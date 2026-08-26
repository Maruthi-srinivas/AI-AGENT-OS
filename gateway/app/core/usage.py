from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timezone

from app.core.config import settings
from app.core.redis import redis

MOCK_TOKENS_PER_CALL = 50

_user_id: ContextVar[str | None] = ContextVar("usage_user_id", default=None)
_tokens: ContextVar[int] = ContextVar("usage_tokens", default=0)


def bind_usage(user_id: str | None, tokens: int = 0) -> None:
    _user_id.set(user_id)
    _tokens.set(tokens)


def current_tokens() -> int:
    return int(_tokens.get() or 0)


def budget_key(user_id: str, day: str | None = None) -> str:
    day = day or datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"agentos:budget:{user_id}:{day}"


async def daily_tokens(user_id: str) -> int:
    raw = await redis.get(budget_key(user_id))
    return int(raw or 0)


async def add_tokens(n: int) -> int:
    added = max(int(n), 0)
    total = current_tokens() + added
    _tokens.set(total)
    uid = _user_id.get()
    if uid and added:
        key = budget_key(uid)
        value = await redis.incrby(key, added)
        if value == added:
            await redis.expire(key, 60 * 60 * 48)
        try:
            from app.core.metrics import TOKENS

            TOKENS.inc(added)
        except Exception:
            pass
    return total
