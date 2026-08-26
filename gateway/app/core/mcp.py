from __future__ import annotations

import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.llm import use_mock_llm
from app.core.redis import redis
from app.models import AgentDefinition, ToolLog

MOCK_MCP_KEY = "agentos:mock_mcp"
DEFAULT_TOOLS = ["fs.list", "github.get_file"]
MUTATING_TOOLS = {"fs.write", "github.create_file", "github.update_file", "github.delete_file"}


async def use_mock_mcp() -> bool:
    if settings.mock_mcp:
        return True
    if await use_mock_llm():
        return True
    flag = await redis.get(MOCK_MCP_KEY)
    return flag in {"1", "true", "yes"}


async def get_allowlist(user_id: UUID) -> list[str]:
    async with SessionLocal() as db:
        result = await db.execute(
            select(AgentDefinition)
            .where(AgentDefinition.user_id == user_id)
            .order_by(AgentDefinition.created_at.asc())
        )
        agent = result.scalars().first()
        if agent is None:
            return list(DEFAULT_TOOLS)
        tools = (agent.config or {}).get("tools")
        if isinstance(tools, list) and tools:
            return [str(t) for t in tools]
        return list(DEFAULT_TOOLS)


async def set_allowlist(db: AsyncSession, user_id: UUID, tenant_id: UUID, tools: list[str]) -> list[str]:
    result = await db.execute(
        select(AgentDefinition)
        .where(AgentDefinition.user_id == user_id)
        .order_by(AgentDefinition.created_at.asc())
    )
    agent = result.scalars().first()
    config = {"tools": tools}
    if agent is None:
        agent = AgentDefinition(user_id=user_id, tenant_id=tenant_id, name="default", config=config)
        db.add(agent)
    else:
        merged = dict(agent.config or {})
        merged["tools"] = tools
        agent.config = merged
        flag_modified(agent, "config")
    await db.commit()
    return tools


async def log_tool(
    *,
    run_id: UUID,
    user_id: UUID,
    tool_name: str,
    args: dict,
    phase: str,
    outcome: str,
    result: str | None = None,
) -> None:
    async with SessionLocal() as db:
        db.add(
            ToolLog(
                run_id=run_id,
                user_id=user_id,
                tool_name=tool_name,
                args=args or {},
                phase=phase,
                outcome=outcome,
                result=result,
            )
        )
        await db.commit()


def fake_mcp(tool: str, args: dict) -> str:
    if tool == "fs.list":
        return json.dumps(["notes.txt", "README.md"])
    if tool == "github.get_file":
        return "MOCK_GITHUB: # Sample repo\nThe canned GitHub file body.\n"
    if tool == "fs.write":
        return f"wrote {args.get('path', 'file.txt')}"
    return f"unknown tool {tool}"


class FakeMCP:
    """Deterministic MCP stand-in for Compose tests (no GitHub.com)."""

    def call(self, tool: str, args: dict) -> str:
        return fake_mcp(tool, args)


async def call_mcp(tool: str, args: dict) -> str:
    if await use_mock_mcp():
        return fake_mcp(tool, args)
    import httpx

    if tool == "fs.list":
        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.get(f"{settings.mcp_filesystem_url}/list")
            res.raise_for_status()
            return json.dumps(res.json())
    if tool == "fs.write":
        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.post(f"{settings.mcp_filesystem_url}/write", json=args)
            res.raise_for_status()
            return json.dumps(res.json())
    if tool == "github.get_file":
        params = dict(args)
        if not params.get("repo") and settings.github_default_repo:
            owner, _, repo = settings.github_default_repo.partition("/")
            params.setdefault("owner", owner)
            params.setdefault("repo", repo)
        params.setdefault("path", "README.md")
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.get(f"{settings.mcp_github_url}/file", params=params)
            res.raise_for_status()
            return res.text
    raise ValueError(f"unsupported tool {tool}")


def is_mutating(tool: str) -> bool:
    return tool in MUTATING_TOOLS
