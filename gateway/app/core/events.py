import json
from typing import Any

from app.core.redis import redis

STREAM_TTL_SECONDS = 3600


def run_stream_key(run_id: str) -> str:
    return f"run:{run_id}:events"


async def emit_event(run_id: str, event: str, data: dict[str, Any] | None = None) -> None:
    key = run_stream_key(run_id)
    await redis.xadd(
        key,
        {"event": event, "data": json.dumps(data or {})},
        maxlen=500,
        approximate=True,
    )
    await redis.expire(key, STREAM_TTL_SECONDS)
