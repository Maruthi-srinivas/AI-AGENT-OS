from uuid import UUID

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db
from app.core.mcp import get_allowlist, set_allowlist
from app.core.queue import get_arq_pool
from app.models import AgentRun, AuditEvent, User
from app.schemas import ApprovalRequest, ToolsUpdate


async def list_tools(user: User = Depends(get_current_user)) -> dict:
    tools = await get_allowlist(user.id)
    return {"tools": tools}


async def update_tools(
    body: ToolsUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    tools = await set_allowlist(db, user.id, user.tenant_id, body.tools)
    return {"tools": tools}


async def approve_run(
    run_id: UUID,
    body: ApprovalRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    result = await db.execute(select(AgentRun).where(AgentRun.id == run_id, AgentRun.user_id == user.id))
    run = result.scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if run.status != "awaiting_approval":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Run is not awaiting approval")
    run.status = "running"
    db.add(
        AuditEvent(
            tenant_id=user.tenant_id,
            user_id=user.id,
            action="tools.approve" if body.approve else "tools.deny",
            data={"run_id": str(run.id)},
        )
    )
    pool = await get_arq_pool()
    await db.commit()
    await pool.enqueue_job("resume_agent_job", str(run.id), body.approve)
    return {"run_id": str(run.id), "approve": body.approve}
