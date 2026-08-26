import asyncio
import logging
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4

from pypdf import PdfReader
from sqlalchemy import select, text
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.embeddings import chunk_text, embed_texts
from app.core.events import emit_event
from app.core.minio_client import get_bytes
from app.graph.builder import invoke_graph, resume_graph
from app.core.telemetry import node_span
from app.models import AgentRun, Document, Message, User

logger = logging.getLogger("gateway.worker")


async def _finish_run(run_id: str, result_state: dict, interrupted: bool) -> None:
    run_uuid = UUID(run_id)
    if interrupted:
        async with SessionLocal() as db:
            run_result = await db.execute(select(AgentRun).where(AgentRun.id == run_uuid))
            run = run_result.scalar_one_or_none()
            if run and run.status != "awaiting_approval":
                run.status = "awaiting_approval"
                run.updated_at = datetime.now(timezone.utc)
                await db.commit()
        return
    reason = result_state.get("limit_reason")
    async with SessionLocal() as db:
        run_result = await db.execute(select(AgentRun).where(AgentRun.id == run_uuid))
        run = run_result.scalar_one()
        if run.status == "failed":
            return
        if reason:
            run.status = "failed"
            run.error = str(reason)[:2000]
            run.updated_at = datetime.now(timezone.utc)
            await db.commit()
            await emit_event(run_id, "run.failed", {"error": reason, "reason": reason})
            try:
                from app.core.metrics import RUNS

                RUNS.labels(status="failed").inc()
            except Exception:
                pass
            return
        run.status = "succeeded"
        run.error = None
        run.updated_at = datetime.now(timezone.utc)
        answer = result_state.get("answer") or ""
        db.add(
            Message(
                user_id=run.user_id,
                conversation_id=run.conversation_id,
                role="assistant",
                content=answer,
            )
        )
        await db.commit()
    await emit_event(run_id, "run.completed", {"answer": answer})
    try:
        from app.core.metrics import RUNS

        RUNS.labels(status="succeeded").inc()
    except Exception:
        pass


async def run_agent_job(ctx: dict, run_id: str) -> None:
    run_uuid = UUID(run_id)
    async with SessionLocal() as db:
        result = await db.execute(select(AgentRun).where(AgentRun.id == run_uuid))
        run = result.scalar_one_or_none()
        if run is None:
            logger.error("run missing %s", run_id)
            return
        if run.status in {"succeeded", "awaiting_approval"}:
            return
        user_result = await db.execute(
            select(User).options(selectinload(User.tenant)).where(User.id == run.user_id)
        )
        user = user_result.scalar_one()
        run.status = "running"
        run.updated_at = datetime.now(timezone.utc)
        await db.commit()
        user_id = str(run.user_id)
        tenant_id = str(user.tenant_id)
        conversation_id = str(run.conversation_id) if run.conversation_id else run_id
        user_message = run.input or ""
        thread_id = str(run.thread_id or run.id)

    await emit_event(run_id, "run.started", {"run_id": run_id})
    try:
        with node_span("run"):
            result_state, interrupted = await asyncio.wait_for(
                invoke_graph(
                    {
                        "run_id": run_id,
                        "user_id": user_id,
                        "tenant_id": tenant_id,
                        "conversation_id": conversation_id,
                        "user_message": user_message,
                        "revision": 0,
                        "supervisor_hops": 0,
                        "used_rag": False,
                        "used_tool": False,
                        "tokens_used": 0,
                        "started_at": datetime.now(timezone.utc).isoformat(),
                    },
                    thread_id=thread_id,
                ),
                timeout=settings.graph_timeout_seconds,
            )
        await _finish_run(run_id, result_state, interrupted)
    except TimeoutError:
        logger.exception("run timed out %s", run_id)
        async with SessionLocal() as db:
            run_result = await db.execute(select(AgentRun).where(AgentRun.id == run_uuid))
            run = run_result.scalar_one_or_none()
            if run:
                run.status = "failed"
                run.error = "run.time"
                run.updated_at = datetime.now(timezone.utc)
                await db.commit()
        await emit_event(run_id, "limit.exceeded", {"reason": "run.time"})
        await emit_event(run_id, "run.failed", {"error": "run.time", "reason": "run.time"})
        return
    except Exception as exc:
        logger.exception("run failed %s", run_id)
        async with SessionLocal() as db:
            run_result = await db.execute(select(AgentRun).where(AgentRun.id == run_uuid))
            run = run_result.scalar_one_or_none()
            if run:
                run.status = "failed"
                run.error = str(exc)[:2000]
                run.updated_at = datetime.now(timezone.utc)
                await db.commit()
        await emit_event(run_id, "run.failed", {"error": str(exc)})
        raise


async def resume_agent_job(ctx: dict, run_id: str, approve: bool) -> None:
    run_uuid = UUID(run_id)
    async with SessionLocal() as db:
        result = await db.execute(select(AgentRun).where(AgentRun.id == run_uuid))
        run = result.scalar_one_or_none()
        if run is None:
            return
        thread_id = str(run.thread_id or run.id)
        run.status = "running"
        run.updated_at = datetime.now(timezone.utc)
        await db.commit()
    try:
        result_state, interrupted = await asyncio.wait_for(
            resume_graph(thread_id, approve),
            timeout=settings.graph_timeout_seconds,
        )
        await _finish_run(run_id, result_state, interrupted)
    except Exception as exc:
        logger.exception("resume failed %s", run_id)
        async with SessionLocal() as db:
            run_result = await db.execute(select(AgentRun).where(AgentRun.id == run_uuid))
            run = run_result.scalar_one_or_none()
            if run:
                run.status = "failed"
                run.error = str(exc)[:2000]
                await db.commit()
        await emit_event(run_id, "run.failed", {"error": str(exc)})
        raise


def _pdf_text(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    parts = []
    for page in reader.pages:
        parts.append(page.extract_text() or "")
    return "\n".join(parts).strip()


def _write_sandbox(filename: str, text: str) -> None:
    root = Path(settings.sandbox_path)
    try:
        root.mkdir(parents=True, exist_ok=True)
        (root / "README.md").write_text("AI Agent OS sandbox. Uploaded extracts land here.\n", encoding="utf-8")
        safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in filename)
        (root / f"{safe}.txt").write_text(text[:8000], encoding="utf-8")
    except OSError:
        logger.warning("sandbox not writable at %s", root)


async def ingest_document(ctx: dict, document_id: str) -> None:
    doc_uuid = UUID(document_id)
    async with SessionLocal() as db:
        result = await db.execute(select(Document).where(Document.id == doc_uuid))
        doc = result.scalar_one_or_none()
        if doc is None:
            return
        key = doc.minio_key
        filename = doc.filename
    try:
        data = get_bytes(key)
        extracted = ""
        if filename.lower().endswith(".pdf"):
            try:
                extracted = _pdf_text(data)
            except Exception:
                logger.warning("pdf parse failed for %s, using raw bytes", filename)
        if not extracted.strip():
            extracted = data.decode("utf-8", errors="ignore")
        chunks = chunk_text(extracted)
        if not chunks:
            raise ValueError("no text extracted")
        vectors = await embed_texts(chunks)
        async with SessionLocal() as db:
            for index, (content, vector) in enumerate(zip(chunks, vectors, strict=True)):
                vec_str = "[" + ",".join(str(x) for x in vector) + "]"
                await db.execute(
                    text(
                        """
                        INSERT INTO embeddings (id, document_id, chunk_index, content, embedding)
                        VALUES (:id, :document_id, :chunk_index, :content, CAST(:embedding AS vector))
                        """
                    ),
                    {
                        "id": uuid4(),
                        "document_id": doc_uuid,
                        "chunk_index": index,
                        "content": content,
                        "embedding": vec_str,
                    },
                )
            await db.execute(
                text("UPDATE embeddings SET tsv = to_tsvector('english', content) WHERE document_id = :id"),
                {"id": doc_uuid},
            )
            doc_row = await db.execute(select(Document).where(Document.id == doc_uuid))
            stored = doc_row.scalar_one()
            stored.status = "ready"
            stored.error = None
            stored.updated_at = datetime.now(timezone.utc)
            await db.commit()
        _write_sandbox(filename, extracted)
    except Exception as exc:
        logger.exception("ingest failed %s", document_id)
        async with SessionLocal() as db:
            doc_row = await db.execute(select(Document).where(Document.id == doc_uuid))
            stored = doc_row.scalar_one_or_none()
            if stored:
                stored.status = "failed"
                stored.error = str(exc)[:2000]
                stored.updated_at = datetime.now(timezone.utc)
                await db.commit()
        raise
