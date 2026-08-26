from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db
from app.core.events import emit_event
from app.core.queue import get_arq_pool
from app.models import AgentRun, Message, User
from app.schemas import ChatRequest, ChatResponse


async def chat(
    body: ChatRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatResponse:
    conversation_id = uuid4()
    if body.conversation_id:
        try:
            conversation_id = UUID(body.conversation_id)
        except ValueError:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid conversation_id")
    run = AgentRun(
        user_id=user.id,
        conversation_id=conversation_id,
        thread_id=None,
        input=body.content,
        status="queued",
    )
    db.add(
        Message(
            user_id=user.id,
            conversation_id=conversation_id,
            role="user",
            content=body.content,
        )
    )
    db.add(run)
    await db.flush()
    run.thread_id = run.id
    await db.commit()
    await db.refresh(run)
    await emit_event(str(run.id), "run.queued", {"run_id": str(run.id)})
    pool = await get_arq_pool()
    await pool.enqueue_job("run_agent_job", str(run.id))
    return ChatResponse(run_id=str(run.id), conversation_id=str(conversation_id))
