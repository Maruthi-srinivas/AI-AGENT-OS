from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.embeddings import embed_texts
from app.models import Document


def rrf_score(rank: int, k: int = 60) -> float:
    return 1.0 / (k + rank)


async def hybrid_search(db: AsyncSession, user_id: UUID, query: str, top_k: int | None = None) -> list[dict]:
    k = top_k or settings.rag_top_k
    vectors = await embed_texts([query])
    query_vec = vectors[0]
    vec_sql = text(
        """
        SELECT e.id, e.content, d.filename,
               1 - (e.embedding <=> CAST(:qvec AS vector)) AS score
        FROM embeddings e
        JOIN documents d ON d.id = e.document_id
        WHERE d.user_id = :user_id AND d.status = 'ready'
        ORDER BY e.embedding <=> CAST(:qvec AS vector)
        LIMIT :lim
        """
    )
    fts_sql = text(
        """
        SELECT e.id, e.content, d.filename,
               ts_rank(e.tsv, plainto_tsquery('english', :q)) AS score
        FROM embeddings e
        JOIN documents d ON d.id = e.document_id
        WHERE d.user_id = :user_id AND d.status = 'ready'
          AND e.tsv @@ plainto_tsquery('english', :q)
        ORDER BY score DESC
        LIMIT :lim
        """
    )
    vec_vec = "[" + ",".join(str(x) for x in query_vec) + "]"
    vec_rows = (await db.execute(vec_sql, {"qvec": vec_vec, "user_id": user_id, "lim": k * 4})).mappings().all()
    fts_rows = (await db.execute(fts_sql, {"q": query, "user_id": user_id, "lim": k * 4})).mappings().all()
    fused: dict[str, dict] = {}
    for rank, row in enumerate(vec_rows):
        item = fused.setdefault(
            str(row["id"]),
            {"content": row["content"], "filename": row["filename"], "score": 0.0},
        )
        item["score"] += rrf_score(rank)
    for rank, row in enumerate(fts_rows):
        item = fused.setdefault(
            str(row["id"]),
            {"content": row["content"], "filename": row["filename"], "score": 0.0},
        )
        item["score"] += rrf_score(rank)
    ranked = sorted(fused.values(), key=lambda r: r["score"], reverse=True)
    return ranked[:k]


async def user_has_ready_docs(db: AsyncSession, user_id: UUID) -> bool:
    result = await db.execute(
        select(Document.id).where(Document.user_id == user_id, Document.status == "ready").limit(1)
    )
    return result.scalar_one_or_none() is not None
