from __future__ import annotations

import json
import re

from app.core.llm import complete, use_mock_llm

PLAN_SYSTEM = (
    "You are the planner/supervisor for an AI Agent OS. Reply with a JSON object only, no markdown: "
    '{"text":"short plan","need_rag":false,"need_tool":false,"tool":null,'
    '"tool_args":{},"mutating":false}. '
    "Set need_rag true if uploaded documents or PDF content are still needed. "
    "Set need_tool true to use fs.list, fs.write, or github.get_file when not already done. "
    "If retrieval and a tool result are already in context, set both flags false so we can generate. "
    "mutating is true only for fs.write or GitHub write/delete. "
    "Honor critic notes when present."
)

_RAG_TOKENS = (
    "cerulean",
    "cw-9481",
    "widget serial",
    "uploaded document",
    "the pdf",
    "the document",
)


def _wants_rag(msg: str) -> bool:
    return any(token in msg for token in _RAG_TOKENS)


def _wants_list(msg: str) -> bool:
    return "list file" in msg or "what files" in msg or "sandbox" in msg or "list the files" in msg


def _direct() -> dict:
    return {
        "text": "Plan: 1) Use loaded memory if present. 2) Answer the user directly. No tools needed.",
        "need_rag": False,
        "need_tool": False,
        "tool": None,
        "tool_args": {},
        "mutating": False,
    }


def mock_plan(
    user_message: str,
    *,
    used_rag: bool = False,
    used_tool: bool = False,
    critic_notes: str = "",
) -> dict:
    msg = user_message.lower()
    if ("write" in msg and "file" in msg) or "write_sandbox" in msg:
        if used_tool:
            return _direct()
        return {
            "text": "Plan: write a file in the sandbox after policy checks.",
            "need_rag": False,
            "need_tool": True,
            "tool": "fs.write",
            "tool_args": {"path": "note.txt", "content": "hello from agent"},
            "mutating": True,
        }
    if "github" in msg or "repo file" in msg:
        if used_tool:
            return _direct()
        return {
            "text": "Plan: read a file from GitHub.",
            "need_rag": False,
            "need_tool": True,
            "tool": "github.get_file",
            "tool_args": {"path": "README.md"},
            "mutating": False,
        }
    if _wants_rag(msg) and _wants_list(msg):
        if not used_tool:
            return {
                "text": "Plan: list sandbox files, then retrieve the uploaded document.",
                "need_rag": False,
                "need_tool": True,
                "tool": "fs.list",
                "tool_args": {},
                "mutating": False,
            }
        if not used_rag:
            return {
                "text": "Plan: retrieve from uploaded documents after listing files.",
                "need_rag": True,
                "need_tool": False,
                "tool": None,
                "tool_args": {},
                "mutating": False,
            }
        extra = f" Critic notes: {critic_notes}" if critic_notes else ""
        return {
            "text": f"Plan: answer using retrieved documents and tool results.{extra}",
            "need_rag": False,
            "need_tool": False,
            "tool": None,
            "tool_args": {},
            "mutating": False,
        }
    if _wants_list(msg):
        if used_tool:
            return _direct()
        return {
            "text": "Plan: list sandbox files.",
            "need_rag": False,
            "need_tool": True,
            "tool": "fs.list",
            "tool_args": {},
            "mutating": False,
        }
    if _wants_rag(msg):
        if used_rag:
            extra = f" Critic notes: {critic_notes}" if critic_notes else ""
            return {
                "text": f"Plan: answer from retrieved documents.{extra}",
                "need_rag": False,
                "need_tool": False,
                "tool": None,
                "tool_args": {},
                "mutating": False,
            }
        return {
            "text": "Plan: retrieve from uploaded documents, then answer.",
            "need_rag": True,
            "need_tool": False,
            "tool": None,
            "tool_args": {},
            "mutating": False,
        }
    return _direct()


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


async def make_plan(
    user_message: str,
    context: str = "",
    *,
    used_rag: bool = False,
    used_tool: bool = False,
    critic_notes: str = "",
) -> dict:
    if await use_mock_llm():
        return mock_plan(
            user_message,
            used_rag=used_rag,
            used_tool=used_tool,
            critic_notes=critic_notes,
        )
    extra = ""
    if used_rag:
        extra += "\nRetrieval already ran this revision."
    if used_tool:
        extra += "\nA tool already ran this revision."
    if critic_notes:
        extra += f"\nCritic notes:\n{critic_notes}"
    blob = (context + extra).strip()
    blob = user_message if not blob else f"{blob}\n\nUser message:\n{user_message}"
    raw = await complete(system=PLAN_SYSTEM, user=blob)
    parsed = _parse_json(raw) or {}
    fallback = mock_plan(
        user_message,
        used_rag=used_rag,
        used_tool=used_tool,
        critic_notes=critic_notes,
    )
    return {
        "text": str(parsed.get("text") or fallback["text"]),
        "need_rag": bool(parsed.get("need_rag", fallback["need_rag"])),
        "need_tool": bool(parsed.get("need_tool", fallback["need_tool"])),
        "tool": parsed.get("tool") or fallback.get("tool"),
        "tool_args": parsed.get("tool_args") if isinstance(parsed.get("tool_args"), dict) else fallback["tool_args"],
        "mutating": bool(parsed.get("mutating", fallback["mutating"])),
    }
