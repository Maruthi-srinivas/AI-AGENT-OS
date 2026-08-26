from __future__ import annotations

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from app.core.checkpointer import get_checkpointer
from app.core.config import settings
from app.graph.nodes import generate_node, load_memory, plan_node, rag_node, route_after_plan, tool_executor, write_memory
from app.graph.state import AgentState

_compiled = None


def build_graph():
    builder = StateGraph(AgentState)
    builder.add_node("load_memory", load_memory)
    builder.add_node("plan", plan_node)
    builder.add_node("rag", rag_node)
    builder.add_node("tools", tool_executor)
    builder.add_node("generate", generate_node)
    builder.add_node("write_memory", write_memory)
    builder.add_edge(START, "load_memory")
    builder.add_edge("load_memory", "plan")
    builder.add_conditional_edges(
        "plan",
        route_after_plan,
        {"rag": "rag", "tools": "tools", "generate": "generate"},
    )
    builder.add_edge("rag", "generate")
    builder.add_edge("tools", "generate")
    builder.add_edge("generate", "write_memory")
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
    graph = await get_compiled_graph()
    try:
        result = await graph.ainvoke(state, config=_config(thread_id))
    except Exception as exc:
        snapshot = await graph.aget_state(_config(thread_id))
        if _is_interrupted(snapshot) and type(exc).__name__ in {"GraphInterrupt", "NodeInterrupt"}:
            return (getattr(snapshot, "values", None) or {}), True
        raise
    snapshot = await graph.aget_state(_config(thread_id))
    return result, _is_interrupted(snapshot)


async def resume_graph(thread_id: str, approve: bool) -> tuple[AgentState, bool]:
    graph = await get_compiled_graph()
    try:
        result = await graph.ainvoke(Command(resume={"approve": approve}), config=_config(thread_id))
    except Exception as exc:
        snapshot = await graph.aget_state(_config(thread_id))
        if _is_interrupted(snapshot) and type(exc).__name__ in {"GraphInterrupt", "NodeInterrupt"}:
            return (getattr(snapshot, "values", None) or {}), True
        raise
    snapshot = await graph.aget_state(_config(thread_id))
    return result, _is_interrupted(snapshot)
