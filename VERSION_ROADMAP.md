# AI Agent OS — Features by Version

This file is the **implementation source of truth**. It replaces the PDF’s 8-week checklist.

Build **one version at a time**. Do not start the next version until the current version’s Definition of Done is met.

## Non-negotiable rules (every version)

- **Docker only.** No Python, Node, Postgres, Redis, or package managers on the host. Docker Desktop is the only local install.
- Host commands are only `docker compose ...`. No Makefile (that would require `make` on Windows).
- One public port via **Caddy** (`8080`). Internal services talk over Compose DNS.
- Agents (Planner, Memory, RAG, Tools, Critic) are **LangGraph nodes in one orchestrator**, not separate HTTP microservices.
- Every feature ships with tests that run inside containers.
- Secrets live in `.env`. Never bake them into images.
- **LLM is OpenRouter** (cloud). No Ollama. The API key is required at boot; it is not called until v0.3.

---

## Version map

| Version | Name | Ships when |
|---|---|---|
| **v0.1** | Platform | Stack boots with healthchecks, no host packages |
| **v0.2** | Identity & data | Users, JWT, migrated schema |
| **v0.3** | Agent runtime | One graph run, checkpoints, streaming chat |
| **v0.4** | Memory | Short-term Redis + long-term Postgres |
| **v0.5** | RAG | Upload → chunk → embed → hybrid search |
| **v0.6** | Tools | MCP + allowlist + human approval |
| **v0.7** | Multi-agent | Supervisor + critic loop with hard limits |
| **v0.8** | Observability | Traces, metrics, dashboards |
| **v0.9** | Console | React UI for chat, agents, docs, memory |
| **v1.0** | Production | Hardening, budgets, load tests, deploy |

Later: **v1.1+** (optional product extras). Do not schedule them before v1.0.

---

## Target architecture (from v0.1)

```
User
  └── Caddy (:8080)
        ├── frontend/public  (static placeholder until v0.9)
        └── gateway  (FastAPI + LangGraph from v0.3)
              ├── postgres    (pgvector + checkpoints)
              ├── redis       (cache, sessions, queue)
              ├── minio       (documents)
              ├── OpenRouter  (cloud LLM; called from v0.3)
              └── mcp-*       (from v0.6)
```

Containers that exist as **code packages**, not services: `planner`, `memory`, `rag`, `tool_executor`, `critic`.

---

## v0.1 — Platform

**Goal:** A Compose stack that is the only way to run the project.

### Features

- `docker-compose.yml` with: `caddy`, `gateway`, `postgres` (pgvector), `redis`, `minio`, `migrate`
- Multi-stage Dockerfiles; bind-mount + reload only in override file
- `.env.example`, `.dockerignore`
- Gateway `GET /health` and `GET /ready` (Postgres + Redis only; not OpenRouter)
- Postgres / Redis / MinIO healthchecks; `depends_on: service_healthy`
- Named volumes only (no host filesystem mounts for app data)
- Tiny static placeholder at `/`; API under `/api`
- `docker compose --profile test run --rm test` smoke test

### Out of scope

LangGraph, React console, MCP, Grafana, Ollama.

### Done when

```bash
docker compose up --build
# http://localhost:8080
# http://localhost:8080/health  → {"status":"ok"}
docker compose --profile test run --rm test
```

No `pip` / `npm` / `psql` on the host. Everything needed is in images.

---

## v0.2 — Identity & data

**Goal:** Real users and a migrated database. Still no agent intelligence.

### Features

- Alembic migrations in the `migrate` container (gateway waits for it)
- Tables: `tenants`, `users`, `sessions`, `messages`, `agent_definitions`, `agent_runs`, `audit_events`
- JWT access + refresh tokens; password hashing
- `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`
- `GET /api/v1/me` (authenticated stub)
- Pydantic Settings; process exits if required env is missing (including `OPENROUTER_API_KEY`)
- Request validation + basic rate limit (Redis)
- Structured JSON logs with `request_id`

### Out of scope

Chat graph, RAG, MCP.

### Done when

Register → login → hit an authenticated stub route. Schema is created only by `migrate`, never by app startup `create_all`.

---

## v0.3 — Agent runtime

**Goal:** A request is a **state machine**, not a single LLM call. Crashes can resume.

### Features

- LangGraph graph: `START → Plan → Generate → END` (tools/RAG/critic come later)
- Postgres checkpointer for graph state
- `POST /api/v1/chat` returns a run id; tokens stream over **SSE** (`GET /api/v1/runs/{id}/events`)
- `worker` container (same image as gateway) for runs that outlive HTTP
- `agent_runs` rows: queued / running / succeeded / failed / cancelled
- Timeouts and max-step cap on the graph
- OpenRouter as the LLM (`OPENROUTER_API_KEY` / `OPENROUTER_MODEL`), called from inside Docker

### Out of scope

Memory search, document RAG, MCP tools, critic loop.

### Done when

Authenticated chat streams a plan + answer. Kill the gateway mid-run; resume from checkpoint. Tests cover graph nodes inside Compose.

---

## v0.4 — Memory

**Goal:** Agents remember without stuffing the whole history into every prompt.

### Features

- Short-term: Redis (recent turns, session scratchpad)
- Long-term: Postgres `memories` (summaries, preferences)
- Memory node in the graph: load → use → write-back
- Token-budget trim / rolling summary so context stays bounded
- `GET /api/v1/memory` (user-scoped)
- Cache frequently read memories in Redis

### Out of scope

Document RAG (that is v0.5). MCP.

### Done when

A later turn uses a preference stored earlier. Redis flush does not wipe long-term memories.

---

## v0.5 — RAG

**Goal:** Answers can use uploaded documents. Files never live on the host disk.

### Features

- `POST /api/v1/documents/upload` → MinIO; ingest job on `worker`
- Parse → chunk → embed → `documents` + `embeddings` (pgvector)
- Hybrid search: pgvector + Postgres `tsvector`
- Optional rerank inside the orchestrator
- RAG node in the graph (only if the planner says retrieval is needed)
- Ingest status on the document record (pending / ready / failed)

### Out of scope

MCP, multi-agent critic, UI (API/tests are enough).

### Done when

Upload a PDF, wait until ready, ask a question only answerable from that PDF. Tests cover chunking and retrieval in Compose.

---

## v0.6 — Tools (MCP)

**Goal:** Tools are discovered and called dynamically, with least privilege.

### Features

- MCP containers: start with **filesystem** (MinIO volume only) and **GitHub**
- Tool executor node; planner decides whether a tool is needed
- Allowlist per `agent_definitions` (agent cannot see every MCP tool)
- Human-in-the-loop for mutating tools (approve / deny)
- `tool_logs`: before-call and after-call records
- Slack / browser / Notion MCP **not** required yet (stubs or later)

### Out of scope

Full MCP catalog. Unrestricted host filesystem. Auto-execute of write actions.

### Done when

An agent lists files in the sandbox volume and (with approval) performs one GitHub read. Denied tools are audited and never executed.

---

## v0.7 — Multi-agent

**Goal:** Specialized nodes collaborate; the critic cannot loop forever.

### Features

- Supervisor/planner routes among Memory, RAG, Tools, Generate, Critic
- Critic node: accept or send back with notes
- Hard limits: max critic revisions, max tokens, max wall time, per-user budget
- `agent_definitions` can enable/disable nodes and tools
- Collaboration is **one graph**, not HTTP calls between agent containers

### Out of scope

A marketplace of third-party agents. Separate planner/rag/critic services.

### Done when

A run that needs retrieval + a tool is planned, executed, critiqued, and finishes or fails with a clear limit reason. Tests cover the revision cap.

---

## v0.8 — Observability

**Goal:** You can see latency, tokens, tool failures, and cache hits without SSH.

### Features

- OpenTelemetry on gateway + worker (every request and graph node)
- `otel-collector` → Prometheus (+ traces to Tempo if added)
- Grafana dashboards: request latency, token usage, tool error rate, Redis hit rate, run success rate
- `GET /metrics` (internal; scrape via Compose network)
- Trace id in logs and SSE events

### Out of scope

PagerDuty / production alerting SaaS. Custom business BI.

### Done when

A Grafana board shows a live chat run’s latency and token count. A failed MCP call is visible as a metric and a trace.

---

## v0.9 — Console

**Goal:** A real user can operate the OS without curl.

### Features

- React frontend in Docker (dev: Vite; prod: Nginx behind Caddy)
- Pages: login, chat (streaming), agents, document upload, memory, run history
- UI talks **only** to the gateway (never Postgres/Redis/MCP)
- Empty, error, and unauthorized states
- Mobile-width layout for chat

### Out of scope

Mobile native apps. Multi-player realtime collab UI.

### Done when

Register → create agent → upload doc → stream a chat → inspect memory, all in the browser, all via Compose.

---

## v1.0 — Production

**Goal:** Safe to expose beyond localhost.

### Features

- Resource limits on Postgres, MinIO, and later MCP
- Encrypted secrets pattern documented; no default passwords in committed files
- Audit log coverage for auth, tool approve/deny, document access
- Load test container (k6 or similar) for `/health` and chat
- Backup notes for Postgres + MinIO volumes
- CORS, security headers on Caddy, refresh-token rotation
- README: only Docker Desktop + clone + `docker compose up`

### Out of scope

Kubernetes (optional later). Multi-region. Fine-tuned custom models.

### Done when

Compose prod overlay runs without bind-mounts. Load test baseline is recorded. README onboarding uses **zero** host package installs.

---

## v1.1+ (after v1.0, not before)

Only pull these in if v1.0 is done:

| Item | Why it waited |
|---|---|
| Slack / Notion / browser MCP | Extra attack surface |
| Multi-provider LLM failover | OpenRouter is the default |
| Prompt/version registry | Nice; not required to prove the OS |
| Agent marketplace / sharing | Product, not platform |
| Kubernetes Helm chart | Different runtime than Compose |

---

## Suggested repo layout (create in v0.1, fill over versions)

```text
AGENT/
├── VERSION_ROADMAP.md
├── docker-compose.yml
├── docker-compose.override.yml
├── docker-compose.test.yml
├── .env.example
├── caddy/
│   └── Caddyfile
├── gateway/                    # FastAPI + LangGraph + nodes
│   ├── app/
│   │   ├── api/
│   │   ├── graph/              # planner, memory, rag, tools, critic (from v0.3)
│   │   ├── models/
│   │   └── workers/
│   └── tests/
├── frontend/
│   └── public/                 # static placeholder until v0.9
├── mcp_servers/
└── monitoring/
```

---

## How to use this file in Cursor

1. Implement **only** the current version’s feature list.
2. Stop at that version’s **Done when**.
3. Add a git tag `v0.1`, `v0.2`, … when Done when is true.
4. Do not mix v0.5 RAG work into v0.3.

Current target: **v0.7 — Multi-agent** (after v0.1–v0.6 are done).
