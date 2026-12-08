import base64
import json

import pytest

from dashboard.api import APIError, BaladiyaAPI


class FakeResponse:
    def __init__(self, status=200, body=None, lines=()):
        self.status_code, self._body, self._lines = status, body if body is not None else {}, lines
        self.text = json.dumps(self._body)

    def json(self):
        return self._body

    def iter_lines(self, decode_unicode=True):
        return iter(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return self.responses.pop(0)

    def get(self, url, **kw):
        self.calls.append(("GET", url, kw))
        return self.responses.pop(0)


def _jwt(claims: dict) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    return f"{enc({'alg': 'HS256'})}.{enc(claims)}.sig"


def test_login_stores_token_and_exposes_role_claim():
    session = FakeSession([FakeResponse(200, {"access": _jwt({"role": "MUNICIPAL_AUDITOR"})})])
    api = BaladiyaAPI("http://x/", session)
    assert api.login("u", "p")["role"] == "MUNICIPAL_AUDITOR"
    session.responses.append(FakeResponse(200, {"ok": 1}))
    api._request("GET", "/health/")
    assert session.calls[-1][2]["headers"]["Authorization"].startswith("Bearer ")


def test_list_all_follows_pagination():
    session = FakeSession([
        FakeResponse(200, {"results": [1, 2], "next": "http://x/?page=2"}),
        FakeResponse(200, {"results": [3], "next": None}),
    ])
    assert BaladiyaAPI("http://x", session).list_all("/api/v1/proposals/") == [1, 2, 3]


def test_http_errors_raise_api_error_with_detail():
    session = FakeSession([FakeResponse(409, {"detail": "not waiting"})])
    with pytest.raises(APIError) as info:
        BaladiyaAPI("http://x", session).approve("t1")
    assert info.value.status == 409 and "not waiting" in info.value.detail


def test_stream_events_parses_sse_and_ignores_keepalives():
    lines = [": connected", "", 'data: {"type": "anomaly", "id": 1}', ": keepalive", 'data: {"type": "agent"}']
    session = FakeSession([FakeResponse(200, lines=lines)])
    events = list(BaladiyaAPI("http://x", session).stream_events(5))
    assert [e["type"] for e in events] == ["anomaly", "agent"]


def test_run_agent_audio_posts_multipart_with_long_timeout():
    session = FakeSession([FakeResponse(200, {"outcome": "NO_ACTION", "darja_input": "win wsal"})])
    api = BaladiyaAPI("http://x", session)
    out = api.run_agent_audio("Kasserine", "SIM-0002", b"RIFF-wav", "note.wav", "audio/wav")
    assert out["outcome"] == "NO_ACTION"
    method, url, kw = session.calls[-1]
    assert method == "POST" and url.endswith("/api/v1/darja-intent/")
    assert kw["files"]["audio"] == ("note.wav", b"RIFF-wav", "audio/wav")
    assert kw["data"] == {"municipality": "Kasserine", "proposal_code": "SIM-0002"}
    assert kw["timeout"] == 120


def test_claims_of_garbage_token_is_empty():
    api = BaladiyaAPI("http://x")
    api.token = "not-a-jwt"
    assert api.claims() == {}
