# AI Agent OS

Production-style multi-agent platform. Implementation order is in [`VERSION_ROADMAP.md`](VERSION_ROADMAP.md).

**Host install:** Docker Desktop only. No Python, Node, Postgres, Redis, or npm on the machine.

## Run

```powershell
Copy-Item .env.example .env
# Set OPENROUTER_API_KEY in .env (used for chat unless MOCK_LLM=true)
docker compose up --build
```

- UI: http://localhost:8080 (register / login / streaming chat)
- Health: http://localhost:8080/health
- Ready: http://localhost:8080/ready
- API: http://localhost:8080/api/v1

If `OPENROUTER_API_KEY` is still `replace-me`, the worker uses a mock LLM so the UI still streams.

## Tests

```powershell
docker compose --profile test run --rm test
```

Tests force a mock LLM via Redis so they do not call OpenRouter.

## Current scope

- **v0.1** Platform: Caddy, gateway, Postgres (pgvector), Redis, MinIO
- **v0.2** Identity: register / login / refresh / me
- **v0.3** Agent runtime: LangGraph, worker, SSE chat, OpenRouter (`openai/gpt-4o-mini`)
- **v0.4** Memory: Redis short-term turns + Postgres long-term memories
