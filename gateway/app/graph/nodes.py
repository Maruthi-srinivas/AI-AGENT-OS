from datetime import datetime, timezone
from uuid import UUID

from langgraph.types import interrupt
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.events import emit_event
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
from app.graph.planner import make_plan
from app.graph.state import AgentState
from app.models import AgentRun, Memory


def _context_block(state: AgentState) -> str:
    parts = []
    memories = state.get("memories_text") or ""
    turns = state.get("turns_text") or ""
    rag = state.get("rag_context") or ""
    tool_result = state.get("tool_result") or ""
    if memories:
        parts.append(f"Long-term memory:\n{memories}")
    if turns:
        parts.append(f"Recent turns:\n{turns}")
    if rag:
        parts.append(f"Retrieved documents:\n{rag}")
    if tool_result:
        parts.append(f"Tool result:\n{tool_result}")
    return "\n\n".join(parts)


async def load_memory(state: AgentState) -> dict:
    user_id = UUID(state["user_id"])
    async with SessionLocal() as db:
        memories: list[Memory] = await list_memories(db, user_id)
    memories_text = "\n".join(f"- ({m.kind}) {m.content}" for m in memories)
    turns = await load_turns(state["user_id"], state["conversation_id"])
    return {
        "memories_text": memories_text,
        "turns_text": turns_as_text(turns),
    }


async def plan_node(state: AgentState) -> dict:
    planned = await make_plan(state["user_message"], _context_block(state))
    await emit_event(state["run_id"], "node.plan", {"text": planned["text"], "need_rag": planned["need_rag"], "need_tool": planned["need_tool"]})
    return {
        "plan": planned["text"],
        "need_rag": planned["need_rag"],
        "need_tool": planned["need_tool"],
        "tool": planned.get("tool"),
        "tool_args": planned.get("tool_args") or {},
        "mutating": planned["mutating"],
    }


def route_after_plan(state: AgentState) -> str:
    if state.get("need_tool"):
        return "tools"
    if state.get("need_rag"):
        return "rag"
    return "generate"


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
    return {"rag_context": context}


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
        return {"tool_result": msg}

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
            return {"tool_result": msg}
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
        return {"tool_result": output}
    except Exception as exc:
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
        return {"tool_result": msg}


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
            "Honor long-term memory, retrieved documents, and tool results. Be concise."
        ),
        user=user,
    ):
        chunks.append(token)
        await emit_event(state["run_id"], "token.delta", {"text": token})
    answer = "".join(chunks)
    await emit_event(state["run_id"], "node.generate", {"text": answer})
    return {"answer": answer}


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
