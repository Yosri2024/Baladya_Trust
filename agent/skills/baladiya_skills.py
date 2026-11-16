"""
Week 2 — money math and ZK voter skills (Guide §5.9).

Both skills are deterministic and pure (no LLM, no DB): the golden rule
of the project is that money thresholds and hashing stay in tested
Python — the LLM only handles language.

- QuadraticFundingMathSkill: (Σ√cᵢ)² − Σcᵢ matching, capped by the
  available pool. Mirrors mcp_server.compute_quadratic_funding exactly;
  a test locks the two implementations together.
- ZKSoulboundResidencyVoterSkill: salted SHA-256 residency commitment
  ("0x" + 64 hex = 66 chars, fits StakeholderUser.residency_commitment)
  plus a non-transferable ("soulbound") voter token derived from the
  commitment itself — transferring the token would require revealing
  the voter secret.
"""
import hashlib
import math
from dataclasses import dataclass

COMMITMENT_PREFIX = "0x"


def _hash66(payload: str) -> str:
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return COMMITMENT_PREFIX + digest


@dataclass
class QuadraticFundingMathSkill:
    skill_name: str = "QuadraticFundingMathSkill"

    def execute(
        self, contributions: list[float], matching_pool_tnd: float | None = None
    ) -> dict:
        """Public matching for a proposal: (Σ√cᵢ)² − Σcᵢ, capped by pool."""
        amounts = [float(value) for value in contributions]
        if any(amount < 0 for amount in amounts):
            return {"skill": self.skill_name, "error": "NEGATIVE_CONTRIBUTION"}

        positive = [amount for amount in amounts if amount > 0]
        total = sum(positive)
        raw_match = (sum(math.sqrt(amount) for amount in positive) ** 2) - total
        match = max(0.0, raw_match)
        capped = min(match, matching_pool_tnd) if matching_pool_tnd is not None else match

        return {
            "skill": self.skill_name,
            "contributor_count": len(positive),
            "total_contributions_tnd": round(total, 2),
            "quadratic_match_tnd": round(match, 2),
            "capped_match_tnd": round(capped, 2),
            "matching_pool_tnd": (
                round(float(matching_pool_tnd), 2)
                if matching_pool_tnd is not None
                else None
            ),
            "pool_exhausted": bool(
                matching_pool_tnd is not None and match > matching_pool_tnd
            ),
            "matching_ratio": round(match / total, 4) if total > 0 else 0.0,
        }


@dataclass
class ZKSoulboundResidencyVoterSkill:
    skill_name: str = "ZKSoulboundResidencyVoterSkill"
    soulbound_domain: str = "baladiya-soulbound-voter-v1"

    def _commitment(self, voter_secret: str, municipality: str, salt: str) -> str:
        return _hash66(f"{voter_secret}|{municipality}|{salt}")

    def execute(self, voter_secret: str, municipality: str, salt: str) -> dict:
        """
        Register a residency commitment without revealing the identity:
        only the salted hash is stored publicly.
        """
        if not voter_secret or not salt or not municipality:
            return {"skill": self.skill_name, "error": "MISSING_INPUT"}

        commitment = self._commitment(voter_secret, municipality, salt)
        # Soulbound token: derived from the commitment itself, so the token
        # cannot be moved to another wallet without knowing the secret.
        token_id = _hash66(f"{commitment}|{self.soulbound_domain}")

        return {
            "skill": self.skill_name,
            "municipality": municipality,
            "residency_commitment": commitment,
            "voter_token_id": token_id,
            "is_soulbound": True,
            "transferable": False,
        }

    def verify(
        self,
        claimed_commitment: str,
        voter_secret: str,
        municipality: str,
        salt: str,
    ) -> bool:
        """True iff the secret + salt reproduce the claimed commitment."""
        if not voter_secret or not salt or not municipality:
            return False
        return self._commitment(voter_secret, municipality, salt) == claimed_commitment
