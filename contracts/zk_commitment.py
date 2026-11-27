"""
Salted commitments for Baladiya-Trust (pure Python: hashlib + hmac only).

Why this module has no web3 import: the agent and the unit tests must be able to
build and check commitments without a blockchain node.

Tranche commitment
------------------
C = SHA-256( project | tranche | amount_millimes | progress_bp | paid_bp
             | photo_hash | latitude | longitude | salt )

The contractor evidence (photo hash and GPS position) stays off-chain; only C is
anchored. The salt is NOT stored anywhere: it is re-derived with
HMAC(ZK_SALT_SECRET, thread_id|project|tranche), so an auditor who holds the
secret can reproduce C and prove the evidence matches, while an outsider cannot
brute-force the low-entropy inputs (progress, amount) without the secret.
"""
import hashlib
import hmac
import logging
import os
import sys

logger = logging.getLogger(__name__)

MAX_LAG_POINTS = 20.0  # same threshold as ml_anomaly.evaluate_progress_lag
_DEV_SECRET = "dev-only-change-me"


class CommitmentError(ValueError):
    """The private witness violates the range constraint (no valid commitment)."""


def _dev_mode() -> bool:
    return os.getenv("DEBUG", "").lower() in ("1", "true", "yes") or "pytest" in sys.modules


def _secret() -> bytes:
    value = os.getenv("ZK_SALT_SECRET", "")
    if not value or value == _DEV_SECRET:
        if not _dev_mode():
            raise CommitmentError("ZK_SALT_SECRET must be set to a private random value when DEBUG is off")
        logger.warning("ZK_SALT_SECRET not set: using the insecure development secret")
        value = _DEV_SECRET
    return value.encode("utf-8")


def derive_salt(thread_id: str, project_code: str, tranche_index: int) -> str:
    message = f"{thread_id}|{project_code}|{tranche_index}".encode("utf-8")
    return hmac.new(_secret(), message, hashlib.sha256).hexdigest()


def to_millimes(amount_tnd: float) -> int:
    """TND has 3 decimals: 1 TND = 1000 millimes (integers on-chain, no floats)."""
    return int(round(float(amount_tnd) * 1000))


def to_basis_points(pct: float) -> int:
    """Percent -> basis points (100 % = 10 000)."""
    return int(round(float(pct) * 100))


def build_tranche_commitment(
    *,
    project_code: str,
    tranche_index: int,
    amount_tnd: float,
    progress_pct: float,
    paid_pct: float,
    photo_hash: str,
    latitude: float,
    longitude: float,
    thread_id: str,
    max_lag: float = MAX_LAG_POINTS,
) -> dict:
    if not (0.0 <= progress_pct <= 100.0 and 0.0 <= paid_pct <= 100.0):
        raise CommitmentError("progress_pct and paid_pct must be within [0, 100]")
    if amount_tnd <= 0:
        raise CommitmentError("amount_tnd must be positive")
    lag = paid_pct - progress_pct
    if lag > max_lag:
        raise CommitmentError(
            f"Range constraint violated: paid {paid_pct}% - progress {progress_pct}% "
            f"= {lag:.2f} points > {max_lag}"
        )

    amount_millimes = to_millimes(amount_tnd)
    progress_bp = to_basis_points(progress_pct)
    paid_bp = to_basis_points(paid_pct)
    salt = derive_salt(thread_id, project_code, tranche_index)
    witness = "|".join(
        [
            project_code,
            str(tranche_index),
            str(amount_millimes),
            str(progress_bp),
            str(paid_bp),
            photo_hash,
            f"{latitude:.6f}",
            f"{longitude:.6f}",
            salt,
        ]
    )
    return {
        "commitment": "0x" + hashlib.sha256(witness.encode("utf-8")).hexdigest(),
        "amount_millimes": amount_millimes,
        "progress_bp": progress_bp,
        "paid_bp": paid_bp,
    }
