"""Gemini embeddings (768-d, L2-normalized) with persistent SQLite caching and hash fallback."""

from __future__ import annotations

import hashlib
import logging
import math
import re
from typing import Literal, Protocol

from panchayat.agents.ledger import current_telemetry, get_ledger
from panchayat.agents.models import QuotaInfo, is_overloaded, is_quota_error, limiter_for, quota_board
from panchayat.config import Settings

log = logging.getLogger(__name__)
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
        self._rpm = max(10, settings.model_rpm * 2)
        self._simulate_429 = settings.simulate_gemini_429
        self._ledger = get_ledger(settings.effective_cache_db_path())
        self._fallback = HashEmbedder(self._dims)

    async def embed(self, texts: list[str], task_type: TaskType) -> list[list[float]]:
        from google.genai import types

        if not texts:
            return []

        telemetry = current_telemetry()
        cached: list[list[float] | None] = [
            self._ledger.get_embedding(self._model, task_type, t) for t in texts
        ]
        missing_idx = [i for i, v in enumerate(cached) if v is None]
        if telemetry is not None and len(missing_idx) < len(texts):
            telemetry.record_cache_hit(len(texts) - len(missing_idx))
        if not missing_idx:
            return [v for v in cached if v is not None]

        if self._simulate_429 or not quota_board.available(self._model):
            if telemetry is not None and self._simulate_429:
                telemetry.record_failover(self._model, "hash-embedder", "429 simulated")
            fallback_vecs = await self._fallback.embed([texts[i] for i in missing_idx], task_type)
            for idx, vec in zip(missing_idx, fallback_vecs, strict=True):
                cached[idx] = vec
            return [v for v in cached if v is not None]

        missing_texts = [texts[i] for i in missing_idx]
        computed: list[list[float]] = []
        try:
            for i in range(0, len(missing_texts), 100):  # API batch limit
                await limiter_for(self._model, self._rpm).acquire()
                self._ledger.record_request(self._model)
                res = await self._client.aio.models.embed_content(
                    model=self._model,
                    contents=missing_texts[i : i + 100],
                    config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=self._dims),
                )
                # Truncated (non-3072) Gemini embeddings must be re-normalized before cosine search.
                computed.extend(normalize(list(e.values or [])) for e in res.embeddings or [])
            if len(computed) != len(missing_texts):
                raise RuntimeError("embedding count mismatch")
            if telemetry is not None:
                telemetry.record_embed_call(max(1, (len(missing_texts) + 99) // 100))
            for idx, text, vec in zip(missing_idx, missing_texts, computed, strict=True):
                self._ledger.put_embedding(self._model, task_type, text, vec)
                cached[idx] = vec
        except Exception as exc:  # noqa: BLE001 — any embed API failure degrades to HashEmbedder
            if is_quota_error(exc):
                info = QuotaInfo(exc)
                quota_board.block(
                    self._model,
                    3600.0 if info.daily else min(info.retry_after or 120.0, 300.0),
                    daily=info.daily,
                    reason=str(exc),
                )
            elif is_overloaded(exc):
                quota_board.block(self._model, 60.0, reason="503 overloaded")
            log.warning("embedding fallback to HashEmbedder (%s): %s", self._model, exc)
            if telemetry is not None:
                telemetry.record_failover(self._model, "hash-embedder", type(exc).__name__)
            fallback_vecs = await self._fallback.embed(missing_texts, task_type)
            for idx, vec in zip(missing_idx, fallback_vecs, strict=True):
                cached[idx] = vec
        return [v for v in cached if v is not None]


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
