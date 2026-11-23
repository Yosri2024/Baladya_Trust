"""
ASGI config: HTTP (Django) + WebSocket (Channels).

Run with an ASGI server, not `runserver`:  daphne -b 0.0.0.0 -p 8000 config.asgi:application
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

django_asgi_app = get_asgi_application()  # must run before importing app code that needs models

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from django.urls import path  # noqa: E402

from backend.tunisovereign_core.stream import LiveEventsConsumer  # noqa: E402

application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        "websocket": URLRouter([path("ws/live/", LiveEventsConsumer.as_asgi())]),
    }
)
