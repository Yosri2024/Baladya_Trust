"""HTTP client used by the Streamlit command center (no Django import: it talks to the API)."""
import base64
import json
import time
from typing import Iterator, Optional

import requests


class APIError(RuntimeError):
    def __init__(self, status: int, detail: str):
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status
        self.detail = detail


class BaladiyaAPI:
    def __init__(self, base_url: str, session: Optional[requests.Session] = None):
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.token: str = ""
        self.username: str = ""

    # -- auth -----------------------------------------------------------------
    def login(self, username: str, password: str) -> dict:
        data = self._request("POST", "/api/auth/token/", json={"username": username, "password": password})
        self.token = data["access"]
        self.username = username
        return self.claims()

    def claims(self) -> dict:
        """JWT payload, for DISPLAY ONLY (the server enforces every permission)."""
        if not self.token:
            return {}
        try:
            payload = self.token.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            return json.loads(base64.urlsafe_b64decode(payload))
        except Exception:
            return {}

    # -- plumbing ---------------------------------------------------------------
    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def _request(self, method: str, path: str, **kwargs):
        timeout = kwargs.pop("timeout", 30)
        response = self.session.request(
            method, f"{self.base_url}{path}", headers=self._headers(), timeout=timeout, **kwargs
        )
        try:
            body = response.json()
        except ValueError:
            body = {"detail": response.text[:200]}
        if response.status_code >= 400:
            raise APIError(response.status_code, str(body.get("detail", body)) if isinstance(body, dict) else str(body))
        return body

    def list_all(self, path: str, params: Optional[dict] = None, max_pages: int = 20) -> list:
        """Follow DRF pagination (PAGE_SIZE=50) up to max_pages."""
        rows, page, url_params = [], 0, dict(params or {})
        while page < max_pages:
            url_params["page"] = page + 1
            body = self._request("GET", path, params=url_params)
            if isinstance(body, list):
                return body
            rows.extend(body.get("results", []))
            if not body.get("next"):
                break
            page += 1
        return rows

    # -- domain calls -------------------------------------------------------------
    def run_agent(self, municipality: str, proposal_code: str, darja_input: str) -> dict:
        return self._request(
            "POST", "/api/v1/darja-intent/",
            json={"municipality": municipality, "proposal_code": proposal_code, "darja_input": darja_input},
        )

    def run_agent_audio(
        self,
        municipality: str,
        proposal_code: str,
        audio: bytes,
        filename: str = "voice.wav",
        content_type: str = "audio/wav",
    ) -> dict:
        """Send a recorded voice note; the API transcribes it with Groq Whisper."""
        return self._request(
            "POST", "/api/v1/darja-intent/",
            data={"municipality": municipality, "proposal_code": proposal_code},
            files={"audio": (filename, audio, content_type)},
            timeout=120,
        )

    def approve(self, thread_id: str) -> dict:
        return self._request("POST", f"/api/v1/agent/{thread_id}/approve/")

    def reject(self, thread_id: str) -> dict:
        return self._request("POST", f"/api/v1/agent/{thread_id}/reject/")

    def stream_events(self, max_seconds: float = 30.0) -> Iterator[dict]:
        """Consume the SSE endpoint for at most `max_seconds`."""
        deadline = time.monotonic() + max_seconds
        with self.session.get(
            f"{self.base_url}/api/v1/stream/", headers=self._headers(), stream=True, timeout=(5, 20)
        ) as response:
            if response.status_code >= 400:
                raise APIError(response.status_code, "stream refused")
            for line in response.iter_lines(decode_unicode=True):
                if time.monotonic() > deadline:
                    return
                if line and line.startswith("data: "):
                    yield json.loads(line[6:])
