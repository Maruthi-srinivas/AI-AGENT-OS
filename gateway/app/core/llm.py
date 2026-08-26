from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.core.config import settings
from app.core.redis import redis

logger = logging.getLogger("gateway.llm")

MOCK_FLAG_KEY = "agentos:mock_llm"
MOCK_PROMPTS_KEY = "mock:prompts"
PLACEHOLDER_KEYS = {"replace-me", "changeme", "changeme-openrouter"}


async def use_mock_llm() -> bool:
    if settings.mock_llm:
        return True
    if settings.openrouter_api_key.strip().lower() in PLACEHOLDER_KEYS:
        return True
    flag = await redis.get(MOCK_FLAG_KEY)
    return flag in {"1", "true", "yes"}


async def record_prompt(system: str, user: str) -> None:
    payload = json.dumps({"system": system, "user": user})
    await redis.rpush(MOCK_PROMPTS_KEY, payload)
    await redis.ltrim(MOCK_PROMPTS_KEY, -50, -1)


def _mock_reply(system: str, user: str) -> str:
    blob = f"{system}\n{user}".lower()
    if "you are the planner" in system.lower():
        return "Plan: 1) Use loaded memory if present. 2) Answer the user directly. No tools needed."
    extra = ""
    if "cw-9481" in blob or "cerulean" in blob:
        extra += " The cerulean widget serial is CW-9481."
    if "notes.txt" in blob:
        extra += " Sandbox files include notes.txt."
    if "mock_github" in blob or "canned github" in blob:
        extra += " Loaded the canned GitHub file."
    if "call me " in blob or "alex" in blob:
        extra += " I'll call you Alex."
    if "prefer brief" in blob:
        extra += " Keeping it brief."
    return f"MOCK answer.{extra} You said: {user[:240]}"


async def complete(*, system: str, user: str) -> str:
    if await use_mock_llm():
        await record_prompt(system, user)
        return _mock_reply(system, user)
    model = ChatOpenAI(
        model=settings.openrouter_model,
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        temperature=0.2,
        default_headers={
            "HTTP-Referer": "http://localhost:8080",
            "X-Title": "AI Agent OS",
        },
    )
    result = await model.ainvoke([SystemMessage(content=system), HumanMessage(content=user)])
    content = result.content
    if isinstance(content, list):
        return "".join(str(part) for part in content)
    return str(content)


async def stream_complete(*, system: str, user: str) -> AsyncIterator[str]:
    if await use_mock_llm():
        await record_prompt(system, user)
        text = _mock_reply(system, user)
        for i in range(0, len(text), 12):
            yield text[i : i + 12]
        return
    model = ChatOpenAI(
        model=settings.openrouter_model,
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        temperature=0.2,
        streaming=True,
        default_headers={
            "HTTP-Referer": "http://localhost:8080",
            "X-Title": "AI Agent OS",
        },
    )
    async for chunk in model.astream([SystemMessage(content=system), HumanMessage(content=user)]):
        piece = chunk.content
        if not piece:
            continue
        if isinstance(piece, list):
            yield "".join(str(part) for part in piece)
        else:
            yield str(piece)
