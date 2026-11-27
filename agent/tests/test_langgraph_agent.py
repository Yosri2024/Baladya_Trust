"""
Routing tests for the LangGraph loop. All external dependencies are faked through
AgentDeps: no Django, Postgres, MCP, Groq or blockchain node is needed.
"""
import pytest

pytest.importorskip("langgraph")

from langgraph.checkpoint.memory import MemorySaver  # noqa: E402

from agent.langgraph_agent import (  # noqa: E402
    AgentDeps, approve_and_resume, reject_and_stop, run_baladiya_agent_loop,
)


class Recorder:
    def __init__(self):
        self.settle_calls, self.alerts, self.persisted = [], [], []


def make_deps(rec: Recorder, *, progress=60.0, paid=50.0, available=1_000_000.0, estimated=100_000.0,
              reasons=None, evidence="default", dedup_status="SUBMITTED", settle_error=None,
              released=0, released_rows=0):
    ev = ({"progress_pct": progress, "paid_pct": paid, "photo_hash": "ab" * 32,
           "latitude": 35.1, "longitude": 8.8} if evidence == "default" else evidence)

    def settle(**kwargs):
        if settle_error:
            raise settle_error
        rec.settle_calls.append(kwargs)
        return {"zk_commitment_hash": "0x" + "1" * 64, "tx_hash": "0x" + "2" * 64, "block_number": 7,
                "network": "Foundry-Anvil-Local",
                "public_inputs": {"tranche_index": kwargs["tranche_index"]}}

    def eligibility(code):
        lag = (paid - progress) if ev else None
        r = list(reasons) if reasons is not None else (
            ["PROGRESS_LAG_ABOVE_20"] if lag is not None and lag > 20 else [])
        if not ev:
            r.append("NO_MILESTONE_REPORT")
        return {"project_code": code, "eligible": not r, "reasons": r, "next_tranche_index": 1 + released_rows,
                "released_tranches": released,
                "recommended_amount_tnd": estimated / 4.0, "requires_human_approval": True}

    return AgentDeps(
        parse_intent=lambda text: {"intent": "TRANCHE_REQUEST", "project_code": "SIM-0001", "source": "fake"},
        find_duplicates=lambda code: {"found": True, "status": dedup_status},
        get_treasury=lambda name: {"municipality": name, "matching_pool_tnd": 50_000.0,
                                   "available_budget_tnd": available},
        get_contributions=lambda code: [1.0] * 100,
        compute_qf=lambda amounts, pool: {"quadratic_match_tnd": 9900.0},
        check_eligibility=eligibility,
        get_evidence=lambda code: ev,
        assess_milestone=lambda p, q: {"is_anomaly": q - p > 20, "severity": "LOW", "lag": q - p},
        build_commitment=lambda **kw: {"commitment": "0x" + "3" * 64},
        settle=settle,
        persist=lambda state: rec.persisted.append(state.get("outcome")) or len(rec.persisted),
        alert_auditor=lambda state: rec.alerts.append(state.get("hold_reasons")),
    )


STATE = {"thread_id": "t-1", "municipality": "Kasserine", "proposal_code": "SIM-0001",
         "darja_input": "khlass tranche SIM-0001", "trigger_source": "test", "skills_trace": []}


def test_nominal_run_pauses_for_human_approval_then_releases():
    rec, cp = Recorder(), MemorySaver()
    deps = make_deps(rec)
    paused = run_baladiya_agent_loop(dict(STATE), deps, cp)
    assert paused["outcome"] == "AWAITING_APPROVAL"
    assert rec.settle_calls == []  # nothing on-chain before approval

    done = approve_and_resume("t-1", "auditor_x", deps, cp)
    assert done["outcome"] == "RELEASED"
    assert len(rec.settle_calls) == 1
    assert rec.settle_calls[0]["amount_tnd"] == 25_000.0
    assert done["zk_receipt"]["tx_hash"].startswith("0x")


def test_25_point_lag_goes_through_replan_and_sends_no_transaction():
    rec, cp = Recorder(), MemorySaver()
    out = run_baladiya_agent_loop(dict(STATE), make_deps(rec, progress=30.0, paid=55.0), cp)
    assert out["outcome"] == "HELD"
    assert "PROGRESS_LAG_ABOVE_20" in out["hold_reasons"]
    assert rec.settle_calls == [] and rec.alerts  # auditor alerted, no tx
    assert "Replan" in out["skills_trace"]


def test_auditor_rejection_sends_no_transaction():
    rec, cp = Recorder(), MemorySaver()
    deps = make_deps(rec)
    run_baladiya_agent_loop(dict(STATE), deps, cp)
    out = reject_and_stop("t-1", "auditor_x", deps, cp)
    assert out["outcome"] == "REJECTED" and rec.settle_calls == []


def test_budget_shortfall_is_self_corrected_by_capping_the_tranche():
    rec, cp = Recorder(), MemorySaver()
    deps = make_deps(rec, available=10_000.0)  # tranche would be 25 000
    paused = run_baladiya_agent_loop(dict(STATE), deps, cp)
    assert paused["outcome"] == "AWAITING_APPROVAL"
    assert paused["tranche_amount_tnd"] == 10_000.0
    assert paused["replan_count"] == 1


def test_empty_budget_is_held():
    rec, cp = Recorder(), MemorySaver()
    out = run_baladiya_agent_loop(dict(STATE), make_deps(rec, available=0.0), cp)
    assert out["outcome"] == "HELD" and "BUDGET_INSUFFICIENT" in out["hold_reasons"]


def test_merged_duplicate_proposal_is_never_paid():
    rec, cp = Recorder(), MemorySaver()
    out = run_baladiya_agent_loop(dict(STATE), make_deps(rec, dedup_status="MERGED"), cp)
    assert out["outcome"] == "HELD" and "PROPOSAL_MERGED_DUPLICATE" in out["hold_reasons"]


def test_missing_milestone_is_held():
    rec, cp = Recorder(), MemorySaver()
    out = run_baladiya_agent_loop(dict(STATE), make_deps(rec, evidence=None), cp)
    assert out["outcome"] == "HELD" and "NO_MILESTONE_REPORT" in out["hold_reasons"]


def test_contract_revert_is_recorded_not_raised():
    class Revert(Exception):
        revert_reason = "Tranche out of order"

    rec, cp = Recorder(), MemorySaver()
    deps = make_deps(rec, settle_error=Revert("boom"))
    run_baladiya_agent_loop(dict(STATE), deps, cp)
    out = approve_and_resume("t-1", "auditor_x", deps, cp)
    assert out["outcome"] == "SETTLEMENT_FAILED"
    assert any("Tranche out of order" in r for r in out["hold_reasons"])


def test_reused_thread_id_never_resumes_an_old_run():
    rec, cp = Recorder(), MemorySaver()
    deps = make_deps(rec)
    first = run_baladiya_agent_loop(dict(STATE), deps, cp)
    second = run_baladiya_agent_loop(dict(STATE), deps, cp)
    assert first["thread_id"] != second["thread_id"]


def test_cannot_approve_a_thread_that_is_not_waiting():
    rec, cp = Recorder(), MemorySaver()
    deps = make_deps(rec, progress=30.0, paid=55.0)
    run_baladiya_agent_loop(dict(STATE), deps, cp)
    with pytest.raises(ValueError):
        approve_and_resume("t-1", "auditor_x", deps, cp)


def test_tranche_index_uses_released_count_not_precreated_rows():
    """4 Tranche rows exist (none released): next index must be 1, as the contract expects."""
    rec, cp = Recorder(), MemorySaver()
    deps = make_deps(rec, released=0, released_rows=4)
    run_baladiya_agent_loop(dict(STATE), deps, cp)
    approve_and_resume("t-1", "auditor_x", deps, cp)
    assert rec.settle_calls[0]["tranche_index"] == 1


def test_second_tranche_index_follows_released_count():
    rec, cp = Recorder(), MemorySaver()
    deps = make_deps(rec, released=1, released_rows=4)
    run_baladiya_agent_loop(dict(STATE), deps, cp)
    approve_and_resume("t-1", "auditor_x", deps, cp)
    assert rec.settle_calls[0]["tranche_index"] == 2


def test_treasury_is_taken_from_the_proposal_municipality_not_the_request():
    rec, cp = Recorder(), MemorySaver()
    deps = make_deps(rec)
    seen = []
    deps.get_treasury = lambda name: seen.append(name) or {
        "municipality": name, "matching_pool_tnd": 1.0, "available_budget_tnd": 1_000_000.0}
    deps.resolve_municipality = lambda code: "Kasserine"
    run_baladiya_agent_loop({**STATE, "municipality": "Tunis"}, deps, cp)
    assert seen == ["Kasserine"]


def test_grpc_alert_with_a_known_code_never_calls_the_llm():
    rec, cp = Recorder(), MemorySaver()
    deps = make_deps(rec)

    def boom(text):
        raise AssertionError("the LLM must not be called for machine-generated alerts")

    deps.parse_intent = boom
    out = run_baladiya_agent_loop({**STATE, "trigger_source": "gRPC_Milestone_Lag"}, deps, cp)
    assert out["parsed_intent"]["source"] == "heuristic"


def test_heuristic_intent_matches_whole_words_only():
    from agent.langgraph_agent import heuristic_parse_intent as parse

    assert parse("probleme au village SIM-0001")["intent"] == "COMPLAINT"  # not "lag" in "village"
    assert parse("la plage est sale")["intent"] == "OTHER"
    assert parse("khlass tranche SIM-0001")["intent"] == "TRANCHE_REQUEST"
    assert parse("lag SIM-0001")["intent"] == "TRANCHE_REQUEST"


def test_complaint_or_status_query_never_starts_the_payment_flow():
    for intent in ("COMPLAINT", "STATUS_QUERY"):
        rec, cp = Recorder(), MemorySaver()
        deps = make_deps(rec)
        deps.parse_intent = lambda text, i=intent: {"intent": i, "project_code": "SIM-0001", "source": "fake"}
        called = []
        deps.get_treasury = lambda name: called.append(name) or {}
        out = run_baladiya_agent_loop({**STATE, "thread_id": f"t-{intent}"}, deps, cp)
        assert out["outcome"] == "NO_ACTION", intent
        assert called == [] and rec.settle_calls == [] and rec.alerts == []  # nothing run, nobody paged
        assert rec.persisted == ["NO_ACTION"]  # but the exchange is still auditable


def test_machine_alerts_are_never_skipped_by_the_intent_filter():
    rec, cp = Recorder(), MemorySaver()
    deps = make_deps(rec, progress=30.0, paid=55.0)
    out = run_baladiya_agent_loop(
        {**STATE, "trigger_source": "gRPC_Milestone_Lag", "darja_input": "plainte village"}, deps, cp)
    assert out["outcome"] == "HELD"  # ran the full pipeline despite a complaint-like text
