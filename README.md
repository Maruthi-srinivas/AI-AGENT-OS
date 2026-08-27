# AI Agent OS

Production-style multi-agent platform. Implementation order is in [`VERSION_ROADMAP.md`](VERSION_ROADMAP.md).

**Host install:** Docker Desktop only. No Python, Node, Postgres, Redis, or npm on the machine.

## Run

```powershell
Copy-Item .env.example .env
# Set OPENROUTER_API_KEY in .env (used for chat unless MOCK_LLM=true)
docker compose up --build
```

- Console: http://localhost:8080 (register / login / chat / agents / documents / memory / runs)
- Health: http://localhost:8080/health
- Ready: http://localhost:8080/ready
- API: http://localhost:8080/api/v1
- Grafana: http://localhost:8080/grafana (anonymous Admin in default Compose)

If `OPENROUTER_API_KEY` is still `replace-me`, the worker uses a mock LLM so the UI still streams.

## Tests

```powershell
docker compose --profile test run --rm --build test
docker compose --profile e2e run --rm --build e2e
```

Tests force a mock LLM via Redis / `MOCK_LLM` so they do not call OpenRouter.

## Production overlay

Requires unique secrets in `.env` (not the example values). Grafana requires `GRAFANA_ADMIN_PASSWORD`.

```powershell
docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build
```

This file is used without `docker-compose.override.yml`, so there are no code bind-mounts. Grafana at `/grafana` requires login.

## Load baseline

```powershell
docker compose --profile load run --rm k6
```

Recorded numbers live in [`loadtest/BASELINE.md`](loadtest/BASELINE.md). This is not a pass/fail gate.

## Backups

```powershell
docker compose --profile backup run --rm --build backup
```

Writes a Postgres dump and MinIO mirror under `./backups/<timestamp>/`. Restore is manual: `psql` the dump into Postgres and `mc mirror` back into MinIO.

## Current scope

- **v0.1** Platform: Caddy, gateway, Postgres (pgvector), Redis, MinIO
- **v0.2** Identity: register / login / refresh / me
- **v0.3** Agent runtime: LangGraph, worker, SSE chat, OpenRouter (`openai/gpt-4o-mini`)
- **v0.4** Memory: Redis short-term turns + Postgres long-term memories
- **v0.5** RAG: MinIO + pgvector hybrid retrieval
- **v0.6** MCP tools + HITL
- **v0.7** Multi-agent supervisor + critic + limits
- **v0.8** OpenTelemetry, Prometheus, Grafana
- **v0.9** React console behind Caddy
- **v1.0** Prod overlay, secrets guard, audit, k6, backups
