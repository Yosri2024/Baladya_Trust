"""Regression tests for the code-review fixes (non-ASCII secrets, GraphQL scoping)."""
import json

import pytest
from django.test import Client
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from backend.tunisovereign_core.models import (
    AgentLoopExecution, Municipality, Proposal, StakeholderUser,
)
from grpc_service import baladiya_pb2
from grpc_service.security import verify_packet_signature


@pytest.mark.django_db
def test_non_ascii_n8n_secret_header_is_rejected_not_a_500(monkeypatch):
    monkeypatch.setenv("N8N_WEBHOOK_SECRET", "right-secret")
    response = APIClient().post("/api/v1/darja-intent/", {}, format="json", HTTP_X_N8N_SECRET="é")
    assert response.status_code == 401


def test_non_ascii_grpc_signature_is_rejected_not_an_exception():
    packet = baladiya_pb2.MilestonePacket(project_code="SIM-0001", municipality="Kasserine",
                                          signature_hmac="é")
    assert verify_packet_signature(packet, secret="s") is False


def _auditor(username, municipality):
    return StakeholderUser.objects.create_user(
        username=username, password="Auditor-pass-2026!", role=StakeholderUser.Role.MUNICIPAL_AUDITOR,
        municipality=municipality)


def _execution(code, thread):
    return AgentLoopExecution.objects.create(
        thread_id=thread, trigger_source="pytest", proposal_code=code, outcome="HELD",
        final_recommendation="x", confidence_score=1.0)


@pytest.mark.django_db
def test_graphql_agent_executions_are_scoped_to_the_auditor_municipality():
    author = StakeholderUser.objects.create_user(username="author", password="x")
    for name, code in (("Kasserine", "KAS-001"), ("Gafsa", "GAF-001")):
        municipality = Municipality.objects.create(name=name, governorate=name, total_budget_tnd=1, matching_pool_tnd=1)
        Proposal.objects.create(municipality=municipality, author=author, project_code=code,
                                title="t", text="t", category="ROAD")
    _execution("KAS-001", "t-kas")
    _execution("GAF-001", "t-gaf")
    auditor = _auditor("aud-kas", "Kasserine")

    def query(user):
        headers = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(user)}"}
        response = Client().post("/graphql/", data=json.dumps({"query": "{ agentExecutions { threadId } }"}),
                                 content_type="application/json", **headers)
        body = response.json()
        assert body.get("errors") is None, body
        return [row["threadId"] for row in body["data"]["agentExecutions"]]

    assert query(auditor) == ["t-kas"]
    admin = StakeholderUser.objects.create_user(
        username="adm", password="x", role=StakeholderUser.Role.NATIONAL_ADMIN)
    assert sorted(query(admin)) == ["t-gaf", "t-kas"]


@pytest.mark.django_db
def test_recent_held_run_suppresses_a_second_agent_run(monkeypatch):
    from grpc_service import server

    AgentLoopExecution.objects.create(
        thread_id="t-old", trigger_source=server.GRPC_TRIGGER_SOURCE, proposal_code="KAS-001",
        outcome="HELD", final_recommendation="x", confidence_score=1.0)

    def must_not_run(*args):
        raise AssertionError("the agent must not be started again for a recently held project")

    monkeypatch.setattr(server, "_trigger_agent", must_not_run)
    assert server._dispatch_agent("new", "Kasserine", "KAS-001", 30.0) == "t-old"


@pytest.mark.django_db
def test_background_dispatch_does_not_block_the_stream(monkeypatch):
    import threading
    import time

    from grpc_service import server

    monkeypatch.setenv("GRPC_AGENT_MODE", "background")
    started, release = threading.Event(), threading.Event()

    def slow_agent(thread_id, *args):
        started.set()
        release.wait(5)
        return thread_id

    monkeypatch.setattr(server, "_trigger_agent", slow_agent)
    begin = time.monotonic()
    assert server._dispatch_agent("th-1", "Kasserine", "KAS-002", 30.0) == "th-1"
    assert time.monotonic() - begin < 1  # returned while the agent is still running
    assert started.wait(2)
    assert server._dispatch_agent("th-2", "Kasserine", "KAS-002", 31.0) == ""  # one run per project
    release.set()
