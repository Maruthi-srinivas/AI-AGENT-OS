from __future__ import annotations

import hashlib
import math

import httpx

from app.core.config import settings
from app.core.llm import use_mock_llm

DIM = 1536


def mock_embedding(text: str, dim: int = DIM) -> list[float]:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    values: list[float] = []
    seed = digest
    while len(values) < dim:
        for b in seed:
            values.append(((b / 255.0) * 2.0) - 1.0)
            if len(values) >= dim:
                break
        seed = hashlib.sha256(seed).digest()
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values[:dim]]


def chunk_text(text: str, size: int = 1800, overlap: int = 200) -> list[str]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(start + size, len(cleaned))
        chunks.append(cleaned[start:end])
        if end == len(cleaned):
            break
        start = max(end - overlap, start + 1)
    return chunks


async def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    if await use_mock_llm():
        return [mock_embedding(t, settings.embedding_dimensions) for t in texts]
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            f"{settings.openrouter_base_url}/embeddings",
            headers={
                "Authorization": f"Bearer {settings.openrouter_api_key}",
                "HTTP-Referer": "http://localhost:8080",
                "X-Title": "AI Agent OS",
            },
            json={"model": settings.openrouter_embedding_model, "input": texts},
        )
        response.raise_for_status()
        payload = response.json()
        items = sorted(payload["data"], key=lambda row: row["index"])
        return [item["embedding"] for item in items]
