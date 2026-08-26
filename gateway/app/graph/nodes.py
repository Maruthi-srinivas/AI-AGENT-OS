from datetime import datetime, timezone
from uuid import UUID

from langgraph.types import interrupt
from sqlalchemy import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.events import emit_event
from app.core.limits import check_run, get_agent_config
from app.core.llm import stream_complete
from app.core.mcp import call_mcp, get_allowlist, is_mutating, log_tool
from app.core.memory import (
    add_preference,
    append_turn,
    extract_preferences,
    invalidate_memory_cache,
    list_memories,
    load_turns,
    turns_as_text,
    upsert_summary,
)
from app.core.rag import hybrid_search
from app.core.telemetry import traced_node
from app.core.usage import current_tokens
from app.graph.critic import critique
from app.graph.planner import make_plan
from app.graph.state import AgentState
from app.models import AgentRun, Memory


def _context_block(state: AgentState) -> str:
    parts = []
    memories = state.get("memories_text") or ""
    turns = state.get("turns_text") or ""
    rag = state.get("rag_context") or ""
    tool_result = state.get("tool_result") or ""
    notes = state.get("critic_notes") or ""
    if memories:
        parts.append(f"Long-term memory:\n{memories}")
    if turns:
        parts.append(f"Recent turns:\n{turns}")
    if rag:
        parts.append(f"Retrieved documents:\n{rag}")
    if tool_result:
        parts.append(f"Tool result:\n{tool_result}")
    if notes:
        parts.append(f"Critic notes:\n{notes}")
    return "\n\n".join(parts)


def _nodes(state: AgentState) -> dict[str, bool]:
    raw = state.get("nodes_enabled")
    if isinstance(raw, dict) and raw:
        return raw
    return {"memory": True, "rag": True, "tools": True, "critic": True}


async def load_memory(state: AgentState) -> dict:
    user_id = UUID(state["user_id"])
    cfg = await get_agent_config(user_id)
    nodes = cfg["nodes"]
    if not nodes.get("memory", True):
        return {
            "memories_text": "",
            "turns_text": "",
            "nodes_enabled": nodes,
            "started_at": state.get("started_at") or datetime.now(timezone.utc).isoformat(),
        }
    async with SessionLocal() as db:
        memories: list[Memory] = await list_memories(db, user_id)
    memories_text = "\n".join(f"- ({m.kind}) {m.content}" for m in memories)
    turns = await load_turns(state["user_id"], state["conversation_id"])
    return {
        "memories_text": memories_text,
        "turns_text": turns_as_text(turns),
        "nodes_enabled": nodes,
        "started_at": state.get("started_at") or datetime.now(timezone.utc).isoformat(),
    }


@traced_node("supervisor")
async def supervisor(state: AgentState) -> dict:
    hops = int(state.get("supervisor_hops") or 0) + 1
    cfg = await get_agent_config(UUID(state["user_id"]))
    nodes = cfg["nodes"]
    limits = cfg["limits"]
    started = state.get("started_at") or datetime.now(timezone.utc).isoformat()
    tokens = current_tokens()
    reason = await check_run({**state, "tokens_used": tokens, "started_at": started}, limits)
    if reason:
        return {
            "limit_reason": reason,
            "supervisor_hops": hops,
            "nodes_enabled": nodes,
            "started_at": started,
            "tokens_used": tokens,
        }
    planned = await make_plan(
        state["user_message"],
        _context_block(state),
        used_rag=bool(state.get("used_rag")),
        used_tool=bool(state.get("used_tool")),
        critic_notes=state.get("critic_notes") or "",
    )
    if not nodes.get("tools", True):
        planned["need_tool"] = False
    if not nodes.get("rag", True):
        planned["need_rag"] = False
    await emit_event(
        state["run_id"],
        "node.plan",
        {"text": planned["text"], "need_rag": planned["need_rag"], "need_tool": planned["need_tool"]},
    )
    return {
        "plan": planned["text"],
        "need_rag": planned["need_rag"],
        "need_tool": planned["need_tool"],
        "tool": planned.get("tool"),
        "tool_args": planned.get("tool_args") or {},
        "mutating": planned["mutating"],
        "supervisor_hops": hops,
        "nodes_enabled": nodes,
        "started_at": started,
        "tokens_used": current_tokens(),
    }


def route_supervisor(state: AgentState) -> str:
    if state.get("limit_reason"):
        return "fail"
    hops = int(state.get("supervisor_hops") or 0)
    if hops > settings.max_supervisor_hops:
        return "generate"
    nodes = _nodes(state)
    if state.get("need_tool") and nodes.get("tools", True) and not state.get("used_tool"):
        return "tools"
    if state.get("need_rag") and nodes.get("rag", True) and not state.get("used_rag"):
        return "rag"
    return "generate"


@traced_node("rag")
async def rag_node(state: AgentState) -> dict:
    user_id = UUID(state["user_id"])
    async with SessionLocal() as db:
        hits = await hybrid_search(db, user_id, state["user_message"])
    if not hits:
        context = ""
    else:
        context = "\n\n".join(f"[{h['filename']}] {h['content']}" for h in hits)
    await emit_event(
        state["run_id"],
        "rag.retrieved",
        {"count": len(hits), "filenames": [h["filename"] for h in hits]},
    )
    return {"rag_context": context, "used_rag": True}


@traced_node("tools")
async def tool_executor(state: AgentState) -> dict:
    tool = state.get("tool") or ""
    args = state.get("tool_args") or {}
    run_id = UUID(state["run_id"])
    user_id = UUID(state["user_id"])
    allowlist = await get_allowlist(user_id)
    mutating = bool(state.get("mutating")) or is_mutating(tool)
    await log_tool(
        run_id=run_id,
        user_id=user_id,
        tool_name=tool or "unknown",
        args=args,
        phase="before",
        outcome="pending" if mutating else "ok",
    )
    if not tool or tool not in allowlist:
        msg = f"Denied: {tool or 'unknown'} is not on the agent allowlist."
        await log_tool(
            run_id=run_id,
            user_id=user_id,
            tool_name=tool or "unknown",
            args=args,
            phase="after",
            outcome="denied",
            result=msg,
        )
        await emit_event(state["run_id"], "tool.denied", {"tool": tool, "reason": msg})
        return {"tool_result": msg, "used_tool": True}

    if mutating:
        await emit_event(state["run_id"], "tool.pending", {"tool": tool, "args": args})
        async with SessionLocal() as db:
            result = await db.execute(select(AgentRun).where(AgentRun.id == run_id))
            run = result.scalar_one_or_none()
            if run:
                run.status = "awaiting_approval"
                run.updated_at = datetime.now(timezone.utc)
                await db.commit()
        decision = interrupt({"tool": tool, "args": args})
        approved = decision.get("approve") if isinstance(decision, dict) else bool(decision)
        if not approved:
            msg = "User denied the tool call."
            await log_tool(
                run_id=run_id,
                user_id=user_id,
                tool_name=tool,
                args=args,
                phase="after",
                outcome="denied",
                result=msg,
            )
            await emit_event(state["run_id"], "tool.denied", {"tool": tool})
            return {"tool_result": msg, "used_tool": True}
        await emit_event(state["run_id"], "tool.approved", {"tool": tool})

    try:
        output = await call_mcp(tool, args)
        await log_tool(
            run_id=run_id,
            user_id=user_id,
            tool_name=tool,
            args=args,
            phase="after",
            outcome="ok",
            result=output[:4000],
        )
        await emit_event(state["run_id"], "tool.result", {"tool": tool, "result": output[:2000]})
        return {"tool_result": output, "used_tool": True}
    except Exception as exc:
        try:
            from app.core.metrics import TOOL_ERRORS

            TOOL_ERRORS.inc()
        except Exception:
            pass
        msg = f"tool error: {exc}"
        await log_tool(
            run_id=run_id,
            user_id=user_id,
            tool_name=tool,
            args=args,
            phase="after",
            outcome="error",
            result=msg,
        )
        await emit_event(state["run_id"], "tool.result", {"tool": tool, "error": msg})
        return {"tool_result": msg, "used_tool": True}


@traced_node("generate")
async def generate_node(state: AgentState) -> dict:
    context = _context_block(state)
    user = (
        f"{context}\n\nPlan:\n{state.get('plan') or ''}\n\n"
        f"User message:\n{state['user_message']}"
    ).strip()
    chunks: list[str] = []
    async for token in stream_complete(
        system=(
            "You are the generator for an AI Agent OS. Follow the plan. "
            "Honor long-term memory, retrieved documents, critic notes, and tool results. Be concise."
        ),
        user=user,
    ):
        chunks.append(token)
        await emit_event(state["run_id"], "token.delta", {"text": token})
    answer = "".join(chunks)
    await emit_event(state["run_id"], "node.generate", {"text": answer})
    return {"answer": answer, "tokens_used": current_tokens()}


@traced_node("critic")
async def critic_node(state: AgentState) -> dict:
    nodes = _nodes(state)
    if not nodes.get("critic", True):
        return {"critic_verdict": "skipped"}
    cfg = await get_agent_config(UUID(state["user_id"]))
    max_revisions = int(cfg["limits"]["max_revisions"])
    verdict = await critique(
        user_message=state["user_message"],
        answer=state.get("answer") or "",
        context=_context_block(state),
        plan=state.get("plan") or "",
    )
    revision = int(state.get("revision") or 0)
    await emit_event(
        state["run_id"],
        "node.critic",
        {"accept": verdict["accept"], "notes": verdict["notes"], "revision": revision},
    )
    if verdict["accept"]:
        return {"critic_verdict": "accept", "critic_notes": verdict["notes"]}
    next_rev = revision + 1
    try:
        from app.core.metrics import CRITIC_REVISIONS

        CRITIC_REVISIONS.inc()
    except Exception:
        pass
    if next_rev >= max_revisions:
        return {
            "critic_verdict": "reject",
            "revision": next_rev,
            "critic_notes": verdict["notes"],
            "limit_reason": "critic.revisions",
        }
    return {
        "critic_verdict": "reject",
        "revision": next_rev,
        "critic_notes": verdict["notes"],
        "used_rag": False,
        "used_tool": False,
        "supervisor_hops": 0,
    }


def route_after_critic(state: AgentState) -> str:
    if state.get("limit_reason"):
        return "fail"
    if state.get("critic_verdict") == "reject":
        return "supervisor"
    return "write_memory"


async def fail_limit(state: AgentState) -> dict:
    reason = state.get("limit_reason") or "limit"
    await emit_event(state["run_id"], "limit.exceeded", {"reason": reason})
    run_uuid = UUID(state["run_id"])
    async with SessionLocal() as db:
        result = await db.execute(select(AgentRun).where(AgentRun.id == run_uuid))
        run = result.scalar_one_or_none()
        if run and run.status not in {"failed", "succeeded"}:
            run.status = "failed"
            run.error = reason[:2000]
            run.updated_at = datetime.now(timezone.utc)
            await db.commit()
    await emit_event(state["run_id"], "run.failed", {"error": reason, "reason": reason})
    try:
        from app.core.metrics import RUNS

        RUNS.labels(status="failed").inc()
    except Exception:
        pass
    return {}


async def write_memory(state: AgentState) -> dict:
    user_id = UUID(state["user_id"])
    tenant_id = UUID(state["tenant_id"])
    user_message = state["user_message"]
    answer = state.get("answer") or ""
    await append_turn(state["user_id"], state["conversation_id"], "user", user_message)
    if answer:
        await append_turn(state["user_id"], state["conversation_id"], "assistant", answer)
    async with SessionLocal() as db:
        await upsert_summary(
            db,
            user_id=user_id,
            tenant_id=tenant_id,
            content=f"User: {user_message[:400]}\nAssistant: {answer[:400]}",
        )
        for pref in extract_preferences(user_message):
            await add_preference(db, user_id=user_id, tenant_id=tenant_id, content=pref)
        await db.commit()
    await invalidate_memory_cache(str(user_id))
    return {}
