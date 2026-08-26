from __future__ import annotations

import json
import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis import redis
from app.models import Memory

TURNS_PREFIX = "mem:turns:"
CACHE_PREFIX = "mem:cache:"
CHARS_PER_TOKEN = 4

CALL_ME_RE = re.compile(
    r"(?:please\s+)?(?:call me|my name is)\s+([A-Za-z][A-Za-z0-9_-]{0,40})",
    re.IGNORECASE,
)
BRIEF_RE = re.compile(r"prefer brief", re.IGNORECASE)


def turns_key(user_id: str, conversation_id: str) -> str:
    return f"{TURNS_PREFIX}{user_id}:{conversation_id}"


def cache_key(user_id: str) -> str:
    return f"{CACHE_PREFIX}{user_id}"


def trim_to_budget(text: str, token_budget: int) -> str:
    max_chars = max(token_budget * CHARS_PER_TOKEN, 256)
    if len(text) <= max_chars:
        return text
    return text[-max_chars:]


async def append_turn(user_id: str, conversation_id: str, role: str, content: str) -> None:
    key = turns_key(user_id, conversation_id)
    await redis.rpush(key, json.dumps({"role": role, "content": content}))
    await redis.ltrim(key, -settings.memory_max_turns, -1)
    await redis.expire(key, settings.memory_turns_ttl_seconds)


async def load_turns(user_id: str, conversation_id: str) -> list[dict]:
    raw = await redis.lrange(turns_key(user_id, conversation_id), 0, -1)
    turns = [json.loads(item) for item in raw]
    blob = "\n".join(f"{t['role']}: {t['content']}" for t in turns)
    trimmed = trim_to_budget(blob, settings.memory_token_budget)
    if trimmed == blob:
        return turns
    # Keep newest turns that fit the budget.
    kept: list[dict] = []
    acc = ""
    for turn in reversed(turns):
        piece = f"{turn['role']}: {turn['content']}\n"
        if len(piece) + len(acc) > settings.memory_token_budget * CHARS_PER_TOKEN:
            break
        acc = piece + acc
        kept.append(turn)
    kept.reverse()
    return kept


def turns_as_text(turns: list[dict]) -> str:
    return trim_to_budget(
        "\n".join(f"{t['role']}: {t['content']}" for t in turns),
        settings.memory_token_budget,
    )


def extract_preferences(text: str) -> list[str]:
    found: list[str] = []
    match = CALL_ME_RE.search(text)
    if match:
        found.append(f"call me {match.group(1)}")
    if BRIEF_RE.search(text):
        found.append("prefer brief answers")
    return found


async def list_memories(db: AsyncSession, user_id: UUID) -> list[Memory]:
    cached = await redis.get(cache_key(str(user_id)))
    if cached:
        try:
            from app.core.metrics import REDIS_MEMORY

            REDIS_MEMORY.labels(result="hit").inc()
        except Exception:
            pass
        rows = json.loads(cached)
        memories = []
        for row in rows:
            mem = Memory(
                id=row["id"],
                user_id=user_id,
                tenant_id=row["tenant_id"],
                kind=row["kind"],
                content=row["content"],
            )
            memories.append(mem)
        return memories
    try:
        from app.core.metrics import REDIS_MEMORY

        REDIS_MEMORY.labels(result="miss").inc()
    except Exception:
        pass
    result = await db.execute(
        select(Memory).where(Memory.user_id == user_id).order_by(Memory.updated_at.desc())
    )
    memories = list(result.scalars().all())
    payload = [
        {
            "id": str(m.id),
            "tenant_id": str(m.tenant_id),
            "kind": m.kind,
            "content": m.content,
        }
        for m in memories
    ]
    await redis.set(cache_key(str(user_id)), json.dumps(payload), ex=60)
    return memories


async def invalidate_memory_cache(user_id: str) -> None:
    await redis.delete(cache_key(user_id))


async def upsert_summary(
    db: AsyncSession, *, user_id: UUID, tenant_id: UUID, content: str
) -> None:
    result = await db.execute(
        select(Memory).where(Memory.user_id == user_id, Memory.kind == "summary")
    )
    existing = result.scalar_one_or_none()
    if existing:
        existing.content = content
    else:
        db.add(Memory(user_id=user_id, tenant_id=tenant_id, kind="summary", content=content))


async def add_preference(
    db: AsyncSession, *, user_id: UUID, tenant_id: UUID, content: str
) -> None:
    result = await db.execute(
        select(Memory).where(
            Memory.user_id == user_id,
            Memory.kind == "preference",
            Memory.content == content,
        )
    )
    if result.scalar_one_or_none():
        return
    db.add(Memory(user_id=user_id, tenant_id=tenant_id, kind="preference", content=content))
