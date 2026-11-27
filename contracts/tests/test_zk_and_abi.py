"""Pure-Python tests (no node, no Django): commitment properties and ABI/contract consistency."""
import re
from pathlib import Path

import pytest

from contracts import web3_zk_client
from contracts.zk_commitment import CommitmentError, build_tranche_commitment

BASE = dict(project_code="SIM-0001", tranche_index=1, amount_tnd=25000.0, progress_pct=50.0,
            paid_pct=45.0, photo_hash="ab" * 32, latitude=35.1676, longitude=8.8365,
            thread_id="thread-1")


def test_commitment_is_66_chars_and_deterministic(monkeypatch):
    monkeypatch.setenv("ZK_SALT_SECRET", "s1")
    first, second = build_tranche_commitment(**BASE), build_tranche_commitment(**BASE)
    assert first == second
    assert len(first["commitment"]) == 66 and first["commitment"].startswith("0x")
    assert first["amount_millimes"] == 25_000_000
    assert (first["progress_bp"], first["paid_bp"]) == (5000, 4500)


def test_different_secret_or_thread_changes_commitment(monkeypatch):
    monkeypatch.setenv("ZK_SALT_SECRET", "s1")
    a = build_tranche_commitment(**BASE)["commitment"]
    monkeypatch.setenv("ZK_SALT_SECRET", "s2")
    b = build_tranche_commitment(**BASE)["commitment"]
    c = build_tranche_commitment(**{**BASE, "thread_id": "thread-2"})["commitment"]
    assert len({a, b, c}) == 3


def test_evidence_is_bound_into_the_commitment(monkeypatch):
    monkeypatch.setenv("ZK_SALT_SECRET", "s1")
    a = build_tranche_commitment(**BASE)["commitment"]
    b = build_tranche_commitment(**{**BASE, "photo_hash": "cd" * 32})["commitment"]
    assert a != b


def test_range_constraint_rejects_lag_above_20(monkeypatch):
    monkeypatch.setenv("ZK_SALT_SECRET", "s1")
    with pytest.raises(CommitmentError):
        build_tranche_commitment(**{**BASE, "progress_pct": 30.0, "paid_pct": 55.0})  # 25 points
    # exactly 20 points is accepted, like the contract
    assert build_tranche_commitment(**{**BASE, "progress_pct": 30.0, "paid_pct": 50.0})


def test_missing_or_placeholder_secret_is_refused_outside_dev_mode(monkeypatch):
    from contracts import zk_commitment

    monkeypatch.setattr(zk_commitment, "_dev_mode", lambda: False)
    monkeypatch.setenv("ZK_SALT_SECRET", "")
    with pytest.raises(CommitmentError):
        build_tranche_commitment(**BASE)
    monkeypatch.setenv("ZK_SALT_SECRET", "dev-only-change-me")  # the published placeholder is not a secret
    with pytest.raises(CommitmentError):
        build_tranche_commitment(**BASE)
    monkeypatch.setenv("ZK_SALT_SECRET", "a-real-private-value")
    assert build_tranche_commitment(**BASE)["commitment"].startswith("0x")


def test_embedded_abi_matches_solidity_signatures():
    source = (Path(__file__).resolve().parent.parent / "BaladiyaLedger.sol").read_text()
    for entry in web3_zk_client.EMBEDDED_ABI:
        name = entry["name"]
        match = re.search(rf"function {name}\s*\((.*?)\)", source, re.S)
        if match:
            sol_types = [p.split()[0] for p in match.group(1).split(",") if p.strip()]
            assert sol_types == [i["type"] for i in entry["inputs"]], name
        else:  # public state variable: Solidity generates the getter
            assert re.search(rf"mapping\(.*?\)\s+public\s+{name}\b", source), (
                f"{name} is neither a function nor a public mapping in BaladiyaLedger.sol"
            )
