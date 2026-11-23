"""Week 4 — agent approval API, audit trail scoping and live WebSocket events."""
import pytest
from asgiref.sync import async_to_sync, sync_to_async
from channels.testing import WebsocketCommunicator
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from backend.tunisovereign_core.models import (
    AgentLoopExecution, AnomalyEvent, Municipality, Proposal, StakeholderUser,
)
from config.asgi import application


def _user(username, role, municipality="Kasserine"):
    return StakeholderUser.objects.create_user(
        username=username, password="TestPass2026!", role=role, municipality=municipality
    )


def _token(user):
    return str(RefreshToken.for_user(user).access_token)


def _client(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {_token(user)}")
    return client


def _proposal(name="Kasserine", code="SIM-0001"):
    municipality, _ = Municipality.objects.get_or_create(
        name=name, defaults={"governorate": name, "total_budget_tnd": 1e6, "matching_pool_tnd": 1e5}
    )
    author, _ = StakeholderUser.objects.get_or_create(username=f"author_{code}")
    return Proposal.objects.create(
        municipality=municipality, author=author, project_code=code, title="Route",
        text="tarmim triq", category=Proposal.Category.ROAD, estimated_cost_tnd=100_000,
    )


def _execution(code="SIM-0001", outcome="AWAITING_APPROVAL", thread="thread-a"):
    return AgentLoopExecution.objects.create(
        thread_id=thread, trigger_source="test", proposal_code=code, outcome=outcome,
        final_recommendation="x", confidence_score=1.0,
    )


@pytest.fixture
def fake_agent(monkeypatch):
    calls = []

    def approve(thread_id, auditor, *a, **k):
        calls.append(("approve", thread_id, auditor))
        return {"outcome": "RELEASED", "final_explanation": "ok", "zk_receipt": {"tx_hash": "0x" + "a" * 64}}

    def reject(thread_id, auditor, *a, **k):
        calls.append(("reject", thread_id, auditor))
        return {"outcome": "REJECTED", "final_explanation": "no", "hold_reasons": ["NO_HUMAN_APPROVAL"]}

    monkeypatch.setattr("agent.langgraph_agent.approve_and_resume", approve)
    monkeypatch.setattr("agent.langgraph_agent.reject_and_stop", reject)
    return calls


@pytest.mark.django_db
def test_auditor_of_the_municipality_can_approve(fake_agent):
    _proposal()
    _execution()
    auditor = _user("aud", StakeholderUser.Role.MUNICIPAL_AUDITOR)
    response = _client(auditor).post("/api/v1/agent/thread-a/approve/")
    assert response.status_code == 200, response.content
    assert response.json()["tx_hash"].startswith("0x")
    assert fake_agent == [("approve", "thread-a", "aud")]  # decided_by comes from the JWT user


@pytest.mark.django_db
def test_auditor_can_reject(fake_agent):
    _proposal()
    _execution()
    auditor = _user("aud", StakeholderUser.Role.MUNICIPAL_AUDITOR)
    response = _client(auditor).post("/api/v1/agent/thread-a/reject/")
    assert response.status_code == 200 and response.json()["outcome"] == "REJECTED"


@pytest.mark.django_db
def test_auditor_of_another_municipality_gets_404(fake_agent):
    _proposal("Kasserine")
    _execution()
    other = _user("aud2", StakeholderUser.Role.MUNICIPAL_AUDITOR, municipality="Gafsa")
    assert _client(other).post("/api/v1/agent/thread-a/approve/").status_code == 404
    assert fake_agent == []


@pytest.mark.django_db
def test_national_admin_can_approve_any_municipality(fake_agent):
    _proposal("Kasserine")
    _execution()
    admin = _user("adm", StakeholderUser.Role.NATIONAL_ADMIN, municipality="")
    assert _client(admin).post("/api/v1/agent/thread-a/approve/").status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("role", [StakeholderUser.Role.CITIZEN, StakeholderUser.Role.AGENT_SERVICE])
def test_other_roles_cannot_approve(role, fake_agent):
    _proposal()
    _execution()
    assert _client(_user("u", role)).post("/api/v1/agent/thread-a/approve/").status_code == 403
    assert APIClient().post("/api/v1/agent/thread-a/approve/").status_code == 401
    assert fake_agent == []


@pytest.mark.django_db
def test_thread_not_waiting_returns_409(fake_agent):
    _proposal()
    _execution(outcome="RELEASED")
    auditor = _user("aud", StakeholderUser.Role.MUNICIPAL_AUDITOR)
    assert _client(auditor).post("/api/v1/agent/thread-a/approve/").status_code == 409
    assert fake_agent == []


@pytest.mark.django_db
def test_stale_checkpoint_returns_409(monkeypatch):
    _proposal()
    _execution()

    def boom(*a, **k):
        raise ValueError("Thread thread-a is not waiting for approval")

    monkeypatch.setattr("agent.langgraph_agent.approve_and_resume", boom)
    auditor = _user("aud", StakeholderUser.Role.MUNICIPAL_AUDITOR)
    assert _client(auditor).post("/api/v1/agent/thread-a/approve/").status_code == 409


@pytest.mark.django_db
def test_execution_list_is_scoped_to_the_auditor_municipality():
    _proposal("Kasserine", "SIM-0001")
    _proposal("Gafsa", "SIM-0002")
    _execution("SIM-0001", thread="t1")
    _execution("SIM-0002", thread="t2")
    auditor = _user("aud", StakeholderUser.Role.MUNICIPAL_AUDITOR, municipality="Kasserine")
    body = _client(auditor).get("/api/v1/agent-executions/").json()
    rows = body["results"] if isinstance(body, dict) else body
    assert [r["thread_id"] for r in rows] == ["t1"]


@pytest.mark.django_db(transaction=True)
def test_websocket_rejects_citizens_and_streams_anomalies_to_auditors():
    citizen = _user("cit", StakeholderUser.Role.CITIZEN)
    auditor = _user("aud", StakeholderUser.Role.MUNICIPAL_AUDITOR)
    proposal = _proposal()

    async def scenario():
        denied = WebsocketCommunicator(application, "/ws/live/")
        await denied.connect()
        await denied.send_json_to({"type": "auth", "token": _token(citizen)})
        assert (await denied.receive_output(timeout=2))["type"] == "websocket.close"

        live = WebsocketCommunicator(application, "/ws/live/")
        await live.connect()
        await live.send_json_to({"type": "auth", "token": _token(auditor)})
        assert (await live.receive_json_from(timeout=2))["type"] == "ready"

        await sync_to_async(AnomalyEvent.objects.create)(
            proposal=proposal, kind="PROGRESS_LAG", severity="CRITICAL", isolation_forest_score=0.9
        )
        event = await live.receive_json_from(timeout=2)
        assert event["type"] == "anomaly" and event["project_code"] == "SIM-0001"
        await live.disconnect()

    async_to_sync(scenario)()
