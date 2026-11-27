import hashlib
import hmac
import logging
import os
import sys

logger = logging.getLogger(__name__)


def _dev_mode() -> bool:
    return os.getenv("DEBUG", "").lower() in ("1", "true", "yes") or "pytest" in sys.modules


def milestone_payload(
    project_code: str,
    municipality: str,
    progress_pct: float,
    paid_pct: float,
    photo_hash: str,
    latitude: float,
    longitude: float,
    iso_timestamp: str,
) -> str:
    return "|".join(
        [
            project_code.strip(),
            municipality.strip(),
            f"{float(progress_pct):.2f}",
            f"{float(paid_pct):.2f}",
            photo_hash.strip().lower(),
            f"{float(latitude):.6f}",
            f"{float(longitude):.6f}",
            iso_timestamp.strip(),
        ]
    )


def milestone_signature(
    project_code: str,
    municipality: str,
    progress_pct: float,
    paid_pct: float,
    photo_hash: str,
    latitude: float,
    longitude: float,
    iso_timestamp: str,
    secret: str | None = None,
) -> str:
    key = (secret or os.getenv("MILESTONE_HMAC_SECRET", "baladiya-dev-hmac-secret")).encode()
    payload = milestone_payload(
        project_code,
        municipality,
        progress_pct,
        paid_pct,
        photo_hash,
        latitude,
        longitude,
        iso_timestamp,
    )
    return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_packet_signature(packet, secret: str | None = None) -> bool:
    # Server side fails closed: no configured secret outside dev mode = reject every packet.
    if secret is None and not os.getenv("MILESTONE_HMAC_SECRET") and not _dev_mode():
        logger.error("MILESTONE_HMAC_SECRET is not set: rejecting every milestone packet")
        return False
    expected = milestone_signature(
        packet.project_code,
        packet.municipality,
        packet.progress_pct,
        packet.paid_pct,
        packet.photo_hash,
        packet.latitude,
        packet.longitude,
        packet.iso_timestamp,
        secret=secret,
    )
    return hmac.compare_digest(expected.encode("utf-8"), packet.signature_hmac.encode("utf-8"))


def sign_packet(packet, secret: str | None = None) -> str:
    return milestone_signature(
        packet.project_code,
        packet.municipality,
        packet.progress_pct,
        packet.paid_pct,
        packet.photo_hash,
        packet.latitude,
        packet.longitude,
        packet.iso_timestamp,
        secret=secret,
    )
