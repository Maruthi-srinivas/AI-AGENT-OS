from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db
from app.core.memory import list_memories
from app.models import User
from app.schemas import MemoryItem


async def get_memory(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[MemoryItem]:
    rows = await list_memories(db, user.id)
    return [
        MemoryItem(id=str(row.id), kind=row.kind, content=row.content)
        for row in rows
    ]
