#!/usr/bin/env python
"""Complete end-to-end scenario for Baladiya-Trust (local running stack).

    .venv/bin/python scripts/full_demo_check.py

The script drives the real APIs (no Django import except for the Web3 receipt check)
and walks through the whole platform:

  1. services (API, dashboard, n8n, Anvil contract)
  2. JWT login + role claims
  3. REST permission matrix (403/200 per role)
  4. citizen writes: create a proposal + vote
  5. GraphQL nested read
  6. gRPC milestone ingestion (HMAC-signed)
  7. Darja agent: status query, then tranche request (human gate)
  8. admin approval -> on-chain release -> ZK receipt verified against Anvil
  9. anomaly path: lagging packet -> anomaly + SSE event + HELD agent run
 10. Darja voice note -> Groq Whisper transcript -> agent

It creates two throwaway proposals (prefix E2E-) and releases one tranche for the
first one. Re-running is safe: codes are timestamped, so each run starts fresh.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

BASE = os.getenv("BALADIYA_API_URL", "http://127.0.0.1:8000").rstrip("/")
DASHBOARD = os.getenv("BALADIYA_DASHBOARD_URL", "http://127.0.0.1:8501").rstrip("/")
N8N = os.getenv("N8N_BASE_URL", "http://127.0.0.1:5678").rstrip("/")
PASSWORD = os.getenv("DEMO_PASSWORD", "")
GRPC_ADDR = os.getenv("BALADIYA_GRPC_URL", "127.0.0.1:50051")
MUNICIPALITY = os.getenv("E2E_MUNICIPALITY", "Kasserine")

PASSED: list[str] = []
FAILED: list[tuple[str, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    ok = bool(ok)
    (PASSED if ok else FAILED).append(label if ok else (label, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}" + (f"  -> {detail}" if detail else ""))


def step(title: str) -> None:
    print(f"\n=== {title} " + "=" * max(0, 62 - len(title)))


def call(method: str, path: str, token: str | None = None, **kwargs):
    headers = kwargs.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    kwargs.setdefault("timeout", 180)
    response = requests.request(method, f"{BASE}{path}", headers=headers, **kwargs)
    try:
        body = response.json()
    except ValueError:
        body = response.text
    return response.status_code, body


def rows(body) -> list:
    if isinstance(body, dict) and "results" in body:
        return body["results"]
    return body if isinstance(body, list) else []


def login(username: str) -> str:
    status, body = call(
        "POST", "/api/auth/token/", json={"username": username, "password": PASSWORD}
    )
    if status != 200:
        raise SystemExit(f"Login failed for {username}: HTTP {status} {body}")
    return body["access"]


def claims(token: str) -> dict:
    import base64

    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def create_proposal(token: str, municipality_id, code: str, title: str):
    return call(
        "POST",
        "/api/v1/proposals/",
        token,
        json={
            "municipality": municipality_id,
            "project_code": code,
            "title": title,
            "text": f"Projet de démonstration {code}",
            "language": "ar-TN",
            "category": "ROAD",
            "estimated_cost_tnd": 90_000,
        },
    )


def graphql(token: str, query: str, variables: dict):
    return call("POST", "/graphql/", token, json={"query": query, "variables": variables})


def send_grpc(code: str, municipality: str, progress: float, paid: float, photo: str):
    import grpc

    from grpc_service import baladiya_pb2, baladiya_pb2_grpc
    from grpc_service.security import milestone_signature

    stamp = datetime.now(timezone.utc).isoformat()
    payload = dict(
        project_code=code,
        municipality=municipality,
        progress_pct=float(progress),
        paid_pct=float(paid),
        photo_hash=photo,
        latitude=35.1676,
        longitude=8.8365,
        iso_timestamp=stamp,
    )
    packet = baladiya_pb2.MilestonePacket(
        **payload, signature_hmac=milestone_signature(**payload)
    )
    with grpc.insecure_channel(GRPC_ADDR) as channel:
        stub = baladiya_pb2_grpc.MilestoneIngestServiceStub(channel)
        return stub.StreamMilestones(iter([packet]), timeout=60)


def main() -> int:
    if not PASSWORD:
        raise SystemExit("DEMO_PASSWORD is missing from .env")

    stamp = time.strftime("%H%M%S")
    code = f"E2E-{stamp}"
    lag_code = f"E2E-LAG-{stamp}"

    step("1. Services")
    status, health = call("GET", "/health/")
    check("API /health/", status == 200 and health.get("status") == "ok", str(health))
    status, _ = call("GET", "/api/v1/proposals/")
    check("API is protected (401 without JWT)", status == 401, f"HTTP {status}")

    try:
        response = requests.get(f"{DASHBOARD}/", timeout=10)
        check("Streamlit dashboard reachable", response.status_code == 200, f"HTTP {response.status_code}")
    except Exception as exc:
        check("Streamlit dashboard reachable", False, str(exc))
    try:
        response = requests.get(f"{N8N}/", timeout=10)
        check("n8n reachable", response.status_code == 200, f"HTTP {response.status_code}")
    except Exception as exc:
        check("n8n reachable", False, str(exc))

    from web3 import Web3

    rpc = os.getenv("WEB3_RPC_URL", "http://127.0.0.1:8545")
    address = os.getenv("CONTRACT_ADDRESS", "")
    w3 = Web3(Web3.HTTPProvider(rpc))
    on_chain_code = w3.eth.get_code(Web3.to_checksum_address(address)) if address else b""
    check(
        "Anvil + BaladiyaLedger deployed",
        w3.is_connected() and len(on_chain_code) > 0,
        f"chain={w3.eth.chain_id if w3.is_connected() else '?'} bytecode={len(on_chain_code)}B",
    )

    step("2. JWT login + roles")
    tokens = {
        "demo_citizen": login("demo_citizen"),
        "demo_auditor": login("demo_auditor"),
        "demo_admin": login("demo_admin"),
        "demo_agent": login("demo_agent"),
    }
    expected_roles = {
        "demo_citizen": "CITIZEN",
        "demo_auditor": "MUNICIPAL_AUDITOR",
        "demo_admin": "NATIONAL_ADMIN",
        "demo_agent": "AGENT_SERVICE",
    }
    for user, expected in expected_roles.items():
        role = claims(tokens[user]).get("role")
        check(f"JWT {user} -> {expected}", role == expected, str(role))

    step("3. REST permission matrix on /api/v1/anomalies/")
    expected_codes = {
        "demo_citizen": 403,
        "demo_auditor": 200,
        "demo_admin": 200,
        "demo_agent": 403,
    }
    for user, expected in expected_codes.items():
        status, _ = call("GET", "/api/v1/anomalies/", tokens[user])
        check(f"{user} -> HTTP {expected}", status == expected, f"HTTP {status}")

    step("4. Citizen write path: proposal + vote")
    citizen, admin, auditor = (tokens["demo_citizen"], tokens["demo_admin"], tokens["demo_auditor"])
    status, body = call("GET", "/api/v1/municipalities/", citizen)
    municipalities = rows(body)
    municipality = next((m for m in municipalities if m["name"] == MUNICIPALITY), None)
    check(f"Municipality {MUNICIPALITY} found", municipality is not None, f"{len(municipalities)} municipalities")
    if municipality is None:
        return finish()

    status, proposal = create_proposal(citizen, municipality["id"], code, "E2E route de démonstration")
    check(f"Citizen creates proposal {code}", status == 201, f"HTTP {status} {proposal if status != 201 else ''}")
    if status != 201:
        return finish()
    proposal_id = proposal["id"]

    status, vote = call(
        "POST", "/api/v1/votes/", citizen, json={"proposal": proposal_id, "amount_tnd": 25}
    )
    check("Citizen votes 25 TND", status == 201, f"HTTP {status} {vote if status != 201 else ''}")

    status, created_lag = create_proposal(
        citizen, municipality["id"], lag_code, "E2E chantier avec retard"
    )
    check(f"Citizen creates second proposal {lag_code}", status == 201, f"HTTP {status}")

    step("5. GraphQL nested read")
    query = """
    query Demo($code: String!) {
      proposal(projectCode: $code) {
        projectCode
        title
        votesCount
        raisedTnd
        milestones(limit: 5) { progressPct paidPct }
        tranches { index amountTnd }
      }
    }
    """
    status, body = graphql(citizen, query, {"code": code})
    data = (body or {}).get("data", {}).get("proposal") if isinstance(body, dict) else None
    check(
        "GraphQL proposal + votes",
        status == 200 and data is not None and data["votesCount"] >= 1,
        f"votes={data['votesCount'] if data else '?'} raised={data['raisedTnd'] if data else '?'}",
    )

    step("6. gRPC milestone ingestion (HMAC)")
    photo = uuid.uuid4().hex * 2
    ack = send_grpc(code, MUNICIPALITY, progress=55, paid=40, photo=photo)
    check(
        "Healthy packet accepted, no anomaly",
        ack.accepted_count == 1 and not ack.anomaly_triggered,
        f"accepted={ack.accepted_count} anomaly={ack.anomaly_triggered}",
    )

    status, body = graphql(citizen, query, {"code": code})
    data = (body or {}).get("data", {}).get("proposal") if isinstance(body, dict) else None
    check(
        "GraphQL sees the new milestone",
        bool(data and data["milestones"]),
        f"{len(data['milestones']) if data else 0} milestone(s)",
    )

    step("7. Darja agent: status query, then tranche request")
    status, state = call(
        "POST",
        "/api/v1/darja-intent/",
        admin,
        json={
            "municipality": MUNICIPALITY,
            "proposal_code": code,
            "darja_input": f"Win wsal el projet {code} ya rayes ?",
        },
    )
    parsed = (state or {}).get("parsed_intent") or {}
    check(
        "Status question -> STATUS_QUERY / NO_ACTION",
        status == 200 and parsed.get("intent") == "STATUS_QUERY" and state.get("outcome") == "NO_ACTION",
        f"source={parsed.get('source')} intent={parsed.get('intent')} outcome={state.get('outcome')}",
    )

    status, state = call(
        "POST",
        "/api/v1/darja-intent/",
        admin,
        json={
            "municipality": MUNICIPALITY,
            "proposal_code": code,
            "darja_input": f"Khallas tranche {code} ya rayes",
        },
    )
    parsed = (state or {}).get("parsed_intent") or {}
    thread_id = (state or {}).get("thread_id", "")
    check(
        "Tranche request -> AWAITING_APPROVAL",
        status == 200 and parsed.get("intent") == "TRANCHE_REQUEST" and state.get("outcome") == "AWAITING_APPROVAL",
        f"intent={parsed.get('intent')} outcome={state.get('outcome')} thread={thread_id}",
    )

    step("8. Human gate: admin approves -> on-chain release")
    if thread_id:
        status, decision = call("POST", f"/api/v1/agent/{thread_id}/approve/", admin)
        check(
            "Admin approval -> RELEASED",
            status == 200 and decision.get("outcome") == "RELEASED",
            f"HTTP {status} outcome={decision.get('outcome')} hold={decision.get('hold_reasons')}",
        )
        tx_hash = decision.get("tx_hash", "")
    else:
        tx_hash = ""
        check("Admin approval -> RELEASED", False, "no thread_id")

    status, body = call("GET", "/api/v1/zk-receipts/", auditor)
    receipts = rows(body)
    receipt = next((r for r in receipts if r.get("tx_hash") == tx_hash), None)
    check(
        "ZK receipt stored by Django",
        receipt is not None,
        f"{len(receipts)} receipt(s) total",
    )
    if receipt:
        try:
            from contracts.web3_zk_client import LedgerClient

            verification = LedgerClient().verify_receipt(tx_hash, receipt["zk_commitment_hash"])
            check(
                "Chain agrees with the database (commitment match)",
                verification.get("tx_succeeded") and verification.get("commitment_matches"),
                json.dumps(verification, default=str),
            )
        except Exception as exc:
            check("Chain agrees with the database (commitment match)", False, str(exc))

    step("9. Anomaly path: lagging packet -> anomaly + SSE + HELD run")
    events: list[str] = []

    def listen_sse():
        try:
            with requests.get(
                f"{BASE}/api/v1/stream/",
                headers={"Authorization": f"Bearer {auditor}"},
                stream=True,
                timeout=(5, 8),
            ) as response:
                for line in response.iter_lines(decode_unicode=True):
                    if line:
                        events.append(line)
        except Exception:
            pass

    listener = threading.Thread(target=listen_sse, daemon=True)
    listener.start()
    time.sleep(1.5)

    ack = send_grpc(lag_code, MUNICIPALITY, progress=30, paid=70, photo=uuid.uuid4().hex * 2)
    check(
        "Lagging packet triggers an anomaly",
        ack.accepted_count == 1 and ack.anomaly_triggered,
        f"accepted={ack.accepted_count} anomaly={ack.anomaly_triggered}",
    )

    status, body = call("GET", f"/api/v1/anomalies/?proposal={created_lag.get('id')}", auditor)
    anomalies = rows(body)
    check(
        "AnomalyEvent visible in REST",
        len(anomalies) >= 1,
        f"{len(anomalies)} anomaly(ies) kind={[a['kind'] for a in anomalies]}",
    )

    time.sleep(2.5)
    check(
        "SSE stream pushed the anomaly",
        any(line.startswith("data:") for line in events),
        f"{sum(1 for line in events if line.startswith('data:'))} event(s) received",
    )

    held = None
    for _ in range(20):
        status, body = call("GET", f"/api/v1/agent-executions/?proposal_code={lag_code}", auditor)
        held = next((e for e in rows(body) if e.get("outcome") in ("HELD", "AWAITING_APPROVAL")), None)
        if held:
            break
        time.sleep(1)
    check(
        "gRPC alert produced an agent run (HELD/AWAITING_APPROVAL)",
        held is not None,
        f"outcome={held.get('outcome') if held else 'none'}",
    )

    step("10. Voice note -> Groq Whisper -> agent")
    wav = Path("/tmp/opencode/baladiya/e2e_voice.wav")
    wav.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            ["espeak-ng", "-v", "ar", "-s", "135", "-w", str(wav), "واش وصل المشروع"],
            check=True,
            capture_output=True,
        )
        with wav.open("rb") as handle:
            status, state = call(
                "POST",
                "/api/v1/darja-intent/",
                admin,
                data={"municipality": MUNICIPALITY, "proposal_code": code},
                files={"audio": ("e2e_voice.wav", handle.read(), "audio/wav")},
            )
        transcript = (state or {}).get("darja_input", "")
        parsed = (state or {}).get("parsed_intent") or {}
        check(
            "Voice note transcribed by Whisper and analysed",
            status == 200 and bool(transcript) and parsed.get("source") == "groq",
            f"transcript={transcript[:60]!r} intent={parsed.get('intent')} outcome={state.get('outcome')}",
        )
    except FileNotFoundError:
        print("  SKIP  espeak-ng not installed (voice test skipped)")

    return finish()


def finish() -> int:
    print("\n" + "=" * 66)
    total = len(PASSED) + len(FAILED)
    print(f"  RESULT: {len(PASSED)}/{total} checks passed")
    if FAILED:
        print("\n  Failed checks:")
        for label, detail in FAILED:
            print(f"   - {label}: {detail}")
    print("=" * 66)
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
