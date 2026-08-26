from __future__ import annotations

import json
import re

from app.core.llm import complete, use_mock_llm
from app.core.redis import redis

MOCK_CRITIC_KEY = "agentos:mock_critic"

CRITIC_SYSTEM = (
    "You are the critic for an AI Agent OS. Reply with JSON only, no markdown: "
    '{"accept":true,"notes":"short review"}. '
    "accept true if the answer is adequate given the user message, plan, retrieved docs, and tool results. "
    "If you reject, notes must say what to fix (more retrieval, another tool, or a clearer answer)."
)


def _parse_json(raw: str) -> dict | None:
    raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.S)
        if not match:
            return None
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return None


async def mock_should_reject(user_message: str) -> bool:
    flag = await redis.get(MOCK_CRITIC_KEY)
    if flag in {"reject", "1", "true", "yes"}:
        return True
    return "fail critic" in user_message.lower()


async def critique(*, user_message: str, answer: str, context: str, plan: str) -> dict:
    if await use_mock_llm():
        if await mock_should_reject(user_message):
            return {"accept": False, "notes": "Mock critic rejected the answer. Revise with more evidence."}
        return {"accept": True, "notes": "Looks good."}
    blob = (
        f"Plan:\n{plan}\n\nContext:\n{context}\n\n"
        f"User message:\n{user_message}\n\nAnswer:\n{answer}"
    )
    raw = await complete(system=CRITIC_SYSTEM, user=blob)
    parsed = _parse_json(raw) or {}
    return {
        "accept": bool(parsed.get("accept", True)),
        "notes": str(parsed.get("notes") or ("Accepted." if parsed.get("accept", True) else "Please revise.")),
    }
