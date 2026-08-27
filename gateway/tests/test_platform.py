import json
import os
import time
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.llm import MOCK_FLAG_KEY, MOCK_PROMPTS_KEY
from app.core.mcp import MOCK_MCP_ERROR_KEY, MOCK_MCP_KEY
from app.core.usage import budget_key
from app.graph.builder import invoke_graph
from app.graph.critic import MOCK_CRITIC_KEY
from tests.fixtures.pdfutil import CERULEAN_FACT, make_text_pdf

GATEWAY_URL = os.environ.get("GATEWAY_URL", "http://gateway:8000")
GRAFANA_URL = os.environ.get("GRAFANA_URL", "http://grafana:3000")
DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ["REDIS_URL"]

REQUIRED_TABLES = {
    "tenants",
    "users",
    "sessions",
    "messages",
    "agent_definitions",
    "agent_runs",
    "audit_events",
    "memories",
    "documents",
    "embeddings",
    "tool_logs",
}


@pytest.fixture
def client() -> httpx.Client:
    with httpx.Client(base_url=GATEWAY_URL, timeout=90.0) as session:
        yield session


@pytest.fixture
def cache() -> redis.Redis:
    r = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    r.set(MOCK_FLAG_KEY, "1")
    r.set(MOCK_MCP_KEY, "1")
    r.delete(MOCK_PROMPTS_KEY)
    r.delete(MOCK_CRITIC_KEY)
    r.delete(MOCK_MCP_ERROR_KEY)
    yield r


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register(client: httpx.Client) -> str:
    email = f"user-{uuid4().hex[:10]}@example.com"
    res = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "correct-horse", "tenant_name": "Acme"},
    )
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _collect_sse(
    client: httpx.Client,
    token: str,
    run_id: str,
    stop: set[str] | None = None,
) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    event_type = None
    data_lines: list[str] = []
    stop = stop or {"run.completed", "run.failed", "tool.pending", "run.awaiting_approval"}
    with client.stream(
        "GET",
        f"/api/v1/runs/{run_id}/events",
        headers=_auth_headers(token),
        timeout=60.0,
    ) as resp:
        assert resp.status_code == 200, resp.read()
        for line in resp.iter_lines():
            if line.startswith("event:"):
                event_type = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_lines.append(line.split(":", 1)[1].strip())
            elif line == "":
                if event_type:
                    payload = json.loads("".join(data_lines) or "{}")
                    events.append((event_type, payload))
                    if event_type in stop:
                        break
                event_type = None
                data_lines = []
    return events


def _wait_run(client: httpx.Client, token: str, run_id: str, timeout: float = 45.0) -> dict:
    deadline = time.time() + timeout
    body = {}
    while time.time() < deadline:
        res = client.get(f"/api/v1/runs/{run_id}", headers=_auth_headers(token))
        assert res.status_code == 200, res.text
        body = res.json()
        if body["status"] in {"succeeded", "failed", "cancelled"}:
            return body
        time.sleep(0.4)
    raise AssertionError(f"run did not finish: {body}")


def _wait_status(client: httpx.Client, token: str, run_id: str, wanted: str, timeout: float = 45.0) -> dict:
    deadline = time.time() + timeout
    body = {}
    while time.time() < deadline:
        res = client.get(f"/api/v1/runs/{run_id}", headers=_auth_headers(token))
        assert res.status_code == 200, res.text
        body = res.json()
        if body["status"] == wanted:
            return body
        if body["status"] in {"succeeded", "failed", "cancelled"} and body["status"] != wanted:
            raise AssertionError(f"run ended as {body['status']}: {body}")
        time.sleep(0.4)
    raise AssertionError(f"run did not reach {wanted}: {body}")


def _wait_doc_ready(client: httpx.Client, token: str, doc_id: str, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    match = {}
    while time.time() < deadline:
        res = client.get("/api/v1/documents", headers=_auth_headers(token))
        assert res.status_code == 200, res.text
        match = next((d for d in res.json() if d["id"] == doc_id), {})
        if match.get("status") == "ready":
            return match
        if match.get("status") == "failed":
            raise AssertionError(f"ingest failed: {match}")
        time.sleep(0.5)
    raise AssertionError(f"document not ready: {match}")


def _cerulean_pdf() -> bytes:
    fixture = Path(__file__).parent / "fixtures" / "cerulean.pdf"
    if fixture.exists():
        return fixture.read_bytes()
    return make_text_pdf(CERULEAN_FACT)


def test_health(client: httpx.Client) -> None:
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
    assert res.headers.get("x-request-id")


def test_ready(client: httpx.Client) -> None:
    res = client.get("/ready")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["checks"]["postgres"] is True
    assert body["checks"]["redis"] is True


@pytest.mark.asyncio
async def test_schema_migrated() -> None:
    engine = create_async_engine(DATABASE_URL)
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))
        tables = {row[0] for row in result}
    await engine.dispose()
    missing = REQUIRED_TABLES - tables
    assert not missing, f"missing tables: {missing}"


def test_register_login_me(client: httpx.Client) -> None:
    email = f"user-{uuid4().hex[:10]}@example.com"
    password = "correct-horse"
    register = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "tenant_name": "Acme"},
    )
    assert register.status_code == 200, register.text
    tokens = register.json()
    me = client.get("/api/v1/me", headers=_auth_headers(tokens["access_token"]))
    assert me.status_code == 200
    assert me.json()["email"] == email
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    refreshed = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": login.json()["refresh_token"]},
    )
    assert refreshed.status_code == 200
    me2 = client.get("/api/v1/me", headers=_auth_headers(refreshed.json()["access_token"]))
    assert me2.status_code == 200


def test_cookie_refresh_and_logout(client: httpx.Client) -> None:
    email = f"cookie-{uuid4().hex[:10]}@example.com"
    register = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "correct-horse", "tenant_name": "Acme"},
    )
    assert register.status_code == 200, register.text
    assert register.cookies.get("refresh_token")
    original = register.json()["refresh_token"]
    assert original
    rotated = client.post("/api/v1/auth/refresh")
    assert rotated.status_code == 200, rotated.text
    assert rotated.json()["access_token"]
    assert rotated.json().get("refresh_token") in (None, "")
    me = client.get("/api/v1/me", headers=_auth_headers(rotated.json()["access_token"]))
    assert me.status_code == 200
    with httpx.Client(base_url=GATEWAY_URL, timeout=90.0) as bare:
        reused = bare.post("/api/v1/auth/refresh", json={"refresh_token": original})
        assert reused.status_code == 401
    logout = client.post("/api/v1/auth/logout")
    assert logout.status_code == 200
    after_logout = client.post("/api/v1/auth/refresh")
    assert after_logout.status_code == 401


def test_list_runs_is_user_scoped(client: httpx.Client, cache: redis.Redis) -> None:
    token_a = _register(client)
    first = client.post("/api/v1/chat", json={"content": "First run"}, headers=_auth_headers(token_a))
    assert first.status_code == 200, first.text
    _wait_run(client, token_a, first.json()["run_id"])
    second = client.post("/api/v1/chat", json={"content": "Second run"}, headers=_auth_headers(token_a))
    assert second.status_code == 200, second.text
    _wait_run(client, token_a, second.json()["run_id"])
    listed = client.get("/api/v1/runs", headers=_auth_headers(token_a))
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    ids = [item["id"] for item in items]
    assert second.json()["run_id"] in ids
    assert first.json()["run_id"] in ids
    assert ids.index(second.json()["run_id"]) < ids.index(first.json()["run_id"])
    page = client.get("/api/v1/runs?limit=1", headers=_auth_headers(token_a))
    assert page.status_code == 200
    assert len(page.json()["items"]) == 1
    assert page.json()["items"][0]["id"] == second.json()["run_id"]
    assert page.json()["next_cursor"]
    token_b = _register(client)
    other = client.get("/api/v1/runs", headers=_auth_headers(token_b))
    assert other.status_code == 200
    other_ids = {item["id"] for item in other.json()["items"]}
    assert first.json()["run_id"] not in other_ids
    assert second.json()["run_id"] not in other_ids


def test_bad_token_unauthorized(client: httpx.Client) -> None:
    assert client.get("/api/v1/me", headers=_auth_headers("not-a-token")).status_code == 401
    assert client.post("/api/v1/chat", json={"content": "hi"}, headers=_auth_headers("not-a-token")).status_code == 401
    fake = uuid4()
    assert client.get(f"/api/v1/runs/{fake}/events", headers=_auth_headers("not-a-token")).status_code == 401


def test_duplicate_register(client: httpx.Client) -> None:
    email = f"dup-{uuid4().hex[:10]}@example.com"
    payload = {"email": email, "password": "correct-horse"}
    assert client.post("/api/v1/auth/register", json=payload).status_code == 200
    assert client.post("/api/v1/auth/register", json=payload).status_code == 409


def test_chat_streams_plan_and_answer(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    chat = client.post("/api/v1/chat", json={"content": "Hello there"}, headers=_auth_headers(token))
    assert chat.status_code == 200, chat.text
    run_id = chat.json()["run_id"]
    events = _collect_sse(client, token, run_id)
    names = [name for name, _payload in events]
    assert "node.plan" in names
    assert "token.delta" in names or "node.generate" in names
    assert "run.completed" in names
    assert "rag.retrieved" not in names
    run = _wait_run(client, token, run_id)
    assert run["status"] == "succeeded"


@pytest.mark.asyncio
async def test_checkpoint_resume(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    me = client.get("/api/v1/me", headers=_auth_headers(token)).json()
    chat = client.post("/api/v1/chat", json={"content": "First turn"}, headers=_auth_headers(token))
    run_id = chat.json()["run_id"]
    _wait_run(client, token, run_id)
    engine = create_async_engine(DATABASE_URL)
    async with engine.connect() as conn:
        count = await conn.execute(
            text("SELECT count(*) FROM checkpoints WHERE thread_id = :tid"),
            {"tid": run_id},
        )
        n = count.scalar_one()
    await engine.dispose()
    assert n >= 1
    follow, _interrupted = await invoke_graph(
        {
            "run_id": str(uuid4()),
            "user_id": me["id"],
            "tenant_id": me["tenant_id"],
            "conversation_id": chat.json()["conversation_id"],
            "user_message": "Second turn on the same thread",
        },
        thread_id=run_id,
    )
    assert follow.get("answer")


def test_memory_preference_and_redis_flush(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    headers = _auth_headers(token)
    first = client.post(
        "/api/v1/chat",
        json={"content": "Please call me Alex and prefer brief answers"},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    conv = first.json()["conversation_id"]
    _wait_run(client, token, first.json()["run_id"])
    memories = client.get("/api/v1/memory", headers=headers)
    assert memories.status_code == 200
    contents = " ".join(item["content"] for item in memories.json())
    assert "call me Alex" in contents
    assert "prefer brief answers" in contents

    cache.flushdb()
    cache.set(MOCK_FLAG_KEY, "1")
    cache.set(MOCK_MCP_KEY, "1")
    cache.delete(MOCK_CRITIC_KEY)

    after_flush = client.get("/api/v1/memory", headers=headers)
    assert after_flush.status_code == 200
    contents2 = " ".join(item["content"] for item in after_flush.json())
    assert "call me Alex" in contents2

    cache.delete(MOCK_PROMPTS_KEY)
    second = client.post(
        "/api/v1/chat",
        json={"content": "What should you call me?", "conversation_id": conv},
        headers=headers,
    )
    _wait_run(client, token, second.json()["run_id"])
    prompts = cache.lrange(MOCK_PROMPTS_KEY, 0, -1)
    blob = " ".join(prompts).lower()
    assert "alex" in blob


def test_upload_pdf_ready_and_rag_on_topic(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    headers = _auth_headers(token)
    upload = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": ("cerulean.pdf", _cerulean_pdf(), "application/pdf")},
    )
    assert upload.status_code == 200, upload.text
    doc = upload.json()
    assert doc["status"] == "pending"
    ready = _wait_doc_ready(client, token, doc["id"])
    assert ready["status"] == "ready"

    chat = client.post(
        "/api/v1/chat",
        json={"content": "What is the cerulean widget serial?"},
        headers=headers,
    )
    assert chat.status_code == 200, chat.text
    events = _collect_sse(client, token, chat.json()["run_id"])
    names = [name for name, _payload in events]
    assert "rag.retrieved" in names
    retrieved = next(payload for name, payload in events if name == "rag.retrieved")
    assert retrieved.get("count", 0) >= 1
    answer = "".join(payload.get("text") or "" for name, payload in events if name in {"token.delta", "node.generate"})
    completed = next((payload for name, payload in events if name == "run.completed"), {})
    blob = answer + " " + (completed.get("answer") or "")
    assert "CW-9481" in blob


def test_planner_skips_rag_off_topic(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    headers = _auth_headers(token)
    upload = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": ("cerulean.pdf", _cerulean_pdf(), "application/pdf")},
    )
    assert upload.status_code == 200, upload.text
    _wait_doc_ready(client, token, upload.json()["id"])
    chat = client.post("/api/v1/chat", json={"content": "Hello there"}, headers=headers)
    events = _collect_sse(client, token, chat.json()["run_id"])
    names = [name for name, _payload in events]
    assert "run.completed" in names
    assert "rag.retrieved" not in names


def test_default_tools_and_fs_list(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    headers = _auth_headers(token)
    tools = client.get("/api/v1/tools", headers=headers)
    assert tools.status_code == 200, tools.text
    assert "fs.list" in tools.json()["tools"]
    assert "github.get_file" in tools.json()["tools"]
    chat = client.post(
        "/api/v1/chat",
        json={"content": "List the files in the sandbox"},
        headers=headers,
    )
    events = _collect_sse(client, token, chat.json()["run_id"])
    names = [name for name, _payload in events]
    assert "tool.result" in names
    result = next(payload for name, payload in events if name == "tool.result")
    blob = json.dumps(result) + "".join(
        payload.get("text") or "" for name, payload in events if name in {"token.delta", "node.generate"}
    )
    assert "notes.txt" in blob
    assert "run.completed" in names


def test_github_read_mock(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    chat = client.post(
        "/api/v1/chat",
        json={"content": "Read a github repo file README.md"},
        headers=_auth_headers(token),
    )
    events = _collect_sse(client, token, chat.json()["run_id"])
    names = [name for name, _payload in events]
    assert "tool.result" in names
    result = next(payload for name, payload in events if name == "tool.result")
    blob = json.dumps(result).lower()
    assert "canned github" in blob or "mock_github" in blob
    assert "run.completed" in names


@pytest.mark.asyncio
async def test_non_allowlisted_tool_denied(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    headers = _auth_headers(token)
    updated = client.put("/api/v1/tools", headers=headers, json={"tools": ["fs.list"]})
    assert updated.status_code == 200, updated.text
    chat = client.post(
        "/api/v1/chat",
        json={"content": "Read a github repo file"},
        headers=headers,
    )
    run_id = chat.json()["run_id"]
    events = _collect_sse(client, token, run_id)
    names = [name for name, _payload in events]
    assert "tool.denied" in names
    assert "run.completed" in names
    engine = create_async_engine(DATABASE_URL)
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT phase, outcome FROM tool_logs WHERE run_id = :id ORDER BY created_at"
                ),
                {"id": run_id},
            )
        ).all()
    await engine.dispose()
    assert any(phase == "after" and outcome == "denied" for phase, outcome in rows)
    assert not any(phase == "after" and outcome == "ok" for phase, outcome in rows)


@pytest.mark.asyncio
async def test_mutating_tool_deny_never_executes(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    headers = _auth_headers(token)
    updated = client.put(
        "/api/v1/tools",
        headers=headers,
        json={"tools": ["fs.list", "github.get_file", "fs.write"]},
    )
    assert updated.status_code == 200, updated.text
    chat = client.post(
        "/api/v1/chat",
        json={"content": "Write a file in the sandbox"},
        headers=headers,
    )
    run_id = chat.json()["run_id"]
    _collect_sse(client, token, run_id)
    _wait_status(client, token, run_id, "awaiting_approval")
    deny = client.post(
        f"/api/v1/runs/{run_id}/approvals",
        headers=headers,
        json={"approve": False},
    )
    assert deny.status_code == 200, deny.text
    events = _collect_sse(client, token, run_id, stop={"run.completed", "run.failed"})
    names = [name for name, _payload in events]
    assert "tool.denied" in names or "run.completed" in names
    run = _wait_run(client, token, run_id)
    assert run["status"] == "succeeded"
    engine = create_async_engine(DATABASE_URL)
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT phase, outcome, result FROM tool_logs WHERE run_id = :id ORDER BY created_at"
                ),
                {"id": run_id},
            )
        ).all()
        actions = (
            await conn.execute(
                text(
                    "SELECT action FROM audit_events WHERE user_id = "
                    "(SELECT user_id FROM agent_runs WHERE id = :id)"
                ),
                {"id": run_id},
            )
        ).scalars().all()
    await engine.dispose()
    assert any(phase == "before" for phase, _outcome, _result in rows)
    assert any(phase == "after" and outcome == "denied" for phase, outcome, _result in rows)
    assert not any(phase == "after" and outcome == "ok" for phase, outcome, _result in rows)
    assert not any((result or "").startswith("wrote ") for _phase, _outcome, result in rows)
    assert "tools.deny" in actions


def test_rag_and_tool_in_one_run(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    headers = _auth_headers(token)
    upload = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": ("cerulean.pdf", _cerulean_pdf(), "application/pdf")},
    )
    assert upload.status_code == 200, upload.text
    _wait_doc_ready(client, token, upload.json()["id"])
    chat = client.post(
        "/api/v1/chat",
        json={"content": "What is the cerulean widget serial and list the files in the sandbox"},
        headers=headers,
    )
    events = _collect_sse(client, token, chat.json()["run_id"])
    names = [name for name, _payload in events]
    assert "rag.retrieved" in names
    assert "tool.result" in names
    assert "node.critic" in names
    assert "run.completed" in names
    blob = json.dumps(events)
    assert "CW-9481" in blob
    assert "notes.txt" in blob


def test_critic_revision_cap(client: httpx.Client, cache: redis.Redis) -> None:
    cache.set(MOCK_CRITIC_KEY, "reject")
    token = _register(client)
    chat = client.post(
        "/api/v1/chat",
        json={"content": "Hello there"},
        headers=_auth_headers(token),
    )
    events = _collect_sse(client, token, chat.json()["run_id"], stop={"run.completed", "run.failed"})
    names = [name for name, _payload in events]
    assert "limit.exceeded" in names or "run.failed" in names
    generates = names.count("node.generate")
    assert generates == 3
    assert names.count("node.generate") < 4
    run = _wait_run(client, token, chat.json()["run_id"])
    assert run["status"] == "failed"
    assert "critic.revisions" in (run.get("error") or "")
    cache.delete(MOCK_CRITIC_KEY)


def test_disable_critic_node(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    headers = _auth_headers(token)
    updated = client.put(
        "/api/v1/agent",
        headers=headers,
        json={"nodes": {"memory": True, "rag": True, "tools": True, "critic": False}},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["nodes"]["critic"] is False
    chat = client.post("/api/v1/chat", json={"content": "Hello there"}, headers=headers)
    events = _collect_sse(client, token, chat.json()["run_id"])
    names = [name for name, _payload in events]
    assert "node.critic" not in names
    assert "run.completed" in names


def test_daily_budget_fail(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    headers = _auth_headers(token)
    me = client.get("/api/v1/me", headers=headers)
    assert me.status_code == 200
    cache.set(budget_key(me.json()["id"]), "200001")
    chat = client.post("/api/v1/chat", json={"content": "Hello there"}, headers=headers)
    events = _collect_sse(client, token, chat.json()["run_id"], stop={"run.completed", "run.failed"})
    names = [name for name, _payload in events]
    assert "run.failed" in names or "limit.exceeded" in names
    assert "node.generate" not in names
    run = _wait_run(client, token, chat.json()["run_id"])
    assert run["status"] == "failed"
    assert "user.budget" in (run.get("error") or "")


def test_sse_includes_trace_id(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    chat = client.post("/api/v1/chat", json={"content": "Hello there"}, headers=_auth_headers(token))
    events = _collect_sse(client, token, chat.json()["run_id"])
    traced = [payload for _name, payload in events if payload.get("trace_id")]
    assert traced, f"no trace_id in events: {events[:5]}"


def test_failed_mcp_metric_and_trace(client: httpx.Client, cache: redis.Redis) -> None:
    cache.set(MOCK_MCP_ERROR_KEY, "1")
    token = _register(client)
    chat = client.post(
        "/api/v1/chat",
        json={"content": "List the files in the sandbox"},
        headers=_auth_headers(token),
    )
    events = _collect_sse(client, token, chat.json()["run_id"])
    tool_events = [payload for name, payload in events if name == "tool.result"]
    assert tool_events
    assert "error" in tool_events[0] or "mock mcp error" in json.dumps(tool_events[0]).lower()
    assert any(payload.get("trace_id") for _name, payload in events)
    metrics = client.get("/metrics")
    assert metrics.status_code == 200, metrics.text
    body = metrics.text
    assert "agentos_tool_errors_total" in body
    cache.delete(MOCK_MCP_ERROR_KEY)


def test_grafana_health() -> None:
    with httpx.Client(base_url=GRAFANA_URL, timeout=20.0) as session:
        res = session.get("/api/health")
        assert res.status_code == 200, res.text


def test_secrets_guard_denylist() -> None:
    from app.core.secrets_guard import postgres_password_from_url, weak_secret_names

    assert postgres_password_from_url(
        "postgresql+asyncpg://agent:agent-dev-change-me@postgres:5432/agentos"
    ) == "agent-dev-change-me"
    weak = weak_secret_names(
        {
            "JWT_SECRET": "dev-only-change-me-use-a-long-random-string",
            "POSTGRES_PASSWORD": "agent-dev-change-me",
            "MINIO_ROOT_PASSWORD": "minio-dev-change-me",
            "OPENROUTER_API_KEY": "replace-me",
            "GRAFANA_ADMIN_PASSWORD": "admin",
        }
    )
    assert "JWT_SECRET" in weak
    assert "POSTGRES_PASSWORD" in weak
    assert "MINIO_ROOT_PASSWORD" in weak
    assert "OPENROUTER_API_KEY" in weak
    assert "GRAFANA_ADMIN_PASSWORD" in weak
    assert not weak_secret_names(
        {
            "JWT_SECRET": "unique-jwt-secret-value-not-example",
            "POSTGRES_PASSWORD": "unique-db-pass",
            "MINIO_ROOT_PASSWORD": "unique-minio-pass",
            "OPENROUTER_API_KEY": "sk-or-unique",
            "GRAFANA_ADMIN_PASSWORD": "unique-grafana-pass",
        }
    )
    assert "GRAFANA_ADMIN_PASSWORD" in weak_secret_names({"GRAFANA_ADMIN_PASSWORD": ""})


@pytest.mark.asyncio
async def test_audit_coverage(client: httpx.Client, cache: redis.Redis) -> None:
    token = _register(client)
    headers = _auth_headers(token)
    me = client.get("/api/v1/me", headers=headers)
    assert me.status_code == 200
    user_id = me.json()["id"]
    updated = client.put(
        "/api/v1/agent",
        headers=headers,
        json={"tools": ["fs.list", "github.get_file"]},
    )
    assert updated.status_code == 200, updated.text
    listed = client.get("/api/v1/documents", headers=headers)
    assert listed.status_code == 200, listed.text
    upload = client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": ("cerulean.pdf", _cerulean_pdf(), "application/pdf")},
    )
    assert upload.status_code == 200, upload.text
    engine = create_async_engine(DATABASE_URL)
    async with engine.connect() as conn:
        actions = set(
            (
                await conn.execute(
                    text("SELECT action FROM audit_events WHERE user_id = :id"),
                    {"id": user_id},
                )
            ).scalars().all()
        )
    await engine.dispose()
    assert "auth.register" in actions
    assert "agent.update" in actions
    assert "documents.list" in actions
    assert "documents.upload" in actions

