"""Vector store port over Firestore Vector Search (cosine), with an in-memory twin for dev/tests.

Equality pre-filters (``scope``, ``owner_uid``) run inside the vector query and need the composite
vector indexes in ``infra/firestore.indexes.json``. Expiry is post-filtered in code to keep the indexes small.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol

from .embeddings import cosine

Hit = tuple[dict[str, Any], float]  # (document, cosine similarity in [-1, 1])


class VectorStore(Protocol):
    async def upsert(self, collection: str, doc_id: str, doc: dict[str, Any], embedding: list[float]) -> None: ...
    async def get(self, collection: str, doc_id: str) -> dict[str, Any] | None: ...
    async def is_empty(self, collection: str) -> bool: ...
    async def nearest(
        self, collection: str, vector: list[float], *, limit: int, filters: dict[str, Any], min_similarity: float
    ) -> list[Hit]: ...


def _alive(doc: dict[str, Any]) -> bool:
    exp = doc.get("expires_at")
    if exp is None:
        return True
    if isinstance(exp, str):
        exp = datetime.fromisoformat(exp)
    return exp > datetime.now(UTC)


class InMemoryVectorStore:
    def __init__(self) -> None:
        self._data: dict[str, dict[str, tuple[dict[str, Any], list[float]]]] = {}

    async def upsert(self, collection: str, doc_id: str, doc: dict[str, Any], embedding: list[float]) -> None:
        self._data.setdefault(collection, {})[doc_id] = (doc, embedding)

    async def get(self, collection: str, doc_id: str) -> dict[str, Any] | None:
        item = self._data.get(collection, {}).get(doc_id)
        return item[0] if item else None

    async def is_empty(self, collection: str) -> bool:
        return not self._data.get(collection)

    async def nearest(
        self, collection: str, vector: list[float], *, limit: int, filters: dict[str, Any], min_similarity: float
    ) -> list[Hit]:
        hits = [
            (doc, cosine(vector, emb))
            for doc, emb in self._data.get(collection, {}).values()
            if all(doc.get(k) == v for k, v in filters.items()) and _alive(doc)
        ]
        hits = [h for h in hits if h[1] >= min_similarity]
        return sorted(hits, key=lambda h: h[1], reverse=True)[:limit]


class FirestoreVectorStore:
    def __init__(self, db: Any) -> None:  # google.cloud.firestore.AsyncClient
        self._db = db

    async def upsert(self, collection: str, doc_id: str, doc: dict[str, Any], embedding: list[float]) -> None:
        from google.cloud.firestore_v1.vector import Vector

        await self._db.collection(collection).document(doc_id).set({**doc, "embedding": Vector(embedding)})

    async def get(self, collection: str, doc_id: str) -> dict[str, Any] | None:
        snap = await self._db.collection(collection).document(doc_id).get()
        if not snap.exists:
            return None
        data = snap.to_dict()
        data.pop("embedding", None)
        return data

    async def is_empty(self, collection: str) -> bool:
        return False

    async def nearest(
        self, collection: str, vector: list[float], *, limit: int, filters: dict[str, Any], min_similarity: float
    ) -> list[Hit]:
        from google.cloud.firestore_v1.base_vector_query import DistanceMeasure
        from google.cloud.firestore_v1.vector import Vector

        q: Any = self._db.collection(collection)
        for k, v in filters.items():
            q = q.where(k, "==", v)
        vq = q.find_nearest(
            vector_field="embedding",
            query_vector=Vector(vector),
            distance_measure=DistanceMeasure.COSINE,
            limit=limit * 2,  # head-room for expiry post-filter
            distance_result_field="_distance",
            distance_threshold=1.0 - min_similarity,  # cosine distance = 1 − similarity
        )
        hits: list[Hit] = []
        async for snap in vq.stream():
            d = snap.to_dict()
            d.pop("embedding", None)
            sim = 1.0 - float(d.pop("_distance", 1.0))
            if _alive(d):
                hits.append((d, sim))
        return hits[:limit]
