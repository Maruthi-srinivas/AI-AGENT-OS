from uuid import uuid4

from fastapi import Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db
from app.core.minio_client import put_bytes
from app.core.queue import get_arq_pool
from app.models import AuditEvent, Document, User
from app.schemas import DocumentItem


async def upload_document(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DocumentItem:
    data = await file.read()
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty file")
    filename = file.filename or "upload.bin"
    key = f"{user.id}/{uuid4()}/{filename}"
    put_bytes(key, data, file.content_type or "application/octet-stream")
    doc = Document(
        user_id=user.id,
        tenant_id=user.tenant_id,
        filename=filename,
        content_type=file.content_type or "application/octet-stream",
        minio_key=key,
        status="pending",
    )
    db.add(doc)
    db.add(
        AuditEvent(
            tenant_id=user.tenant_id,
            user_id=user.id,
            action="documents.upload",
            data={"filename": filename},
        )
    )
    await db.commit()
    await db.refresh(doc)
    pool = await get_arq_pool()
    await pool.enqueue_job("ingest_document", str(doc.id))
    return DocumentItem(
        id=str(doc.id),
        filename=doc.filename,
        status=doc.status,
        error=doc.error,
    )


async def list_documents(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DocumentItem]:
    db.add(
        AuditEvent(
            tenant_id=user.tenant_id,
            user_id=user.id,
            action="documents.list",
            data={},
        )
    )
    await db.commit()
    result = await db.execute(
        select(Document).where(Document.user_id == user.id).order_by(Document.created_at.desc())
    )
    rows = result.scalars().all()
    return [
        DocumentItem(id=str(d.id), filename=d.filename, status=d.status, error=d.error)
        for d in rows
    ]
