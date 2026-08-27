from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db
from app.core.limits import get_agent_config, save_agent_config
from app.models import AuditEvent, User
from app.schemas import AgentConfigUpdate


async def get_agent(user: User = Depends(get_current_user)) -> dict:
    return await get_agent_config(user.id)


async def update_agent(
    body: AgentConfigUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    db.add(
        AuditEvent(
            tenant_id=user.tenant_id,
            user_id=user.id,
            action="agent.update",
            data={"nodes": body.nodes, "tools": body.tools, "limits": body.limits},
        )
    )
    return await save_agent_config(
        db,
        user.id,
        user.tenant_id,
        nodes=body.nodes,
        tools=body.tools,
        limits=body.limits,
    )
