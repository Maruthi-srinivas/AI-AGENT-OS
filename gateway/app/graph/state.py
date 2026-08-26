from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    run_id: str
    user_id: str
    tenant_id: str
    conversation_id: str
    user_message: str
    memories_text: str
    turns_text: str
    plan: str
    need_rag: bool
    need_tool: bool
    tool: str | None
    tool_args: dict[str, Any]
    mutating: bool
    rag_context: str
    tool_result: str
    answer: str
    revision: int
    supervisor_hops: int
    used_rag: bool
    used_tool: bool
    tokens_used: int
    critic_notes: str
    critic_verdict: str
    limit_reason: str
    started_at: str
    nodes_enabled: dict[str, bool]
