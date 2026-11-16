"""
Week 2 — tests for QuadraticFundingMathSkill and
ZKSoulboundResidencyVoterSkill. All offline and deterministic.
"""
import pytest

from agent.skills.baladiya_skills import (
    QuadraticFundingMathSkill,
    ZKSoulboundResidencyVoterSkill,
)


# ------------------------------------------------- QuadraticFundingMathSkill
def test_qf_rewards_many_small_voters():
    result = QuadraticFundingMathSkill().execute([1.0] * 100)
    assert result["quadratic_match_tnd"] == 9_900.0  # (100·√1)² − 100
    assert result["total_contributions_tnd"] == 100.0


def test_qf_ignores_one_whale():
    result = QuadraticFundingMathSkill().execute([100.0])
    assert result["quadratic_match_tnd"] == 0.0  # (10)² − 100 = 0


def test_qf_insufficient_pool_is_normalized():
    result = QuadraticFundingMathSkill().execute(
        [1.0] * 100, matching_pool_tnd=5_000.0
    )
    assert result["quadratic_match_tnd"] == 9_900.0
    assert result["capped_match_tnd"] == 5_000.0
    assert result["pool_exhausted"] is True


def test_qf_sufficient_pool_is_not_capped():
    result = QuadraticFundingMathSkill().execute(
        [1.0] * 100, matching_pool_tnd=50_000.0
    )
    assert result["capped_match_tnd"] == 9_900.0
    assert result["pool_exhausted"] is False


def test_qf_rejects_negative_contributions():
    result = QuadraticFundingMathSkill().execute([10.0, -5.0])
    assert result["error"] == "NEGATIVE_CONTRIBUTION"


def test_qf_empty_and_zero_contributions():
    result = QuadraticFundingMathSkill().execute([])
    assert result["quadratic_match_tnd"] == 0.0
    assert result["matching_ratio"] == 0.0


def test_qf_matches_mcp_implementation():
    """The skill and the MCP tool must never disagree on money math."""
    from mcp_server.tunisovereign_mcp import compute_quadratic_funding

    cases = [
        ([1.0] * 100, None),
        ([1.0] * 100, 5_000.0),
        ([100.0], None),
        ([3.0, 7.0, 30.0, 150.0, 480.0], 900.0),
        ([0.0, 0.0, 25.0], 1_000.0),
    ]
    for contributions, pool in cases:
        skill_out = QuadraticFundingMathSkill().execute(contributions, pool)
        mcp_out = compute_quadratic_funding(contributions, pool)
        for key in (
            "total_contributions_tnd",
            "quadratic_match_tnd",
            "capped_match_tnd",
            "pool_exhausted",
            "matching_ratio",
        ):
            assert skill_out[key] == mcp_out[key], (key, contributions, pool)


# ------------------------------------------- ZKSoulboundResidencyVoterSkill
def test_zk_same_input_and_salt_gives_same_commitment():
    skill = ZKSoulboundResidencyVoterSkill()
    first = skill.execute("citizen-secret-1", "Kasserine", "pepper-42")
    second = skill.execute("citizen-secret-1", "Kasserine", "pepper-42")
    assert first["residency_commitment"] == second["residency_commitment"]
    assert first["voter_token_id"] == second["voter_token_id"]


def test_zk_different_salt_gives_different_commitment():
    skill = ZKSoulboundResidencyVoterSkill()
    first = skill.execute("citizen-secret-1", "Kasserine", "pepper-42")
    second = skill.execute("citizen-secret-1", "Kasserine", "pepper-43")
    assert first["residency_commitment"] != second["residency_commitment"]
    assert first["voter_token_id"] != second["voter_token_id"]


def test_zk_commitment_fits_model_field():
    skill = ZKSoulboundResidencyVoterSkill()
    result = skill.execute("citizen-secret-1", "Kasserine", "pepper-42")
    commitment = result["residency_commitment"]
    assert len(commitment) == 66  # 0x + 64 hex — StakeholderUser field limit
    assert commitment.startswith("0x")
    int(commitment[2:], 16)  # valid hex


def test_zk_token_is_soulbound():
    result = ZKSoulboundResidencyVoterSkill().execute(
        "citizen-secret-1", "Kasserine", "pepper-42"
    )
    assert result["is_soulbound"] is True
    assert result["transferable"] is False
    # token derives from the commitment: moving it would need the secret
    assert result["voter_token_id"] not in (result["residency_commitment"],)


def test_zk_missing_input_rejected():
    skill = ZKSoulboundResidencyVoterSkill()
    assert skill.execute("", "Kasserine", "salt")["error"] == "MISSING_INPUT"
    assert skill.execute("secret", "Kasserine", "")["error"] == "MISSING_INPUT"


def test_zk_verify_roundtrip_and_tamper():
    skill = ZKSoulboundResidencyVoterSkill()
    result = skill.execute("citizen-secret-1", "Kasserine", "pepper-42")

    assert (
        skill.verify(
            result["residency_commitment"], "citizen-secret-1", "Kasserine", "pepper-42"
        )
        is True
    )
    assert (
        skill.verify(
            result["residency_commitment"], "citizen-secret-1", "Kasserine", "pepper-43"
        )
        is False
    )
    assert (
        skill.verify(
            result["residency_commitment"], "other-secret", "Kasserine", "pepper-42"
        )
        is False
    )
    assert skill.verify(result["residency_commitment"], "", "Kasserine", "pepper-42") is False
