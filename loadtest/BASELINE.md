# k6 load baseline (mock LLM)

Recorded with:

```powershell
docker compose --profile load run --rm k6
```

Conditions:

- Entry: `http://caddy:8080` on the Compose network
- Script: `loadtest/chat.js` (`GET /health`, one register per VU, then `POST /api/v1/chat`)
- Mock LLM/MCP via Redis flags (`agentos:mock_llm`, `agentos:mock_mcp`)
- VUs: 5
- Duration: 30s
- Date: 2026-08-26

| Metric | Value |
|---|---|
| iterations | 141 |
| http_reqs | 287 (9.28/s) |
| http_req_duration p95 | 134.16ms |
| http_req_duration avg | 34.44ms |
| http_req_failed | 0.00% |
| checks | 100% (287/287) |

This is a recorded baseline, not a pass/fail gate.
