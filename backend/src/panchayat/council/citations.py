"""Grounded citation tracking (STORM-style global [n] references).

Citations are built ONLY from Gemini ``groundingMetadata`` chunks. The model refers to evidence by its
local index; :class:`CitationRegistry` maps those to session-global refs, de-duplicating by URL, so the
same source has one number across the whole debate and the final report.
"""

from __future__ import annotations

from typing import Any

from panchayat.contracts.arguments import Evidence


def extract_evidence(grounding_metadata: Any) -> list[Evidence]:
    """Turn one response's grounding metadata into a local, 1-based evidence list."""
    if grounding_metadata is None:
        return []
    chunks = getattr(grounding_metadata, "grounding_chunks", None) or []
    supports = getattr(grounding_metadata, "grounding_supports", None) or []

    snippets: dict[int, tuple[str, float | None]] = {}
    for s in supports:
        seg = getattr(s, "segment", None)
        text = getattr(seg, "text", None) if seg else None
        scores = getattr(s, "confidence_scores", None) or []
        for pos, idx in enumerate(getattr(s, "grounding_chunk_indices", None) or []):
            if text and idx not in snippets:
                snippets[idx] = (text, scores[pos] if pos < len(scores) else None)

    out: list[Evidence] = []
    for i, ch in enumerate(chunks):
        web = getattr(ch, "web", None)
        if not web or not getattr(web, "uri", None):
            continue
        snippet, conf = snippets.get(i, (None, None))
        out.append(
            Evidence(
                ref=len(out) + 1,
                url=web.uri,
                title=getattr(web, "title", None) or getattr(web, "domain", None) or web.uri,
                snippet=snippet,
                support_confidence=conf,
            )
        )
    return out


def evidence_block(evidence: list[Evidence]) -> str:
    if not evidence:
        return "(no evidence retrieved)"
    lines = []
    for e in evidence:
        line = f"[{e.ref}] {e.title}"
        if e.snippet:
            line += f" — \"{e.snippet[:280]}\""
        lines.append(line)
    return "\n".join(lines)


class CitationRegistry:
    """Session-global citation numbering, persisted inside the Blackboard's ``evidence_pool``."""

    def __init__(self, pool: list[Evidence]):
        self._pool = pool
        self._by_url = {e.url: e for e in pool}

    @property
    def pool(self) -> list[Evidence]:
        return self._pool

    def register(self, local: list[Evidence]) -> dict[int, Evidence]:
        """Add a turn's local evidence; return local index → global Evidence."""
        mapping: dict[int, Evidence] = {}
        for e in local:
            existing = self._by_url.get(e.url)
            if existing is None:
                existing = e.model_copy(update={"ref": len(self._pool) + 1})
                self._pool.append(existing)
                self._by_url[e.url] = existing
            mapping[e.ref] = existing
        return mapping

    @staticmethod
    def bind(refs: list[int], mapping: dict[int, Evidence]) -> list[Evidence]:
        """Resolve model-supplied indexes; unknown indexes are dropped (never trusted)."""
        seen: set[int] = set()
        out = []
        for r in refs:
            ev = mapping.get(r)
            if ev is not None and ev.ref not in seen:
                seen.add(ev.ref)
                out.append(ev)
        return out
