# Memory schema: Firestore + Gemini Embeddings

Two tiers, following the Mem0 pattern (extract, search, decide, write) on Firestore Vector Search.

| | Tier 1: short-term (live debate) | Tier 2: long-term (semantic) |
|---|---|---|
| Lives in | ADK `session.state["bb"]` (authoritative while the session runs), mirrored to `sessions/{sid}` | `memories/{mid}`, `precedents/{pid}` |
| Written by | Serialized graph nodes only (`fact_check`, `moderator`, `report`) | `commit_memory` node, after a quality gate |
| Read by | Briefing compiler (per-agent context), SSE snapshot, resume | `recall` node at the start of each session |
| Lifetime | Session (kept for history and replays) | TTL by volatility (7 d / 90 d / 365 d), precedents 30 d |
| Code | [`contracts/council.py`](../backend/src/panchayat/contracts/council.py) `Blackboard`, [`memory/short_term.py`](../backend/src/panchayat/memory/short_term.py) | [`contracts/memory.py`](../backend/src/panchayat/contracts/memory.py), [`memory/long_term.py`](../backend/src/panchayat/memory/long_term.py) |

## Collections

```
sessions/{sid}                                   SessionDoc — checkpoint at every round boundary
│   owner_uid, question, visibility, status, round, seq,
│   blackboard: { frame, seats, claims{}, evidence_pool[], cited_refs[], user_constraints[],
│                 rounds[], stance_history[], recalled_findings[], precedent_ids[] }
│   lease_owner, lease_expires_at, created_at, updated_at
├── turns/{sid}:{round}:{agent_id}               Argument — one specialist turn (idempotent key)
│       headline, body, claims[{claim_id, text, kind, confidence, evidence[{ref,url,title,snippet}],
│       verification{verdict, rationale, evidence[], checked_round}}], counter_targets[], stance{dim: [-1,1]},
│       status (ok|timeout|failed|superseded), directive, model, latency_ms
├── events/{seq:08d}                             CouncilEvent — append-only, create() only, single writer
│       v, sid, seq, ts, type, ephemeral, payload
└── inbox/{interjection_id}                      Interjection — voice/text barge-ins from other services
        text, kind, urgency (normal|redirect), target_agent, language, source, created_at

memories/{mid}                                   MemoryRecord — atomic verified finding (deduplicated)
    scope ("public" | "user"), owner_uid?, text, kind, language, topic_tags[],
    citations[{ref,url,title,snippet}], confidence, volatility (stable|slow|volatile),
    source_sessions[], hits, created_at, verified_at, expires_at (TTL policy),
    embedding: Vector(768)   ← gemini-embedding-001, task RETRIEVAL_DOCUMENT, L2-normalized

precedents/{pid = sid}                           PrecedentDoc — debate-synthesis cache (instant replay)
    scope, owner_uid?, question, proposition, language, dimensions[], verdict, executive_summary,
    confidence, consensus, council[], report{TradeOffReport}, memory_ids[], created_at, expires_at,
    embedding: Vector(768)   ← question only, task SEMANTIC_SIMILARITY, L2-normalized
```

Vector indexes are in [`infra/firestore.indexes.json`](../infra/firestore.indexes.json): flat, 768 dimensions, composite with `scope` and `scope + owner_uid`. `expires_at` has a Firestore TTL policy, and queries also filter expired documents in code.

## Embedding conventions

| Use | Task type | Why |
|---|---|---|
| Store a finding | `RETRIEVAL_DOCUMENT` | Asymmetric retrieval: short query → longer fact |
| Recall findings for a question | `RETRIEVAL_QUERY` | Pairs with the above |
| Store / match a precedent question | `SEMANTIC_SIMILARITY` | Question ↔ question near-duplicate detection must be symmetric |
| Persona routing | `SEMANTIC_SIMILARITY` | Frame text ↔ AgentCard skill text |

Embeddings are requested with `output_dimensionality=768` and re-normalized, because truncated Gemini embeddings aren't unit-length. All similarities are cosine. Firestore returns cosine *distance*, which the store converts as `similarity = 1 − distance`.

## Write path (`commit_memory`)

1. **Gate.** The session must be `completed` with `evidence_coverage ≥ 0.6` and `verified_ratio ≥ 0.5`. Otherwise nothing is written.
2. **Scope.** `public`/`unlisted` sessions go to `scope="public"`. `private` sessions go to `scope="user", owner_uid=uid`.
3. **Extract.** Candidates are claims with `verification.verdict == "verified"` and at least one citation. These are structured outputs that already exist, so no extra LLM call is needed. User interjections are never stored as facts.
4. **Decide**, per candidate, against the nearest memory in the same scope:
   - similarity ≥ `MEMORY_MERGE_SIMILARITY` (0.90), from a new session: **UPDATE** (merge citations, raise confidence to the max, refresh `verified_at` and TTL, `hits+1`)
   - the same, but the existing record already came from this session: **NOOP**
   - otherwise: **ADD**, with volatility classified from the claim (numbers, prices, rates → `volatile`)
5. **Precedent.** Write `precedents/{sid}` with the full report and the IDs of the memories written.

## Read path (`recall`)

1. Embed the question twice: `SEMANTIC_SIMILARITY` (for precedents) and `RETRIEVAL_QUERY` (for findings).
2. Search `precedents` and `memories` in both the `public` scope and the user's own `user` scope.
3. If the top precedent has similarity ≥ `PRECEDENT_REPLAY_SIMILARITY` (0.95), is unexpired, and `force_fresh` is not set, take the **replay** route: emit the cached report without convening the council.
4. Otherwise the top findings go into the blackboard as `recalled_findings`, and the briefing compiler shows them to agents as `PRIOR COUNCIL FINDINGS (re-verify anything time-sensitive)`.
