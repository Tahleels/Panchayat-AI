"""Grounded citation tracking (STORM-style global [n] references).

Citations are built ONLY from Gemini ``groundingMetadata`` chunks. The model refers to evidence by its
local index; :class:`CitationRegistry` maps those to session-global refs, de-duplicating by URL, so the
same source has one number across the whole debate and the final report.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from panchayat.contracts.arguments import Evidence


def extract_evidence(grounding_metadata: Any) -> list[Evidence]:
    """Turn one response's grounding metadata into a local, 1-based evidence list."""
    return _extract(grounding_metadata)[0]


def _extract(grounding_metadata: Any) -> tuple[list[Evidence], dict[int, int]]:
    """Evidence list plus the grounding-chunk index → local ref mapping."""
    if grounding_metadata is None:
        return [], {}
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
    chunk_ref: dict[int, int] = {}
    for i, ch in enumerate(chunks):
        web = getattr(ch, "web", None)
        if not web or not getattr(web, "uri", None):
            continue
        snippet, conf = snippets.get(i, (None, None))
        chunk_ref[i] = len(out) + 1
        out.append(
            Evidence(
                ref=len(out) + 1,
                url=web.uri,
                title=getattr(web, "title", None) or getattr(web, "domain", None) or web.uri,
                snippet=snippet,
                support_confidence=conf,
            )
        )
    return out, chunk_ref


def _norm(text: str) -> str:
    return re.sub(r"[^0-9a-z]+", " ", text.lower()).strip()


def _overlaps(segment: str, text: str) -> bool:
    a, b = _norm(segment), _norm(text)
    if len(a) < 12 or len(b) < 12:
        return False
    if a in b or b in a:
        return True
    ta, tb = set(a.split()), set(b.split())
    return len(ta & tb) / max(1, min(len(ta), len(tb))) >= 0.6


def _cited_items(node: Any) -> list[BaseModel]:
    """Every sub-model carrying ``evidence_refs`` (claims, verdicts), depth-first."""
    found: list[BaseModel] = []
    if isinstance(node, BaseModel):
        if "evidence_refs" in type(node).model_fields:
            found.append(node)
        for name in type(node).model_fields:
            found.extend(_cited_items(getattr(node, name)))
    elif isinstance(node, list):
        for item in node:
            found.extend(_cited_items(item))
    return found


def bind_by_supports(draft: BaseModel, grounding_metadata: Any) -> list[Evidence]:
    """Single-call turns: attach sources to each claim from Gemini's own grounding supports.

    A support says "this span of the answer is backed by chunks i, j". Any claim (or verdict rationale)
    whose text overlaps a supported span gets those chunks as ``evidence_refs``. Nothing is guessed:
    a claim with no supported span keeps no citation.
    """
    evidence, chunk_ref = _extract(grounding_metadata)
    supports = getattr(grounding_metadata, "grounding_supports", None) or []
    spans = [
        (getattr(getattr(s, "segment", None), "text", "") or "", getattr(s, "grounding_chunk_indices", None) or [])
        for s in supports
    ]
    for item in _cited_items(draft):
        text = getattr(item, "text", None) or getattr(item, "rationale", None) or ""
        refs = {chunk_ref[i] for seg, idx in spans if _overlaps(seg, text) for i in idx if i in chunk_ref}
        item.evidence_refs = sorted(refs)  # type: ignore[attr-defined]
    return evidence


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
