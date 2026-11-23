"""
Web3.py client for BaladiyaLedger.sol (Anvil, Polygon Amoy or Arbitrum Sepolia).

Differences from the Track 1 starter:
- real transactions only: there is NO simulated "offline" mode that invents a tx hash.
  If the node is unreachable or the contract reverts, `SettlementError` is raised
  and the agent records the failure instead of a fake receipt;
- revert reasons from the contract are surfaced in `SettlementError.revert_reason`;
- the ABI is loaded from `contracts/BaladiyaLedger.abi.json` (written by deploy.py)
  and falls back to the embedded ABI below.
"""
import json
import logging
import os
from pathlib import Path

from .zk_commitment import build_tranche_commitment

logger = logging.getLogger(__name__)

CONTRACTS_DIR = Path(__file__).resolve().parent

CHAIN_NAMES = {
    31337: "Foundry-Anvil-Local",
    80002: "Polygon-Amoy",
    421614: "Arbitrum-Sepolia",
}

EMBEDDED_ABI = [
    {
        "type": "function",
        "name": "releaseTranche",
        "stateMutability": "nonpayable",
        "inputs": [
            {"name": "commitment", "type": "bytes32"},
            {"name": "projectCode", "type": "string"},
            {"name": "trancheIndex", "type": "uint8"},
            {"name": "amountMillimes", "type": "uint256"},
            {"name": "progressBp", "type": "uint16"},
            {"name": "paidBp", "type": "uint16"},
        ],
        "outputs": [],
    },
    {
        "type": "function",
        "name": "registerVoter",
        "stateMutability": "nonpayable",
        "inputs": [
            {"name": "residencyCommitment", "type": "bytes32"},
            {"name": "municipality", "type": "string"},
        ],
        "outputs": [],
    },
    {
        "type": "function",
        "name": "releasedTranches",
        "stateMutability": "view",
        "inputs": [{"name": "projectCode", "type": "string"}],
        "outputs": [{"name": "", "type": "uint8"}],
    },
    {
        "type": "function",
        "name": "releases",
        "stateMutability": "view",
        "inputs": [{"name": "", "type": "bytes32"}],
        "outputs": [
            {"name": "commitment", "type": "bytes32"},
            {"name": "projectCode", "type": "string"},
            {"name": "trancheIndex", "type": "uint8"},
            {"name": "amountMillimes", "type": "uint256"},
            {"name": "progressBp", "type": "uint16"},
            {"name": "paidBp", "type": "uint16"},
            {"name": "timestamp", "type": "uint256"},
            {"name": "releasedBy", "type": "address"},
        ],
    },
    {
        "type": "function",
        "name": "isVoter",
        "stateMutability": "view",
        "inputs": [{"name": "", "type": "bytes32"}],
        "outputs": [{"name": "", "type": "bool"}],
    },
]


class SettlementError(RuntimeError):
    """Raised when the chain is unreachable or the contract rejects the transaction."""

    def __init__(self, message: str, revert_reason: str | None = None):
        super().__init__(message)
        self.revert_reason = revert_reason


def _load_abi() -> list:
    abi_file = CONTRACTS_DIR / "BaladiyaLedger.abi.json"
    if abi_file.exists():
        return json.loads(abi_file.read_text())
    return EMBEDDED_ABI


def _revert_reason(exc: Exception) -> str:
    text = str(exc)
    for marker in ("execution reverted: ", "revert "):
        if marker in text:
            return text.split(marker, 1)[1].strip(" '\"")
    return text


class LedgerClient:
    def __init__(self, rpc_url=None, contract_address=None, private_key=None):
        from web3 import Web3

        self.rpc_url = rpc_url or os.getenv("WEB3_RPC_URL", "http://localhost:8545")
        address = contract_address or os.getenv("CONTRACT_ADDRESS", "")
        key = private_key or os.getenv("AGENT_PRIVATE_KEY", "")
        if not address:
            raise SettlementError("CONTRACT_ADDRESS must be set")

        self.w3 = Web3(Web3.HTTPProvider(self.rpc_url, request_kwargs={"timeout": 10}))
        if not self.w3.is_connected():
            raise SettlementError(f"Blockchain node unreachable at {self.rpc_url}")
        # The key is only needed to SEND transactions; read-only callers (dashboard) omit it.
        self.account = self.w3.eth.account.from_key(key) if key else None
        self.contract = self.w3.eth.contract(
            address=Web3.to_checksum_address(address), abi=_load_abi()
        )
        self.chain_id = self.w3.eth.chain_id
        self.network_name = CHAIN_NAMES.get(self.chain_id, f"chain-{self.chain_id}")

    def _send(self, fn) -> dict:
        if self.account is None:
            raise SettlementError("AGENT_PRIVATE_KEY must be set to send transactions")
        try:
            fn.call({"from": self.account.address})  # pre-flight: surfaces the revert reason
        except Exception as exc:  # web3 ContractLogicError and friends
            reason = _revert_reason(exc)
            raise SettlementError(f"Contract rejected the call: {reason}", reason) from exc

        tx = fn.build_transaction(
            {
                "from": self.account.address,
                "nonce": self.w3.eth.get_transaction_count(self.account.address),
                "chainId": self.chain_id,
            }
        )
        signed = self.account.sign_transaction(tx)
        tx_hash = self.w3.eth.send_raw_transaction(signed.raw_transaction)
        receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash, timeout=30)
        if receipt.status != 1:
            raise SettlementError(f"Transaction {tx_hash.hex()} failed on-chain")
        return {
            "tx_hash": "0x" + tx_hash.hex().removeprefix("0x"),
            "block_number": receipt.blockNumber,
            "network": self.network_name,
        }

    def release_tranche(self, *, commitment: str, project_code: str, tranche_index: int,
                        amount_millimes: int, progress_bp: int, paid_bp: int) -> dict:
        fn = self.contract.functions.releaseTranche(
            bytes.fromhex(commitment.removeprefix("0x")),
            project_code, tranche_index, amount_millimes, progress_bp, paid_bp,
        )
        return self._send(fn)

    def register_voter(self, residency_commitment: str, municipality: str) -> dict:
        fn = self.contract.functions.registerVoter(
            bytes.fromhex(residency_commitment.removeprefix("0x")), municipality
        )
        return self._send(fn)

    def released_tranches(self, project_code: str) -> int:
        return int(self.contract.functions.releasedTranches(project_code).call())

    def verify_receipt(self, tx_hash: str, commitment: str) -> dict:
        """Independent check used by the dashboard: does the chain agree with our database?"""
        try:
            receipt = self.w3.eth.get_transaction_receipt(tx_hash)
        except Exception:
            return {"tx_found": False, "commitment_matches": False}
        stored = self.contract.functions.releases(bytes.fromhex(commitment.removeprefix("0x"))).call()
        on_chain = "0x" + bytes(stored[0]).hex()
        return {
            "tx_found": True,
            "tx_succeeded": receipt.status == 1,
            "block_number": receipt.blockNumber,
            "commitment_matches": on_chain == commitment.lower() and stored[6] > 0,
            "project_code": stored[1],
            "tranche_index": stored[2],
            "amount_millimes": stored[3],
            "network": self.network_name,
        }

    def is_voter(self, residency_commitment: str) -> bool:
        return bool(
            self.contract.functions.isVoter(
                bytes.fromhex(residency_commitment.removeprefix("0x"))
            ).call()
        )


def settle_tranche_on_chain(*, project_code: str, tranche_index: int, amount_tnd: float,
                            progress_pct: float, paid_pct: float, photo_hash: str,
                            latitude: float, longitude: float, thread_id: str) -> dict:
    """Build the commitment, anchor it on-chain, return the receipt for OnChainZKReceipt."""
    built = build_tranche_commitment(
        project_code=project_code, tranche_index=tranche_index, amount_tnd=amount_tnd,
        progress_pct=progress_pct, paid_pct=paid_pct, photo_hash=photo_hash,
        latitude=latitude, longitude=longitude, thread_id=thread_id,
    )
    sent = LedgerClient().release_tranche(
        commitment=built["commitment"], project_code=project_code,
        tranche_index=tranche_index, amount_millimes=built["amount_millimes"],
        progress_bp=built["progress_bp"], paid_bp=built["paid_bp"],
    )
    return {
        "zk_commitment_hash": built["commitment"],
        "tx_hash": sent["tx_hash"],
        "block_number": sent["block_number"],
        "network": sent["network"],
        "public_inputs": {
            "project_code": project_code,
            "tranche_index": tranche_index,
            "amount_millimes": built["amount_millimes"],
            "progress_bp": built["progress_bp"],
            "paid_bp": built["paid_bp"],
            "max_lag_bp": 2000,
        },
    }
