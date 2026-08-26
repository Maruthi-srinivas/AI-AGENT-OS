from __future__ import annotations

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from app.core.checkpointer import get_checkpointer
from app.core.config import settings
from app.core.usage import bind_usage, current_tokens
from app.graph.nodes import (
    critic_node,
    fail_limit,
    generate_node,
    load_memory,
    rag_node,
    route_after_critic,
    route_supervisor,
    supervisor,
    tool_executor,
    write_memory,
)
from app.graph.state import AgentState

_compiled = None


def build_graph():
    builder = StateGraph(AgentState)
    builder.add_node("load_memory", load_memory)
    builder.add_node("supervisor", supervisor)
    builder.add_node("rag", rag_node)
    builder.add_node("tools", tool_executor)
    builder.add_node("generate", generate_node)
    builder.add_node("critic", critic_node)
    builder.add_node("fail", fail_limit)
    builder.add_node("write_memory", write_memory)
    builder.add_edge(START, "load_memory")
    builder.add_edge("load_memory", "supervisor")
    builder.add_conditional_edges(
        "supervisor",
        route_supervisor,
        {"rag": "rag", "tools": "tools", "generate": "generate", "fail": "fail"},
    )
    builder.add_edge("rag", "supervisor")
    builder.add_edge("tools", "supervisor")
    builder.add_edge("generate", "critic")
    builder.add_conditional_edges(
        "critic",
        route_after_critic,
        {"supervisor": "supervisor", "write_memory": "write_memory", "fail": "fail"},
    )
    builder.add_edge("fail", END)
    builder.add_edge("write_memory", END)
    return builder


async def get_compiled_graph():
    global _compiled
    if _compiled is None:
        checkpointer = await get_checkpointer()
        _compiled = build_graph().compile(checkpointer=checkpointer)
    return _compiled


def _config(thread_id: str) -> dict:
    return {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": settings.graph_recursion_limit,
    }


def _is_interrupted(snapshot) -> bool:
    tasks = getattr(snapshot, "tasks", None) or ()
    for task in tasks:
        if getattr(task, "interrupts", None):
            return True
    nxt = getattr(snapshot, "next", None) or ()
    return bool(nxt)


async def invoke_graph(state: AgentState, thread_id: str) -> tuple[AgentState, bool]:
    bind_usage(state.get("user_id"), int(state.get("tokens_used") or 0))
    graph = await get_compiled_graph()
    try:
        result = await graph.ainvoke(state, config=_config(thread_id))
    except Exception as exc:
        snapshot = await graph.aget_state(_config(thread_id))
        if _is_interrupted(snapshot) and type(exc).__name__ in {"GraphInterrupt", "NodeInterrupt"}:
            return (getattr(snapshot, "values", None) or {}), True
        if type(exc).__name__ == "GraphRecursionError":
            values = dict(getattr(snapshot, "values", None) or state)
            values["limit_reason"] = "graph.recursion"
            values["tokens_used"] = current_tokens()
            return values, False
        raise
    snapshot = await graph.aget_state(_config(thread_id))
    if isinstance(result, dict):
        result["tokens_used"] = current_tokens()
    return result, _is_interrupted(snapshot)


async def resume_graph(thread_id: str, approve: bool) -> tuple[AgentState, bool]:
    graph = await get_compiled_graph()
    snapshot = await graph.aget_state(_config(thread_id))
    values = getattr(snapshot, "values", None) or {}
    bind_usage(values.get("user_id") if isinstance(values, dict) else None, int((values or {}).get("tokens_used") or 0))
    try:
        result = await graph.ainvoke(Command(resume={"approve": approve}), config=_config(thread_id))
    except Exception as exc:
        snapshot = await graph.aget_state(_config(thread_id))
        if _is_interrupted(snapshot) and type(exc).__name__ in {"GraphInterrupt", "NodeInterrupt"}:
            return (getattr(snapshot, "values", None) or {}), True
        if type(exc).__name__ == "GraphRecursionError":
            rec = dict(getattr(snapshot, "values", None) or {})
            rec["limit_reason"] = "graph.recursion"
            return rec, False
        raise
    snapshot = await graph.aget_state(_config(thread_id))
    return result, _is_interrupted(snapshot)
