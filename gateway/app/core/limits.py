from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.usage import current_tokens, daily_tokens
from app.models import AgentDefinition

DEFAULT_TOOLS = ["fs.list", "github.get_file"]
DEFAULT_NODES = {"memory": True, "rag": True, "tools": True, "critic": True}


def default_limits() -> dict:
    return {
        "max_revisions": settings.max_critic_revisions,
        "max_tokens_per_run": settings.max_tokens_per_run,
        "max_wall_seconds": settings.graph_timeout_seconds,
        "max_tokens_per_day": settings.max_tokens_per_day,
        "max_supervisor_hops": settings.max_supervisor_hops,
    }


def normalize_nodes(raw: dict | None) -> dict[str, bool]:
    nodes = dict(DEFAULT_NODES)
    if isinstance(raw, dict):
        for key in DEFAULT_NODES:
            if key in raw:
                nodes[key] = bool(raw[key])
    return nodes


def normalize_limits(raw: dict | None) -> dict:
    limits = default_limits()
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in limits and value is not None:
                try:
                    limits[key] = int(value)
                except (TypeError, ValueError):
                    continue
    return limits


async def get_agent_definition(user_id: UUID) -> AgentDefinition | None:
    async with SessionLocal() as db:
        result = await db.execute(
            select(AgentDefinition)
            .where(AgentDefinition.user_id == user_id)
            .order_by(AgentDefinition.created_at.asc())
        )
        return result.scalars().first()


async def get_agent_config(user_id: UUID) -> dict:
    agent = await get_agent_definition(user_id)
    config = dict(agent.config or {}) if agent else {}
    tools = config.get("tools")
    if not isinstance(tools, list) or not tools:
        tools = list(DEFAULT_TOOLS)
    return {
        "nodes": normalize_nodes(config.get("nodes") if isinstance(config.get("nodes"), dict) else None),
        "tools": [str(t) for t in tools],
        "limits": normalize_limits(config.get("limits") if isinstance(config.get("limits"), dict) else None),
    }


async def save_agent_config(
    db: AsyncSession,
    user_id: UUID,
    tenant_id: UUID,
    *,
    nodes: dict | None = None,
    tools: list[str] | None = None,
    limits: dict | None = None,
) -> dict:
    result = await db.execute(
        select(AgentDefinition)
        .where(AgentDefinition.user_id == user_id)
        .order_by(AgentDefinition.created_at.asc())
    )
    agent = result.scalars().first()
    merged = dict(agent.config or {}) if agent else {}
    if nodes is not None:
        merged["nodes"] = normalize_nodes(nodes)
    if tools is not None:
        merged["tools"] = [str(t) for t in tools]
    if limits is not None:
        merged["limits"] = normalize_limits({**normalize_limits(merged.get("limits")), **limits})
    if "nodes" not in merged:
        merged["nodes"] = dict(DEFAULT_NODES)
    if "tools" not in merged:
        merged["tools"] = list(DEFAULT_TOOLS)
    if agent is None:
        agent = AgentDefinition(user_id=user_id, tenant_id=tenant_id, name="default", config=merged)
        db.add(agent)
    else:
        agent.config = merged
        flag_modified(agent, "config")
    await db.commit()
    return await get_agent_config(user_id)


def _elapsed_seconds(started_at: str | None) -> float:
    if not started_at:
        return 0.0
    try:
        started = datetime.fromisoformat(started_at)
    except ValueError:
        return 0.0
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return max((datetime.now(timezone.utc) - started).total_seconds(), 0.0)


async def check_run(state: dict, limits: dict | None = None) -> str | None:
    cfg = limits or default_limits()
    user_id = state.get("user_id") or ""
    if user_id:
        used_day = await daily_tokens(user_id)
        if used_day >= int(cfg["max_tokens_per_day"]):
            return "user.budget"
    tokens = int(state.get("tokens_used") or current_tokens() or 0)
    if tokens >= int(cfg["max_tokens_per_run"]):
        return "run.tokens"
    if _elapsed_seconds(state.get("started_at")) >= int(cfg["max_wall_seconds"]):
        return "run.time"
    return None
