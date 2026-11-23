"""
Compile and deploy BaladiyaLedger.sol with py-solc-x + Web3.py.

    python -m contracts.deploy

Needs a running node (docker compose up -d anvil-blockchain) and, the first time,
internet access so py-solc-x can download solc 0.8.20. Writes
contracts/BaladiyaLedger.abi.json and contracts/deployed.json (both git-ignorable).
It never edits your .env: copy the printed address into CONTRACT_ADDRESS yourself.
On a fresh Anvil with its first default account the address is deterministic.
"""
import json
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

CONTRACTS_DIR = Path(__file__).resolve().parent
SOLC_VERSION = "0.8.20"


def main() -> int:
    from solcx import compile_source, install_solc
    from web3 import Web3

    load_dotenv(CONTRACTS_DIR.parent / ".env")
    rpc_url = os.getenv("WEB3_RPC_URL", "http://localhost:8545")
    key = os.getenv("AGENT_PRIVATE_KEY", "")
    if not key:
        print("AGENT_PRIVATE_KEY is missing from .env", file=sys.stderr)
        return 1

    w3 = Web3(Web3.HTTPProvider(rpc_url))
    for _ in range(30):  # docker compose: Anvil may still be starting
        if w3.is_connected():
            break
        time.sleep(1)
    if not w3.is_connected():
        print(f"No node at {rpc_url} (docker compose up -d anvil-blockchain)", file=sys.stderr)
        return 1

    existing = os.getenv("CONTRACT_ADDRESS", "")
    if existing and w3.eth.get_code(Web3.to_checksum_address(existing)):
        print(f"BaladiyaLedger already deployed at {existing}: nothing to do")
        return 0

    install_solc(SOLC_VERSION)
    source = (CONTRACTS_DIR / "BaladiyaLedger.sol").read_text()
    compiled = compile_source(source, output_values=["abi", "bin"], solc_version=SOLC_VERSION)
    _, interface = next(iter(compiled.items()))

    account = w3.eth.account.from_key(key)
    contract = w3.eth.contract(abi=interface["abi"], bytecode=interface["bin"])
    tx = contract.constructor().build_transaction(
        {
            "from": account.address,
            "nonce": w3.eth.get_transaction_count(account.address),
            "chainId": w3.eth.chain_id,
        }
    )
    signed = account.sign_transaction(tx)
    receipt = w3.eth.wait_for_transaction_receipt(w3.eth.send_raw_transaction(signed.raw_transaction))

    (CONTRACTS_DIR / "BaladiyaLedger.abi.json").write_text(json.dumps(interface["abi"], indent=2))
    (CONTRACTS_DIR / "deployed.json").write_text(
        json.dumps(
            {"address": receipt.contractAddress, "chain_id": w3.eth.chain_id,
             "deployer": account.address, "block": receipt.blockNumber},
            indent=2,
        )
    )
    print(f"BaladiyaLedger deployed at {receipt.contractAddress} (chain {w3.eth.chain_id})")
    print("Set CONTRACT_ADDRESS to this value in your .env")
    return 0


if __name__ == "__main__":
    sys.exit(main())
