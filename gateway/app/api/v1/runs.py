import json
import time
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import SessionLocal, get_db
from app.core.events import run_stream_key
from app.core.redis import redis
from app.models import AgentRun, User
from app.schemas import RunResponse


async def get_run(
    run_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RunResponse:
    result = await db.execute(select(AgentRun).where(AgentRun.id == run_id, AgentRun.user_id == user.id))
    run = result.scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return RunResponse(
        id=str(run.id),
        status=run.status,
        conversation_id=str(run.conversation_id) if run.conversation_id else None,
        input=run.input,
        error=run.error,
    )


async def run_events(
    run_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    result = await db.execute(select(AgentRun).where(AgentRun.id == run_id, AgentRun.user_id == user.id))
    run = result.scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")

    async def gen():
        key = run_stream_key(str(run_id))
        last_id = "0-0"
        deadline = time.time() + 180
        while time.time() < deadline:
            entries = await redis.xread({key: last_id}, block=5000, count=50)
            if not entries:
                async with SessionLocal() as probe:
                    status_row = await probe.execute(select(AgentRun.status).where(AgentRun.id == run_id))
                    current = status_row.scalar_one_or_none()
                if current in {"succeeded", "failed", "cancelled"}:
                    yield f"event: run.{current}\ndata: {json.dumps({'status': current})}\n\n"
                    return
                if current == "awaiting_approval":
                    yield f"event: run.awaiting_approval\ndata: {json.dumps({'status': current})}\n\n"
                    return
                continue
            for _name, messages in entries:
                for msg_id, fields in messages:
                    last_id = msg_id
                    event = fields["event"]
                    data = fields["data"]
                    yield f"event: {event}\ndata: {data}\n\n"
                    if event in {"run.completed", "run.failed"}:
                        return
        yield 'event: run.failed\ndata: {"error":"timeout waiting for events"}\n\n'

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
