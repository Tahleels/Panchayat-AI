"""Long-term semantic memory, Mem0-style: extract → search → decide (ADD / UPDATE / NOOP) → write.

Differences from Mem0, on purpose:
* **Extraction needs no LLM call.** The debate already produced typed, fact-checked claims, so candidates
  are the ``verified`` claims from the blackboard ledger. User interjections are never stored as facts.
* **Quality gate.** A session is committed only if its evidence coverage and verified ratio pass thresholds.
* **Scoping.** ``public``/``unlisted`` sessions feed shared memory; ``private`` ones write to the owner's
  namespace (``scope='user'``), so private questions never surface for other users.
* **Two record types.** ``memories`` (atomic findings, deduplicated) and ``precedents`` (the
  debate-synthesis cache that powers instant replay of near-duplicate questions).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Literal

from panchayat.config import Settings
from panchayat.contracts.arguments import Claim, Evidence
from panchayat.contracts.council import Blackboard, utcnow
from panchayat.contracts.memory import (
    VOLATILITY_TTL,
    MemoryDecision,
    MemoryRecord,
    PrecedentDoc,
    Scope,
    Volatility,
)
from panchayat.contracts.report import TradeOffReport

from .embeddings import Embedder
from .store import VectorStore

MEMORIES = "memories"
PRECEDENTS = "precedents"
PRECEDENT_TTL = timedelta(days=30)
MIN_EVIDENCE_COVERAGE = 0.6
MIN_VERIFIED_RATIO = 0.5


@dataclass
class RecallResult:
    precedent: dict[str, Any] | None = None
    precedent_similarity: float = 0.0
    findings: list[dict[str, Any]] = field(default_factory=list)

    def replayable(self, threshold: float) -> bool:
        return self.precedent is not None and self.precedent_similarity >= threshold


@dataclass
class CommitResult:
    committed: bool
    reason: str = ""
    decisions: list[MemoryDecision] = field(default_factory=list)
    precedent_id: str | None = None


def classify_volatility(claim: Claim) -> Volatility:
    """Numbers, prices, rates and dates go stale fast; values and mechanisms don't."""
    if claim.kind == "normative":
        return "stable"
    if re.search(r"\d|%|₹|\$|percent|rate|price|cost", claim.text, flags=re.IGNORECASE):
        return "volatile"
    return "slow"


def _scopes(uid: str) -> list[dict[str, Any]]:
    return [{"scope": "public"}, {"scope": "user", "owner_uid": uid}]


class LongTermMemory:
    def __init__(self, store: VectorStore, embedder: Embedder, settings: Settings) -> None:
        self._store = store
        self._embed = embedder
        self._s = settings

    # ------------------------------------------------------------------ recall
    async def recall(self, question: str, uid: str) -> RecallResult:
        # Precedents: question ↔ question (symmetric) for near-duplicate detection.
        # Findings: query → document (asymmetric retrieval).
        no_precedents = await self._store.is_empty(PRECEDENTS)
        no_memories = await self._store.is_empty(MEMORIES)
        if no_precedents and no_memories:
            return RecallResult()

        result = RecallResult()
        sv = None if no_precedents else (await self._embed.embed([question], "SEMANTIC_SIMILARITY"))[0]
        qv = None if no_memories else (await self._embed.embed([question], "RETRIEVAL_QUERY"))[0]
        for filters in _scopes(uid):
            if sv is not None:
                for doc, sim in await self._store.nearest(
                    PRECEDENTS, sv, limit=1, filters=filters, min_similarity=0.75
                ):
                    if sim > result.precedent_similarity:
                        result.precedent, result.precedent_similarity = doc, sim
            if qv is not None:
                hits = await self._store.nearest(
                    MEMORIES, qv, limit=self._s.memory_recall_limit, filters=filters, min_similarity=0.55
                )
                result.findings.extend(d | {"similarity": s} for d, s in hits)
        result.findings.sort(key=lambda d: d["similarity"], reverse=True)
        result.findings = result.findings[: self._s.memory_recall_limit]
        return result

    # ------------------------------------------------------------------ commit
    async def commit(
        self,
        bb: Blackboard,
        report: TradeOffReport,
        *,
        uid: str,
        visibility: Literal["private", "unlisted", "public"],
    ) -> CommitResult:
        conf = report.confidence
        if bb.status != "completed":
            return CommitResult(False, "session did not complete")
        if conf.evidence_coverage < MIN_EVIDENCE_COVERAGE or conf.verified_ratio < MIN_VERIFIED_RATIO:
            return CommitResult(False, f"quality gate: coverage={conf.evidence_coverage:.2f} "
                                       f"verified={conf.verified_ratio:.2f}")

        scope: Scope = "user" if visibility == "private" else "public"
        owner = uid if scope == "user" else None
        candidates = [
            c for c in bb.claims.values()
            if c.verification and c.verification.verdict == "verified" and c.evidence
        ]
        decisions: list[MemoryDecision] = []
        memory_ids: list[str] = []
        if candidates:
            vectors = await self._embed.embed([c.text for c in candidates], "RETRIEVAL_DOCUMENT")
            for claim, vec in zip(candidates, vectors, strict=True):
                decision, mid = await self._upsert_finding(claim, vec, bb, scope, owner)
                decisions.append(decision)
                memory_ids.append(mid)

        pid = await self._write_precedent(bb, report, scope, owner, memory_ids)
        return CommitResult(True, "ok", decisions, pid)

    async def _upsert_finding(
        self, claim: Claim, vec: list[float], bb: Blackboard, scope: Scope, owner: str | None
    ) -> tuple[MemoryDecision, str]:
        filters: dict[str, Any] = {"scope": scope} | ({"owner_uid": owner} if owner else {})
        near = await self._store.nearest(MEMORIES, vec, limit=1, filters=filters, min_similarity=0.0)
        now = utcnow()
        volatility = classify_volatility(claim)

        if near and near[0][1] >= self._s.memory_merge_similarity:
            existing, sim = near[0]
            if bb.session_id in existing.get("source_sessions", []):
                return MemoryDecision(op="NOOP", candidate_text=claim.text, target_mid=existing["mid"],
                                      similarity=sim), existing["mid"]
            rec = MemoryRecord.model_validate(existing)
            merged = {e.url: e for e in [*rec.citations, *claim.evidence]}
            rec = rec.model_copy(update={
                "citations": list(merged.values())[:8],
                "confidence": max(rec.confidence, claim.confidence),
                "source_sessions": [*rec.source_sessions, bb.session_id][-20:],
                "hits": rec.hits + 1,
                "verified_at": now,
                "expires_at": now + VOLATILITY_TTL[rec.volatility],
            })
            await self._store.upsert(MEMORIES, rec.mid, rec.model_dump(mode="json"), vec)
            return MemoryDecision(op="UPDATE", candidate_text=claim.text, target_mid=rec.mid, similarity=sim), rec.mid

        rec = MemoryRecord(
            mid=uuid.uuid4().hex,
            scope=scope,
            owner_uid=owner,
            text=claim.text,
            kind=claim.kind,
            language=bb.frame.language if bb.frame else "en",
            topic_tags=bb.frame.dimensions if bb.frame else [],
            citations=[Evidence.model_validate(e.model_dump()) for e in claim.evidence],
            confidence=claim.confidence,
            volatility=volatility,
            source_sessions=[bb.session_id],
            expires_at=now + VOLATILITY_TTL[volatility],
        )
        await self._store.upsert(MEMORIES, rec.mid, rec.model_dump(mode="json"), vec)
        return MemoryDecision(op="ADD", candidate_text=claim.text, similarity=near[0][1] if near else None), rec.mid

    async def _write_precedent(
        self, bb: Blackboard, report: TradeOffReport, scope: Scope, owner: str | None, memory_ids: list[str]
    ) -> str:
        frame = bb.frame
        [vec] = await self._embed.embed([bb.question], "SEMANTIC_SIMILARITY")
        doc = PrecedentDoc(
            pid=bb.session_id,
            scope=scope,
            owner_uid=owner,
            question=bb.question,
            proposition=frame.proposition if frame else bb.question,
            language=report.language,
            dimensions=frame.dimensions if frame else [],
            verdict=report.verdict,
            executive_summary=report.executive_summary,
            confidence=report.confidence.overall,
            consensus=report.consensus_trajectory[-1] if report.consensus_trajectory else 0.0,
            council=report.council,
            report=report.model_dump(mode="json"),
            memory_ids=memory_ids,
            expires_at=utcnow() + PRECEDENT_TTL,
        )
        await self._store.upsert(PRECEDENTS, doc.pid, doc.model_dump(mode="json"), vec)
        return doc.pid
