"""
Week 2 — wire the ML detectors to Django signals.

Every `MilestoneReport` or `Vote` saved through the ORM (REST ViewSets,
gRPC servicer, simulator seeding) automatically runs the corresponding
detectors from `ml_anomaly.py` and persists an `AnomalyEvent` when needed.
Detection failures are logged and swallowed so ingestion never breaks.
"""
import logging
from datetime import timedelta

from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from .ml_anomaly import detect_duplicate_photo, evaluate_progress_lag
from .models import AnomalyEvent, MilestoneReport, Proposal, Vote

logger = logging.getLogger(__name__)

# Minimum delay between two SYBIL_VOTES events for the same proposal, so a
# sustained sybil burst does not spam one event per vote.
SYBIL_EVENT_COOLDOWN_SECONDS = 60.0


def _record(proposal: Proposal, kind: str, severity: str, score: float) -> AnomalyEvent:
    return AnomalyEvent.objects.create(
        proposal=proposal,
        kind=kind,
        severity=severity,
        isolation_forest_score=score,
    )


@receiver(post_save, sender=MilestoneReport)
def check_milestone_anomalies(sender, instance: MilestoneReport, **kwargs) -> None:
    """Progress-lag and duplicate-photo rules on every saved milestone."""
    try:
        proposal = instance.proposal

        history = list(
            MilestoneReport.objects.filter(
                proposal=proposal, timestamp__lt=instance.timestamp
            )
            .order_by("-timestamp")
            .values_list("progress_pct", "paid_pct")[:20]
        )
        rolling_lags = [paid - progress for progress, paid in history]
        lag_report = evaluate_progress_lag(
            instance.progress_pct, instance.paid_pct, rolling_lags=rolling_lags
        )
        if lag_report["is_anomaly"]:
            _record(
                proposal,
                AnomalyEvent.Kind.PROGRESS_LAG,
                lag_report["severity"],
                lag_report["score"],
            )

        previous_hashes = list(
            MilestoneReport.objects.filter(
                proposal=proposal,
                photo_hash=instance.photo_hash,
                timestamp__lt=instance.timestamp,
            )
            .values_list("photo_hash", flat=True)
        )
        duplicate_report = detect_duplicate_photo(instance.photo_hash, previous_hashes)
        if duplicate_report["is_duplicate"]:
            _record(
                proposal,
                AnomalyEvent.Kind.DUPLICATE_PHOTO,
                duplicate_report["severity"],
                duplicate_report["score"],
            )
    except Exception:
        logger.exception(
            "Anomaly detection failed for milestone %s", instance.pk
        )


@receiver(post_save, sender=Vote)
def check_vote_anomalies(sender, instance: Vote, **kwargs) -> None:
    """Z-score sybil-burst rule on every saved vote."""
    try:
        proposal = instance.proposal

        votes = list(
            Vote.objects.filter(proposal=proposal)
            .order_by("created_at")
            .values("amount_tnd", "created_at", "voter_hash")
        )
        from .ml_anomaly import detect_sybil_votes

        report = detect_sybil_votes(votes)
        if not report["is_sybil"]:
            return

        cooldown_start = timezone.now() - timedelta(
            seconds=SYBIL_EVENT_COOLDOWN_SECONDS
        )
        recent_event = AnomalyEvent.objects.filter(
            proposal=proposal,
            kind=AnomalyEvent.Kind.SYBIL_VOTES,
            detected_at__gte=cooldown_start,
        ).exists()
        if recent_event:
            return

        _record(
            proposal,
            AnomalyEvent.Kind.SYBIL_VOTES,
            report["severity"],
            report["score"],
        )
    except Exception:
        logger.exception("Anomaly detection failed for vote %s", instance.pk)


# --------------------------------------------------------------------------
# Week 4 — live events (WebSocket/SSE) and n8n boundary alerts
# --------------------------------------------------------------------------
from .models import AgentLoopExecution, OnChainZKReceipt  # noqa: E402
from .realtime import notify_n8n, publish_event  # noqa: E402


@receiver(post_save, sender=AnomalyEvent)
def broadcast_anomaly(sender, instance: AnomalyEvent, created: bool, **kwargs) -> None:
    if not created:
        return
    payload = {
        "id": instance.pk,
        "project_code": instance.proposal.project_code,
        "kind": instance.kind,
        "severity": instance.severity,
        "score": instance.isolation_forest_score,
    }
    publish_event("anomaly", payload)
    if instance.severity == AnomalyEvent.Severity.CRITICAL:
        notify_n8n({"event": "CRITICAL_ANOMALY", **payload})


@receiver(post_save, sender=AgentLoopExecution)
def broadcast_agent_execution(sender, instance: AgentLoopExecution, **kwargs) -> None:
    publish_event(
        "agent",
        {
            "id": instance.pk,
            "thread_id": instance.thread_id,
            "project_code": instance.proposal_code,
            "outcome": instance.outcome,
        },
    )


@receiver(post_save, sender=OnChainZKReceipt)
def broadcast_receipt(sender, instance: OnChainZKReceipt, created: bool, **kwargs) -> None:
    if not created:
        return
    payload = {
        "tx_hash": instance.tx_hash,
        "block_number": instance.block_number,
        "network": instance.network_name,
        "thread_id": instance.agent_execution.thread_id,
    }
    publish_event("receipt", payload)
    notify_n8n({"event": "ZK_RECEIPT_ANCHORED", **payload})
