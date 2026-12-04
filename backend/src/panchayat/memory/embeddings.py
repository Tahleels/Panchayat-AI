"""Gemini embeddings (768-d, L2-normalized) with an offline hash fallback."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Literal, Protocol

from panchayat.config import Settings

TaskType = Literal["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY", "SEMANTIC_SIMILARITY"]


def normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))  # inputs are normalized


class Embedder(Protocol):
    async def embed(self, texts: list[str], task_type: TaskType) -> list[list[float]]: ...


class GeminiEmbedder:
    def __init__(self, settings: Settings) -> None:
        from google import genai

        self._client = genai.Client()
        self._model = settings.model_embed
        self._dims = settings.embed_dimensions

    async def embed(self, texts: list[str], task_type: TaskType) -> list[list[float]]:
        from google.genai import types

        out: list[list[float]] = []
        for i in range(0, len(texts), 100):  # API batch limit
            res = await self._client.aio.models.embed_content(
                model=self._model,
                contents=texts[i : i + 100],
                config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=self._dims),
            )
            # Truncated (non-3072) Gemini embeddings must be re-normalized before cosine search.
            out.extend(normalize(list(e.values or [])) for e in res.embeddings or [])
        return out


class HashEmbedder:
    """Bag-of-words feature hashing: semantically crude, but deterministic and good enough to
    exercise dedupe/recall logic offline (identical or near-identical text → high cosine)."""

    def __init__(self, dims: int = 768) -> None:
        self._dims = dims

    async def embed(self, texts: list[str], task_type: TaskType) -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.0] * self._dims
            for tok in re.findall(r"\w+", t.lower()):
                h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
                v[h % self._dims] += 1.0 if (h >> 64) & 1 else -1.0
            out.append(normalize(v))
        return out


def make_embedder(settings: Settings) -> Embedder:
    return HashEmbedder(settings.embed_dimensions) if settings.fake_llm else GeminiEmbedder(settings)
