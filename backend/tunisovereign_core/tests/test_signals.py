"""
Week 2 — the detectors must write AnomalyEvent rows automatically
when MilestoneReport / Vote rows are saved (REST, gRPC or simulator).
"""
from concurrent import futures
from datetime import timedelta

import grpc
import pytest
from django.db import connections
from django.utils import timezone

from backend.tunisovereign_core.models import (
    AnomalyEvent,
    MilestoneReport,
    Municipality,
    Proposal,
    Vote,
)
from grpc_service import baladiya_pb2, baladiya_pb2_grpc
from grpc_service.security import sign_packet
from grpc_service.server import MilestoneIngestServicer


@pytest.fixture
def proposal(db):
    municipality = Municipality.objects.create(
        name="Kasserine",
        governorate="Kasserine",
        total_budget_tnd=500_000,
        matching_pool_tnd=50_000,
    )
    from backend.tunisovereign_core.models import StakeholderUser

    author = StakeholderUser.objects.create_user(
        username="sig-author", password="signals-pass-123"
    )
    return Proposal.objects.create(
        municipality=municipality,
        author=author,
        project_code="KAS-SIG-001",
        title="Réhabilitation route Sbeitla",
        text="tarmim triq Sbeitla",
        language="ar-TN",
        category="ROAD",
        estimated_cost_tnd=120_000,
    )


def test_lagging_milestone_creates_progress_lag_event(proposal):
    MilestoneReport.objects.create(
        proposal=proposal,
        timestamp=timezone.now(),
        progress_pct=30.0,
        paid_pct=70.0,
        photo_hash="a" * 64,
        latitude=35.1,
        longitude=8.6,
    )
    event = AnomalyEvent.objects.get(proposal=proposal)
    assert event.kind == AnomalyEvent.Kind.PROGRESS_LAG
    assert event.severity == AnomalyEvent.Severity.CRITICAL
    assert event.isolation_forest_score == 0.4


def test_healthy_milestone_creates_no_event(proposal):
    MilestoneReport.objects.create(
        proposal=proposal,
        timestamp=timezone.now(),
        progress_pct=60.0,
        paid_pct=65.0,
        photo_hash="b" * 64,
        latitude=35.1,
        longitude=8.6,
    )
    assert AnomalyEvent.objects.count() == 0


def test_reused_photo_creates_duplicate_photo_event(proposal):
    base = dict(
        proposal=proposal,
        progress_pct=50.0,
        paid_pct=52.0,
        latitude=35.1,
        longitude=8.6,
    )
    MilestoneReport.objects.create(
        timestamp=timezone.now() - timedelta(hours=1),
        photo_hash="c" * 64,
        **base,
    )
    assert AnomalyEvent.objects.count() == 0

    MilestoneReport.objects.create(
        timestamp=timezone.now(),
        photo_hash="c" * 64,  # same photo, one hour later
        **base,
    )
    event = AnomalyEvent.objects.get(kind=AnomalyEvent.Kind.DUPLICATE_PHOTO)
    assert event.severity == AnomalyEvent.Severity.CRITICAL
    assert event.isolation_forest_score == 1.0


def test_sybil_burst_creates_single_event_with_cooldown(proposal):
    for i in range(12):
        Vote.objects.create(
            proposal=proposal,
            voter_hash="0x" + f"{i:064x}",
            amount_tnd=100.0,  # identical amounts → amount_cv = 0
        )
    events = AnomalyEvent.objects.filter(kind=AnomalyEvent.Kind.SYBIL_VOTES)
    assert events.count() == 1
    assert events.first().proposal == proposal


def test_normal_votes_create_no_event(proposal):
    start = timezone.now() - timedelta(days=3)
    for i in range(12):
        vote = Vote.objects.create(
            proposal=proposal,
            voter_hash="0x" + f"{i:064x}",
            amount_tnd=10.0 + i * 9.5,  # varied amounts, no burst
        )
        Vote.objects.filter(pk=vote.pk).update(created_at=start + timedelta(hours=i))
    assert AnomalyEvent.objects.count() == 0


class _ClosingServicer(MilestoneIngestServicer):
    def StreamMilestones(self, request_iterator, context):
        try:
            return super().StreamMilestones(request_iterator, context)
        finally:
            connections.close_all()


@pytest.mark.django_db(transaction=True)
def test_grpc_path_records_anomaly_exactly_once():
    from backend.tunisovereign_core.models import StakeholderUser

    municipality = Municipality.objects.create(
        name="Kasserine",
        governorate="Kasserine",
        total_budget_tnd=500_000,
        matching_pool_tnd=50_000,
    )
    author = StakeholderUser.objects.create_user(
        username="sig-grpc-author", password="signals-pass-123"
    )
    proposal = Proposal.objects.create(
        municipality=municipality,
        author=author,
        project_code="KAS-SIG-GRPC",
        title="Réhabilitation route Sbeitla",
        text="tarmim triq Sbeitla",
        language="ar-TN",
        category="ROAD",
        estimated_cost_tnd=120_000,
    )

    packet = baladiya_pb2.MilestonePacket(
        project_code=proposal.project_code,
        municipality=proposal.municipality.name,
        progress_pct=20.0,
        paid_pct=80.0,
        photo_hash="d" * 64,
        latitude=35.1,
        longitude=8.6,
        iso_timestamp="2026-11-12T10:00:00+00:00",
    )
    packet.signature_hmac = sign_packet(packet)

    server = grpc.server(futures.ThreadPoolExecutor(max_workers=2))
    baladiya_pb2_grpc.add_MilestoneIngestServiceServicer_to_server(
        _ClosingServicer(), server
    )
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    try:
        with grpc.insecure_channel(f"127.0.0.1:{port}") as channel:
            stub = baladiya_pb2_grpc.MilestoneIngestServiceStub(channel)
            ack = stub.StreamMilestones(iter([packet]))
    finally:
        server.stop(0).wait(timeout=5)

    assert ack.accepted_count == 1
    assert ack.anomaly_triggered is True
    lag_events = AnomalyEvent.objects.filter(
        proposal=proposal, kind=AnomalyEvent.Kind.PROGRESS_LAG
    )
    assert lag_events.count() == 1
    assert lag_events.first().severity == AnomalyEvent.Severity.CRITICAL
