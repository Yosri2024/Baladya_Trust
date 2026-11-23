"""
Real-time fan-out (Django Channels) and n8n boundary alerts.

`publish_event` is called from post_save signals, i.e. from REST, gRPC and simulator
code paths. It must NEVER break ingestion: every failure is logged and swallowed.
Events go to one channel-layer group read by the WebSocket consumer and the SSE view.
"""
import logging
import os
import threading

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

logger = logging.getLogger(__name__)

LIVE_GROUP = "baladiya_live"


def publish_event(event_type: str, payload: dict) -> None:
    try:
        layer = get_channel_layer()
        if layer is None:
            return
        async_to_sync(layer.group_send)(
            LIVE_GROUP,
            {"type": "live.event", "event": {"type": event_type, **payload}},
        )
    except Exception:
        logger.exception("Realtime publish failed (%s)", event_type)


def notify_n8n(payload: dict) -> None:
    """Fire-and-forget POST to the n8n alert webhook; never blocks ingestion."""
    url = os.getenv("N8N_ALERT_WEBHOOK_URL", "")
    if not url:
        return

    def _post() -> None:
        try:
            import requests

            requests.post(url, json=payload, timeout=3)
        except Exception:
            logger.exception("n8n webhook failed")

    threading.Thread(target=_post, daemon=True).start()
