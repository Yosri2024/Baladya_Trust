"""WebSocket consumer and SSE view for live anomaly / agent / receipt events."""
import asyncio
import json
import logging

from asgiref.sync import sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.layers import get_channel_layer
from django.http import HttpResponse, StreamingHttpResponse
from redis.exceptions import TimeoutError as RedisTimeoutError
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

from .models import StakeholderUser
from .realtime import LIVE_GROUP

logger = logging.getLogger(__name__)

# Events carry anomaly data, which only auditors and admins may read over REST too.
ALLOWED_ROLES = (StakeholderUser.Role.MUNICIPAL_AUDITOR, StakeholderUser.Role.NATIONAL_ADMIN)
_jwt = JWTAuthentication()


@sync_to_async
def _user_from_raw_token(raw_token: str):
    try:
        validated = _jwt.get_validated_token(raw_token)
        return _jwt.get_user(validated)
    except (InvalidToken, TokenError, Exception):
        return None


def _allowed(user) -> bool:
    return bool(user and getattr(user, "is_active", False) and user.role in ALLOWED_ROLES)


class LiveEventsConsumer(AsyncJsonWebsocketConsumer):
    """
    Auth by first message {"type": "auth", "token": "<JWT access>"} so the token never
    appears in a URL (URLs end up in proxy and server logs). Unauthenticated sockets
    are closed after AUTH_TIMEOUT seconds.
    """

    AUTH_TIMEOUT = 10

    async def connect(self):
        self.authenticated = False
        await self.accept()
        self._timeout = asyncio.create_task(self._close_if_unauthenticated())

    async def _close_if_unauthenticated(self):
        await asyncio.sleep(self.AUTH_TIMEOUT)
        if not self.authenticated:
            await self.close(code=4401)

    async def receive_json(self, content, **kwargs):
        if self.authenticated:
            return
        if content.get("type") != "auth":
            await self.close(code=4401)
            return
        user = await _user_from_raw_token(str(content.get("token", "")))
        if not _allowed(user):
            await self.close(code=4403)
            return
        self.authenticated = True
        await self.channel_layer.group_add(LIVE_GROUP, self.channel_name)
        await self.send_json({"type": "ready"})

    async def live_event(self, message):
        await self.send_json(message["event"])

    async def disconnect(self, code):
        task = getattr(self, "_timeout", None)
        if task:
            task.cancel()
        if getattr(self, "authenticated", False):
            await self.channel_layer.group_discard(LIVE_GROUP, self.channel_name)


async def sse_events(request):
    """GET /api/v1/stream/  (Authorization: Bearer <JWT>) -> text/event-stream."""
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return HttpResponse(status=401)
    user = await _user_from_raw_token(header[7:])
    if user is None:
        return HttpResponse(status=401)
    if not _allowed(user):
        return HttpResponse(status=403)

    layer = get_channel_layer()

    async def stream():
        channel = await layer.new_channel()
        await layer.group_add(LIVE_GROUP, channel)
        receive_task: asyncio.Task | None = None
        try:
            yield ": connected\n\n"
            receive_task = asyncio.create_task(layer.receive(channel))
            while True:
                done, _ = await asyncio.wait({receive_task}, timeout=15)
                if not done:
                    yield ": keepalive\n\n"
                    continue
                try:
                    message = receive_task.result()
                except (asyncio.TimeoutError, RedisTimeoutError):
                    # An idle channels_redis receive can surface its server-side
                    # read timeout. Treat it like an idle heartbeat, not a lost
                    # client connection; the next receive starts cleanly.
                    receive_task = asyncio.create_task(layer.receive(channel))
                    yield ": keepalive\n\n"
                    continue
                receive_task = asyncio.create_task(layer.receive(channel))
                yield f"data: {json.dumps(message['event'])}\n\n"
        finally:
            if receive_task is not None and not receive_task.done():
                receive_task.cancel()
                try:
                    await receive_task
                except asyncio.CancelledError:
                    pass
            await layer.group_discard(LIVE_GROUP, channel)

    response = StreamingHttpResponse(stream(), content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response
