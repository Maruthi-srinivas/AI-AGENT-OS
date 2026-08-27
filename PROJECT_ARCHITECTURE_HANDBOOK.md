# AI Agent OS — Project Architecture Handbook

**Repository:** `AGENT`  
**Document type:** Reverse-engineered engineering handbook for interview preparation  
**Code version covered:** v1.0 stack as implemented (v0.1–v1.0 complete; v1.1+ not scheduled in code)  
**Source of truth for product intent:** `VERSION_ROADMAP.md`  
**Source of truth for runtime behavior:** the files cited in each section  

This handbook is written so you can sit in a staff-level interview and walk the board through every hop, table, token, and tradeoff without opening the repo. Where a component **does not exist**, this document says so explicitly.

---

# 1. Executive Summary

## What this project does

AI Agent OS is a **production-style, Docker-only multi-agent platform**. A user registers, chats with an agent, uploads documents, inspects long-term memory, configures which graph nodes and tools are allowed, and watches a run stream token-by-token. The agent is not a single LLM call. It is a **LangGraph state machine** with a supervisor/planner, optional RAG, optional MCP tools with human-in-the-loop, a critic loop with hard limits, and checkpointed state in Postgres so a crash or an approval pause can resume.

## What business problem it solves

Teams that want “an agent product” usually glue a chat UI to one model call. That fails in production: no identity, no tenancy, no resumable runs, no document grounding, no tool allowlists, no budgets, no audit, no observability. This repository is a **reference operating system for agents**: identity, durable runs, memory, retrieval, tools, critic, metrics, and a console — all runnable with Docker Desktop and nothing else on the host.

## Target users

1. **End users of the console** (`frontend/`): register, chat, upload PDFs, inspect memory and run history.
2. **Platform operators** running Compose: health/ready, Grafana, backups, prod overlay, load baseline.
3. **You, in interviews:** the intended consumer of this architecture. The product is small; the **system design is the product**.

## Core features (mapped to versions)

| Version | Feature | Where it lives |
|---|---|---|
| v0.1 | Platform: Caddy, gateway, Postgres+pgvector, Redis, MinIO | `docker-compose.yml` |
| v0.2 | Register / login / refresh / me, JWT, Alembic schema | `gateway/app/api/v1/auth.py`, `gateway/alembic/` |
| v0.3 | LangGraph runtime, ARQ worker, SSE chat, OpenRouter | `gateway/app/graph/`, `gateway/app/workers/` |
| v0.4 | Redis short-term turns + Postgres long-term memories | `gateway/app/core/memory.py` |
| v0.5 | MinIO upload → chunk → embed → hybrid RAG | `gateway/app/core/rag.py`, `ingest_document` |
| v0.6 | MCP filesystem + GitHub, allowlist, HITL | `mcp_servers/`, `gateway/app/core/mcp.py` |
| v0.7 | Supervisor + critic + hard limits | `gateway/app/graph/nodes.py`, `limits.py` |
| v0.8 | OTel, Prometheus, Grafana | `gateway/app/core/telemetry.py`, `monitoring/` |
| v0.9 | React console behind Caddy | `frontend/` |
| v1.0 | Prod overlay, secrets guard, audit, k6, backups | `docker-compose.prod.yml`, `secrets_guard.py` |

## Why this architecture was chosen

The roadmap (`VERSION_ROADMAP.md`) is explicit: **Planner, Memory, RAG, Tools, and Critic are LangGraph nodes in one orchestrator, not separate HTTP microservices.** That is the central architectural decision.

Interview phrasing:

> “We used a **modular monolith** for the agent brain. Splitting planner/rag/critic into five HTTP services would add network hops, distributed sagas, and dual writes for a workload that is one sequential state machine with shared state. We *did* split by **runtime responsibility**: gateway (HTTP), worker (long jobs), Postgres, Redis, MinIO, MCP sidecars, and the observability stack. That is the right grain.”

Supporting constraints that drove the rest:

- **Docker only.** Host has Docker Desktop. No Makefile (would require `make` on Windows). No host Python/Node/Postgres.
- **One public port.** Caddy `:8080`. Internal services use Compose DNS.
- **Schema only via migrate container.** Gateway never `create_all`.
- **LLM is OpenRouter** (cloud). No Ollama. Mock path exists for tests and missing keys.
- **Kubernetes is out of scope** until after v1.0. There are **no** Helm charts, **no** k8s manifests, **no** Terraform.

## Technology stack overview

| Layer | Choice | Role |
|---|---|---|
| Edge | Caddy 2 Alpine | Reverse proxy, one public port, security headers |
| Console | React 19 + Vite 6 + React Router 7 | SPA; prod served by Nginx 1.27 Alpine |
| API | FastAPI + Uvicorn on Python 3.12 | Sync HTTP + SSE |
| Agent runtime | LangGraph + Postgres checkpointer | State machine, interrupt/resume |
| Jobs | ARQ on Redis | `run_agent_job`, `resume_agent_job`, `ingest_document` |
| Identity | JWT HS256 access + hashed refresh sessions | Auth |
| Passwords | pwdlib Argon2 | Hashing |
| Primary DB | Postgres 16 + pgvector | Relational + vectors + FTS + checkpoints |
| Cache / queue / streams | Redis 7 Alpine | Rate limit, SSE, ARQ, memory turns, budgets |
| Object storage | MinIO | Uploaded documents |
| Tools | FastAPI MCP sidecars | Filesystem sandbox, GitHub reads |
| LLM | OpenRouter (`openai/gpt-4o-mini`) via langchain-openai | Chat + planner + critic |
| Embeddings | OpenRouter `text-embedding-3-small` (1536-d) | RAG |
| Observability | OTel SDK, Prometheus 2.54, Grafana 11.1 | Traces (debug exporter), metrics, dashboards |
| Tests | pytest in Compose; Playwright e2e; k6 load | All containerized |

**Does not exist:** Kubernetes, Terraform, RabbitMQ, Kafka, Nginx as the public API gateway, GitHub Actions, Prisma, gRPC between services, WebSockets (SSE instead), OAuth/OIDC, Tempo/Jaeger UI, PagerDuty.

## Elevator pitch (interview, ~20 seconds)

> “AI Agent OS is a Docker-only agent platform. Users hit Caddy on 8080, the React console talks only to a FastAPI gateway, and every chat is a LangGraph run executed by an ARQ worker: load memory, supervisor plans, optional hybrid RAG and MCP tools with human approval, generate, critic with a revision cap, then write memory. State is checkpointed in Postgres, events stream over Redis Streams as SSE, documents live in MinIO, and Grafana scrapes Prometheus. Agents are graph nodes, not microservices.”

---

# 2. Repository Overview

## Complete folder tree

```text
AGENT/
├── .env.example
├── .gitignore
├── README.md
├── VERSION_ROADMAP.md
├── AI_Agent_OS_Master_Blueprint.md
├── PROJECT_ARCHITECTURE_HANDBOOK.md          # this file
├── docker-compose.yml                        # canonical stack
├── docker-compose.override.yml               # local bind-mount + Vite HMR
├── docker-compose.prod.yml                   # no bind-mounts, resource limits, secrets guard
├── docker-compose.test.yml                   # optional mock overlay
├── caddy/
│   ├── Caddyfile                             # default (unsafe-inline CSP for Vite)
│   └── Caddyfile.prod                        # stricter CSP
├── gateway/                                  # FastAPI + LangGraph + ARQ worker image
│   ├── Dockerfile
│   ├── .dockerignore
│   ├── requirements.txt
│   ├── pytest.ini
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   ├── script.py.mako
│   │   └── versions/
│   │       ├── 001_initial.py
│   │       ├── 002_runtime.py
│   │       ├── 003_memories.py
│   │       ├── 004_rag.py
│   │       └── 005_tools.py
│   ├── app/
│   │   ├── main.py
│   │   ├── middleware.py
│   │   ├── schemas.py
│   │   ├── migrate.py
│   │   ├── api/
│   │   │   ├── deps.py
│   │   │   └── v1/
│   │   │       ├── router.py
│   │   │       ├── auth.py
│   │   │       ├── chat.py
│   │   │       ├── runs.py
│   │   │       ├── memory.py
│   │   │       ├── documents.py
│   │   │       ├── tools.py
│   │   │       └── agent.py
│   │   ├── core/                             # infrastructure adapters
│   │   ├── graph/                            # LangGraph nodes
│   │   ├── models/
│   │   └── workers/
│   └── tests/
│       ├── test_platform.py
│       └── fixtures/pdfutil.py
├── frontend/                                 # React console
│   ├── Dockerfile                            # multi-stage: dev / build / prod
│   ├── nginx.conf                            # SPA fallback only
│   ├── package.json
│   ├── vite.config.ts
│   ├── playwright.config.ts
│   ├── src/
│   └── e2e/golden.spec.ts
├── mcp_servers/
│   ├── filesystem/                           # sandbox list/read/write
│   └── github/                               # GitHub contents API
├── monitoring/
│   ├── prometheus.yml
│   ├── otel-collector.yml
│   └── grafana/
├── backup/
│   ├── Dockerfile
│   └── backup.sh
└── loadtest/
    ├── chat.js
    └── BASELINE.md
```

**Absent from the repo (do not invent them in interviews):**

- `.github/workflows/` — **no CI/CD pipeline**
- `k8s/`, `helm/`, `terraform/` — **none**
- `nginx/` as an API gateway — **none** (Caddy is the edge; frontend prod image embeds Nginx for static files only)
- `pom.xml`, `build.gradle`, `CMakeLists.txt`, `Makefile` — **none**
- OpenAPI YAML committed — **none** (FastAPI generates `/docs` at runtime; Caddy does not expose it specially)

## Folder purposes

### Root

**Purpose:** Compose orchestration and documentation.  
**Important files:** `docker-compose.yml` (all services), overlays, `.env.example`.  
**Dependencies:** Docker Compose; `.env` copied from example (gitignored).

### `caddy/`

**Purpose:** Single public ingress.  
**Responsibilities:** Route `/health`, `/ready`, `/api*`, `/grafana*` to backends; everything else to frontend; set security headers.  
**Important files:** `Caddyfile`, `Caddyfile.prod`.  
**Dependencies:** `caddy:2-alpine` image; bind-mounted config.

### `gateway/`

**Purpose:** The entire application brain. Same image is used for **gateway**, **worker**, **migrate**, and **test**.  
**Responsibilities:** HTTP API, auth, graph compilation, job functions, ORM, migrations.  
**Dependencies:** listed in `gateway/requirements.txt`. Talks to Postgres, Redis, MinIO, MCP, OpenRouter, OTel collector.

### `frontend/`

**Purpose:** Operator/user console. Talks **only** to `/api/v1` via Caddy. Never Postgres/Redis/MCP.  
**Dependencies:** React 19, Vite 6, Playwright 1.49.1.

### `mcp_servers/`

**Purpose:** Least-privilege tool sidecars. HTTP, not the official MCP stdio protocol despite the folder name.  
**Dependencies:** FastAPI + Uvicorn (+ httpx for GitHub). Shared volume `sandbox_data` for filesystem.

### `monitoring/`

**Purpose:** Metrics scrape + trace collection + dashboard provisioning.  
**Note:** traces currently export to the collector’s **debug** exporter, not Tempo. See §10/§22.

### `backup/`

**Purpose:** One-shot Postgres dump + MinIO mirror to `./backups/<timestamp>/`. Profile `backup`.

### `loadtest/`

**Purpose:** k6 script and recorded baseline. Profile `load`. Not a pass/fail gate.

---

# 3. Technology Stack Deep Dive

For each technology: why it exists, role, alternatives, interview line, version when known.

## 3.1 Docker / Docker Compose

- **Why:** Non-negotiable rule: host install is Docker Desktop only. Reproducible, Windows-friendly, no Makefile.
- **Role:** Process isolation, DNS, healthchecks, named volumes, profiles (`test`, `e2e`, `load`, `backup`).
- **Alternatives:** Kubernetes (explicitly deferred), Nix, local pyenv (rejected).
- **Interview:** “Compose is the runtime. Profiles keep test/e2e/load/backup off the default `up`. Prod overlay is a second compose file, not a cluster.”
- **Version:** Compose file uses images pinned where it matters (`pgvector/pgvector:pg16`, `redis:7-alpine`, `caddy:2-alpine`, `otel/opentelemetry-collector-contrib:0.109.0`, `prom/prometheus:v2.54.1`, `grafana/grafana:11.1.4`, `grafana/k6:0.54.0`, Playwright `v1.49.1-jammy`). MinIO is `minio/minio:latest` (a real prod risk; see §33).

## 3.2 Caddy 2

- **Why:** Automatic HTTPS later, simpler than Nginx for this routing table, `flush_interval -1` for SSE.
- **Role:** Only published port `8080`. Path-based reverse proxy.
- **Alternatives:** Nginx, Traefik, Envoy, AWS ALB.
- **Interview:** “Caddy is the BFF/ingress. The SPA never talks to gateway:8000 from the browser; it talks to same-origin `/api`.”

## 3.3 Nginx 1.27-alpine (frontend prod only)

- **Why:** Serve the Vite `dist/` with SPA `try_files`.
- **Role:** Static file server inside the frontend container. **Not** the public reverse proxy.
- **Does not:** gzip config, caching headers, TLS, upstreams, load balancing. Those are absent from `frontend/nginx.conf`.
- **Interview:** “People say ‘Nginx’ and I clarify: public edge is Caddy. Nginx is only the static SPA container in prod.”

## 3.4 FastAPI + Uvicorn

- **Why:** Async Python, Pydantic validation, dependency injection, OpenAPI for free.
- **Role:** Gateway HTTP surface. MCP sidecars also FastAPI.
- **Version:** `fastapi>=0.115.0`, `uvicorn[standard]>=0.32.0`.
- **Alternatives:** Django Ninja, Flask, Go chi, NestJS.
- **Interview:** “FastAPI’s `Depends` is our DI. Auth is a dependency, not a decorator soup. Graph work is *not* in the request thread beyond enqueue — chat returns a run id.”

## 3.5 LangGraph

- **Why:** Agents are state machines with cycles (critic → supervisor), interrupts (HITL), and checkpoints.
- **Role:** `StateGraph(AgentState)` in `gateway/app/graph/builder.py`.
- **Alternatives:** raw while-loop, Temporal, CrewAI, AutoGen, “just chain LangChain runnables.”
- **Interview:** “LangGraph gives us `interrupt()` for HITL and `AsyncPostgresSaver` so killing the worker does not lose the graph. Recursion limit is 40; we also have product limits on hops and critic revisions.”

## 3.6 LangChain / langchain-openai

- **Why:** ChatOpenAI client pointed at OpenRouter’s OpenAI-compatible API.
- **Role:** `complete()` and `stream_complete()` in `gateway/app/core/llm.py`.
- **Version:** `langchain-openai>=0.3.0`, `langchain-core>=0.3.0`.
- **Tradeoff:** Couples to LangChain message types; a raw httpx client would be thinner. The embedding path already uses raw httpx.

## 3.7 ARQ

- **Why:** Redis-backed async job queue that speaks Python coroutines. Same Redis already required.
- **Role:** Worker process `arq app.workers.settings.WorkerSettings`.
- **Alternatives:** Celery (heavier, often Redis+Rabbit), RQ, Dramatiq, Temporal, SQS.
- **Interview:** “ARQ because the worker must `await` LangGraph. Celery’s asyncio story is worse. Redis is already there for streams and cache, so we didn’t add Kafka for three job types.”

## 3.8 PostgreSQL 16 + pgvector

- **Why:** One database for OLTP, JSONB configs, full-text search, vector similarity, and LangGraph checkpoints.
- **Image:** `pgvector/pgvector:pg16`.
- **Alternatives:** separate vector DB (Pinecone, Qdrant, Weaviate) + Postgres. Rejected for v1 to keep Compose small.
- **Interview:** “Hybrid search is cosine kNN plus `tsvector`, fused with Reciprocal Rank Fusion in Python. HNSW index on embeddings. Checkpoints use a second driver (psycopg) because LangGraph’s saver is not SQLAlchemy.”

## 3.9 Redis 7

- **Why:** Multi-purpose: ARQ broker, SSE stream (`XADD`/`XREAD`), rate limit counters, short-term conversation turns, memory cache, daily token budget, feature flags for mock LLM/MCP/critic.
- **Alternatives:** dedicated broker + ElastiCache + separate pub/sub. Overkill for v1.
- **Interview:** “Redis is the volatile plane. Flushing Redis must not destroy long-term memories — that’s a tested invariant.”

## 3.10 MinIO

- **Why:** S3-compatible object store. Files never on the host disk (named volume).
- **Role:** Document blobs; gateway writes, worker reads for ingest.
- **Alternatives:** real S3, local filesystem (forbidden by roadmap).

## 3.11 OpenRouter

- **Why:** One API key, many models. Default `openai/gpt-4o-mini`. Embeddings `openai/text-embedding-3-small`.
- **Base URL:** `https://openrouter.ai/api/v1` (`gateway/app/core/config.py`).
- **Alternatives:** Ollama (explicitly forbidden), Azure OpenAI, Anthropic direct.
- **Mock:** `MOCK_LLM=true`, placeholder API key, or Redis key `agentos:mock_llm`.

## 3.12 React 19 + Vite 6 + React Router 7

- **Why:** Console without a heavy meta-framework. Vite HMR in override via bind-mount.
- **Version:** `frontend/package.json` `0.9.0` matching roadmap v0.9.
- **State:** In-memory access token (`frontend/src/auth/session.ts`). Refresh cookie is HttpOnly.

## 3.13 JWT (PyJWT) + refresh sessions

- **Access:** HS256, 900s TTL, claims `sub`, `tid`, `typ=access`, `iat`, `exp`.
- **Refresh:** 32-byte `token_urlsafe`, SHA-256 stored in `sessions`, 7-day TTL, **rotation** (old session revoked).
- **Not used:** OAuth2/OIDC, refresh JWT, Redis session store for refresh (Postgres is the source of truth).

## 3.14 pwdlib Argon2

- **Why:** `PasswordHash.recommended()` — Argon2id, not bcrypt-by-hand.
- **File:** `gateway/app/core/security.py`.

## 3.15 SQLAlchemy 2.0 async + Alembic + asyncpg

- **Engine:** `postgresql+asyncpg://...`, `pool_pre_ping=True`.
- **Migrations:** Alembic async in `alembic/env.py`. Apply via `migrate` container only.

## 3.16 OpenTelemetry + Prometheus + Grafana

- **Traces:** OTLP HTTP to `otel-collector:4318/v1/traces`. Collector exports to **debug** (stdout), not a trace backend.
- **Metrics:** `prometheus_client` at `GET /metrics`. Prometheus scrapes `gateway:8000/metrics` every 5s.
- **Grafana:** provisioned datasource + “AI Agent OS” dashboard.

## 3.17 Playwright + pytest + k6

- pytest: Compose profile `test`, `MOCK_LLM`/`MOCK_MCP` true.
- Playwright: profile `e2e`, hits Caddy, Chromium only.
- k6: profile `load`, 5 VUs, 30s, recorded in `loadtest/BASELINE.md`.

## 3.18 Technologies that do **not** exist here

| Name | Status |
|---|---|
| RabbitMQ / Kafka | **Does not exist.** Queue is ARQ on Redis. |
| WebSockets | **Does not exist.** Streaming is SSE. |
| gRPC | **Does not exist.** MCP is HTTP JSON. |
| Prisma / TypeORM | **Does not exist.** SQLAlchemy. |
| MongoDB / MySQL | **Does not exist.** |
| Spring Boot / Node API | **Does not exist.** Python gateway. |
| OAuth / OIDC | **Does not exist.** Email/password. |
| Kubernetes / Terraform | **Does not exist.** |
| GitHub Actions | **Does not exist.** Tests run via Compose profiles. |

---

# 4. System Architecture

## 4.1 High-level architecture

```mermaid
flowchart TB
  User[Browser / k6 / curl]
  Caddy[Caddy :8080]
  FE[Frontend<br/>Vite dev or Nginx SPA]
  GW[Gateway FastAPI :8000]
  W[Worker ARQ]
  PG[(Postgres 16 + pgvector<br/>+ LangGraph checkpoints)]
  RD[(Redis 7)]
  MN[(MinIO)]
  FS[mcp-filesystem :8000]
  GH[mcp-github :8000]
  OR[OpenRouter cloud]
  OTEL[otel-collector]
  PROM[Prometheus]
  GRAF[Grafana]

  User --> Caddy
  Caddy -->|/ and SPA| FE
  Caddy -->|/api /health /ready| GW
  Caddy -->|/grafana| GRAF
  GW --> PG
  GW --> RD
  GW --> MN
  GW -->|enqueue jobs| RD
  W --> RD
  W --> PG
  W --> MN
  W --> FS
  W --> GH
  W --> OR
  GW --> OR
  GW --> OTEL
  W --> OTEL
  PROM -->|scrape /metrics| GW
  GRAF --> PROM
  FS --- SANDBOX[(sandbox_data volume)]
  W --- SANDBOX
```

## 4.2 What every arrow means

| Arrow | Protocol | Why |
|---|---|---|
| User → Caddy | HTTP `:8080` | Only published port |
| Caddy → frontend:80 | HTTP reverse_proxy | SPA / Vite |
| Caddy → gateway:8000 | HTTP, `flush_interval -1` on `/api*` | Disable buffering so SSE flushes |
| Caddy → grafana:3000 | HTTP | Subpath `/grafana` |
| Gateway → Postgres | asyncpg | Users, runs, memories, docs, audit |
| Gateway → Redis | redis-py asyncio | Rate limit, SSE `XADD`, ARQ enqueue, cache |
| Gateway → MinIO | MinIO SDK (sync) | `put_bytes` on upload |
| Gateway → Redis ARQ | ARQ pool | `enqueue_job("run_agent_job" \| "ingest_document" \| "resume_agent_job")` |
| Worker → LangGraph | in-process | Same codebase, different process |
| Worker → MCP | httpx HTTP | `fs.list` / `fs.write` / `github.get_file` |
| Worker/Gateway → OpenRouter | HTTPS | Chat + embeddings (unless mock) |
| Gateway/Worker → OTel | OTLP HTTP 4318 | Spans |
| Prometheus → Gateway | scrape `/metrics` | **Internal Compose network only**; not routed on Caddy |

**Frontend never talks to Postgres, Redis, MinIO, or MCP.** That is a hard product rule (`VERSION_ROADMAP.md` v0.9).

## 4.3 Client-server flow (console)

```mermaid
sequenceDiagram
  participant B as Browser
  participant C as Caddy
  participant F as Frontend
  participant G as Gateway
  B->>C: GET /
  C->>F: reverse_proxy
  F-->>B: index.html + JS
  B->>C: POST /api/v1/auth/login
  C->>G: proxy
  G-->>B: access_token + Set-Cookie refresh
  B->>C: POST /api/v1/chat
  G-->>B: run_id
  B->>C: GET /api/v1/runs/{id}/events
  Note over G: SSE from Redis Stream
```

## 4.4 External systems

| System | Direction | Required at boot? |
|---|---|---|
| OpenRouter | outbound HTTPS | API key required by Pydantic Settings; **not called** if mock |
| GitHub API | outbound from `mcp-github` | Optional; 503 if token missing |
| Host filesystem for app data | **none** | Named Docker volumes only |
| Tempo / Jaeger | **does not exist** | Collector debug exporter only |

## 4.5 Why not five agent microservices

```text
Rejected:
  planner-svc ──HTTP──► rag-svc ──HTTP──► tool-svc ──HTTP──► critic-svc

Chosen:
  one StateGraph:
    START → load_memory → supervisor ⇄ rag|tools → generate → critic
         → write_memory | fail → END
```

Shared `AgentState` TypedDict is the contract. HTTP between nodes would duplicate that state on the wire and break `interrupt()` / checkpointer semantics.

---

# 5. Complete Request Lifecycle

This section traces real code paths. Repeat for every major feature.

## 5.1 Login

**Files:** `frontend/src/pages/Login.tsx` → `frontend/src/api/client.ts` → Caddy `/api*` → `gateway/app/api/v1/auth.py` `login` → `security.py` → `sessions` table.

1. **Browser.** User submits email/password. `api("/auth/login", { retry: false })` so a 401 does not try refresh.
2. **Caddy.** `handle /api*` → `gateway:8000` with `flush_interval -1` (irrelevant for this JSON POST).
3. **CORS.** `CORSMiddleware` allows `http://localhost:8080`, credentials, `Authorization` / `Content-Type` / `X-Request-Id`.
4. **RequestIdMiddleware.** Allocates UUID if no `x-request-id`; later logs JSON and records `HTTP_LATENCY`.
5. **Routing.** `POST /api/v1/auth/login` via `router.py` with `Depends(auth.rate_limit_auth)`.
6. **Rate limit.** Redis `INCR rl:auth:{ip}` with 60s TTL. Limit `auth_rate_limit_per_minute` default 20. If Redis is down, limiter **fails open** (`except Exception: return`).
7. **Validation.** `LoginRequest`: `EmailStr`, password 8–128 chars.
8. **Service logic.** Email lowercased. `SELECT User WHERE email`. `verify_password` (Argon2). Same error for missing user and bad password (`401 Invalid email or password`) — no user enumeration via distinct messages.
9. **Audit.** `AuditEvent(action="auth.login")`.
10. **Tokens.** `_issue_tokens`: new refresh, `Session` row with SHA-256 hash, commit, JWT access.
11. **Cookie.** `refresh_token` HttpOnly, SameSite=Lax, path `/api/v1/auth`, `secure=False` (HTTP localhost).
12. **Response.** `{ access_token, refresh_token, token_type: bearer }`. Frontend stores access in RAM only (`setSession`).
13. **No cache, no queue.** Login is synchronous.

## 5.2 Register

Same middleware/rate limit. Extra: create `Tenant`, `User`, default `AgentDefinition` (tools `fs.list`, `github.get_file`; all nodes on), `AuditEvent auth.register`. `IntegrityError` → `409 Email already registered`. Then same token issue as login.

## 5.3 Chat (the flagship path)

1. **Browser.** `POST /api/v1/chat` with `{ content, conversation_id? }`.
2. **Auth.** `get_current_user`: Bearer JWT, `typ==access`, load `User` with `selectinload(User.tenant)`.
3. **Handler** `chat.py`: parse optional conversation UUID (else new), insert `Message(role=user)` + `AgentRun(status=queued)`, `flush`, set `thread_id = run.id`, commit.
4. **Event.** `emit_event(run_id, "run.queued")` → Redis Stream `run:{id}:events`, maxlen ~500, TTL 3600s.
5. **Queue.** `pool.enqueue_job("run_agent_job", str(run.id))`.
6. **HTTP returns immediately:** `{ run_id, conversation_id }`. Gateway does **not** run the graph on the request.
7. **Browser opens SSE** `GET /api/v1/runs/{id}/events`.
8. **Worker** `run_agent_job`: load run, skip if already succeeded/awaiting_approval, set `running`, `invoke_graph` with timeout `graph_timeout_seconds` (120).
9. **Graph** (see §6): load_memory → supervisor loop → generate → critic → write_memory. Each node `emit_event`. Tokens via `token.delta`.
10. **SSE loop** `XREAD BLOCK 5000`. If stream quiet, probe DB status; terminal statuses end the stream. 180s deadline.
11. **Finish.** Worker writes assistant `Message`, `status=succeeded`, `run.completed`.

## 5.4 Document upload + ingest

1. Multipart `POST /api/v1/documents/upload`.
2. Read bytes; reject empty; MinIO key `{user_id}/{uuid}/{filename}`; `put_bytes`.
3. `Document(status=pending)` + audit `documents.upload`; commit.
4. Enqueue `ingest_document`.
5. Worker: `get_bytes` → PDF extract (`pypdf`) or UTF-8 decode → `chunk_text` (1800/200 overlap) → `embed_texts` → INSERT embeddings → `to_tsvector` → `status=ready`. Also writes a truncated extract into `/sandbox` for MCP list.
6. UI polls `GET /api/v1/documents` (also writes audit `documents.list` every list — see §23).

## 5.5 HITL mutating tool

1. Planner sets `need_tool` + `mutating` (e.g. `fs.write`).
2. `tool_executor` logs `phase=before`, sets run `awaiting_approval`, `interrupt({tool, args})`.
3. LangGraph raises interrupt; `invoke_graph` returns `interrupted=True`; worker `_finish_run` keeps awaiting_approval.
4. SSE: `tool.pending` or DB probe yields `run.awaiting_approval`. Chat UI shows Approve/Deny.
5. `POST /api/v1/runs/{id}/approvals` `{ approve: bool }`. Audit `tools.approve` or `tools.deny`. Enqueue `resume_agent_job`.
6. `resume_graph` `Command(resume={"approve": ...})`. If denied, never calls MCP; `tool.denied`. If approved, `call_mcp`.

## 5.6 Memory read

`GET /api/v1/memory` → `list_memories`: Redis `mem:cache:{user_id}` (TTL 60s) else Postgres `memories` ordered by `updated_at desc`, then SET cache. Metrics `REDIS_MEMORY` hit/miss.

## 5.7 Agent config update

`PUT /api/v1/agent` → audit `agent.update` → `save_agent_config` merges JSONB `nodes`/`tools`/`limits` with `flag_modified` so SQLAlchemy persists JSONB mutation.

---

# 6. Every Service Explained

Runtime services are **Compose services**, not agent HTTP services.

## 6.1 Caddy

- **Image:** `caddy:2-alpine`
- **Startup:** waits `gateway` healthy and `frontend` healthy.
- **Health:** `wget http://127.0.0.1:8080/health` (which proxies to gateway).
- **Shutdown:** `restart: unless-stopped`; no custom graceful logic.
- **Sequence:** see §13.

## 6.2 Frontend

**Dev (override):** target `dev`, Vite on port 80, bind-mount source, anonymous volume for `node_modules`, HMR `clientPort: 8080`.

**Prod:** multi-stage build → `nginx:1.27-alpine` with `dist/`.

**Startup (SPA):** `main.tsx` → `BrowserRouter` → `App`. Boot: if no in-memory token, `POST /auth/refresh` with cookies; on success `GET /me`. Guard wraps authenticated routes in `Layout`.

**Pages:** Chat, Agents, Documents, Memory, Runs, Login, Register.

## 6.3 Gateway (FastAPI)

### Startup (`lifespan` in `main.py`)

```text
configure_logging()
enforce_strong_secrets(...)          # no-op unless REQUIRE_STRONG_SECRETS
ensure_bucket()                      # MinIO; exceptions swallowed
yield  # serving
close_arq_pool()
close_checkpointer()
engine.dispose()
redis.aclose()
```

Settings load at **import time** (`settings = load_settings()`). Missing env → `SystemExit(1)` before Uvicorn serves. That is why `OPENROUTER_API_KEY` is required even when mocked.

**DI:** FastAPI `Depends(get_db)`, `Depends(get_current_user)`. No third-party container (no dependency-injector).

**Routers:** mounted at `/api/v1`. Plus `/health`, `/ready`, `/metrics` on the app.

**Workers:** none inside the gateway process. Jobs are ARQ.

### Ready vs health

- `/health` — process is up. No dependency checks.
- `/ready` — `SELECT 1` on Postgres and Redis `PING`. 503 if either fails. **Does not** check MinIO, OpenRouter, MCP, or worker.

## 6.4 Worker (ARQ)

**Same image as gateway.** Command: `arq app.workers.settings.WorkerSettings`.

```python
functions = [run_agent_job, resume_agent_job, ingest_document]
job_timeout = 180
max_tries = 3
retry_jobs = True
```

**Startup:** `setup_tracer("worker")`.  
**Shutdown:** `close_checkpointer()`. Does **not** close SQLAlchemy engine or Redis explicitly in worker shutdown (process exit).

**Volumes:** `sandbox_data:/sandbox` so ingest can drop extracts and MCP can list them.

**Depends on:** migrate completed, postgres/redis/minio healthy, mcp containers **started** (not necessarily healthy).

## 6.5 Migrate

One-shot: `alembic upgrade head && python -m app.migrate`.

`app.migrate` opens a psycopg pool and `AsyncPostgresSaver.setup()` — creates LangGraph checkpoint tables (`checkpoints`, etc.). Gateway/worker **wait** `service_completed_successfully`.

## 6.6 Postgres

Named volume `postgres_data`. Health: `pg_isready`. Resource limit in prod overlay: 1 CPU / 1G.

## 6.7 Redis

Named volume `redis_data` (AOF/RDB default of the image; no custom `redis.conf` **in this repo**). Health: `redis-cli ping`.

## 6.8 MinIO

Command: `server /data --console-address :9001`. Console port is **not** published via Caddy. Health: `/minio/health/live`.

## 6.9 mcp-filesystem

FastAPI. Sandbox `/sandbox`. Path traversal mitigated by using `Path(path).name` only (basename). Seeds `notes.txt` and `README.md`.

Endpoints: `GET /health`, `GET /list`, `GET /read`, `POST /write`.

## 6.10 mcp-github

`GET /file?path&owner&repo`. Requires `GITHUB_PERSONAL_ACCESS_TOKEN`. Uses GitHub contents API with `Accept: application/vnd.github.raw`.

## 6.11 otel-collector

Contrib 0.109.0. Receives OTLP gRPC 4317 and HTTP 4318. Pipeline: `otlp → batch → debug`. **No Tempo exporter.** Traces are for collector logs, not a UI.

## 6.12 Prometheus

Scrapes only `gateway:8000/metrics`. **Does not scrape the worker.** Worker-side counters (`RUNS`, `TOKENS`, `TOOL_ERRORS`, `CRITIC_REVISIONS`) increment in the **worker process** and are therefore **invisible to Prometheus** unless those processes share a metrics server (they do not). This is a real architecture bug to mention in interviews (see §24).

## 6.13 Grafana

Default Compose: anonymous Admin, login form disabled, password `admin`. Prod overlay: anonymous off, login required, password from env.

Dashboard `agentos-overview`: HTTP p95, token rate, tool errors, Redis memory hit ratio, run success/fail rates.

## 6.14 Test / e2e / k6 / backup

Profile services. `e2e-prep` SETs Redis mock flags. Backup uses `pg_dump` + `mc mirror`.

---

## LangGraph “services” (nodes, not containers)

These are **code packages**, as the roadmap states.

```mermaid
sequenceDiagram
  participant W as Worker
  participant LM as load_memory
  participant S as supervisor
  participant T as tools
  participant R as rag
  participant G as generate
  participant C as critic
  participant WM as write_memory
  W->>LM: START
  LM->>S: memories + turns
  alt need tool and not used
    S->>T: tool_executor
    T-->>S: tool_result
  else need rag and not used
    S->>R: hybrid_search
    R-->>S: rag_context
  else
    S->>G: stream_complete
    G->>C: answer
    alt reject and under revision cap
      C->>S: reset used_rag/used_tool/hops
    else accept or critic disabled
      C->>WM: persist
    else limit
      C->>W: fail
    end
  end
```

### Node catalog

| Node | File | Side effects |
|---|---|---|
| `load_memory` | `nodes.py` | Reads Postgres + Redis turns |
| `supervisor` | `nodes.py` + `planner.py` | LLM or mock plan JSON; `check_run` limits; SSE `node.plan` |
| `rag` | `nodes.py` + `rag.py` | Embed query, hybrid SQL, SSE `rag.retrieved` |
| `tools` | `nodes.py` + `mcp.py` | Allowlist, HITL interrupt, MCP HTTP, `tool_logs` |
| `generate` | `nodes.py` + `llm.py` | Streams tokens SSE `token.delta` |
| `critic` | `nodes.py` + `critic.py` | Accept/reject; may reset flags |
| `fail` | `nodes.py` | Marks run failed |
| `write_memory` | `nodes.py` + `memory.py` | Redis turns, summary, preferences, cache invalidate |

---

# 7. Every API Explained

Base URL through Caddy: `http://localhost:8080`. Gateway internally: `http://gateway:8000`.

FastAPI `redirect_slashes=False` — trailing slashes are **not** redirected.

## 7.1 Endpoint table

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/health` | GET | no | Liveness |
| `/ready` | GET | no | Postgres + Redis |
| `/metrics` | GET | no (internal) | Prometheus text |
| `/api/v1/auth/register` | POST | no + RL | Create tenant+user |
| `/api/v1/auth/login` | POST | no + RL | Issue tokens |
| `/api/v1/auth/refresh` | POST | no + RL | Rotate refresh |
| `/api/v1/auth/logout` | POST | cookie/body | Revoke refresh |
| `/api/v1/me` | GET | Bearer | Current user |
| `/api/v1/chat` | POST | Bearer | Enqueue agent run |
| `/api/v1/runs` | GET | Bearer | Cursor-paginated runs |
| `/api/v1/runs/{run_id}` | GET | Bearer | Run status |
| `/api/v1/runs/{run_id}/events` | GET | Bearer | SSE |
| `/api/v1/runs/{run_id}/approvals` | POST | Bearer | HITL |
| `/api/v1/memory` | GET | Bearer | Long-term memories |
| `/api/v1/documents/upload` | POST | Bearer | Upload + enqueue ingest |
| `/api/v1/documents` | GET | Bearer | List docs (audited) |
| `/api/v1/tools` | GET | Bearer | Allowlist |
| `/api/v1/tools` | PUT | Bearer | Replace allowlist |
| `/api/v1/agent` | GET | Bearer | Nodes/tools/limits |
| `/api/v1/agent` | PUT | Bearer | Update config |

**Not exposed:** MCP ports, Postgres, Redis, MinIO API, Grafana except via `/grafana`, worker HTTP (there is none).

## 7.2 Per-endpoint detail

### `GET /health`

- **Request:** none.
- **Logic:** `{"status":"ok"}`.
- **Errors:** none.

```bash
curl -s http://localhost:8080/health
```

### `GET /ready`

- Checks Postgres `SELECT 1` and Redis `ping`.
- 200 `{status:ok,checks:{postgres,redis}}` or 503 `degraded`.

```bash
curl -s http://localhost:8080/ready
```

### `GET /metrics`

- `prometheus_client.generate_latest()`.
- **Not** on Caddy. From host you cannot hit it unless you exec into the network: `docker compose exec gateway python -c "..."` or scrape from Prometheus container.

### `POST /api/v1/auth/register`

**Request:**

```json
{ "email": "a@example.com", "password": "correct-horse", "tenant_name": "Acme" }
```

`tenant_name` optional; default `"{email}'s workspace"`.

**Validation:** Pydantic email, password 8–128.

**DB:** INSERT tenant, user, agent_definitions, audit_events, sessions.

**Response 200:** `TokenResponse`. **409** duplicate email.

```bash
curl -s http://localhost:8080/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"a@example.com","password":"correct-horse","tenant_name":"Acme"}'
```

### `POST /api/v1/auth/login`

**401** unified invalid credentials.

### `POST /api/v1/auth/refresh`

Reads refresh from **cookie first**, else JSON `{refresh_token}`. Revokes old session, issues new. If from cookie, **response omits** `refresh_token` (cookie is the channel). Reusing an old refresh → 401 (rotation).

### `POST /api/v1/auth/logout`

Revokes session if token present; always clears cookie; `{ok:true}`.

### `GET /api/v1/me`

Requires Bearer. Returns id, email, tenant_id, tenant_name.

### `POST /api/v1/chat`

```json
{ "content": "Hello there", "conversation_id": null }
```

`content` 1–8000 chars. Invalid conversation UUID → 422.

**DB:** messages + agent_runs. **Queue:** `run_agent_job`. **Response:** `{run_id, conversation_id}`.

```bash
TOKEN=...
curl -s http://localhost:8080/api/v1/chat \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"content":"Hello there"}'
```

### `GET /api/v1/runs`

Query: `limit` 1–100 default 50, `before` cursor `"{iso}|{uuid}"` on `(created_at, id)` descending. User-scoped. Keyset pagination, not OFFSET.

### `GET /api/v1/runs/{run_id}`

404 if missing or other user’s run (same 404 — no leak).

### `GET /api/v1/runs/{run_id}/events`

`text/event-stream`. Headers: `Cache-Control: no-cache`, `Connection: keep-alive`, `X-Accel-Buffering: no` (nginx buffering off if anyone put nginx in front). 180s max.

```bash
curl -N http://localhost:8080/api/v1/runs/$RUN_ID/events \
  -H "Authorization: Bearer $TOKEN"
```

### `POST /api/v1/runs/{run_id}/approvals`

```json
{ "approve": true }
```

409 if status ≠ `awaiting_approval`. Enqueues `resume_agent_job`.

### `GET /api/v1/memory`

Array of `{id, kind, content}`. Kinds used: `summary`, `preference`.

### `POST /api/v1/documents/upload`

`multipart/form-data` field `file`. Empty → 400. Returns `{id, filename, status, error}` typically `pending`.

### `GET /api/v1/documents`

List newest first. **Writes an audit row on every GET** then commits.

### `GET/PUT /api/v1/tools`

GET: `{tools: [...]}`. PUT: `{tools: ["fs.list"]}` persisted on agent JSONB.

### `GET/PUT /api/v1/agent`

Shape:

```json
{
  "nodes": { "memory": true, "rag": true, "tools": true, "critic": true },
  "tools": ["fs.list", "github.get_file"],
  "limits": {
    "max_revisions": 3,
    "max_tokens_per_run": 16000,
    "max_wall_seconds": 120,
    "max_tokens_per_day": 200000,
    "max_supervisor_hops": 6
  }
}
```

---

# 8. Authentication Deep Dive

## 8.1 Model

Two-token scheme:

| Token | Form | Storage | TTL |
|---|---|---|---|
| Access | JWT HS256 | Memory in SPA; `Authorization` header | 900s |
| Refresh | Opaque 32-byte urlsafe | HttpOnly cookie **and/or** JSON body; **hash** in `sessions` | 7 days |

Access payload (`security.py`):

```text
sub = user_id
tid = tenant_id
typ = "access"
iat, exp
```

There is **no refresh JWT**. Refresh is a random secret; stolen JWT cannot mint new access without the cookie/body secret.

## 8.2 Password hashing

`pwdlib.PasswordHash.recommended()` → Argon2. Verify via `hasher.verify`.

## 8.3 Middleware vs dependency

Auth is **not** global middleware. Protected routes declare `user: User = Depends(get_current_user)`. Login/register/refresh use rate-limit dependency only.

`HTTPBearer(auto_error=False)` so missing header becomes a clean 401 `"Not authenticated"` instead of FastAPI’s default 403.

## 8.4 Authorization / roles

**There are no roles.** No admin, no RBAC. Isolation is:

- `user_id` on runs, documents, memories, messages
- tenant_id on tenant-owned rows
- JWT `tid` is **issued** but **not re-checked** against the loaded user’s tenant on every request (the user row is loaded by `sub` only). If a user were moved between tenants without new tokens, `tid` could be stale. Mention as a staff-level nit.

## 8.5 Session / refresh rotation

```mermaid
sequenceDiagram
  participant C as Client
  participant G as Gateway
  participant DB as Postgres sessions
  C->>G: POST /auth/login
  G->>DB: INSERT session hash_A
  G-->>C: access + refresh_A + Set-Cookie
  C->>G: POST /auth/refresh (cookie A)
  G->>DB: SELECT hash_A; set revoked_at; INSERT hash_B
  G-->>C: new access; cookie B; body refresh omitted
  C->>G: POST /auth/refresh body refresh_A
  G-->>C: 401 (A revoked)
```

## 8.6 Frontend session

`session.ts`: module-level `accessToken` — **lost on full page reload**. Recovery: boot `refreshAccess()` with `credentials: "include"`. Concurrent 401s share one in-flight refresh (`refreshInFlight`).

Logout: `POST /auth/logout` then `clearSession()`.

## 8.7 Cookie flags

| Flag | Value | Implication |
|---|---|---|
| HttpOnly | true | XSS cannot read refresh |
| SameSite | Lax | CSRF on POST from other sites mostly blocked; still discuss §23 |
| Path | `/api/v1/auth` | Cookie **not** sent to `/api/v1/chat` |
| Secure | **false** | Fine for HTTP localhost; **wrong for real HTTPS prod** |

---

# 9. Database Deep Dive

Schema is created **only** by Alembic + checkpointer setup. Gateway does not `Base.metadata.create_all`.

## 9.1 ER diagram

```mermaid
erDiagram
  tenants ||--o{ users : has
  tenants ||--o{ agent_definitions : has
  tenants ||--o{ audit_events : has
  tenants ||--o{ memories : has
  tenants ||--o{ documents : has
  users ||--o{ sessions : has
  users ||--o{ messages : writes
  users ||--o{ agent_definitions : owns
  users ||--o{ agent_runs : runs
  users ||--o{ audit_events : causes
  users ||--o{ memories : has
  users ||--o{ documents : uploads
  users ||--o{ tool_logs : emits
  agent_definitions ||--o{ agent_runs : optional
  documents ||--o{ embeddings : chunks
  agent_runs ||--o{ tool_logs : logs
```

LangGraph also creates checkpoint tables (not in Alembic 001–005): typically `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations` via `AsyncPostgresSaver.setup()`. Tests query `checkpoints.thread_id`.

## 9.2 Tables and columns

### `tenants` (v0.2)

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | default uuid4 |
| name | VARCHAR(255) | workspace name |
| created_at | timestamptz | server now |

**Why:** Multi-tenant placeholder. One tenant per registration today. Future: invite users into a tenant without new DB design.

### `users`

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | JWT `sub` |
| tenant_id | UUID FK tenants | JWT `tid` |
| email | VARCHAR(320) unique indexed | stored lowercased |
| password_hash | VARCHAR(255) | Argon2 |
| created_at | timestamptz | |

### `sessions`

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK indexed | |
| refresh_token_hash | VARCHAR(64) unique | SHA-256 hex |
| expires_at | timestamptz | |
| revoked_at | timestamptz null | rotation / logout |
| created_at | timestamptz | |

**Why:** Server-side revoke. JWT access cannot be revoked until expiry except by secret rotation.

### `messages`

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK indexed | |
| conversation_id | UUID null indexed | added 002 |
| role | VARCHAR(32) | `user` / `assistant` |
| content | TEXT | |
| created_at | timestamptz | |

**Why:** Durable transcript independent of Redis turns (Redis is a windowed scratchpad).

### `agent_definitions`

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID FK | |
| user_id | UUID FK | |
| name | VARCHAR(255) | `"default"` |
| config | JSONB | nodes, tools, limits |
| created_at | timestamptz | |

**Why:** Per-user agent policy. First-created definition wins (`order_by created_at.asc()`). UI is “one agent per account.”

### `agent_runs`

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | also used as LangGraph `thread_id` |
| agent_definition_id | UUID FK null | unused in chat path today |
| user_id | UUID FK indexed | |
| conversation_id | UUID null indexed | 002 |
| thread_id | UUID null | set equal to run id |
| input | TEXT | user message |
| error | TEXT | limit reason or exception |
| status | VARCHAR(32) | queued/running/succeeded/failed/cancelled/awaiting_approval |
| created_at / updated_at | timestamptz | |

**Why:** Job record for async runs. SSE is ephemeral; this is the source of truth for history.

### `audit_events`

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID FK | |
| user_id | UUID FK null | |
| action | VARCHAR(64) | e.g. `auth.login` |
| data | JSONB | |
| created_at | timestamptz | |

Actions in code: `auth.register`, `auth.login`, `documents.upload`, `documents.list`, `tools.approve`, `tools.deny`, `agent.update`. **Not** chat send, **not** memory read, **not** logout.

### `memories` (003)

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| user_id | UUID FK indexed | |
| tenant_id | UUID FK | |
| kind | VARCHAR(32) | `summary` / `preference` |
| content | TEXT | |
| created_at / updated_at | timestamptz | |

Index `ix_memories_user_kind` on `(user_id, kind)`.

**Why:** Long-term facts that survive Redis flush. Summary is upserted (one row per user). Preferences are unique on `(user_id, kind, content)` in application logic.

### `documents` (004)

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| user_id / tenant_id | UUID FKs | |
| filename | VARCHAR(512) | |
| content_type | VARCHAR(128) | |
| minio_key | VARCHAR(1024) | `{user}/{uuid}/{filename}` |
| status | VARCHAR(32) | pending / ready / failed |
| error | TEXT | |
| created_at / updated_at | timestamptz | |

### `embeddings` (004)

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| document_id | UUID FK indexed | |
| chunk_index | INT | |
| content | TEXT | chunk |
| tsv | TSVECTOR | GIN `ix_embeddings_tsv` |
| embedding | vector(1536) | HNSW `vector_cosine_ops` |

**Why:** Hybrid retrieval. `tsv` filled in ingest with `to_tsvector('english', content)` after insert.

### `tool_logs` (005)

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| run_id | UUID FK indexed | |
| user_id | UUID FK | |
| tool_name | VARCHAR(128) | |
| args | JSONB | |
| phase | VARCHAR(16) | `before` / `after` |
| outcome | VARCHAR(16) | pending/ok/denied/error |
| result | TEXT | truncated in after-ok to 4000 |
| created_at | timestamptz | |

## 9.3 Migrations

| Rev | File | What |
|---|---|---|
| 001_initial | `001_initial.py` | `CREATE EXTENSION vector`; core tables |
| 002_runtime | `002_runtime.py` | conversation/thread/input/error |
| 003_memories | `003_memories.py` | memories |
| 004_rag | `004_rag.py` | documents, embeddings, GIN + HNSW |
| 005_tools | `005_tools.py` | tool_logs |

`alembic/env.py` uses async engine + `NullPool`, metadata from `Base`.

`script.py.mako` is the Alembic template for new revisions.

## 9.4 ORM mapping

All models in **one file** `gateway/app/models/__init__.py`. `DeclarativeBase`. Relationships: Tenant↔User, User↔Session. Other FKs are columns without `relationship()` (runs, documents, etc.) — acceptable; keep it in mind for interview “why sparse relationships?”

## 9.5 Indexes (summary)

- Unique email, unique refresh hash
- `ix_sessions_user_id`, `ix_messages_user_id`, `ix_messages_conversation_id`
- `ix_agent_runs_user_id`, `ix_agent_runs_conversation_id`
- `ix_memories_user_id`, `ix_memories_user_kind`
- `ix_documents_user_id`, `ix_embeddings_document_id`
- GIN tsv, HNSW embedding
- `ix_tool_logs_run_id`

**Missing:** index on `agent_runs.status` (worker/SSE probe by id so OK), `audit_events(user_id, action)`, `sessions(expires_at)` for cleanup jobs (**no TTL sweeper exists**).

---

# 10. Redis Deep Dive

Redis **does** exist. There is **no** committed `redis.conf`; image defaults apply.

## 10.1 Key map

| Key / pattern | Type | TTL | Producer | Consumer |
|---|---|---|---|---|
| `rl:auth:{ip}` | string counter | 60s | auth rate limiter | same |
| `run:{run_id}:events` | stream | 3600s | `emit_event` | SSE `XREAD` |
| ARQ keys (arq library) | various | lib-managed | gateway enqueue | worker |
| `mem:turns:{user}:{conv}` | list | `memory_turns_ttl_seconds` (86400) | `append_turn` | `load_turns` |
| `mem:cache:{user_id}` | string JSON | 60s | `list_memories` | same |
| `agentos:budget:{user}:{YYYYMMDD}` | string int | 48h | `add_tokens` | `check_run` |
| `agentos:mock_llm` | flag | none unless set | tests/e2e-prep | `use_mock_llm` |
| `agentos:mock_mcp` | flag | | tests | `use_mock_mcp` |
| `agentos:mock_mcp_error` | flag | | tests | `call_mcp` |
| `agentos:mock_critic` | flag | | tests | critic mock |
| `mock:prompts` | list | trimmed to 50 | mock LLM | tests |

## 10.2 Caching strategy (memories)

- **Cache-aside.** Read Redis; on miss query Postgres; SETEX 60s.
- **Invalidation:** `invalidate_memory_cache` after `write_memory` (delete key). Not versioned; 60s stale window if invalidation fails.
- **Hit metric:** `agentos_redis_memory_cache_total{result=hit|miss}`.

## 10.3 Short-term turns

RPUSH JSON `{role, content}`, LTRIM to last `memory_max_turns` (20), EXPIRE 24h. Load trims by approximate token budget (`chars/4`).

**Invariant:** Redis FLUSH does not delete Postgres `memories` (tested).

## 10.4 SSE streams

`XADD` with `maxlen=500 approximate`. Client `XREAD` from `0-0` (replays whole stream — late subscribers still see history until TTL).

## 10.5 Rate limiting

Fixed window 60s per IP, not sliding, not user-id. Fail-open if Redis errors.

## 10.6 Token budget

`INCRBY` per LLM call. First increment sets 48h expire. Daily key UTC `YYYYMMDD`. Limit `max_tokens_per_day` default 200000.

## 10.7 Performance benefit

Avoids stuffing full history into every prompt (turns window + summary). Memory list endpoint avoids a DB hit for 60s. Auth limiter is O(1). SSE fan-out without holding DB connections for tokens.

**Worker metrics on Redis:** none scraped; ARQ internals not on Grafana.

---

# 11. Message Queue Deep Dive

**RabbitMQ: does not exist.**  
**Kafka: does not exist.**  
**Queue: ARQ on Redis.**

## 11.1 Jobs

| Function | Enqueued from | Purpose |
|---|---|---|
| `run_agent_job` | `chat.py` | Execute graph |
| `resume_agent_job` | `tools.approve_run` | Resume after HITL |
| `ingest_document` | `documents.upload` | Parse/embed |

## 11.2 Worker settings (`workers/settings.py`)

- `job_timeout = 180` (seconds) — slightly above graph timeout 120
- `max_tries = 3`, `retry_jobs = True`
- Failed jobs retry; `run_agent_job` **re-raises** after marking failed — can retry a run that is already `failed` unless status guards stop it. `run_agent_job` returns early only for `succeeded` and `awaiting_approval`, **not** `failed`. A retry could re-run a failed job. Interview gold.

## 11.3 Acknowledgements

ARQ marks jobs complete when the coroutine returns without error. Exception → retry. There is no explicit NACK API in app code.

## 11.4 Dead letter

**No DLQ configured** in `WorkerSettings`. After max_tries, ARQ stores failed job info in Redis (library default); no operator UI.

## 11.5 Message flow

```mermaid
flowchart LR
  CHAT[POST /chat] -->|enqueue run_agent_job| REDIS[(Redis ARQ)]
  REDIS --> W[Worker]
  W -->|XADD events| STREAM[Redis Stream]
  STREAM --> SSE[GET .../events]
  UP[POST /documents/upload] -->|enqueue ingest_document| REDIS
  AP[POST .../approvals] -->|enqueue resume_agent_job| REDIS
```

No exchanges, no routing keys — those are AMQP concepts. ARQ uses Redis lists/sorted sets internally.

---

# 12. Docker Deep Dive

## 12.1 `gateway/Dockerfile`

Multi-stage:

1. **builder** `python:3.12-slim`: venv, `pip install -r requirements.txt` (layer cache on requirements).
2. **runtime** `python:3.12-slim`: copy `/venv`, `COPY . .` (app + alembic + tests).

ENV: `PYTHONDONTWRITEBYTECODE=1`, `PYTHONUNBUFFERED=1`.

Default CMD: `uvicorn app.main:app --host 0.0.0.0 --port 8000`.

Worker/migrate **override command** in Compose.

`.dockerignore` drops pycache, venv, pytest cache.

**No non-root user.** Process runs as root in the container (prod improvement).

## 12.2 `frontend/Dockerfile`

Three targets:

| Target | Base | Result |
|---|---|---|
| `dev` | node:22-alpine | `npm install`, Vite |
| `build` | node:22-alpine | `npm run build` (`tsc --noEmit && vite build`) |
| `prod` | nginx:1.27-alpine | copy `nginx.conf` + `dist/` |

Default compose `frontend.build.target: prod`. Override switches to `dev`.

`.dockerignore` excludes `node_modules`, `dist`, `e2e`.

## 12.3 MCP Dockerfiles

Single-stage `python:3.12-slim`, pip install fastapi uvicorn (+ httpx for GitHub), copy `main.py`. No multi-stage, no pinned pip hashes.

## 12.4 `backup/Dockerfile`

`postgres:16-bookworm` so `pg_dump` matches PG16, installs `mc` (MinIO client), `ENTRYPOINT /backup.sh`.

## 12.5 Compose images without Dockerfiles

caddy, postgres, redis, minio, otel-collector, prometheus, grafana, e2e-prep (redis), e2e (playwright), k6.

## 12.6 docker-compose.yml structure

YAML anchor `x-gateway-environment` shared by gateway, worker, migrate, test.

**Named volumes:** `postgres_data`, `redis_data`, `minio_data`, `sandbox_data`, `prometheus_data`, `grafana_data`.

**No host bind mounts for app data** in the base file. Code bind-mounts only in override.

## 12.7 Override vs prod vs test

| File | When | Effect |
|---|---|---|
| `docker-compose.override.yml` | automatic on `docker compose up` | gateway `--reload`, Vite, bind-mounts |
| `docker-compose.prod.yml` | explicit `-f` pair **without** override | secrets guard, CPU/mem limits, Caddyfile.prod, Grafana login |
| `docker-compose.test.yml` | optional | forces MOCK_LLM/MCP on gateway/worker |

Prod README: `docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build` — **does not include override**, so no bind-mounts.

## 12.8 Startup order

```mermaid
flowchart TB
  PG[postgres healthy]
  RD[redis healthy]
  MN[minio healthy]
  MIG[migrate completes]
  MCPF[mcp-filesystem started]
  MCPG[mcp-github started]
  GW[gateway healthy]
  W[worker started]
  FE[frontend healthy]
  C[caddy healthy]
  PROM[prometheus]
  GRAF[grafana]
  OTEL[otel-collector]

  PG --> MIG
  PG --> GW
  RD --> GW
  MN --> GW
  MIG --> GW
  PG --> W
  RD --> W
  MN --> W
  MIG --> W
  MCPF --> W
  MCPG --> W
  GW --> C
  FE --> C
  GW --> PROM
  PROM --> GRAF
```

Caddy does not wait for Grafana. Grafana can 502 at `/grafana` until healthy.

`otel-collector` has **no** `depends_on`; it starts independently.

---

# 13. Nginx Deep Dive — and Caddy, the actual edge

## 13.1 Nginx (`frontend/nginx.conf`) — every directive

```nginx
server {
    listen 80;
    server_name _;
    root /usr/share/nginx/html;
    include /etc/nginx/mime.types;

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

| Directive | Meaning |
|---|---|
| `listen 80` | HTTP only, container-internal |
| `server_name _` | Catch-all |
| `root` | Vite build output |
| `include mime.types` | JS/CSS Content-Type |
| `try_files` | SPA client-side routes (`/agents`, `/login`) |

**Absent:** `upstream`, `proxy_pass`, SSL, gzip, `proxy_cache`, load balancing, security headers (those are on **Caddy** for the browser-facing response).

## 13.2 Caddyfile (default) — every block

```caddy
:8080 {
  handle /health { reverse_proxy gateway:8000 }
  handle /ready  { reverse_proxy gateway:8000 }
  handle /grafana* { reverse_proxy grafana:3000 }
  handle /api* {
    reverse_proxy gateway:8000 { flush_interval -1 }
  }
  handle {
    header { X-Content-Type-Options nosniff; X-Frame-Options DENY; ... CSP ... }
    reverse_proxy frontend:80
  }
}
```

| Piece | Meaning |
|---|---|
| `:8080` | HTTP site, no TLS in Compose |
| `handle /health` | exact-prefix style handle; liveness through proxy |
| `flush_interval -1` | flush immediately — **required for SSE** |
| catch-all `handle` | SPA + security headers |
| CSP default | `script-src 'self' 'unsafe-inline'` because Vite HMR/inline |
| prod Caddyfile | `script-src 'self'` only |

**No** `upstream` blocks (Caddy uses service DNS directly). **No** load balancing (one replica each). **No** gzip directive in repo Caddyfiles (Caddy may still encode by default depending on version/defaults — not explicitly configured).

## 13.3 Request flow

```mermaid
flowchart TD
  R[Request :8080]
  R --> H{path?}
  H -->|/health or /ready| G[gateway:8000]
  H -->|/grafana*| GR[grafana:3000]
  H -->|/api*| G2[gateway:8000 flush]
  H -->|else| F[frontend:80]
```

Grafana `GF_SERVER_SERVE_FROM_SUB_PATH=true` and `ROOT_URL=http://localhost:8080/grafana` match the `/grafana*` handle.

---

# 14. Configuration Files

## 14.1 `.env.example` — every variable

Never commit `.env`. Values below are **examples**, not secrets to reuse.

| Variable | Purpose | Security | Runtime |
|---|---|---|---|
| `OPENROUTER_API_KEY` | LLM + embeddings | Secret; placeholder `replace-me` trips mock LLM | Required by Settings even if mock |
| `OPENROUTER_MODEL` | Chat model id | Low | Default `openai/gpt-4o-mini` |
| `MOCK_LLM` | Skip OpenRouter | Dev/test | Also implied by placeholder key or Redis flag |
| `MOCK_MCP` | Skip live MCP HTTP | Tests | Also implied if mock LLM |
| `OPENROUTER_EMBEDDING_MODEL` | Embedding model | Low | Default `text-embedding-3-small` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Trace export | Internal URL | Default collector |
| `GITHUB_PERSONAL_ACCESS_TOKEN` | GitHub MCP | Secret; optional | Empty → GitHub MCP 503 |
| `GITHUB_DEFAULT_REPO` | `owner/repo` default | Low | Used if tool args omit owner/repo |
| `POSTGRES_USER` | DB user | Credential | Compose + URL |
| `POSTGRES_PASSWORD` | DB password | Secret; example denied in prod overlay | Embedded in `DATABASE_URL` |
| `POSTGRES_DB` | DB name | Low | `agentos` |
| `MINIO_ROOT_USER` | MinIO access key | Credential | |
| `MINIO_ROOT_PASSWORD` | MinIO secret | Secret | |
| `MINIO_BUCKET` | Bucket name | Low | default `documents` |
| `JWT_SECRET` | HS256 key | **Critical**; example denied in prod | All access tokens |
| `GRAFANA_ADMIN_USER` | Grafana login | Low | Prod overlay |
| `GRAFANA_ADMIN_PASSWORD` | Grafana login | Secret; empty is weak in prod guard | Prod overlay required |

Compose **synthesizes** `DATABASE_URL` and `REDIS_URL`; they are not in `.env.example` but are required Settings fields.

## 14.2 Settings object (`config.py`) — extra knobs not in `.env.example`

These have defaults; override via environment if needed:

| Field | Default | Meaning |
|---|---|---|
| `jwt_algorithm` | HS256 | |
| `access_token_ttl_seconds` | 900 | 15 min |
| `refresh_token_ttl_seconds` | 604800 | 7 days |
| `auth_rate_limit_per_minute` | 20 | |
| `graph_timeout_seconds` | 120 | worker wait_for |
| `graph_recursion_limit` | 40 | LangGraph |
| `max_critic_revisions` | 3 | |
| `max_tokens_per_run` | 16000 | |
| `max_tokens_per_day` | 200000 | |
| `max_supervisor_hops` | 6 | then force generate |
| `memory_token_budget` | 4000 | ~16k chars |
| `memory_turns_ttl_seconds` | 86400 | |
| `memory_max_turns` | 20 | |
| `embedding_dimensions` | 1536 | |
| `rag_top_k` | 4 | |
| `sandbox_path` | `/sandbox` | |
| `mcp_filesystem_url` | `http://mcp-filesystem:8000` | |
| `mcp_github_url` | `http://mcp-github:8000` | |
| `require_strong_secrets` | false | prod overlay sets true |
| `openrouter_base_url` | OpenRouter v1 | |

`checkpoint_dsn` property strips `+asyncpg` for psycopg.

## 14.3 Other configs

| File | Role |
|---|---|
| `gateway/alembic.ini` | script location, logging |
| `gateway/pytest.ini` | `asyncio_mode = auto`, `testpaths = tests` |
| `frontend/vite.config.ts` | host 0.0.0.0:80, HMR clientPort 8080, `allowedHosts: true` |
| `frontend/tsconfig.json` | strict, noEmit, react-jsx |
| `frontend/playwright.config.ts` | `BASE_URL`, 120s timeout, chromium |
| `monitoring/prometheus.yml` | 5s scrape gateway |
| `monitoring/otel-collector.yml` | OTLP in, debug out |
| Grafana provisioning YAMLs | datasource + file dashboards |

## 14.4 Secrets guard (`secrets_guard.py`)

When `REQUIRE_STRONG_SECRETS=true`, refuse example values including empty Grafana password. Parses Postgres password out of `DATABASE_URL` via `urlparse`.

---

# 15. Codebase Design Patterns

| Pattern | Where | Why | Interview line |
|---|---|---|---|
| **Modular monolith** | `gateway/app` | One deployable, many modules | “Services are processes, nodes are functions.” |
| **Dependency injection** | FastAPI `Depends` | Testable auth/db | “The container is FastAPI, not Spring.” |
| **Repository-lite** | `memory.py`, `limits.py`, `mcp.py` | Persistence helpers without a class per table | “We didn’t add a Repository ABC; SQLAlchemy session *is* the unit of work.” |
| **Unit of Work** | `AsyncSession` commit/rollback | IntegrityError on register | |
| **Factory** | `build_graph()`, `ChatOpenAI(...)`, `minio_client()` | Lazy construction | |
| **Singleton / lazy global** | `settings`, `engine`, `redis`, `_compiled` graph, `_pool` ARQ, `_client` MinIO, `_saver` checkpointer | One per process | “Process singleton, not distributed lock.” |
| **Strategy** | `use_mock_llm` / `use_mock_mcp` vs live HTTP | Tests without network | “Strategy selected at call time via flags.” |
| **Adapter** | `llm.py` wraps OpenRouter; `mcp.py` wraps sidecars; `minio_client.py` wraps S3 | Swap mock/live | |
| **Facade** | `api/client.ts` `api()` + `readSse()` | UI never sees fetch details | |
| **Observer / event stream** | `emit_event` + SSE | Decouple worker from HTTP | “Redis Stream is the subject; SSE subscribers observe.” |
| **State machine** | LangGraph | Agent control flow | |
| **Command** | `Command(resume=...)` | HITL resume | LangGraph API |
| **Builder** | `StateGraph` then `compile` | Graph assembly | |
| **Decorator** | `@traced_node` | Span around nodes | |
| **DTO / Schema** | Pydantic `schemas.py` | API boundary vs ORM | |
| **Checkpointer = memento** | Postgres saver | Restore graph | |
| **Fail-open vs fail-closed** | rate limit fail-open; secrets fail-closed in prod | Conscious | |
| **Cache-aside** | memory list | | |
| **Outbox-lite** | enqueue after commit | Chat commits then enqueue (small race: committed run never queued if process dies between — mention) | |

**Not used as classes:** Abstract Factory, Visitor, classic GoF Observer with interfaces.

---

# 16. SOLID Principles

## Single Responsibility (SRP)

- **Good:** `security.py` only crypto/tokens; `events.py` only streams; MCP servers only tools.
- **Mixed:** `nodes.py` is a **god module** (routing, RAG, tools, generate, critic, fail, write_memory). Interview: “I’d split nodes per file; the graph builder would import them. Today it’s readable for a v1.”
- **Mixed:** `jobs.py` contains agent run + PDF ingest.

## Open/Closed (OCP)

- Adding a tool: extend `call_mcp` if/elif and `MUTATING_TOOLS` — **not closed**. New tools require code change.
- Node enable flags are a weak OCP: disable critic without changing graph topology (node still invoked, short-circuits).

## Liskov Substitution (LSP)

- Mock LLM/MCP preserve call signatures (`complete`, `call_mcp`) so graph nodes do not branch except at the adapter. **Holds.**
- Cached `Memory` objects in `list_memories` are detached instances missing `created_at` — fine for read API, would break if someone flushed them.

## Interface Segregation (ISP)

- No fat service interfaces. FastAPI handlers are small. `AgentState` TypedDict is a wide “god state” — every node sees all keys. Staff nit: split state channels.

## Dependency Inversion (DIP)

- **Partial.** Nodes import `SessionLocal`, `settings`, `redis` concretes. Tests run against real Compose, not injected fakes (except Redis flags).
- `FakeMCP` class exists but production path is functions, not interface injection.

**Verdict for interviews:** “Pragmatic SOLID for a 1.0 Compose app. DIP is the weakest; we invert at HTTP boundaries (Pydantic, MCP HTTP) more than at Python imports.”

---

# 17. Folder-by-Folder Deep Dive

Nested folders included.

### `caddy/`

Ingress config only. Public interface: port 8080. Lifecycle: container restart policy unless-stopped.

### `gateway/app/`

Application package. Public: Uvicorn `app.main:app`. Internal: everything below.

### `gateway/app/api/`

HTTP adapters. `deps.py` is the auth port. `v1/` is the only API version.

### `gateway/app/api/v1/`

One module per resource. `router.py` is the table of contents (explicit `add_api_route` instead of `include_router` per module — makes the surface list auditable).

### `gateway/app/core/`

Infrastructure: config, db, redis, queue, security, secrets, llm, embeddings, rag, memory, mcp, limits, usage, events, logging, metrics, telemetry, checkpointer, minio.

**Lifecycle:** modules import `settings` at import; connections created at import (`engine`, `redis`). Graph checkpointer lazy on first run.

### `gateway/app/graph/`

`state.py` contract; `builder.py` topology; `nodes.py` behavior; `planner.py` / `critic.py` LLM JSON agents; `__init__.py` re-exports invoke/resume.

### `gateway/app/models/`

Single ORM module. Public: `Base` + entity classes for Alembic and handlers.

### `gateway/app/workers/`

`settings.py` ARQ entry; `jobs.py` job implementations. Public interface: function names **are** the job names.

### `gateway/alembic/`

Migration runtime. `versions/` is ordered history. `env.py` wires Settings URL.

### `gateway/tests/`

`test_platform.py` is an **integration suite** against live GATEWAY_URL, not unit tests with mocks of SQLAlchemy. `fixtures/pdfutil.py` builds a PDF with embedded text for RAG.

### `frontend/src/api/`

HTTP + SSE client. Public: `api`, `readSse`, `refreshAccess`, `AuthError`.

### `frontend/src/auth/`

In-memory session. Not persisted.

### `frontend/src/components/`

`Layout.tsx` only — nav + logout.

### `frontend/src/pages/`

Route-level UI. Each page owns its fetch/error/empty states.

### `frontend/src/styles/`

Global tokens + CSS modules for layout/pages. Mobile: 700px nav collapse; 390px chat padding.

### `frontend/e2e/`

Golden path Playwright.

### `mcp_servers/filesystem/` and `github/`

Independent FastAPI apps. Public HTTP as documented in §7 (not under `/api/v1`).

### `monitoring/grafana/provisioning/`

File provisioning. Dashboards mounted read-only.

### `backup/` and `loadtest/`

Operational, not imported by gateway.

---

# 18. Important Classes Explained

Python uses functions more than classes. Important types:

```mermaid
classDiagram
  class Settings {
    +database_url
    +jwt_secret
    +checkpoint_dsn
  }
  class Base
  class Tenant
  class User
  class Session
  class Message
  class AgentDefinition
  class AgentRun
  class AuditEvent
  class Memory
  class Document
  class Embedding
  class ToolLog
  Base <|-- Tenant
  Base <|-- User
  Tenant "1" --> "*" User
  User "1" --> "*" Session
  class RequestIdMiddleware {
    +dispatch()
  }
  class JsonFormatter {
    +format()
  }
  class WorkerSettings {
    +functions
    +on_startup
    +on_shutdown
  }
  class FakeMCP {
    +call()
  }
  class AuthError
```

### `Settings` (`core/config.py`)

- **Ctor:** Pydantic BaseSettings from environment (`env_file=None` — Docker injects env, does not read `.env` inside the container unless Compose passes it).
- **Failure:** `load_settings()` SystemExit 1.

### ORM entities

Constructors are SQLAlchemy mapped classes; fields in §9. `User.tenant` used by `/me`.

### `RequestIdMiddleware`

Starlette `BaseHTTPMiddleware`. Sets `request.state.request_id`, measures latency, UUID-normalizes path ids for metrics cardinality (`/runs/{uuid}` → `/runs/:id`).

### `WorkerSettings`

ARQ convention: class attributes, not instantiated by app code. ARQ imports it.

### `FakeMCP`

Test double; `call_mcp` uses `fake_mcp()` function when mocked rather than always going through the class.

### Frontend `AuthError`

Thrown on 401 after failed refresh; `App` listens to `unhandledrejection`.

### `AgentState` (TypedDict, not a class)

The graph’s blackboard. Keys listed in `state.py`. Interview: “It’s a TypedDict so LangGraph can merge node updates as dicts.”

---

# 19. Important Functions Explained

### `get_current_user` (`api/deps.py`)

- **In:** Bearer creds, DB session.
- **Out:** `User` with tenant loaded.
- **Side effects:** none besides SELECT.
- **Complexity:** O(1) PK lookup.
- **Errors:** 401 on missing/invalid/wrong typ/unknown user.

### `invoke_graph` (`graph/builder.py`)

- **In:** `AgentState`, `thread_id`.
- **Out:** `(state, interrupted)`.
- **Side effects:** full graph, DB, Redis, LLM, MCP.
- **Algorithm:** compile-once singleton; `ainvoke`; catch interrupt and recursion.
- **Complexity:** bounded by hops, critic revisions, recursion_limit 40, wall clock 120s.

### `route_supervisor`

Pure function. Priority: fail if `limit_reason` → if hops > max → generate; else tools if needed unused; else rag if needed unused; else generate.

### `hybrid_search` (`rag.py`)

- Embed query (1 OpenRouter or mock hash).
- Vector search `<=>` cosine, limit `k*4`.
- FTS `plainto_tsquery`, limit `k*4`.
- RRF `1/(60+rank)` fused by embedding id.
- Return top `k` (default 4).
- **Complexity:** DB ANN + FTS + O(n) merge in Python.

### `mock_embedding`

SHA-256 expand to 1536 dims, L2-normalize. Deterministic so RAG tests work without OpenAI.

### `chunk_text`

Whitespace collapse; sliding window 1800 / overlap 200. O(n) on cleaned length.

### `check_run` (`limits.py`)

Returns reason string or None: `user.budget`, `run.tokens`, `run.time`. Hop cap is in `route_supervisor`, critic cap in `critic_node`.

### `emit_event`

XADD + EXPIRE. Attaches `trace_id` if span valid.

### `make_plan`

If mock: keyword planner (`cerulean`, `list file`, `github`, `write file`). Else LLM JSON with regex fallback to mock_plan.

### `stream_complete`

Mock yields 12-char chunks (tests still see tokens). Live: `astream` ChatOpenAI.

### `trim_to_budget`

Approximate tokens as `len/4`. Keeps **suffix** (newest).

### Frontend `api()`

Attaches Bearer, JSON body helper, 401 → refresh once → retry or `AuthError`.

---

# 20. Middleware Flow

Order in FastAPI: **last added runs first** for request (Starlette). `main.py` adds `RequestIdMiddleware` then `CORSMiddleware`. So incoming:

1. **CORSMiddleware** (outer) — OPTIONS preflight, origin check
2. **RequestIdMiddleware** — id, timing, logging, metrics
3. **OTel FastAPIInstrumentor** — spans (`excluded_urls=health,ready,metrics`)
4. **Route dependencies** — `rate_limit_auth` and/or `get_current_user` and `get_db`
5. **Handler**
6. **Pydantic response_model** filtering

```mermaid
flowchart LR
  A[CORS] --> B[RequestId + metrics + JSON log]
  B --> C[OTel span]
  C --> D[Rate limit / JWT / DB session]
  D --> E[Handler]
```

There is **no** dedicated logging middleware beyond RequestId. **No** CSRF middleware. **No** global rate limit (auth only). **No** request body size middleware (chat 8000 via Pydantic; uploads unbounded except memory).

---

# 21. Error Handling

| Layer | Behavior |
|---|---|
| Pydantic validation | 422 `{detail: [...]}` |
| HTTPException | 401/404/409/429 with `detail` string |
| IntegrityError register | rollback, 409 |
| Graph interrupt | treated as success-pause, not 500 |
| GraphRecursionError | `limit_reason=graph.recursion` |
| Worker TimeoutError | `run.time`, run.failed event |
| Worker generic Exception | store `str(exc)[:2000]`, emit run.failed, **re-raise** (ARQ retry) |
| MCP errors | caught in tool_executor, `tool_result` error string, TOOL_ERRORS, run **continues** to generate |
| MinIO ensure_bucket on boot | **swallowed** |
| Rate limiter Redis down | **swallowed** (fail open) |
| SSE timeout | synthetic `run.failed` timeout event |
| Frontend | `errorMessage` reads FastAPI `detail` |

**Retries:** ARQ `max_tries=3`. LLM/httpx: no app-level retry wrapper (httpx default). Embeddings: single POST.

**User-facing vs internal:** API returns generic auth errors; worker errors can flow into `AgentRun.error` and SSE — **exception strings can leak internals** (staff note).

**Logging:** `logger.exception` in worker jobs; request logs at INFO without bodies (good).

---

# 22. Logging System

**Init:** `configure_logging()` in gateway lifespan **and not** automatically in worker except std logging. Worker uses `logging.getLogger("gateway.worker")` — if ARQ doesn’t call `configure_logging`, worker logs may be default text format. Gateway is JSON.

**Formatter:** `JsonFormatter` — `ts`, `level`, `logger`, `msg`, optional `request_id`, `trace_id`, `method`, `path`, `status`, `duration_ms`, `exc`.

**Levels:** root INFO. `uvicorn.access` disabled (avoid duplicate with RequestId).

**Correlation:**
- `x-request-id` header in and out
- OTel `trace_id` 32-hex in logs and SSE payloads (`emit_event` setdefault)

**Not present:** log sampling, shipping (Loki/ELK), PII redaction middleware (emails go into audit JSON).

---

# 23. Security Review

## What is solid

- Argon2 passwords
- Refresh rotation + hashed storage
- Access JWT short TTL
- HttpOnly cookie for refresh
- User-scoped queries (IDOR tests for runs)
- Tool allowlist + mutating HITL + before/after tool_logs
- Path basename-only in filesystem MCP
- Secrets not baked into images; prod denylist for example secrets
- Security headers on Caddy SPA
- CORS allowlist single origin
- Parameterized SQL / SQLAlchemy (hybrid search uses bound params)
- Mock path so tests don’t need real GitHub

## JWT

HS256 with shared secret. Fine for single gateway. **No** `iss`/`aud`. Secret in env. Stolen `JWT_SECRET` forges all access tokens.

## SQL injection

ORM + bound `text()` params. Vector string is built from floats from **our** embedding code, not raw user text concatenated as SQL identifiers. User query goes to `plainto_tsquery` as bound `:q`.

## XSS

React text interpolation (safe). CSP on Caddy. Chat log is text in a `div`, not `dangerouslySetInnerHTML`. **Dev CSP allows `unsafe-inline`.** Stored XSS would require a future HTML render of memories.

## CSRF

SameSite=Lax + refresh path only on `/api/v1/auth`. Chat uses Bearer in memory, not cookie, so CSRF against chat is hard. **Refresh** cookie could be sent on a Lax top-level GET (not an issue) or cross-site POST from a site the user navigates from in older browsers. No CSRF token. `secure=False`.

## CORS

`allow_origins=["http://localhost:8080"]` — prod hostname must be updated or browsers fail. Credentials true.

## Secrets management

`.env` gitignored. No Vault/KMS. Compose env is visible to all services sharing the anchor (gateway **and** worker get GitHub token). Grafana default anonymous Admin on **non-prod** compose — dangerous if port published on a LAN.

## Rate limit

Auth only, per IP, fail-open, 20/min. Chat/upload unlimited → DoS / token bill risk.

## Uploads

No max size, no malware scan, content-type trusted from client, filename used in MinIO key (user id prefix helps). PDF parse in worker.

## HITL

Deny path audited and not executed (tested). Allowlist deny audited via tool_logs.

## Metrics endpoint

Unauthenticated on gateway network. Not on Caddy, so host browsers don’t see it; anyone on Compose network can scrape.

## Suggested improvements

1. `Secure` cookie + TLS on Caddy
2. Upload size limit and antivirus
3. Chat rate limit + per-user concurrency cap
4. Don’t audit-log every document list (noise + write amp)
5. Run worker as non-root; read-only rootfs
6. Pin MinIO image digest
7. Expose worker metrics or pushgateway
8. CSRF token if you ever cookie-auth the API
9. `aud`/`iss` on JWT; consider RS256 if multiple consumers
10. Redact emails in audit or hash them

---

# 24. Performance Analysis

## Measured baseline (`loadtest/BASELINE.md`)

Mock LLM, 5 VUs, 30s, through Caddy: **p95 134ms**, **0% fail**, ~9.3 HTTP req/s. This is **enqueue + health**, not full SSE generation under load.

## Bottlenecks

| Bottleneck | Why |
|---|---|
| OpenRouter RTT | Every plan + generate + critic + embed is cloud HTTP |
| Single worker process | ARQ concurrency default; one graph is CPU/IO bound |
| Hybrid search | Two SQL queries + Python RRF; HNSW helps kNN |
| SSE XREAD 5s block | Fine; many concurrent SSE = many gateway tasks |
| Sync MinIO client | `put_bytes`/`get_bytes` block the event loop |
| Document list audit insert | Extra write per GET |
| Unbounded PDF | Large files → memory in worker |
| Prometheus misses worker metrics | Dashboards under-count tokens/runs/tools |

## Expensive queries

- `hybrid_search` twice per RAG node
- `list_runs` keyset — OK
- `list_memories` full table for user — OK if small; no pagination
- Checkpoint writes every node (LangGraph) — extra Postgres load per step

## Unnecessary API calls

- Frontend refresh + `/me` on every App mount
- Document list writes audit every time
- Runs page may open SSE for in-flight runs

## Memory-heavy

- Upload `await file.read()` entire file
- Ingest loads whole object, whole PDF text, all chunk vectors in RAM
- SSE generator + Redis stream maxlen 500

## Network overhead

- Chat is 2 HTTP calls (POST + SSE) by design
- MCP extra hop vs in-process tools — accepted for isolation
- OTel batch export

## Suggested optimizations

- Async MinIO or threadpool
- Batch embeddings already one POST — good
- Connection pool sizes tuned (checkpointer max_size 5)
- Skip critic when mock and trivial greetings
- Worker replica count + ARQ `max_jobs`
- Don’t store full answer twice (Message table + SSE completed payload)

---

# 25. Scalability Analysis

## Statelessness

- **Gateway HTTP:** mostly stateless; JWT; DB session per request.
- **In-process singletons:** compiled graph, ARQ pool, MinIO client — OK per replica.
- **SSE:** holds a request on the **gateway that the browser connected to**. Sticky sessions needed if you scale gateway behind a load balancer, **or** move SSE to a dedicated subscriber pool all reading Redis (Redis already is the bus — any replica can XREAD). **Good news:** SSE is already Redis-backed, so gateway scale-out works without stickiness for events.

## Horizontal scaling

| Component | Scale how |
|---|---|
| Caddy | replicas + L4 LB; or replace with cloud LB |
| Frontend | many replicas, identical static |
| Gateway | many replicas; JWT; Redis; Postgres |
| Worker | many ARQ workers on same Redis queue |
| Postgres | vertical then read replicas (checkpoints are write-heavy) |
| Redis | Redis Cluster / replica; ARQ must share a logical queue |
| MinIO | distributed MinIO or real S3 |
| MCP | scale filesystem carefully (shared volume / NFS) |

## Load balancing

Compose: **none**. One of each. Caddy has a single upstream hostname.

## Caching

Memory cache 60s. No HTTP cache on API (correct for authed JSON).

## Queue scaling

Add worker replicas. Jobs are independent per run_id. **LangGraph thread_id = run_id** so two workers won’t run the same thread if ARQ delivers once; retries after partial failure are the risk.

## “What happens if traffic becomes 100x?”

Interview answer:

1. **Caddy/gateway** saturate on SSE connections (file descriptors, memory). Split ingest/chat vs SSE or use HTTP/2.
2. **OpenRouter** rate limits / cost explode — budgets help per user but global cap missing.
3. **Single Postgres** becomes the write bottleneck (checkpoints + embeddings inserts).
4. **Single Redis** becomes stream+queue+cache contended; split ARQ DB index vs cache.
5. **One worker** → huge queue latency; scale workers first (easiest 100x for *throughput of runs*, not for *tokens/sec* which is LLM-bound).
6. **MinIO/disk** on ingest.
7. Compose on one Docker Desktop box **cannot** 100x; you’d move to ECS/K8s (roadmap v1.1+), pin resources, and add HPA on workers.
8. Mock vs live: 100x mock is a Redis/Postgres test; 100x live is an LLM bill.

---

# 26. CI/CD Pipeline

**GitHub Actions: does not exist.** No `.github/workflows/`.

**What exists instead:** operator-run Compose profiles:

```powershell
docker compose --profile test run --rm --build test
docker compose --profile e2e run --rm --build e2e
docker compose --profile load run --rm k6
docker compose --profile backup run --rm --build backup
```

| “Job” | Trigger | Steps |
|---|---|---|
| test | human | pytest against healthy stack, MOCK_LLM/MCP |
| e2e | human | redis flags, Playwright vs Caddy |
| load | human | k6; record numbers manually in BASELINE.md |
| prod deploy | human | compose prod overlay |

**No** image registry, **no** staging env, **no** migrate-in-CI gate, **no** Dependabot config in repo.

Interview: “CI is a missing production-readiness item. The tests are real and containerized; they are just not automated on push.”

---

# 27. Testing Strategy

## Unit tests

Almost none in isolation. `test_secrets_guard_denylist` is a true unit test. Planner/critic/RRF could be unit-tested; they are exercised via HTTP instead.

## Integration tests

`gateway/tests/test_platform.py` — the suite. Hits live gateway, Redis, Postgres, worker. Covers:

- health/ready/schema
- register/login/refresh cookie rotation/logout
- user-scoped runs + cursor
- chat SSE plan/answer
- checkpoint rows + invoke_graph resume
- memory preferences survive flushdb
- PDF RAG fact `CW-9481`
- planner skips RAG off-topic
- fs.list + github mock
- allowlist deny + mutating deny never executes
- rag+tool one run
- critic revision cap (3 generates then fail)
- disable critic node
- daily budget fail
- SSE trace_id
- MCP error metric
- Grafana health
- audit coverage

## E2E

`frontend/e2e/golden.spec.ts`: register, logout/login, save agent, upload minimal PDF, chat preference, see memory list.

## Load

k6 not asserting thresholds; documentation only.

## Mocks

Redis flags + `MOCK_*` env + placeholder API key. `FakeMCP` canned filesystem/GitHub. Mock embeddings. Mock critic reject flag.

## Coverage

No `coverage` run in Compose test command. Missing tests (honest list):

- Unit tests for `route_supervisor`, RRF, `chunk_text`
- Concurrent refresh reuse (race)
- Upload size/type rejection (no product rule yet)
- Prod secrets guard boot (would require separate compose)
- Worker retry on failed run
- Caddy headers
- Frontend unit tests (none; only Playwright)
- MCP path traversal extras (`../`)
- `/ready` 503 path
- Cancelled status (status exists, **no cancel API**)

---

# 28. Complete Feature Walkthroughs

## Login / Signup

Architecture: SPA → Caddy → FastAPI → Argon2 + sessions + JWT. No queue. Audit. Rate limit Redis. See §5.1–5.2, §8.

## Chat

Architecture: enqueue + SSE. Graph in worker. Postgres run row + messages. Redis stream. Optional RAG/tools/critic. See §5.3, §6 graph.

## Documents / RAG

Upload MinIO → ingest job → embeddings + tsv → planner `need_rag` → hybrid_search → context in generate. Files never on host.

## Memory

Short-term Redis turns; long-term Postgres; cache; regex preferences (`call me X`, `prefer brief`); summary upsert.

## Tools / HITL / Notification

**There is no notification service, no email, no webhooks.** “Notification” in this product is **SSE events** and the HITL approve UI. Slack/Notion MCP are roadmap v1.1+ **not implemented**.

## Matchmaking / Payment

**Do not exist.**

## Agent configuration

JSONB on `agent_definitions`. Nodes toggles, tool allowlist, numeric limits.

## Observability

Traces on gateway requests and graph nodes; metrics on gateway process; Grafana dashboards.

## Backup

`pg_dump` + `mc mirror` to `./backups`. Restore is **manual** (README).

---

# 29. Sequence Diagrams

## Login

```mermaid
sequenceDiagram
  actor U as User
  participant FE as SPA
  participant C as Caddy
  participant G as Gateway
  participant R as Redis
  participant P as Postgres
  U->>FE: submit
  FE->>C: POST /api/v1/auth/login
  C->>G: proxy
  G->>R: INCR rl:auth:ip
  G->>P: SELECT user
  G->>G: verify Argon2
  G->>P: INSERT session + audit
  G-->>FE: access + Set-Cookie
```

## Signup

Same as login plus INSERT tenant, user, agent_definition.

## “Notification” (SSE)

```mermaid
sequenceDiagram
  participant FE as SPA
  participant G as Gateway
  participant R as Redis Stream
  participant W as Worker
  FE->>G: GET /runs/id/events
  W->>R: XADD token.delta
  G->>R: XREAD
  R-->>G: entries
  G-->>FE: event: token.delta
```

## Queue processing

```mermaid
sequenceDiagram
  participant G as Gateway
  participant Q as Redis ARQ
  participant W as Worker
  participant Graph as LangGraph
  G->>Q: enqueue run_agent_job
  W->>Q: dequeue
  W->>Graph: ainvoke
  Graph-->>W: state
  W->>W: _finish_run
```

## Cache miss (memories)

```mermaid
sequenceDiagram
  participant G as Gateway
  participant R as Redis
  participant P as Postgres
  G->>R: GET mem:cache:user
  R-->>G: miss
  G->>P: SELECT memories
  G->>R: SETEX 60s
```

## Cache hit

```mermaid
sequenceDiagram
  participant G as Gateway
  participant R as Redis
  G->>R: GET mem:cache:user
  R-->>G: JSON rows
  Note over G: reconstruct Memory objects
```

## Database write (chat enqueue)

```mermaid
sequenceDiagram
  participant G as Gateway
  participant P as Postgres
  participant Q as ARQ
  G->>P: INSERT message, run queued
  G->>P: COMMIT
  G->>Q: enqueue
```

## HITL

```mermaid
sequenceDiagram
  participant W as Worker
  participant LG as LangGraph
  participant P as Postgres
  participant FE as SPA
  participant G as Gateway
  W->>LG: tool_executor interrupt
  W->>P: awaiting_approval
  FE->>G: POST approvals
  G->>W: resume_agent_job
  W->>LG: Command resume
```

---

# 30. Interview Preparation

Questions are **only** about this repository. Model answers are short; expand using earlier sections.

## Beginner (20)

**1. What is AI Agent OS?**  
A Docker-only platform where a React console talks to a FastAPI gateway; chats become LangGraph runs on a worker.

**2. How do you start it?**  
Copy `.env.example` to `.env`, set OpenRouter key or leave placeholder for mock, `docker compose up --build`. UI at localhost:8080.

**3. Why Caddy?**  
One public port, reverse proxy, SSE flush, security headers.

**4. What is `/health` vs `/ready`?**  
Health = process up. Ready = Postgres + Redis.

**5. Where are passwords stored?**  
`users.password_hash`, Argon2 via pwdlib. Never plaintext.

**6. What is a JWT used for?**  
15-minute access token with user id and tenant id.

**7. Where is the refresh token stored?**  
HttpOnly cookie and hashed in `sessions`.

**8. What database?**  
Postgres 16 with pgvector.

**9. What is Redis used for?**  
Queue, SSE, cache, rate limit, short-term memory, budgets, mock flags.

**10. What is MinIO?**  
S3-compatible store for uploaded documents.

**11. Does the frontend query Postgres?**  
No. Only `/api/v1`.

**12. What is SSE?**  
Server-Sent Events: `GET /runs/{id}/events` streams graph events.

**13. What is an agent run?**  
A row in `agent_runs` plus a LangGraph thread, processed by ARQ.

**14. Name the graph nodes.**  
load_memory, supervisor, rag, tools, generate, critic, fail, write_memory.

**15. What is MCP here?**  
HTTP sidecars for filesystem and GitHub, called by the tool node.

**16. How do tests avoid paying OpenRouter?**  
`MOCK_LLM=true` / Redis `agentos:mock_llm` / placeholder API key.

**17. What port is public?**  
8080 only.

**18. What is Alembic for?**  
Schema migrations; migrate container runs `upgrade head`.

**19. What is Grafana for?**  
Dashboards on Prometheus metrics at `/grafana`.

**20. Is there Kubernetes?**  
No.

## Intermediate (30)

**1. Why LangGraph instead of one LLM call?**  
Need plan/retrieve/tools/critic cycles, interrupt, checkpoints.

**2. Explain hybrid search.**  
Vector cosine + tsvector, RRF fusion, user-scoped ready documents.

**3. Why thread_id = run.id?**  
Each chat POST is a new run; checkpoints keyed by thread; resume HITL on same thread.

**4. How does critic cap work?**  
`max_revisions` default 3; reject increments revision; at cap `limit_reason=critic.revisions` and fail.

**5. Fail-open rate limiter — why?**  
Auth availability if Redis blips; tradeoff: brute force during outage.

**6. Why SHA-256 refresh hashes not encryption?**  
Lookup by hash; we never need the raw token server-side after issue.

**7. Explain cookie vs body refresh.**  
Cookie-first; cookie rotation omits body refresh to avoid dual storage confusion.

**8. How is tenancy implemented today?**  
One tenant per signup; FKs present; no membership table.

**9. Why ARQ not Celery?**  
Native asyncio, Redis already required, small job set.

**10. What happens if gateway dies mid-chat?**  
Run continues on worker; SSE client reconnects and XREAD from 0-0 (replay).

**11. What happens if worker dies mid-graph?**  
Checkpointer should allow resume; current `run_agent_job` doesn’t auto-resume on restart unless ARQ retries the job. Partial failure semantics are a discussion point.

**12. How are embeddings mocked?**  
Deterministic hashed vectors, L2-normalized.

**13. Why `flag_modified` on JSONB?**  
SQLAlchemy doesn’t detect in-place dict mutation.

**14. Explain `flush_interval -1`.**  
Disable Caddy/proxy buffering so SSE reaches the browser immediately.

**15. Access token in memory vs localStorage?**  
XSS cannot steal from localStorage if we never put it there; reload uses refresh cookie.

**16. How is IDOR prevented on runs?**  
`WHERE id = run_id AND user_id = current`.

**17. Document ingest pipeline?**  
MinIO get → extract → chunk → embed → insert → tsvector → status ready → sandbox extract.

**18. Why basename for MCP paths?**  
Prevent `../../etc/passwd` style writes.

**19. What is RRF?**  
Reciprocal Rank Fusion: score `1/(k+rank)` independent of raw score scales.

**20. Why two DB drivers?**  
asyncpg/SQLAlchemy for app; psycopg for LangGraph saver.

**21. How do you paginate runs?**  
Keyset `(created_at, id)` cursor, not OFFSET.

**22. Mock planner keywords?**  
`cerulean`/`cw-9481`/pdf tokens trigger RAG; list/sandbox trigger fs.list; github trigger get_file; write file trigger fs.write mutating.

**23. What is `bind_usage`?**  
ContextVar for per-run token counters + Redis daily budget.

**24. Why `redirect_slashes=False`?**  
Avoid 307s that drop POST bodies or confuse clients.

**25. How is CORS configured?**  
Single origin localhost:8080, credentials true, limited methods/headers.

**26. Worker job_timeout vs graph_timeout?**  
180 vs 120 so wait_for fires first with a clean `run.time`.

**27. What does `/metrics` expose?**  
Histograms/counters: HTTP latency, runs, tokens, tool errors, redis hits, critic revisions — on **gateway process**.

**28. Why Grafana anonymous in default compose?**  
Local DX; prod overlay disables it.

**29. How does e2e force mock?**  
`e2e-prep` SETs Redis mock flags before Playwright.

**30. What’s in the golden e2e path?**  
Register, login, save agent, upload PDF, chat preference, memory visible.

## Senior (30)

**1. Defend modular monolith for agents.**  
Shared state machine, interrupt, transactions; split by runtime (HTTP vs worker vs data) not by node.

**2. Dual-write chat: DB commit then enqueue.**  
Crash window leaves queued-looking run that never starts. Fix: outbox table, or enqueue then worker creates row, or transactional outbox.

**3. Why not Kafka?**  
Three job types, no fan-out to many independent consumer groups, ops cost.

**4. Checkpoint + HITL interaction.**  
`interrupt()` persists; `Command(resume)` continues; status `awaiting_approval` is a parallel DB flag for API/SSE.

**5. Security of MCP HTTP vs real MCP stdio.**  
Simpler for Compose; larger attack surface if ports leaked (they aren’t published). Not spec-compliant MCP.

**6. Multi-tenant threats.**  
Embeddings filtered by `d.user_id`; must never drop that predicate. Tenant_id on docs is extra; queries use user_id.

**7. Observability hole.**  
Worker metrics not scraped; traces to debug exporter not Tempo; incomplete picture in Grafana.

**8. Secret in JWT vs encrypting refresh.**  
Access is bearer; refresh is capability in DB. Rotation detects reuse.

**9. Backpressure.**  
No max concurrent runs per user; 100x chat POSTs enqueue unbounded. Need admission control.

**10. Embedding dimension coupling.**  
Vector(1536) in migration; changing model requires migration.

**11. `list_documents` audit on GET.**  
Write-on-read hurts replicas and fills audit; sample or only audit downloads.

**12. Sync MinIO in async FastAPI.**  
Blocks loop; use `asyncio.to_thread`.

**13. Graph singleton compile.**  
First request pays compile; multi-worker each compiles; checkpointer pool per process.

**14. Fail-open vs closed.**  
Rate limit open, secrets closed in prod — explain product risk.

**15. RAG poisoning / prompt injection via PDFs.**  
Retrieved text dumped into generator prompt; no sanitization. Critic is not a security boundary.

**16. Allowlist vs planner hallucination of tools.**  
Planner can request github; executor denies if not allowlisted; still consumes a hop.

**17. HNSW vs IVFFlat.**  
HNSW chosen in migration for recall/latency at small scale.

**18. Why no cancel API?**  
Status `cancelled` exists in comments/tests wait-set but no endpoint sets it. Incomplete product.

**19. Cookie Secure=false.**  
HTTPS prod would leak refresh on HTTP.

**20. Test strategy quality.**  
Strong integration, weak unit, no CI, Playwright golden only chromium.

**21. Cost control.**  
Per-user daily tokens; no global kill switch; mock tokens add 50 per call including planner/critic.

**22. Schema migration safety.**  
No expand/contract documented; single migrate container; lock during alembic.

**23. Filesystem MCP shared volume with worker.**  
Ingest writes extracts; list sees them. Coupling via volume, not API.

**24. OpenRouter as SPOF.**  
No failover (roadmap later). Mock is the offline story.

**25. SSE replay from 0-0.**  
Late connect gets full stream; memory OK due to maxlen 500.

**26. JSONB agent config validation.**  
`normalize_*` drops unknown keys; invalid ints skipped. No JSON Schema library.

**27. Password reset / email verification.**  
**Do not exist.**

**28. Horizontal pod autoscaling analog.**  
Compose can’t; scale worker replicas first.

**29. GDPR.**  
No delete-user cascade endpoint; backups on host `./backups`.

**30. Prod overlay `deploy.resources`.**  
Honored by Swarm/Compose depending on version; Docker Desktop may ignore — mention verification.

## Staff (20 architecture)

**1. If you had to split a service first, which and why?**  
Worker from gateway (already split). Next: ingest worker vs agent worker so PDF parse doesn’t steal agent capacity.

**2. How would you add Slack MCP without violating least privilege?**  
New sidecar, default-deny allowlist, HITL for all writes, network egress policy, secret in that container only.

**3. Trace a token from OpenRouter usage to Grafana.**  
`add_tokens` → `TOKENS.inc` in **worker** → Prometheus scrapes **gateway** → dashboard undercounts. Fix: worker `/metrics` or OTel metrics export.

**4. Design cancel-run.**  
API sets cancelled; worker cooperative check between nodes; LangGraph cancel; SSE run.cancelled; ARQ abort if supported.

**5. Multi-region.**  
Sticky? SSE on Redis already global; Postgres primary; MinIO→S3; OpenRouter is global; GDPR data residency.

**6. Why not Temporal?**  
Heavier; already have checkpointer+queue. Temporal wins for human-week workflows; here runs are minutes.

**7. Threat model the sandbox.**  
Shared volume; all users’ extracts in one sandbox — **tenant isolation bug**. Files named from filenames; HITL for write. Staff finding: **sandbox is not per-user.**

**8. How to make planner reliable without keyword hacks?**  
Structured outputs / tool-calling API; keep mock planner for tests; eval set.

**9. Event sourcing vs current audit JSONB.**  
Audit is not a full event store; cannot rebuild state. Runs+checkpoints are the source of truth for agents.

**10. SLO design.**  
Chat enqueue p99 < 200ms (baseline p95 134ms mock); time-to-first-token; ingest to ready; error rate.

**11. Blue/green with migrate container.**  
Expand migrations first; compose rolling; checkpointer schema coupling to langgraph version.

**12. Why one public port?**  
Windows firewall/DX; TLS later at Caddy; cannot independently scale admin vs API without new routes.

**13. Data plane vs control plane.**  
Control: auth, agent config, tools allowlist. Data: documents, embeddings, streams. Mix in one gateway — acceptable v1.

**14. Failure domain of Redis down.**  
No chat enqueue, no SSE, no rate limit (open), no turns, no budget (check may fail closed if daily_tokens errors — `daily_tokens` would throw, supervisor could 500 the job). Memory cache miss goes to Postgres. Long-term memories OK.

**15. MinIO down.**  
Upload fails; chat without RAG OK; ingest fails.

**16. How you’d introduce Kafka later.**  
Only if you need multiple independent consumers (analytics, audit shipper) without polling Postgres. Not for the agent loop.

**17. Consistency of memory write vs SSE completed.**  
write_memory then worker _finish_run adds Message; order is graph then finish. If finish fails after write_memory, memories exist, run might retry — duplicate preferences guarded; summary overwritten.

**18. Frontend auth race.**  
`refreshInFlight` mutex is the right pattern; Access in RAM means multiple tabs don’t share token except via cookie refresh.

**19. Evaluate v1.0 “production” claim.**  
Honest: prod overlay + secrets guard + backups + k6 baseline + audit. Missing: CI, TLS, per-user sandbox, worker metrics, cancel, upload limits, image pins, non-root.

**20. What you’d draw on the whiteboard in 5 minutes.**  
Caddy → FE/GW/Grafana; GW → PG/Redis/MinIO; GW enqueue → Worker → Graph nodes → MCP/OpenRouter; Redis streams → SSE.

---

# 31. Explain Like I'm in an Interview

## Caddy / ingress

- **30s:** “Caddy is the only port we publish. It routes API, health, Grafana, and the SPA.”
- **2min:** Explain handles, SSE flush, headers, why not Nginx at the edge.
- **5min:** Compose health dependency, prod CSP, Grafana subpath, no TLS yet, comparison to Envoy/ALB.

## Gateway

- **30s:** “FastAPI app for auth and enqueue; it does not run the long agent loop.”
- **2min:** Lifespan, settings fail-fast, ready checks, CORS, request ids.
- **5min:** Dual process with worker same image, checkpointer close, secrets guard, DIP limits.

## LangGraph

- **30s:** “The agent is a state machine with a supervisor and a critic, checkpointed in Postgres.”
- **2min:** Node list, routing, HITL interrupt, limits.
- **5min:** Recursion vs product limits, mock planner, token streaming, resume Command.

## Redis

- **30s:** “It’s cache, queue, and the SSE bus.”
- **2min:** Key map, TTL, fail-open limiter, turns vs long-term.
- **5min:** ARQ, streams maxlen, budget keys, what 100x does, split DB indexes later.

## RAG

- **30s:** “Upload to MinIO, worker chunks and embeds into pgvector, hybrid search at query time.”
- **2min:** Chunk params, HNSW, FTS, RRF, user filter.
- **5min:** Mock embeddings, planner gating, prompt injection, dimension migrations.

## Auth

- **30s:** “Argon2 passwords, short JWT, rotating hashed refresh cookies.”
- **2min:** Rotation sequence, SPA memory token, rate limit.
- **5min:** CSRF, Secure flag, no roles, tid claim unused on fetch, session table vs Redis sessions.

## Observability

- **30s:** “OTel spans, Prometheus scrape, Grafana dashboard.”
- **2min:** Metrics names, trace_id on SSE.
- **5min:** Collector debug-only, worker metrics gap, no alerts.

## Docker-only constraint

- **30s:** “No host Python; Compose is the developer experience and the prod story for v1.”
- **2min:** Profiles, override vs prod, migrate container.
- **5min:** Why no Makefile, Windows, later Helm as v1.1+.

---

# 32. Hidden Gems

1. **Agents as graph nodes, not microservices** — the whole point of the roadmap. Interview gold.
2. **Same image for gateway/worker/migrate/test** — ops simplicity, no version skew.
3. **Secrets guard parsing password out of DATABASE_URL** — prod overlay can’t forget Compose interpolation.
4. **Cookie refresh omits body token** — avoids leaking refresh to JS when cookie is primary.
5. **Path UUID cardinality collapse** in metrics (`_ID_RE.sub(":id")`) — prevents Prometheus explosion.
6. **RRF instead of score mixing** — correct when cosine and ts_rank are incomparable.
7. **Mock embedding stability** — RAG tests without network.
8. **HITL via LangGraph interrupt** rather than a homegrown pause table (DB status is still mirrored for API).
9. **e2e-prep Redis flags** — Playwright doesn’t need a different image of the gateway.
10. **Keyset pagination** on runs — senior-quality list API.
11. **`X-Accel-Buffering: no`** — someone thought about proxies besides Caddy.
12. **Preference extraction regex** — cheap structured memory without an extra LLM call.
13. **Default agent created at register** — first chat works with no extra step.
14. **Sandbox seeding** in MCP so `fs.list` always has files in tests.
15. **`use_mock_llm` implies mock MCP** — tests don’t accidentally hit GitHub.

Underrated file: `gateway/app/graph/planner.py` `mock_plan` — it’s a deterministic supervisor used in CI and as JSON fallback when the LLM returns garbage.

---

# 33. Improvement Roadmap

### Quick wins

- Pin `minio/minio` digest
- `Secure` cookie behind TLS; make CSRF story explicit
- Chat/upload rate limits
- Max upload bytes
- Stop auditing every `GET /documents`
- `configure_logging()` in worker startup
- Scrape worker metrics or push them
- Don’t re-raise after persisting failure (or skip retry when status=failed)
- Per-user sandbox prefix

### Medium

- Cancel run API
- Async MinIO
- JSON Schema for agent config
- Tempo exporter + trace drill-down
- Frontend tests for SSE parser
- GitHub Actions: compose test profile on PR
- JWT `iss`/`aud`; rotate secrets runbook
- Pagination on memory and documents
- Structured planner output / tool-calling

### Large refactors

- Split ingest worker vs agent worker
- Split `nodes.py`
- Outbox for enqueue
- Real MCP protocol or keep HTTP but add auth between gateway and MCP
- KMS/Vault
- Per-tenant isolation everywhere including sandbox
- Kubernetes Helm (roadmap v1.1+)

### Production readiness

- CI/CD
- TLS
- Non-root images
- Network policies
- Alerting (roadmap said out of scope for v0.8 SaaS — still need *something*)
- Backup restore drill automation
- Log redaction
- Grafana not anonymous even in default if 8080 is shared networks
- Dependabot / pip hashes
- Document that `deploy.resources` may be ignored on Compose

---

# 34. Complete Dependency Graph

## 34.1 Service dependencies

```mermaid
flowchart TB
  caddy --> gateway
  caddy --> frontend
  caddy --> grafana
  gateway --> postgres
  gateway --> redis
  gateway --> minio
  gateway --> migrate
  worker --> postgres
  worker --> redis
  worker --> minio
  worker --> migrate
  worker --> mcp-filesystem
  worker --> mcp-github
  migrate --> postgres
  prometheus --> gateway
  grafana --> prometheus
  gateway -.-> otel-collector
  worker -.-> otel-collector
  worker -.-> OpenRouter
  mcp-github -.-> GitHubAPI
```

## 34.2 Gateway folder dependencies

```mermaid
flowchart TB
  main --> router
  main --> middleware
  main --> config
  main --> db
  main --> redis
  main --> secrets_guard
  main --> telemetry
  router --> auth
  router --> chat
  router --> runs
  router --> memory
  router --> documents
  router --> tools
  router --> agent
  chat --> queue
  chat --> events
  documents --> minio_client
  documents --> queue
  tools --> mcp
  tools --> queue
  agent --> limits
  workers_jobs --> builder
  builder --> nodes
  nodes --> planner
  nodes --> critic
  nodes --> llm
  nodes --> rag
  nodes --> mcp
  nodes --> memory
  nodes --> limits
  rag --> embeddings
  llm --> usage
  memory --> redis
  mcp --> limits
```

## 34.3 Package dependencies (gateway)

From `requirements.txt` (minimum versions): FastAPI 0.115, Uvicorn 0.32, pydantic-settings 2.6, SQLAlchemy 2.0.36, asyncpg 0.30, Alembic 1.14, redis 5.2, arq 0.26, PyJWT 2.10, pwdlib 0.2.1, httpx 0.28, pytest 8.3, LangGraph 0.4, langchain-openai 0.3, langgraph-checkpoint-postgres 2.0, psycopg 3.2, minio 7.2, pypdf 5.0, pgvector 0.3.6, prometheus-client 0.21, OpenTelemetry 1.27.

Frontend: React 19, react-router-dom 7.1, Vite 6, TypeScript 5.7, Playwright 1.49.1.

MCP images: fastapi, uvicorn, httpx (GitHub only) — **unpinned** in Dockerfiles.

---

# 35. Startup and Shutdown Lifecycle

## `docker compose up`

1. Compose reads `.env`, `docker-compose.yml`, and if present **`docker-compose.override.yml`**.
2. Creates named volumes.
3. Starts **postgres, redis, minio, otel-collector, mcp-*, frontend build** roughly in parallel (no dep between mcp and frontend).
4. Postgres becomes healthy (`pg_isready`).
5. **migrate** runs: Alembic 001→005, then `AsyncPostgresSaver.setup()`. Exits 0.
6. **gateway** starts Uvicorn: import `settings` (exit 1 if env missing) → lifespan logging, secrets no-op, MinIO bucket, listen 8000. Healthcheck hits `/health`.
7. **worker** starts ARQ: `startup` tracer, listens on Redis for jobs. Sandbox volume mounted.
8. **frontend** (override: Vite npm install first — slow `start_period` 40s; prod: nginx).
9. **prometheus** after gateway healthy; **grafana** after prometheus started.
10. **caddy** after gateway **and** frontend healthy. Publishes 8080.
11. Stack is usable: register at http://localhost:8080.

Profile services (test/e2e/k6/backup) **do not start**.

## Per-container boot notes

| Container | Entrypoint/CMD | First app code |
|---|---|---|
| postgres | image default | — |
| redis | image default | — |
| minio | `server /data --console-address :9001` | — |
| mcp-filesystem | uvicorn main:app | `_ensure_sandbox` on first /list |
| mcp-github | uvicorn | — |
| migrate | alembic + `python -m app.migrate` | Settings import |
| gateway | uvicorn `app.main:app` | lifespan |
| worker | `arq app.workers.settings.WorkerSettings` | on_startup |
| frontend prod | nginx | static |
| frontend dev | `npm run dev` | Vite |
| caddy | caddy run with Caddyfile | — |

## Graceful shutdown

- **Gateway lifespan finally:** close ARQ pool, checkpointer, engine, redis.
- **Worker:** `on_shutdown` closes checkpointer only.
- **Uvicorn/ARQ:** SIGTERM from Compose `restart: unless-stopped` — in-flight SSE dropped; in-flight graph may be killed mid-node; checkpointer may have last completed node.
- **Caddy:** stops accepting; browsers error.
- **Postgres/Redis/MinIO:** image default graceful-ish; Compose timeout then SIGKILL.
- **No** preStop hooks, **no** k8s-style terminationGracePeriod.

`docker compose down` does **not** delete named volumes unless `-v`. Data survives.

Prod overlay does not change shutdown logic, only resources and secrets.

---

# 36. End-to-End Data Flow

Example: **user asks a question that needs the uploaded PDF and a sandbox file list.**

```text
User types in ChatPage
  → POST /api/v1/chat { content, conversation_id }
      → JWT auth
      → INSERT messages (user) + agent_runs (queued)
      → COMMIT
      → Redis Stream: run.queued
      → ARQ: run_agent_job
      → HTTP 200 { run_id, conversation_id }
  → GET /api/v1/runs/{id}/events (SSE)

Worker run_agent_job
  → run.status = running
  → Redis: run.started
  → invoke_graph
       load_memory: Redis turns + Postgres memories (+ cache)
       supervisor: check_run (budget/time/tokens)
                   make_plan → need_tool=true fs.list, then later need_rag
                   SSE node.plan
       tools: allowlist check, log before, call_mcp GET mcp-filesystem/list
              SSE tool.result
       supervisor again
       rag: embed query (OpenRouter or mock)
            SQL kNN + FTS → RRF
            SSE rag.retrieved
       supervisor → generate
       generate: stream_complete → SSE token.delta / node.generate
       critic: critique JSON → SSE node.critic accept
       write_memory: Redis turns, summary, preferences, cache DEL
  → _finish_run: messages assistant, status succeeded, SSE run.completed

Browser ChatPage appends plan, rag, tool, tokens; status "done"
```

If the planner chose `fs.write`:

```text
tools node → run.awaiting_approval → interrupt
SSE stops at pending
User clicks Approve
POST /approvals → audit tools.approve → resume_agent_job
resume_graph Command(resume={approve:true})
call_mcp POST /write → generate → critic → write_memory → completed
```

If critic rejects until cap:

```text
generate × 3 → critic reject → limit_reason critic.revisions
fail node → run.failed → SSE limit.exceeded
```

---

# Appendix A — Explicit “does not exist” list

Use this in interviews so you never invent a subsystem:

- Kubernetes / Helm / Terraform
- GitHub Actions / CI
- RabbitMQ / Kafka / SQS
- WebSockets
- gRPC
- OAuth / OIDC / SSO
- Email / Slack notifications / webhooks
- Payment / matchmaking
- Tempo / Jaeger UI (collector debug only)
- Nginx as public API gateway
- Makefile / host Python
- Cancel-run endpoint
- Password reset
- Per-user sandbox isolation
- OpenAPI YAML files in git
- Redis config file
- Worker Prometheus scrape

---

# Appendix B — File index for last-minute revision

| Topic | Path |
|---|---|
| Compose topology | `docker-compose.yml` |
| Graph topology | `gateway/app/graph/builder.py` |
| Node logic | `gateway/app/graph/nodes.py` |
| Auth | `gateway/app/api/v1/auth.py`, `core/security.py` |
| Chat enqueue | `gateway/app/api/v1/chat.py` |
| SSE | `gateway/app/api/v1/runs.py`, `core/events.py` |
| Jobs | `gateway/app/workers/jobs.py` |
| ORM | `gateway/app/models/__init__.py` |
| Settings | `gateway/app/core/config.py` |
| RAG | `gateway/app/core/rag.py` |
| MCP client | `gateway/app/core/mcp.py` |
| Frontend API | `frontend/src/api/client.ts` |
| Tests (behavior spec) | `gateway/tests/test_platform.py` |
| Version intent | `VERSION_ROADMAP.md` |

---

*End of handbook. If you can explain §4, §5.3, §8, §9, §11, and the sandbox isolation nit in §30 Staff Q7, you can defend this system in a staff interview.*
