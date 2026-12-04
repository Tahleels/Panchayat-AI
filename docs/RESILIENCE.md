# Panchayat AI — Quota-Resilient Council Design

> Status: **Proposal v1** · Goal: a council that **always completes**, on anyone's machine, on free tiers, and gets *better* (not broken) as more capacity is added.

---

## 1. The problem, measured

One council today (4 specialists + 1 guest, 2 rounds) makes **28 model calls**, measured by running the real workflow on the deterministic fake model. About **13** of them are Google-Search-grounded, because every specialist searches on every turn.

| Resource | Who can provide it | Free-tier daily cap |
|---|---|---|
| **Web retrieval** (search grounding) | Gemini models only | **small**, and it is the first thing to run out |
| **Reasoning / JSON** | Gemini, Gemma, OpenRouter, local models | much larger in total, spread across providers |

The council runs out of quota because it spends the **scarcest** resource (searches) on every turn, while the **abundant** one (plain reasoning) sits idle. Making the council smaller only trims this, from 28 to 20 calls. The fix is architectural.

## 2. Design principles

| # | Principle | Consequence |
|---|---|---|
| R1 | **Retrieve once, reason many.** | Searches go into a shared *Evidence Pool* (a blackboard). Specialists reason over the pool and cite it by index. A council does **3–5 searches instead of ~13**. |
| R2 | **Route by capability, then by remaining budget.** | Each call declares what it *needs* (`search`, `json`, `long_context`, `quality`). A router picks the cheapest healthy provider that satisfies it, using a persistent quota ledger, not guesswork. |
| R3 | **Retrieval is decoupled from generation.** | Evidence comes from pluggable `EvidenceSource`s: Gemini grounding first, then free search APIs, then Wikipedia (no key, no cap). Citations still come only from retrieved documents, never from model prose (architecture principle P6). |
| R4 | **Plan the council to fit the budget.** | Before seating anyone, the Moderator gets a *call budget* from the ledger and sizes the council (seats × rounds) to fit. The council degrades in **size**, never in **completion**. |
| R5 | **Never pay twice.** | Three cache layers: exact responses, evidence by query, and whole-council precedents. |
| R6 | **Graceful degradation is visible.** | The UI shows the tier the council ran at ("Full · Lean · Offline") and the sources used. Honest degradation reads as engineering; a silent failure reads as broken. |
| R7 | **Zero-key mode is a first-class tier, not a mock.** | With no API keys, a local model plus keyless retrieval still runs a real (smaller, slower) council. A fresh clone always works. |

## 3. Architecture

```
                         ┌──────────────────────── Council Engine (unchanged contracts) ─────────────────────────┐
 question ──► Budget ───►│ Frame ─► Plan(seats × rounds fit budget) ─► Research ─► Debate rounds ─► Fact-check ─► Report │
             Planner     └────────────┬───────────────────────────────────┬────────────────────────────▲──────────┘
               ▲                      │ needs: json                        │ needs: retrieve(queries)   │ cites pool[i]
               │ remaining            ▼                                    ▼                            │
               │ budget     ┌───────────────────┐               ┌──────────────────────┐   ┌──────────────┴──────┐
               │            │   Model Router    │               │   Evidence Router    │──►│   Evidence Pool     │
               │            │ capability match  │               │ fan-out, dedupe,     │   │ (blackboard, per    │
               │            │ → health (breaker)│               │ rank, cache by query │   │  session, indexed)  │
               │            │ → budget (ledger) │               └─────────┬────────────┘   └─────────────────────┘
               │            │ → cost/latency    │                         │
               │            └─────────┬─────────┘          ┌──────────────┼──────────────┬────────────────┐
               │                      │                    ▼              ▼              ▼                ▼
        ┌──────┴───────┐   ┌──────────┼──────────┬─────────────┐   Gemini grounding  Search API     Wikipedia API
        │ Quota Ledger │◄──┤          ▼          ▼             ▼   (best, scarce)    (optional key)  (keyless)
        │ per provider │   │  Gemini Flash   Gemma 4    OpenRouter / local Ollama
        │ RPM · RPD ·  │   │  (quality)     (bulk JSON)  (overflow · zero-key)
        │ breaker state│   └───────────────────────────────────────────────┘
        └──────────────┘          ▲ every call goes through 3 caches: response · evidence · precedent
```

### 3.1 Evidence Pool (the big win)

The current flow has each specialist search for itself:

```
specialist_i: search(own queries) → analysis → typed turn      × every specialist, every round
```

The new flow searches once per round and shares the results:

```
Research phase:  Moderator derives 4–8 queries from sub-questions
                 → Evidence Router → pool[1..N]            (1–2 grounded calls for the whole council)
Debate rounds:   specialist_i reasons over pool + briefing → typed turn citing pool indexes
                 (no search; runs on Gemma / any JSON model)
Gap filling:     a turn may emit `needs_evidence: ["query"]`
                 → batched into ONE retrieval call per round → pool grows
Fact-check:      ONE grounded call per round verifies the round's claims in a batch
```

Specialists still disagree, because they bring different expertise, mandates and priors to shared facts. That is closer to how a real panel works: everyone sees the same dossier and argues about what it means.

### 3.2 Model Router

Every call is a `CallSpec(needs={json, search?, long_context?}, quality="high|normal", est_tokens)`. The router:

1. Filters providers by capability (only Gemini satisfies `search`; anything with JSON mode satisfies `json`).
2. Drops providers whose **circuit breaker** is open (429 or 503 recently, with exponential cool-off).
3. Drops providers the **ledger** says are out of daily budget, so we don't wait for a 429.
4. Picks by `quality` first, then lowest cost and latency.

This generalises the `ChainLlm` failover already in `agents/models.py` from an ordered list to capability-and-budget routing.

### 3.3 Quota Ledger

A persistent store (SQLite locally, Firestore in prod) of `(provider, model, day) → requests, tokens, last_429, breaker_state`. The Gemini API doesn't report how much quota is left, so we count our own usage and **learn the real cap** the first time a daily 429 arrives. This feeds both the router and the Budget Planner.

### 3.4 Budget Planner (R4)

```
available_search = ledger.remaining(search-capable)      available_json = ledger.remaining(json-capable)
choose the largest preset that fits:
  Full    6 specialists · 2 rounds   ≈  5 search + 22 json
  Standard 4 specialists · 2 rounds  ≈  4 search + 16 json
  Lean    3 specialists · 1 round    ≈  3 search + 10 json
  Offline 3 specialists · 1 round    local model + keyless retrieval (no cloud calls)
```

The tier is emitted as a `council.assembled` field and shown in the UI.

### 3.5 Caches (R5)

| Layer | Key | Hit means |
|---|---|---|
| Response cache | hash(model, prompt, schema) | identical call → 0 calls (re-runs, retries, demos) |
| Evidence cache | normalised query (+ embedding similarity), 24 h TTL | a repeated search → 0 retrieval calls |
| Precedent replay | question embedding ≥ 0.95 | a near-identical question → the whole council replays, 0 calls |

All three persist to disk, so they survive restarts.

## 4. The call math

Each design is costed at the Standard tier, 4 specialists and 2 rounds:

| Design | Search calls | JSON calls | Total |
|---|---|---|---|
| Today (per-specialist grounding, two-phase) | ~13 | ~15 | 28 |
| Today with merged turns (Gemini 3) | ~13 | ~2 | ~15 |
| **Evidence Pool + routing** | **~4** | **~16** (Gemma / overflow) | ~20, but only **4 scarce** |

Councils per day on free tiers ≈ `min(search_cap / 4, json_cap / 16)`. Moving from 13 searches to 4 roughly **triples the number of councils per day**, and the JSON side is spread over Gemma, OpenRouter and local models. When search runs out, retrieval falls to the keyless sources, so the council **still completes with real citations**.

## 5. Failure modes

| Event | Behaviour |
|---|---|
| Gemini 429 (per-minute) | Breaker opens for `retryDelay`; JSON work routes to Gemma; search waits briefly or falls back to a search API |
| Gemini daily cap | Ledger marks it; retrieval uses search API → Wikipedia; tier may drop to Lean |
| Gemma 503 "high demand" | Breaker opens for 60 s; JSON work goes to the next model (OpenRouter, then local) |
| All cloud providers exhausted | Offline tier: local model + keyless retrieval |
| No keys at all (fresh clone) | Offline tier, with a setup hint in the UI |
| Provider returns invalid JSON | Re-ask once with the validation error, then try the next provider |

## 6. Guarantees, stated honestly

- **Completion:** a council always produces a report. Size and source quality adapt to available capacity.
- **Citations:** every citation points to a document that was actually retrieved, at every tier.
- **Open source:** anyone who clones the repo runs on *their own* keys, so their quota is never shared with other users. The hosted demo is the only shared deployment, and it adds per-visitor rate limits on top of the caches.
- **Not guaranteed:** that free cloud tiers are unlimited. They aren't, and no design changes that. What the design guarantees is that running out of them **degrades** the council instead of **breaking** it.

## 7. Implementation plan

| Phase | Scope | Proves |
|---|---|---|
| 1 | Evidence Pool + one batched fact-check per round; specialists stop searching | ~3× more councils per day; no contract changes |
| 2 | Quota Ledger (SQLite) + circuit breakers + capability router | no waiting on doomed calls; provider-agnostic |
| 3 | Budget Planner + tier badge in the UI | graceful, visible degradation |
| 4 | Keyless `EvidenceSource` (Wikipedia) + optional search-API source + local Ollama provider | zero-key Offline tier; the clone-and-run guarantee |
| 5 | Persistent response + evidence caches | repeat questions are free |

**Chaos tests** ship with every phase: a fake provider set where we can force any provider to 429, 503 or return invalid JSON, and assert that the council still completes and reports the right tier.
