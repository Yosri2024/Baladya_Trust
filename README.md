# Baladiya-Trust — DS2 Capstone 2026–2027

> **Track 4:** Participatory Municipal Budgeting, Quadratic Funding and Geo-Verified Public Works
> **Course:** AI Engineering and Software Architecture in the Era of AI and AI Agents
> **Institution:** Higher Institute of Management of Tunis (ISG Tunis) — University of Tunis
> **Target cohort:** 3rd Year Business Intelligence (3-BI) & Business Information Systems (3-BIS)
> **Deadline:** Tuesday, December 8, 2026 at 23:59 (Tunis time)
> **Defenses:** December 9–11, 2026

This repository is our group's implementation of **Baladiya-Trust**, built on the official
`tunisovereign-ds2-starter-template` by Chaouki Bayoudhi. The original course template is kept in
[`README_Prof.md`](./README_Prof.md) for reference.

## Team

| Yosri Dkhil | Amine Aslouj | Oumayma Bayoudhi | Yassine Toulgui |
| :--- | :--- | :--- | :--- |
| Yosri Dkhil<br>Amine Aslouj<br>Oumayma Bayoudhi<br>Yassine Toulgui | Yosri Dkhil<br>Amine Aslouj<br>Oumayma Bayoudhi<br>Yassine Toulgui | Yosri Dkhil<br>Amine Aslouj<br>Oumayma Bayoudhi<br>Yassine Toulgui | Yosri Dkhil<br>Amine Aslouj<br>Oumayma Bayoudhi<br>Yassine Toulgui |

### Roles

- **M1 — Backend:** Django models, JWT/RBAC, REST, GraphQL, gRPC, Docker base
- **M2 — Data & ML:** Simulator, anomaly detection, clustering, Precision/Recall/F1
- **M3 — Agent:** LangGraph, FastMCP, 3 skills, Groq/Ollama, tests
- **M4 — Chain & UI:** Solidity, Web3.py, ZK commitments, Streamlit, n8n, README/video

## The problem

Citizens in Tunisian municipalities often lack visibility into how local budgets are allocated and
whether public works are actually progressing. Proposals are duplicated, contractor progress is hard
to verify, and payments can be released without objective evidence.

## What we are building

A platform where citizens submit municipal project proposals (roads, lighting, schools, waste
collection) in Tunisian Darja or French, and public money is allocated and released transparently:

1. **Duplicate proposals are merged** using multilingual embeddings and clustering.
2. **Budget is allocated with quadratic funding**, which rewards projects with many small supporters
   over a few large donors.
3. **Contractor progress is audited**: milestone photos, GPS and progress data are compared with the
   amount already paid.
4. **Funds are released in tranches through a smart contract**, and every release is recorded on-chain.
5. **Privacy is preserved**: voters prove residency through a salted cryptographic commitment and a
   non-transferable voter token, without revealing identity or address.

## Architecture

The project follows the unified 6-layer DS2 architecture, adapted to Track 4:

| Layer | Baladiya-Trust implementation |
| :--- | :--- |
| 1. Backend & auth | Django 6, custom `StakeholderUser` with 4 roles, JWT (SimpleJWT) |
| 2. Multi-protocol APIs | REST (DRF), Strawberry GraphQL with DataLoader, gRPC (proto3) |
| 3. Real-time & UI | Django Channels (SSE/WebSocket), Streamlit + Plotly + Folium |
| 4. Agent | Stateful LangGraph `StateGraph` with PostgreSQL checkpoints and human approval |
| 5. MCP & skills | `BaladiyaTreasuryMCP` + 3 modular Python skill classes |
| 6. Blockchain & ZK | `BaladiyaLedger.sol` + soulbound voter registry, Web3.py, salted commitments |

### End-to-end flow

```text
Citizen (Darja/FR) --REST--> /api/v1/proposals/
Simulator --gRPC--> StreamMilestones --> Django (MilestoneReport)
                                              |
                LangGraph (thread_id + PostgreSQL checkpoint)
  intake -> dedup -> matching(MCP) -> milestone_check(ML) -> policy_gate
                                          | PASS                  | FAIL
                                       zk_prove                replan
                                          |                (hold tranche,
                                       settle               alert auditor)
                                          |
                        Web3.py -> BaladiyaLedger.sol (Anvil)
                                          |
                       OnChainZKReceipt (tx_hash) -> GraphQL -> Streamlit
```

**Rule:** the LLM is used only for language tasks (Darja parsing, explanations, routing). Money,
thresholds and hashing stay deterministic Python and are unit-tested.

Detailed diagrams: [`docs/uml.md`](docs/uml.md) (class model and proposal-to-payout sequence).

### Protocol trade-off matrix (defence slide)

| Concern | REST (DRF) | GraphQL (Strawberry) | gRPC (proto3) | n8n (boundary only) |
| :--- | :--- | :--- | :--- | :--- |
| Role in Baladiya-Trust | CRUD, JWT, Darja webhook | Nested budget/vote/chain reads with DataLoader | Milestone telemetry ingestion, agent microcalls | Outbound alerts, inbound Darja voice/SMS |
| Payload | JSON, resource-shaped | JSON, client-shaped | Protobuf binary, schema-locked | JSON over HTTP webhooks |
| Coupling | Low | Medium (schema) | High (contract + codegen) | Very low (visual nodes) |
| Latency per call | ~ms + JSON parsing | ~ms, fewer round-trips (N+1 removed) | Sub-ms serialization, HTTP/2 multiplexing | Tens of ms, external service |
| Best fit | Citizen-facing writes, auth | Dashboard queries, aggregations | High-frequency, machine-to-machine | System boundary choreography |
| Explicitly **not** used for | Telemetry firehose | Payment decisions | Human UI | Core agent loop / ZK proofs (latency + no type safety) |

**Why n8n stays at the boundary:** routing binary telemetry through n8n would add JSON
serialization and latency, and agent reasoning, MCP calls and ZK hashing need transactional
PostgreSQL checkpoints and Pydantic type safety — never a chain of visual nodes.


## Repository structure

```text
baladiya-trust/
├── agent/
│   ├── langgraph_agent.py          # StateGraph + PostgresSaver + human gate, Groq/Ollama parsing
│   ├── skills/                     # 3 modular skills
│   │   ├── darja_clusterer.py      # Groq normalization + TF-IDF clustering of proposals
│   │   └── baladiya_skills.py      # Quadratic funding math + ZK soulbound voter
│   ├── transcription.py            # Groq Whisper (whisper-large-v3, ar) Darja voice notes
│   └── tests/                      # clusterer, QF/ZK, intent fallback, LangGraph routing, Whisper
├── backend/tunisovereign_core/
│   ├── models.py                   # Track 4 domain models + AgentLoopExecution
│   ├── views.py                    # DRF ViewSets, JWT views, Darja webhook, agent approve/reject
│   ├── serializers.py              # DRF serializers and validation
│   ├── permissions.py              # Role-based permission classes
│   ├── urls.py                     # REST router and auth routes
│   ├── schema_graphql.py           # Strawberry schema + real DataLoader
│   ├── ml_anomaly.py               # Sybil z-score, duplicate hash, lag rule + P/R/F1
│   ├── signals.py                  # post_save hooks: AnomalyEvent + live broadcast + n8n
│   ├── realtime.py                 # Redis pub/sub fan-out and n8n alert helper
│   ├── stream.py                   # Channels WebSocket consumer + SSE endpoint
│   └── management/commands/seed_demo.py  # demo users + simulated data (used by docker compose)
├── config/                         # Django project (settings, ASGI, root URLs)
├── conftest.py                     # pytest bootstrap (deterministic gRPC agent mode)
├── contracts/
│   ├── BaladiyaLedger.sol          # Tranche releases + soulbound voter registry
│   ├── deploy.py                   # Anvil/testnet deployment
│   ├── zk_commitment.py            # Salted SHA-256 tranche commitments
│   ├── web3_zk_client.py           # Web3.py release/verify client
│   ├── test/BaladiyaLedger.t.sol   # Foundry tests
│   └── tests/                      # pytest: commitment + ABI consistency
├── dashboard/                      # Streamlit command center + HTTP API client
│   ├── streamlit_command_center.py # 6 tabs: overview, analysis, agent, approvals, chain, live
│   ├── theme.py                    # dark control-room palette, CSS, Plotly template
│   └── api.py                      # HTTP client (JWT, text + multipart audio)
├── scripts/full_demo_check.py      # 30-check end-to-end verification of the whole stack
├── docs/uml.md                     # Class and proposal-to-payout sequence diagrams
├── grpc_service/                   # gRPC servicer + generated stubs
├── mcp_server/                     # BaladiyaTreasuryMCP
├── protos/baladiya.proto           # Contract-first gRPC definition
├── simulator/                      # Reproducible Tunisian municipality simulator
├── workflows/                      # n8n boundary workflow (Darja inbound + auditor alerts)
├── docker-compose.yml              # db, redis, anvil, bootstrap, backend, grpc, dashboard, n8n
├── Dockerfile
├── requirements.txt
├── .streamlit/config.toml          # Streamlit dark/cyan theme (matches dashboard/theme.py)
├── .env.example
├── .dockerignore
├── README.md                       # This file
└── README_Prof.md                  # Original course starter README
```

## Current status

_Last updated: 2026-12-08_

The repository now has a runnable Django foundation for Baladiya-Trust: Track 4 models are migrated
on PostgreSQL (initial migration `0001_initial` applied and verified), JWT authentication and
role-based permissions are wired, REST + GraphQL + gRPC are live, the simulator/ML anomaly baseline
produces labeled data, and `BaladiyaTreasuryMCP` exposes the treasury and audit domain. Week 1 is
complete and tagged `v0.1`; the review fixes add GraphQL JWT auth, auditor-only raw votes,
password validation, municipality residency checks and REST pagination.

Week 2 is complete: the ML detectors are wired to Django `post_save` signals, so every saved
`MilestoneReport` or `Vote` (REST, gRPC or simulator) automatically writes an `AnomalyEvent`, and
the three deterministic/MCP skills are tested (tag `v0.2`).

Week 3 is complete and tagged `v0.3`: `agent/langgraph_agent.py` is a real `StateGraph` with
conditional edges, `interrupt_before=["settle"]`, PostgresSaver checkpoints and auditor
approve/reject helpers; intent parsing tries Groq first, then local Ollama, then a deterministic
heuristic. `contracts/BaladiyaLedger.sol` adds the tranche ledger and soulbound voter registry,
with `deploy.py`, salted ZK commitments and a Web3.py client.

Week 4 code is in place and the Python suites pass locally: the Streamlit command center, the
agent approve/reject REST endpoints, Django Channels WebSocket/SSE events with n8n alerts, and
the one-command Docker Compose stack (clean-machine run still pending). Remaining work is the
demo video, slides and submission archive.

**Review round 2 (code review hardening).** Security: `SECRET_KEY`, the gRPC HMAC secret and
`ZK_SALT_SECRET` no longer fall back to published development values outside `DEBUG` (the server
refuses to start / rejects packets / refuses to commit instead); secret comparisons are done on
bytes so a non-ASCII header or signature yields `401`/rejection instead of a `500`;
`ALLOWED_HOSTS` no longer contains `testserver`. Agent: an unknown project code reaches the policy
gate instead of crashing; the budget is read from the **proposal's** municipality, not from the
request; the intent heuristic matches whole words only; messages classified `STATUS_QUERY` or
`COMPLAINT` end as `NO_ACTION` (audited, nobody paged) instead of starting a payment flow;
gRPC alerts skip the LLM. gRPC: the agent now runs in a background worker (one run per project,
no new run while a HELD/pending one is newer than `AGENT_GRPC_COOLDOWN_SECONDS`), the rolling-lag
baseline excludes the new packet, and a missing agent no longer pretends a thread was started.
GraphQL `agentExecutions` is scoped per municipality like the REST endpoint. Removed Track 1
leftovers that nothing referenced (`TuniSovereignLedger.sol`, `tunisovereign.proto`,
`tunisovereign_skills.py`, the first n8n workflow).

| Area | Status | Notes |
| :--- | :---: | :--- |
| Fork + local clone + upstream remote | Done | `origin` = Yosri2024 fork, `upstream` = professor repo |
| Environment check | Done | Python 3.14.10, Docker 29.9.3, Compose v5.5.1 |
| Python venv + dependencies | Done | `.venv` recreated; imports verified; no torch/CUDA |
| Docker Postgres + Redis | Done | `postgres:16-alpine`, `redis:7-alpine` running |
| `sentence-transformers` | Deferred | Pulls PyTorch + CUDA (~several GB); TF-IDF fallback is in use |
| `mcp` dependency | Pinned `<2` | Guide uses the 1.x `FastMCP` API (`mcp.server.fastmcp`) |
| Django project scaffold (`config/`, `manage.py`, apps, migrations) | Done | Guide §5.1 |
| Track 4 models (`Municipality`, `Proposal`, `Vote`, `MilestoneReport`, `Tranche`, …) | Done | Guide §5.2; initial migration applied |
| JWT auth + 4-role RBAC + register | Done | Guide §5.3; claims `role`, `municipality`, `wallet_address` |
| REST ViewSets, filters, validation | Done | Guide §5.3; django-filter, search and ordering |
| Darja webhook authentication | Done | JWT (`AGENT_SERVICE`) or `X-N8N-Secret` header |
| Strawberry GraphQL + real DataLoader | Done | Guide §5.4; nested query ≤ 5 SQL (1 auth + 4 batched), pytest |
| gRPC `baladiya.proto` + registered servicer | Done | Guide §5.5; HMAC, ML lag rule, agent hook |
| Simulator + anomaly injection + labels CSV | Done | Guide §5.6; fixed seed, FR/Darja duplicates, sybil bursts, S-curve, reused photos |
| ML sybil/progress/photo detectors + P/R/F1 | Done | Guide §5.7; z-score sybil, duplicate hash, rolling lag; P/R/F1 = 1.0 on synthetic data |
| Detectors wired to Django signals (`AnomalyEvent` auto-written) | Done | Week 2; `post_save` on `MilestoneReport` (lag + duplicate photo) and `Vote` (sybil, 60 s cooldown); covers REST, gRPC and simulator paths |
| `DarjaProposalClustererSkill` (Groq normalization + embeddings) | Done | Week 2; gpt-oss-120b canonicalizes Darja/Arabizi/Arabic/FR in one batch, TF-IDF (1,2)-grams + cosine union-find; live on simulator data: **P=1.00, R=0.96, F1=0.98** |
| `QuadraticFundingMathSkill` + `ZKSoulboundResidencyVoterSkill` | Done | Week 2; pure deterministic skills (no LLM): (Σ√cᵢ)² − Σcᵢ capped by pool, locked to the MCP implementation by test; salted SHA-256 residency commitment (66 chars) + soulbound token, same-salt/different-salt/verify roundtrip tested |
| `BaladiyaTreasuryMCP` resources and tools | Done | Guide §5.8; treasury + audit resources, QF, treasury and tranche tools |
| 3 skills with pytest | Done | `agent/tests/`: Darja clusterer, quadratic funding/ZK, intent fallback and LangGraph routing suites |
| LangGraph `StateGraph` + PostgresSaver + interrupt | Done, verified locally | 9 nodes, replan loop, `interrupt_before=["settle"]`, `approve_and_resume`; 17 routing tests with faked deps, including intent routing and the municipality rule |
| `BaladiyaLedger.sol` + Foundry tests + real Web3.py | Done, verified locally | contract re-checks the 20-point lag rule; Foundry suite included (`forge` not installed on this machine); `contracts/deploy.py`; client has no fake-tx fallback |
| Dashboard (map, charts, agent trace, tx verifier) | Done, verified locally | `dashboard/streamlit_command_center.py` + `dashboard/api.py` (JWT over HTTP, 6 offline tests); dark control-room theme in `dashboard/theme.py` + `.streamlit/config.toml`; Esri dark basemap |
| Darja voice input (Groq Whisper) | Done, verified locally | `st.audio_input` in the agent tab → multipart `POST /api/v1/darja-intent/` (`audio`) → `agent/transcription.py` (`whisper-large-v3`, `ar`); transcript replaces the text field, then follows the same agent loop |
| Django Channels SSE/WebSocket + n8n alerts | Done, verified locally | `ws://…/ws/live/` (first-message JWT auth), `GET /api/v1/stream/` (SSE), signals → n8n webhook; tests in `test_week4.py` |
| Docker Compose: backend + grpc + corrected hosts | Done, verified 2026-12-04 | Python 3.12 base image (3.11 cannot install Django 6), db/redis/anvil/bootstrap/backend/grpc/dashboard/n8n services; `docker compose up --build` brings the whole stack up |
| End-to-end demo script | Done, verified 2026-12-08 | `scripts/full_demo_check.py`: **30/30 checks** — services, JWT roles, REST permission matrix, proposal + vote, GraphQL, gRPC HMAC ingest, Darja text + voice, approval → on-chain release, ZK receipt verified against Anvil, anomaly → SSE → HELD |
| Tests, UML, slides, video, archive | In progress | **114 tests collected and passing** (Postgres + Redis); UML done; slides, video and archive pending |

### Verified locally

| Check | Result |
| :--- | :--- |
| Pytest suite | **114 passed** (Python 3.14.10, PostgreSQL 16 + Redis 7, 2026-12-08) |
| End-to-end script | `scripts/full_demo_check.py` → **30/30 checks** (2026-12-08) |
| Docker Compose full stack | `docker compose up --build` succeeded; `/health/` 200, login 200, GraphQL 200, dashboard :8501 200, n8n :5678 200, gRPC :50051 listening |
| GraphQL nested query | 5 SQL queries (1 auth + 4 batched) for municipalities → proposals → votes → milestones |
| gRPC ingest | `accepted_count=1`, lag anomaly `MEDIUM 0.25`, invalid HMAC → `PERMISSION_DENIED` |
| Anomaly signals | Saving a lagging/reused-photo `MilestoneReport` or a sybil `Vote` burst auto-writes one `AnomalyEvent` (REST, gRPC and simulator paths); healthy rows write none |
| Proposal clusterer (live Groq, 200 proposals) | One gpt-oss-120b batch canonicalizes 98 unique Darja/Arabizi/Arabic/FR phrasings; clustering: **P=1.00, R=0.96, F1=0.98** vs (category, locality) ground truth; deterministic offline fallback mode tested with 49 passing tests |
| Simulator (seed 42, 200 proposals) | 50 duplicates, 4,722 votes (400 sybil), 2,400 milestones (367 lagging, 4 reused photos) |
| ML benchmark on simulator labels | Votes, progress lag, duplicate photos and combined: **P/R/F1 = 1.0** |
| Week 1 integration | register `201` → token `200` → proposal `201` → GraphQL `200` → gRPC `accepted_count=1` |

## Roadmap

### Week 1 — Django foundation and three APIs (Nov 10–17) — complete

- [x] Create `config/` project, `apps.py`, `__init__.py` files, PostgreSQL settings.
- [x] Rewrite `models.py` for Baladiya-Trust, run migrations.
- [x] Draw UML class diagram and proposal-to-payout sequence diagram.
- [x] Implement register/login/refresh JWT with `role`, `municipality`, `wallet_address`.
- [x] Implement `IsCitizen`, `IsMunicipalAuditor`, `IsNationalAdmin`.
- [x] Test 200 vs 403 for each role.
- [x] Implement DRF ViewSets for proposals, votes, milestones, anomalies, receipts.
- [x] Fix Darja webhook authentication (no `AllowAny`).
- [x] Implement nested GraphQL schema and real DataLoader; test query count.
- [x] Create `baladiya.proto`, generate stubs, register `MilestoneIngestServiceServicer`.
- [x] Integration check: register, login, proposal, GraphQL query, gRPC packet. Tag `v0.1` created and pushed.

Week 1 verification:

```bash
source .venv/bin/activate
docker compose up -d db redis
python manage.py check
python manage.py showmigrations tunisovereign_core
```

Expected: `System check identified no issues (0 silenced)` and `[X] 0001_initial`.

### Week 2 — Simulator, ML, MCP and skills (Nov 18–24) — complete

- [x] Simulator: proposals in French/Darja with duplicates, votes, S-curve milestones, fixed seed.
- [x] Inject sybil bursts, progress lag > 20 points, reused photo hash; export CSV with labels.
- [x] Z-score sybil detector + rolling z-score + deterministic lag and duplicate-photo rules.
- [x] Wire detectors to Django signals/tasks writing `AnomalyEvent`.
- [x] Implement `BaladiyaTreasuryMCP` (2 resources, 3 tools), unit-tested; MCP Inspector run pending.
- [x] Implement `DarjaProposalClustererSkill` with Groq normalization + embeddings.
- [x] Implement `QuadraticFundingMathSkill` and `ZKSoulboundResidencyVoterSkill` with tests.
- [x] Stream milestones over gRPC; verify anomalies appear in DB and GraphQL.
- [x] Tag `v0.2` (annotated).

### Week 3 — LangGraph and blockchain/ZK (Nov 25–Dec 1) — complete

- [x] Build the real `StateGraph` with conditional edges and domain nodes.
- [x] Groq JSON + Pydantic intent parsing, local Ollama fallback and deterministic heuristic guard.
- [x] Add PostgresSaver checkpointing and `interrupt_before=["settle"]`.
- [x] Test resume after process stop; persist every run in `AgentLoopExecution`.
- [x] Write `BaladiyaLedger.sol` + `forge test` + Anvil service + `deploy.py` (run `forge test` where Foundry is installed).
- [x] Real Web3.py `releaseTranche`, receipts stored in `OnChainZKReceipt`, revert handling.
- [x] Residency commitment registration; reject duplicate voter commitments.
- [x] End-to-end nominal and blocked (25% lag) scenarios.
- [x] Tag `v0.3` (annotated).

### Week 4 — Dashboard, automation, packaging (Dec 2–8)

- [x] Streamlit: municipality map, Plotly charts, agent trace console, tx verifier; dark control-room theme.
- [x] Auditor approval button resuming the checkpoint (`POST /api/v1/agent/{thread}/approve|reject/`).
- [x] Darja voice input in the agent console: `st.audio_input` → Groq Whisper → `/api/v1/darja-intent/` (multipart `audio`); vocal replaces the text when present.
- [x] Django Channels SSE/WebSocket for live anomalies and receipts (pytest coverage in `test_week4.py`).
- [x] n8n: inbound webhook to `/api/v1/darja-intent/`, outbound alerts (import `workflows/baladiya_n8n_boundary_workflow.json`; Telegram credential still to configure).
- [x] Docker Compose one-command startup (`bootstrap` migrates, seeds and deploys the contract) — verified 2026-12-04.
- [x] Rewrite README with final architecture, setup, API examples.
- [ ] Record 5–10 min demo video, prepare `.pptx` and `.pdf` slides.
- [ ] Submit archive to `homework.isg@gmail.com` before the deadline.

## Getting started

> Always use the project virtual environment. Running `manage.py` with the system Python can load a
> broken global Django installation instead of the pinned project dependencies.

```bash
cp .env.example .env        # never commit .env
docker compose up -d db redis

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py check
python manage.py migrate
python manage.py showmigrations tunisovereign_core
python manage.py runserver
```


Implemented endpoints so far:

| Method | Endpoint | Auth |
| :--- | :--- | :--- |
| `GET` | `/health/` | Public |
| `POST` | `/api/auth/register/` | Public (creates a `CITIZEN`) |
| `POST` | `/api/auth/token/` | Username + password |
| `POST` | `/api/auth/token/refresh/` | Refresh token |
| `GET` | `/api/v1/municipalities/`, `/proposals/`, `/votes/`, `/milestones/`, `/tranches/`, `/zk-receipts/` | JWT |
| `POST` | `/api/v1/proposals/`, `/votes/` | `CITIZEN` |
| `POST` | `/api/v1/milestones/`, `/tranches/` | Auditor/admin (`AGENT_SERVICE` also for milestones) |
| `PATCH` | `/api/v1/proposals/{id}/` | Auditor/admin |
| `GET` | `/api/v1/anomalies/` | Auditor/admin |
| `GET` | `/api/v1/agent-executions/` | Auditor (own municipality) / admin |
| `POST` | `/api/v1/agent/{thread_id}/approve/`, `/reject/` | Auditor (own municipality) / admin: resumes the paused agent |
| `GET` | `/api/v1/stream/` | SSE, `Authorization: Bearer`, auditor/admin |
| `WS` | `/ws/live/` | Send `{"type":"auth","token":"<JWT>"}` first; auditor/admin |
| `POST` | `/api/v1/darja-intent/` | `AGENT_SERVICE` / `NATIONAL_ADMIN` JWT or `X-N8N-Secret`. JSON text (`darja_input`) or multipart audio (`audio`) transcribed by Groq Whisper |

The gRPC `MilestoneIngestService` listens on port `50051`:

```bash
python -m grpc_service.server
```

The simulator writes `proposals.csv`, `votes.csv`, `milestones.csv` and `anomaly_labels.csv` under
`simulator/data/`; the ML baseline reads those labels and prints Precision / Recall / F1:

```bash
python -m simulator.tunisian_simulator --n-proposals 200
python -m backend.tunisovereign_core.ml_anomaly
```

Add `--seed-django` to load the simulated proposals into PostgreSQL before streaming milestone
packets with `--send-grpc`. A full default run is deterministic: 200 proposals (50 duplicates),
4,722 votes (400 sybil), and 2,400 milestones (367 lagging, 4 reused photos).

The MCP server exposes two read-only resources and three tools:

- `baladiya://municipality/{name}/treasury` and `baladiya://proposal/{code}/audit`
- `get_municipality_treasury`, `compute_quadratic_funding`, `check_tranche_eligibility`

```bash
python -m mcp_server.tunisovereign_mcp
# or inspect it interactively:
mcp dev mcp_server/tunisovereign_mcp.py
```

It needs PostgreSQL and applied migrations because it reads the Django models directly.

### One-command startup

```bash
docker compose up --build
```

`bootstrap` runs migrations, `seed_demo` (demo users + 30 simulated proposals) and deploys
`BaladiyaLedger.sol` to the Anvil container; then `backend` (Daphne, HTTP + WebSocket + SSE),
`grpc`, `dashboard` (http://localhost:8501) and `n8n-boundary` (http://localhost:5678) start.
The first deployment downloads solc 0.8.20, so it needs internet access. Without Docker, run
the backend with `daphne -p 8000 config.asgi:application` (not `runserver`: it does not serve
WebSockets). Demo logins: `demo_auditor`, `demo_admin`, `demo_citizen` (password = `DEMO_PASSWORD`, which is
`change-me-demo-password` in `.env.example`: change it before exposing anything).

### Behaviour notes (read before the defense)

- **Required secrets.** With `DEBUG=False`, `DJANGO_SECRET_KEY` and `ZK_SALT_SECRET` must be set to
  private values and `MILESTONE_HMAC_SECRET` must be set on the gRPC server; the shipped
  `.env.example` runs in `DEBUG=True` with placeholders and the public Anvil test key (never use
  those outside a local demo).
- **Intents.** `STATUS_QUERY` and `COMPLAINT` messages never start a payment flow (`NO_ACTION`);
  machine alerts from gRPC always run the full pipeline.
- **gRPC alerts.** The agent runs in a background worker (`GRPC_AGENT_MODE=background`); a project
  with a recent HELD/pending run is not re-run for `AGENT_GRPC_COOLDOWN_SECONDS` (default 3600).
- **Inside Docker**, Ollama on the host is reached through `host.docker.internal`.

## Tests

Run the tests with `pytest` (114 passed; PostgreSQL and Redis must be up for the DB-backed suites). The root `conftest.py` sets `GRPC_AGENT_MODE=inline` so gRPC tests run the agent synchronously:

**Full end-to-end scenario** (needs the whole stack running: backend, gRPC, dashboard, n8n, Anvil + seeded demo data):

```bash
.venv/bin/python scripts/full_demo_check.py
```

- `test_graphql.py` — DataLoader batching and nested query count.
- `test_ingestion.py` — HMAC signature and progress-lag rule.
- `test_ml_anomaly.py` — sybil burst, normal traffic, duplicate photo and lag severity.
- `test_signals.py` — `post_save` signals auto-write `AnomalyEvent` rows: lagging milestone, reused photo, sybil burst (single event + cooldown), healthy rows write none, gRPC path records exactly once.
- `test_darja_clusterer.py` — clusterer: offline fallback mode, mocked-Groq cross-language merging, single-link transitivity, simulator benchmark (P/R/F1 ≥ 0.95), DB persistence (`cluster_id` + MERGED status).
- `test_money_zk_skills.py` — quadratic funding (100×1 → 9,900; 1×100 → 0; pool cap; negatives; locked to the MCP implementation) and ZK voter (same/different salt, 66-char commitment, soulbound token, verify roundtrip).
- `test_simulator.py` — fixed seed reproducibility, labels and benchmark metrics.
- `test_mcp.py` — quadratic funding, treasury snapshot, audit and tranche eligibility.
- `test_permissions.py` — 200/403 matrix for citizen, auditor, national admin and agent.
- `test_integration.py` — register → login → proposal → GraphQL → signed gRPC packet.
- `test_security_week1.py` — GraphQL auth, password validation, residency and pagination regressions.
- `agent/tests/test_intent_fallback.py` — Groq missing/failing → Ollama; unknown intents normalized; weak-model labels corrected by the heuristic; Ollama down → heuristic.
- `agent/tests/test_transcription.py` — Groq Whisper `whisper-large-v3`, language `ar`, file payload, leading/trailing whitespace strip, missing `GROQ_API_KEY`, empty payload.
- `agent/tests/test_langgraph_agent.py` — graph routing with faked dependencies: human gate, 25-point lag hold, budget cap loop, merged duplicate, chain revert, released-tranche index rule.
- `contracts/tests/test_zk_and_abi.py` — commitment determinism, range constraint, ABI vs Solidity; `forge test` runs `contracts/test/BaladiyaLedger.t.sol`.
- `test_week4.py` — approval/reject role matrix, municipality scoping, 409 cases, WebSocket auth and live anomaly event.
- `test_review_fixes.py` — non-ASCII secret header/signature rejected without a 500, GraphQL `agentExecutions` scoping, gRPC agent de-duplication and non-blocking background dispatch.
- `dashboard/tests/test_api.py` — JWT handling, pagination, error mapping, SSE parsing, multipart audio upload.

Planned minimum test set (pytest / pytest-django):

- Auth: citizen gets 403 on `/anomalies/`, auditor gets 200, JWT contains `role` and `municipality`.
- GraphQL: nested municipality → proposals → votes keeps a constant SQL query count.
- Quadratic funding: 100 × 1 TND = 9,900; 1 × 100 TND = 0; insufficient pool is normalized.
- ML: F1 above a fixed threshold on the seeded simulated dataset.
- ZK skill: same input + salt = same commitment; different salt = different commitment.
- Contract: release succeeds; low progress is rejected; duplicate commitment/voter is rejected.
- Agent: 25% lag routes through `replan` and sends no transaction.

## Submission checklist

- [x] `docker compose up --build` works from the repository (verified 2026-12-04).
- [ ] No `.env` or API keys in the archive (keep `.env.example`).
- [x] README rewritten for Baladiya-Trust.
- [x] UML diagrams match the real code (`docs/uml.md`).
- [x] Precision/Recall/F1 table from our own simulated data. (`evaluate_on_simulator`, seed 42, 200 proposals: votes / progress-lag / duplicate-photo / combined P=R=F1=1.0; clusterer P=1.00 R=0.96 F1=0.98)
- [ ] Slides `.pptx` and `.pdf`, video `.mp4` (5–10 minutes).
- [ ] Archive sent before **December 8, 2026 at 23:59**.

## Credits

Based on the official DS2 starter template by **Chaouki Bayoudhi** (ISG Tunis):
[`tunisovereign-ds2-starter-template`](https://github.com/ChaoukiBayoudhi/tunisovereign-ds2-starter-template).
The original README is preserved in [`README_Prof.md`](./README_Prof.md).
