"""
Baladiya-Trust agent loop — real LangGraph StateGraph (Guide §5.10).

    START -> intake -> dedup -> matching -> milestone_check -> policy_gate
                                                         |PASS            |FAIL
                                                      zk_prove          replan --(cap tranche)--> policy_gate
                                                         |                 |
                                              [interrupt_before]        record -> END
                                                       settle
                                                         |
                                                       record -> END

    1. Intake : reçoit la proposition du citoyen.
    2. Dedup : détecte les propositions similaires.
    3. Matching : calcule ou prépare le financement.
    4. Milestone Check : vérifie l'avancement des travaux.
    5. Policy Gate : vérifie les règles.
    6. Replan : adapte le parcours si nécessaire.
    7. ZK Prove : prépare une preuve cryptographique.
    8. Settle : effectue le règlement après validation.

Golden rule: the LLM only does language work (Darja intent parsing). Money, thresholds
and hashing are deterministic Python (MCP tools, skills, ml_anomaly, zk_commitment).

Human gate: the graph is compiled with `interrupt_before=["settle"]`; nothing is sent
on-chain until an auditor calls `approve_and_resume`.
Persistence: every node transition is checkpointed (PostgresSaver in production,
MemorySaver in tests), and the final outcome is written to `AgentLoopExecution`.

External dependencies (DB, MCP, chain, Groq) are injected through `AgentDeps`, so the
routing logic is unit-tested without Django, Postgres, a node or an API key.
"""
from __future__ import annotations

import json
import logging
import operator
import os
import re
import uuid
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any, Callable, Optional, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

logger = logging.getLogger(__name__)

MAX_LAG_POINTS = 20.0
MAX_REPLANS = 2
NON_TRANCHE_INTENTS = ("STATUS_QUERY", "COMPLAINT")
PROJECT_CODE_RE = re.compile(r"\b[A-Z]{2,6}-[A-Z]?\d{2,6}\b")


class AgentState(TypedDict, total=False):
    # inputs (same keys the REST webhook and the gRPC servicer already send)
    thread_id: str
    trigger_source: str
    municipality: str
    proposal_code: str
    darja_input: str
    # node outputs
    parsed_intent: dict
    dedup: dict
    treasury: dict
    quadratic: dict
    eligibility: dict
    evidence: dict
    anomaly_report: dict
    budget_decision: dict
    hold_reasons: list
    replan_count: int
    tranche_amount_tnd: float
    zk_receipt: dict
    zk_commitment: dict
    approved_by: str
    outcome: str
    confidence: float
    final_explanation: str
    execution_id: int
    skills_trace: Annotated[list, operator.add]
    mcp_tools: Annotated[list, operator.add]


# ----------------------------------------------------------------------------
# Dependencies (injectable)
# ----------------------------------------------------------------------------
@dataclass
class AgentDeps:
    parse_intent: Callable[[str], dict]
    find_duplicates: Callable[[str], dict]            # project_code -> dedup info
    get_treasury: Callable[[str], dict]               # municipality -> treasury snapshot (MCP)
    get_contributions: Callable[[str], list]          # project_code -> [amount_tnd]
    compute_qf: Callable[[list, Optional[float]], dict]  # (MCP)
    check_eligibility: Callable[[str], dict]          # project_code -> eligibility (MCP)
    get_evidence: Callable[[str], Optional[dict]]     # latest milestone evidence
    assess_milestone: Callable[[float, float], dict]  # ML lag evaluation
    build_commitment: Callable[..., dict]
    settle: Callable[..., dict]                       # on-chain release
    persist: Callable[[dict], Optional[int]]
    alert_auditor: Callable[[dict], None]
    # Municipality of the proposal itself; the request value is only a fallback.
    resolve_municipality: Callable[[str], Optional[str]] = lambda code: None
    extra: dict = field(default_factory=dict)


# ----------------------------------------------------------------------------
# Language layer (the ONLY place an LLM is used)
# ----------------------------------------------------------------------------
_KNOWN_INTENTS = {"TRANCHE_REQUEST", "STATUS_QUERY", "COMPLAINT", "OTHER"}


def _has_word(text: str, words) -> bool:
    """Whole-word match: 'lag' must not fire on 'village', 'plage' or 'flag'."""
    return re.search(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b", text) is not None


def heuristic_parse_intent(text: str) -> dict:
    lowered = (text or "").lower()
    match = PROJECT_CODE_RE.search(text or "")
    if _has_word(lowered, ("tranche", "paiement", "payment", "khlass", "flous", "lag")):
        intent = "TRANCHE_REQUEST"
    elif _has_word(lowered, ("etat", "état", "status", "win wsal", "avancement")):
        intent = "STATUS_QUERY"
    elif _has_word(lowered, ("plainte", "complaint", "mochkla", "problème", "probleme")):
        intent = "COMPLAINT"
    else:
        intent = "OTHER"
    return {"intent": intent, "project_code": match.group(0) if match else "", "source": "heuristic"}


_INTENT_SYSTEM_PROMPT = (
    "You extract the intent of a Tunisian municipal message (Darja, Arabizi, Arabic or French).\n"
    "TRANCHE_REQUEST: asks to release or pay a tranche (khlass, tranche, paiement, flous, payment).\n"
    "STATUS_QUERY: asks about progress (etat, avancement, win wsal, status).\n"
    "COMPLAINT: reports a problem (plainte, mochkla, probleme).\n"
    "OTHER: anything else.\n"
    'Return ONLY a JSON object with this exact shape: '
    '{"intent": "TRANCHE_REQUEST|STATUS_QUERY|COMPLAINT|OTHER", '
    '"project_code": "SIM-0001 or empty string"}. '
    "No prose, no markdown, no code fences."
)

_INTENT_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": sorted(_KNOWN_INTENTS)},
        "project_code": {"type": "string"},
    },
    "required": ["intent", "project_code"],
}


def _validate_intent(raw: str, source: str) -> dict:
    """Parse a model JSON reply with Pydantic and keep only known intents."""
    from pydantic import BaseModel, field_validator

    class ParsedIntent(BaseModel):
        intent: str
        project_code: str = ""

        @field_validator("intent")
        @classmethod
        def _known(cls, value: str) -> str:
            return value if value in _KNOWN_INTENTS else "OTHER"

    match = re.search(r"\{.*\}", raw or "", re.S)
    if match:
        payload = json.loads(match.group(0))
    else:
        # Tolerate a plain-text reply such as "TRANCHE_REQUEST SIM-0007":
        # some Groq/Ollama models ignore the JSON-only instruction.
        token = next(
            (name for name in _KNOWN_INTENTS if re.search(rf"\b{name}\b", raw or "")),
            "OTHER",
        )
        code = PROJECT_CODE_RE.search(raw or "")
        payload = {"intent": token, "project_code": code.group(0) if code else ""}
    parsed = ParsedIntent(**payload)
    data = parsed.model_dump()
    data["source"] = source
    return data


def ollama_parse_intent(text: str) -> dict:
    """Local Ollama fallback (same JSON contract); any failure falls back to the heuristic."""
    if not text:
        return heuristic_parse_intent(text)
    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "qwen2.5:0.5b")
    try:
        import requests

        response = requests.post(
            f"{base_url}/api/chat",
            json={
                "model": model,
                "stream": False,
                "format": _INTENT_JSON_SCHEMA,
                "options": {"temperature": 0},
                "messages": [
                    {"role": "system", "content": _INTENT_SYSTEM_PROMPT},
                    {"role": "user", "content": text},
                ],
            },
            timeout=float(os.getenv("OLLAMA_TIMEOUT", "60")),
        )
        response.raise_for_status()
        data = _validate_intent(response.json()["message"]["content"], "ollama")
        fallback = heuristic_parse_intent(text)
        if not data["project_code"]:
            data["project_code"] = fallback["project_code"]
        if fallback["intent"] != "OTHER" and fallback["intent"] != data["intent"]:
            data["intent"] = fallback["intent"]
            data["source"] = "ollama+heuristic"
        return data
    except Exception as exc:
        logger.warning("Ollama intent parsing failed (%s); using heuristic", exc)
        return heuristic_parse_intent(text)


def groq_parse_intent(text: str) -> dict:
    """Groq JSON parse validated by Pydantic; failure falls back to Ollama, then the heuristic."""
    api_key = os.getenv("GROQ_API_KEY", "")
    if not text or not api_key or "your_free" in api_key:
        return ollama_parse_intent(text)
    try:
        from groq import Groq

        from agent.skills.darja_clusterer import DEFAULT_GROQ_MODEL

        reply = Groq(api_key=api_key).chat.completions.create(
            model=DEFAULT_GROQ_MODEL,
            temperature=0,
            max_tokens=400,
            messages=[
                {"role": "system", "content": _INTENT_SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
        )
        data = _validate_intent(reply.choices[0].message.content, "groq")
        if not data["project_code"]:
            data["project_code"] = heuristic_parse_intent(text)["project_code"]
        return data
    except Exception:
        logger.exception("Groq intent parsing failed; trying Ollama")
        return ollama_parse_intent(text)


# ----------------------------------------------------------------------------
# Default (Django-backed) dependencies — imported lazily so tests need no Django
# ----------------------------------------------------------------------------
def default_deps() -> AgentDeps:
    from django.utils import timezone

    from agent.skills.baladiya_skills import QuadraticFundingMathSkill
    from agent.skills.darja_clusterer import DarjaProposalClustererSkill
    from backend.tunisovereign_core.ml_anomaly import evaluate_progress_lag
    from backend.tunisovereign_core.models import (
        AgentLoopExecution, MilestoneReport, OnChainZKReceipt, Proposal, Tranche, Vote,
    )
    from contracts.web3_zk_client import settle_tranche_on_chain
    from contracts.zk_commitment import build_tranche_commitment
    from mcp_server import tunisovereign_mcp as mcp_tools

    qf_skill = QuadraticFundingMathSkill()

    def find_duplicates(project_code: str) -> dict:
        proposal = Proposal.objects.filter(project_code=project_code).first()
        if proposal is None:
            return {"found": False}
        base = {"found": True, "status": proposal.status, "cluster_id": proposal.cluster_id}
        if proposal.cluster_id:  # already clustered: do not call Groq again on every run
            return {**base, "mode": "stored"}
        peers = list(
            Proposal.objects.filter(municipality=proposal.municipality, category=proposal.category)
            .order_by("created_at").values("project_code", "title", "text")[:300]
        )
        result = DarjaProposalClustererSkill().execute(peers)
        info = result["assignments"].get(project_code, {})
        return {**base, "mode": result["normalization_mode"], **info}

    def get_contributions(project_code: str) -> list:
        # filter(), not get(): an unknown code must reach the policy gate, not raise DoesNotExist
        return list(Vote.objects.filter(proposal__project_code=project_code)
                    .values_list("amount_tnd", flat=True))

    def resolve_municipality(project_code: str):
        return (Proposal.objects.filter(project_code=project_code)
                .values_list("municipality__name", flat=True).first())

    def get_evidence(project_code: str):
        latest = (MilestoneReport.objects.filter(proposal__project_code=project_code)
                  .order_by("-timestamp").first())
        if latest is None:
            return None
        return {"progress_pct": latest.progress_pct, "paid_pct": latest.paid_pct,
                "photo_hash": latest.photo_hash, "latitude": latest.latitude,
                "longitude": latest.longitude}

    def persist(state: dict) -> Optional[int]:
        fields = {
            "trigger_source": state.get("trigger_source", "unknown"),
            "proposal_code": state.get("proposal_code", ""),
            "outcome": state.get("outcome", ""),
            "darja_transcript": state.get("darja_input", ""),
            "parsed_intent_json": state.get("parsed_intent", {}),
            "mcp_tools_invoked": state.get("mcp_tools", []),
            "skills_executed": state.get("skills_trace", []),
            "final_recommendation": state.get("final_explanation", ""),
            "confidence_score": float(state.get("confidence", 0.0)),
        }
        execution = (AgentLoopExecution.objects.filter(thread_id=state["thread_id"])
                     .order_by("-id").first())
        if execution is None:
            execution = AgentLoopExecution.objects.create(thread_id=state["thread_id"], **fields)
        else:
            for key, value in fields.items():
                setattr(execution, key, value)
            execution.save()

        receipt = state.get("zk_receipt") or {}
        if receipt.get("tx_hash") and not hasattr(execution, "zk_receipt"):
            proposal = Proposal.objects.get(project_code=state["proposal_code"])
            index = receipt["public_inputs"]["tranche_index"]
            tranche, _ = Tranche.objects.get_or_create(
                proposal=proposal, index=index,
                defaults={"amount_tnd": state.get("tranche_amount_tnd", 0.0)},
            )
            tranche.released_at = timezone.now()
            tranche.save(update_fields=["released_at"])
            OnChainZKReceipt.objects.create(
                agent_execution=execution, tranche=tranche,
                zk_commitment_hash=receipt["zk_commitment_hash"],
                public_inputs_json=receipt["public_inputs"], tx_hash=receipt["tx_hash"],
                block_number=receipt["block_number"], network_name=receipt["network"][:32],
            )
        return execution.pk

    def alert_auditor(state: dict) -> None:
        logger.warning("AUDITOR ALERT thread=%s project=%s reasons=%s", state.get("thread_id"),
                       state.get("proposal_code"), state.get("hold_reasons"))
        url = os.getenv("N8N_ALERT_WEBHOOK_URL", "")
        if url:
            try:
                import requests

                requests.post(url, timeout=3, json={
                    "thread_id": state.get("thread_id"), "project_code": state.get("proposal_code"),
                    "outcome": state.get("outcome"), "reasons": state.get("hold_reasons", []),
                })
            except Exception:
                logger.exception("n8n alert webhook failed")

    return AgentDeps(
        parse_intent=groq_parse_intent,
        find_duplicates=find_duplicates,
        get_treasury=mcp_tools.get_municipality_treasury,
        get_contributions=get_contributions,
        compute_qf=lambda amounts, pool: mcp_tools.compute_quadratic_funding(amounts, pool),
        check_eligibility=mcp_tools.check_tranche_eligibility,
        get_evidence=get_evidence,
        assess_milestone=lambda progress, paid: evaluate_progress_lag(progress, paid),
        build_commitment=build_tranche_commitment,
        settle=settle_tranche_on_chain,
        persist=persist,
        alert_auditor=alert_auditor,
        resolve_municipality=resolve_municipality,
        extra={"qf_skill": qf_skill},
    )


# ----------------------------------------------------------------------------
# Graph
# ----------------------------------------------------------------------------
def build_graph(deps: AgentDeps, checkpointer=None):
    def intake(state: AgentState) -> dict:
        text = state.get("darja_input", "")
        if state.get("proposal_code") and str(state.get("trigger_source", "")).startswith("gRPC"):
            parsed = heuristic_parse_intent(text)  # machine-generated alert: no LLM call
        else:
            parsed = deps.parse_intent(text)
        code = state.get("proposal_code") or parsed.get("project_code", "")
        update = {
            "parsed_intent": parsed,
            "proposal_code": code,
            "replan_count": 0,
            "hold_reasons": [],
            "skills_trace": [f"Intake[{parsed.get('source', 'n/a')}]"],
        }
        machine_alert = str(state.get("trigger_source", "")).startswith("gRPC")
        if not machine_alert and parsed.get("intent") in NON_TRANCHE_INTENTS:
            update["outcome"] = "NO_ACTION"  # a question or a complaint never starts a payment flow
        return update

    def route_after_intake(state: AgentState) -> str:
        return "record" if state.get("outcome") == "NO_ACTION" else "dedup"

    def dedup(state: AgentState) -> dict:
        info = deps.find_duplicates(state["proposal_code"]) if state.get("proposal_code") else {}
        return {"dedup": info, "skills_trace": ["DarjaProposalClustererSkill"]}

    def matching(state: AgentState) -> dict:
        code = state.get("proposal_code", "")
        name = (deps.resolve_municipality(code) if code else None) or state.get("municipality", "")
        treasury = deps.get_treasury(name)
        pool = treasury.get("matching_pool_tnd") if isinstance(treasury, dict) else None
        amounts = deps.get_contributions(state["proposal_code"]) if state.get("proposal_code") else []
        qf = deps.compute_qf(amounts, pool)
        return {
            "treasury": treasury,
            "quadratic": qf,
            "mcp_tools": ["get_municipality_treasury", "compute_quadratic_funding"],
            "skills_trace": ["QuadraticFundingMathSkill"],
        }

    def milestone_check(state: AgentState) -> dict:
        code = state.get("proposal_code", "")
        eligibility = deps.check_eligibility(code)
        evidence = deps.get_evidence(code)
        report = (deps.assess_milestone(evidence["progress_pct"], evidence["paid_pct"])
                  if evidence else {"is_anomaly": True, "severity": "CRITICAL", "lag": None,
                                    "score": 1.0, "note": "no milestone evidence"})
        return {
            "eligibility": eligibility,
            "evidence": evidence or {},
            "anomaly_report": report,
            "mcp_tools": ["check_tranche_eligibility"],
            "skills_trace": ["MilestoneAnomalyCheck"],
        }

    def policy_gate(state: AgentState) -> dict:
        eligibility = state.get("eligibility", {})
        reasons = list(eligibility.get("reasons", []))
        evidence = state.get("evidence") or {}
        lag = (evidence.get("paid_pct", 0.0) - evidence.get("progress_pct", 0.0)) if evidence else None
        if lag is not None and lag > MAX_LAG_POINTS and "PROGRESS_LAG_ABOVE_20" not in reasons:
            reasons.append("PROGRESS_LAG_ABOVE_20")
        if "error" in eligibility and "PROPOSAL_NOT_FOUND" not in reasons:
            reasons.append(eligibility["error"])

        if (state.get("dedup") or {}).get("status") == "MERGED":
            reasons.append("PROPOSAL_MERGED_DUPLICATE")  # never pay a merged duplicate
        treasury = state.get("treasury") or {}
        if "error" in treasury:
            reasons.append(treasury["error"])
        amount = state.get("tranche_amount_tnd") or eligibility.get("recommended_amount_tnd", 0.0)
        available = treasury.get("available_budget_tnd", 0.0)
        if "error" not in treasury and amount > available:
            reasons.append("BUDGET_INSUFFICIENT")
        checks = 5
        failed = len({r for r in reasons})
        return {
            "hold_reasons": sorted(set(reasons)),
            "tranche_amount_tnd": float(amount),
            "confidence": round(max(0.0, (checks - failed) / checks), 2),
            "budget_decision": {"amount_tnd": float(amount), "available_budget_tnd": available,
                                "lag": lag, "approved": not reasons},
            "skills_trace": ["PolicyGate"],
        }

    def route_after_gate(state: AgentState) -> str:
        return "zk_prove" if not state.get("hold_reasons") else "replan"

    def replan(state: AgentState) -> dict:
        count = state.get("replan_count", 0) + 1
        reasons = state.get("hold_reasons", [])
        available = (state.get("treasury") or {}).get("available_budget_tnd", 0.0)
        update: dict[str, Any] = {"replan_count": count, "skills_trace": ["Replan"]}
        if reasons == ["BUDGET_INSUFFICIENT"] and available > 0 and count <= MAX_REPLANS:
            update["tranche_amount_tnd"] = float(available)  # self-correction: cap to the budget
        else:
            update["outcome"] = "HELD"
        return update

    def route_after_replan(state: AgentState) -> str:
        return "record" if state.get("outcome") == "HELD" else "policy_gate"

    def zk_prove(state: AgentState) -> dict:
        evidence = state["evidence"]
        eligibility = state["eligibility"]
        # Must equal the contract's releasedTranches(project) + 1. Do not use
        # `next_tranche_index`: it counts pre-created Tranche rows, released or not.
        index = eligibility.get("released_tranches", eligibility["next_tranche_index"] - 1) + 1
        built = deps.build_commitment(
            project_code=state["proposal_code"], tranche_index=index,
            amount_tnd=state["tranche_amount_tnd"], progress_pct=evidence["progress_pct"],
            paid_pct=evidence["paid_pct"], photo_hash=evidence["photo_hash"],
            latitude=evidence["latitude"], longitude=evidence["longitude"],
            thread_id=state["thread_id"],
        )
        return {"zk_commitment": {**built, "tranche_index": index},
                "skills_trace": ["ZKSoulboundResidencyVoterSkill/commitment"]}

    def settle(state: AgentState) -> dict:
        if not state.get("approved_by"):
            return {"outcome": "REJECTED", "hold_reasons": ["NO_HUMAN_APPROVAL"]}
        evidence, built = state["evidence"], state["zk_commitment"]
        try:
            receipt = deps.settle(
                project_code=state["proposal_code"], tranche_index=built["tranche_index"],
                amount_tnd=state["tranche_amount_tnd"], progress_pct=evidence["progress_pct"],
                paid_pct=evidence["paid_pct"], photo_hash=evidence["photo_hash"],
                latitude=evidence["latitude"], longitude=evidence["longitude"],
                thread_id=state["thread_id"],
            )
        except Exception as exc:
            reason = getattr(exc, "revert_reason", None) or str(exc)
            logger.warning("Settlement failed for %s: %s", state.get("proposal_code"), reason)
            return {"outcome": "SETTLEMENT_FAILED", "hold_reasons": [f"CHAIN: {reason}"],
                    "skills_trace": ["Web3Settlement(failed)"]}
        return {"zk_receipt": receipt, "outcome": "RELEASED", "skills_trace": ["Web3Settlement"]}

    def record(state: AgentState) -> dict:
        outcome = state.get("outcome", "HELD")
        code, amount = state.get("proposal_code", "?"), state.get("tranche_amount_tnd", 0.0)
        if outcome == "NO_ACTION":
            intent = (state.get("parsed_intent") or {}).get("intent", "OTHER")
            text = (f"Message classé {intent} pour {code or 'un projet non précisé'} : "
                    "aucune libération de tranche n'a été demandée, rien n'a été exécuté.")
        elif outcome == "RELEASED":
            text = (f"Tranche {state['zk_commitment']['tranche_index']} de {code} libérée "
                    f"({amount:.3f} TND), approuvée par {state.get('approved_by')}. "
                    f"Tx {state['zk_receipt']['tx_hash']}.")
        else:
            text = (f"Tranche de {code} NON libérée ({outcome}). "
                    f"Raisons: {', '.join(state.get('hold_reasons', [])) or 'n/a'}.")
        update = {"outcome": outcome, "final_explanation": text, "skills_trace": ["Record"]}
        if outcome not in ("RELEASED", "NO_ACTION"):
            deps.alert_auditor({**state, **update})
        merged = {**state, **update}
        update["execution_id"] = deps.persist(merged)
        return update

    graph = StateGraph(AgentState)
    for name, fn in [("intake", intake), ("dedup", dedup), ("matching", matching),
                     ("milestone_check", milestone_check), ("policy_gate", policy_gate),
                     ("replan", replan), ("zk_prove", zk_prove), ("settle", settle),
                     ("record", record)]:
        graph.add_node(name, fn)
    graph.add_edge(START, "intake")
    graph.add_conditional_edges("intake", route_after_intake, {"dedup": "dedup", "record": "record"})
    graph.add_edge("dedup", "matching")
    graph.add_edge("matching", "milestone_check")
    graph.add_edge("milestone_check", "policy_gate")
    graph.add_conditional_edges("policy_gate", route_after_gate,
                                {"zk_prove": "zk_prove", "replan": "replan"})
    graph.add_conditional_edges("replan", route_after_replan,
                                {"policy_gate": "policy_gate", "record": "record"})
    graph.add_edge("zk_prove", "settle")
    graph.add_edge("settle", "record")
    graph.add_edge("record", END)
    return graph.compile(checkpointer=checkpointer or MemorySaver(), interrupt_before=["settle"])


# ----------------------------------------------------------------------------
# Checkpointer + public API
# ----------------------------------------------------------------------------
def _postgres_dsn() -> str:
    return (f"postgresql://{os.getenv('POSTGRES_USER', 'postgres')}:{os.getenv('POSTGRES_PASSWORD', '')}"
            f"@{os.getenv('POSTGRES_HOST', 'localhost')}:{os.getenv('POSTGRES_PORT', '5432')}"
            f"/{os.getenv('POSTGRES_DB', 'tunisovereign_db')}")


@contextmanager
def postgres_checkpointer():
    """PostgresSaver context manager (creates the checkpoint tables on first use)."""
    from langgraph.checkpoint.postgres import PostgresSaver

    with PostgresSaver.from_conn_string(_postgres_dsn()) as saver:
        saver.setup()
        yield saver


@contextmanager
def _checkpointer():
    """
    PostgresSaver by default. An in-memory fallback exists only when
    AGENT_ALLOW_MEMORY_CHECKPOINT=1 (dev/tests): a paused run could not be resumed
    from another process, so we refuse to pretend otherwise in normal operation.
    """
    stack = ExitStack()
    try:
        saver = stack.enter_context(postgres_checkpointer())
    except Exception:
        stack.close()
        if os.getenv("AGENT_ALLOW_MEMORY_CHECKPOINT", "") != "1":
            raise
        logger.exception("PostgresSaver unavailable; using MemorySaver (dev only)")
        saver = MemorySaver()
    with stack:
        yield saver


def _awaiting(app, config) -> bool:
    return tuple(app.get_state(config).next) == ("settle",)


def _finish(app, config, deps: AgentDeps) -> dict:
    snapshot = app.get_state(config)
    values = dict(snapshot.values)
    if tuple(snapshot.next) == ("settle",):
        values["outcome"] = "AWAITING_APPROVAL"
        values["final_explanation"] = (
            f"Tranche de {values.get('proposal_code')} prête ({values.get('tranche_amount_tnd', 0):.3f} TND): "
            "engagement ZK calculé, en attente de l'approbation d'un auditeur.")
        values["execution_id"] = deps.persist(values)
    return values


def run_baladiya_agent_loop(state_in: dict, deps: Optional[AgentDeps] = None, checkpointer=None) -> dict:
    """Run until completion or until the human gate. Signature kept for the REST/gRPC callers."""
    deps = deps or default_deps()
    state = dict(state_in)
    state.setdefault("thread_id", uuid.uuid4().hex)

    def _run(cp) -> dict:
        app = build_graph(deps, cp)
        config = {"configurable": {"thread_id": state["thread_id"]}}
        if app.get_state(config).values:  # thread id already used: never resume an old run by accident
            state["thread_id"] = f"{state['thread_id']}-{uuid.uuid4().hex[:6]}"
            config = {"configurable": {"thread_id": state["thread_id"]}}
        app.invoke(state, config)
        return _finish(app, config, deps)

    if checkpointer is not None:
        return _run(checkpointer)
    with _checkpointer() as cp:
        return _run(cp)


def approve_and_resume(thread_id: str, auditor: str, deps: Optional[AgentDeps] = None,
                       checkpointer=None) -> dict:
    """Auditor approval: write `approved_by` into the checkpoint, then resume at `settle`."""
    deps = deps or default_deps()

    def _run(cp) -> dict:
        app = build_graph(deps, cp)
        config = {"configurable": {"thread_id": thread_id}}
        if not _awaiting(app, config):
            raise ValueError(f"Thread {thread_id} is not waiting for approval")
        app.update_state(config, {"approved_by": auditor})
        app.invoke(None, config)
        return _finish(app, config, deps)

    if checkpointer is not None:
        return _run(checkpointer)
    with _checkpointer() as cp:
        return _run(cp)


def reject_and_stop(thread_id: str, auditor: str, deps: Optional[AgentDeps] = None,
                    checkpointer=None) -> dict:
    """Auditor refuses: resume with no approval, `settle` records REJECTED and nothing is sent."""
    deps = deps or default_deps()

    def _run(cp) -> dict:
        app = build_graph(deps, cp)
        config = {"configurable": {"thread_id": thread_id}}
        if not _awaiting(app, config):
            raise ValueError(f"Thread {thread_id} is not waiting for approval")
        app.update_state(config, {"approved_by": ""})
        app.invoke(None, config)
        values = _finish(app, config, deps)
        return values

    if checkpointer is not None:
        return _run(checkpointer)
    with _checkpointer() as cp:
        return _run(cp)
