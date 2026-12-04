# Panchayat AI — System Architecture

> Status: **Proposal v0.1** — for review before implementation begins.
> Scope: end-to-end architecture for the Living Council (multi-agent deliberation), live event streaming, voice barge-in, layered memory, and the synchronized 3D/2D client.

---

## 0. Design principles (the decisions everything else follows from)

| # | Principle | Consequence |
|---|-----------|-------------|
| P1 | **The deliberation is a durable, replayable event log.** | Every UI surface (3D arena, thread, report) is a pure projection of an ordered `CouncilEvent` stream. Reconnects, late joiners, shared links and crash-recovery all use the same mechanism: replay from a sequence number. |
| P2 | **Request handling and deliberation run in separate processes.** | The API never runs agents. It creates a session, enqueues a job, and streams the log. The worker runs agents and never holds client connections. Neither depends on Cloud Run session affinity. |
| P3 | **Single writer per session.** | Only the orchestrator that holds the session lease appends to its event log, so ordering is total and sequence numbers are gap-free without distributed counters. Other producers (voice, UI) write to an **inbox**, and the orchestrator echoes accepted inputs into the log. |
| P4 | **Our state machine is the source of truth; ADK is the execution substrate.** | Deliberation phases, budgets and safe points are explicit and testable in our code. ADK provides agent execution, tool wiring, sessions and workflow primitives. Upgrading ADK versions doesn't reshape the product. |
| P5 | **Contracts first, with one schema origin.** | Pydantic models in `contracts` are authoritative. They define Gemini `response_schema`s, the event envelope, Firestore documents, and (via JSON Schema codegen) the TypeScript types and Zod validators on the client. |
| P6 | **Citations come from grounding metadata, never from model prose.** | Agents reference evidence by index. The server binds those indexes to `groundingMetadata` chunks. A URL the model types itself is discarded. |
| P7 | **Bounded everything.** | Agents per council, rounds, tokens, wall-clock time, per-turn deadlines and retries are all explicit budgets on the session and enforced by the engine. |
| P8 | **Personas are data, not code.** | The 20+ specialists are declarative specs (YAML → AgentCard). Adding a persona shouldn't need an engine change. |

---

## 1. System overview

```
┌───────────────────────────────────── CLIENT · Next.js (App Router) ─────────────────────────────────────┐
│  ┌──────────────────┐  ┌───────────────────┐  ┌─────────────────────┐  ┌──────────────────────────────┐ │
│  │ 3D Council Arena │  │ Threaded Debate   │  │ Intelligence Report │  │ Voice Dock                   │ │
│  │ R3F · instanced  │  │ (Reddit-style 2D) │  │ radar · causal · Σ  │  │ AudioWorklet mic/playback    │ │
│  └────────▲─────────┘  └─────────▲─────────┘  └──────────▲──────────┘  └───────┬───────────▲──────────┘ │
│           └──────────── selectors / transient subs ──────┘                     │           │            │
│                    Council Store  (Zustand · pure applyEvent reducer)          │           │            │
│                              ▲  Zod-validated CouncilEvent                     │           │            │
└──────────────────────────────┼─────────────────────────────────────────────────┼───────────┼────────────┘
     POST /v1/sessions         │  GET /v1/sessions/{id}/events  (SSE,            │ WSS /v1/voice/{id}     │
     POST …/interjections      │       Last-Event-ID resume)                     │ PCM16 16k ↑ · 24k ↓   │
                               │                                                 ▼           │
┌──────────────────────────────┴────────────┐                     ┌──────────────────────────┴───────────┐
│ API service  · Cloud Run · FastAPI         │                     │ Voice Gateway · Cloud Run · FastAPI  │
│ • auth (Identity Platform JWT), rate limit │                     │ • WS ↔ Gemini Live bidi proxy        │
│ • idempotent session create → Cloud Tasks  │                     │ • server VAD barge-in, transcripts   │
│ • SSE: replay log, then live tail          │                     │ • Live tool-calls → Interjection     │
│ • one shared Firestore listener / session  │                     │ • narrates council state (Moderator) │
└────────┬──────────────────────▲────────────┘                     └───────┬─────────────────▲────────────┘
         │ Cloud Tasks (OIDC)   │ on_snapshot                              │ write inbox     │ on_snapshot
         ▼                      │                                          ▼                 │ (round summaries)
┌───────────────────────────────┴──────────────────── Cloud Firestore ─────────────────────┴──────────────┐
│ sessions/{sid}                 state checkpoint · lease · budget · status                                │
│   ├─ events/{seq}              append-only CouncilEvent log   ← single writer (orchestrator)             │
│   ├─ inbox/{iid}               interjections from voice / text  ← many writers                           │
│   └─ turns/{round}_{agent}     typed AgentTurn records (idempotent keys)                                 │
│ precedents/{pid}  claims/{cid} long-term semantic memory · vector indexes (Gemini Embeddings)            │
│ personas/{id}                  AgentCards + skill embeddings (synced from /personas YAML)                │
└───────────────────────────────▲───────────────────────────────────────────▲───────────────────────────────┘
          append events, ckpt   │                                           │ listen inbox
┌───────────────────────────────┴───────────────────────────────────────────┴───────────────────────────────┐
│ Orchestrator Worker · Cloud Run · instance-based billing · concurrency ≈ 4–8 deliberations / instance      │
│                                                                                                           │
│  Deliberation Engine (explicit state machine, §4)                                                         │
│   RECALL → ROUTE → PLAN → RESEARCH ∥ → VERIFY → CROSS-EXAMINE ⟲ → CONVERGE? → SYNTHESIZE → REPORT → COMMIT  │
│        ▲                                     │                                                            │
│        └──────── REPLAN (on interjection at a safe point) ◄──┘                                            │
│                                                                                                           │
│  ┌───────────────┐ ┌───────────────────┐ ┌───────────────────────┐ ┌───────────────┐ ┌──────────────────┐   │
│  │ Router        │ │ ADK runtime       │ │ LLM Gateway           │ │ Memory        │ │ A2A client       │   │
│  │ embed+planner │ │ persona LlmAgents │ │ tiers · thinking ·    │ │ working (ckpt)│ │ remote / partner │   │
│  │ MMR diversity │ │ workflow nodes    │ │ grounding · schema ·  │ │ semantic (vec)│ │ specialists      │   │
│  └───────────────┘ └───────────────────┘ │ retry · breaker · $   │ └───────────────┘ └──────────────────┘   │
│                                          └───────────────────────┘                                        │
└───────────────────────────────────────────────────┬───────────────────────────────────────────────────────┘
                                                    ▼
          Gemini API — reasoning tier (Pro) · fast tier (Flash) · Thinking · Google Search grounding ·
                       Structured Outputs · Embeddings · Live (native audio)
```

### 1.1 Deployables

All Python services ship from **one container image** with three entrypoints, so they share one dependency lockfile and contracts and are deployed as separate Cloud Run services with different scaling profiles.

| Service | Trigger | Cloud Run profile | Why |
|---|---|---|---|
| `web` | browser | min 1, concurrency 80 | Next.js SSR + static. (Firebase App Hosting is an acceptable alternative.) |
| `api` | HTTPS | request timeout 60 min, concurrency ~250, request-based billing | Mostly idle SSE connections on asyncio. Clients reconnect after the 60-min cap and resume losslessly. |
| `orchestrator` | Cloud Tasks HTTP (OIDC) | **instance-based billing**, timeout 30 min, concurrency 4–8, max-instances capped by Gemini quota | Long CPU/IO-bound jobs. The Cloud Tasks dispatch deadline (max 30 min) is above the deliberation wall-clock budget (default 10 min). |
| `voice` | WSS | **session affinity on**, timeout 60 min, concurrency ~40 | A WebSocket is pinned to one instance anyway. Affinity helps fast reconnects land on the instance that still holds the Live session handle. |

Why not one Cloud Run service per agent? Twenty network hops per round add latency, cold starts and cost without isolating anything useful. Agents are **in-process by default** and **A2A-addressable by design** (§3.4), so a specialist can move out of process when there's a reason to (different owner, different runtime, or a partner agent).

---

## 2. End-to-end data and event flow

### 2.1 Ask → live debate → report

```
Browser            API                 Cloud Tasks        Orchestrator                 Firestore            Gemini
  │ POST /sessions   │                      │                  │                          │                  │
  │ (Idempotency-Key)│── create sessions/{sid} (status=QUEUED, budget) ──────────────────►│                  │
  │                  │── enqueue job(sid) ─►│                  │                          │                  │
  │◄─ 202 {sid, events_url}                 │── POST /jobs ───►│ acquire lease (txn) ────►│                  │
  │ GET …/events (SSE)                      │                  │                          │                  │
  │                  │── replay events where seq > Last-Event-ID, then on_snapshot tail ─►│                  │
  │                  │                      │                  │ RECALL: embed q ────────────────────────────►│
  │                  │                      │                  │   find_nearest(precedents, claims) ────────►│
  │◄═ memory.recalled ══════════════════════════════════════════ append event ───────────►│                  │
  │                  │                      │                  │ ROUTE/PLAN (fast tier, structured) ────────►│
  │◄═ council.assembled ════════════════════════════════════════ append ─────────────────►│                  │
  │                  │                      │                  │ RESEARCH ∥ (N agents, grounded, thinking) ─►│
  │◄═ agent.state / turn.delta / turn.completed / claim.* ══════ append ─────────────────►│                  │
  │                  │                      │                  │ VERIFY → CROSS-EXAMINE ⟲ → CONVERGE?        │
  │◄═ edge.created / consensus.updated / round.completed ═══════ append + checkpoint ────►│                  │
  │                  │                      │                  │ SYNTHESIZE → REPORT (reasoning tier)        │
  │◄═ report.section × k / report.completed ════════════════════ append ─────────────────►│                  │
  │                  │                      │                  │ COMMIT: distill → embed → precedents/claims │
  │◄═ session.status(COMPLETED) ════════════════════════════════ release lease ──────────►│                  │
```

### 2.2 Voice barge-in ("Step Into the Panchayat")

```
Mic ─AudioWorklet─► PCM16@16k ─WS─► Voice Gateway ─► Gemini Live (native audio, server VAD)
                                         │   ◄── input transcription, model audio, tool_call, interrupted
                                         │
                     tool_call: submit_interjection{kind, text, target_agent?, urgency}
                                         ▼
                         sessions/{sid}/inbox/{iid}   (status=PENDING)
                                         ▼  (orchestrator on_snapshot)
              Engine: ACK immediately → event interjection.received (UI shows the user's "card" in the thread)
                      urgency=redirect → cancel in-flight turns at their next await, go to REPLAN
                      urgency=normal   → apply at the next safe point (round boundary)
                                         ▼
                         plan.revised event → arena re-forms, new specialist may be summoned

Speaker ◄─AudioWorklet ring buffer◄─ PCM16@24k ◄─ Live model audio
            on `interrupted` → flush playback buffer instantly (true barge-in)
```

- The gateway is built on **ADK `Runner.run_live` + `LiveRequestQueue`**, not a hand-rolled Gemini Live client. Upstream it uses `send_realtime(Blob(audio/pcm;rate=16000))` and activity start/end signals. Downstream, ADK events carry audio parts, `input_transcription` / `output_transcription`, function calls, `interrupted` and `turn_complete`. `submit_interjection` is an ordinary ADK tool on the Moderator voice agent.
- The **Live session is the Moderator's voice**. The gateway feeds it compact round summaries (`round.completed`, `consensus.updated`) as text context, so when the user cuts in, the Moderator answers from the current state of the debate, not from a stale prompt.
- Live sessions have connection and session-duration limits. The gateway turns on **context-window compression** and **session resumption**, handles `GoAway` by reconnecting with the resumption handle, and the client doesn't notice.
- **Optional latency optimization (ADR-007):** the browser connects to Live directly with a short-lived **ephemeral token** minted by `api`, and sends interjections through `POST /interjections`. The default is the proxy because it keeps tool calls, transcripts and safety policy on the server.

---

## 3. Multi-agent design

### 3.1 Persona registry (23 personas in v1: 20 specialists + 3 process seats)

Personas live in `/personas/*.yaml`, are validated against the `PersonaSpec` contract at build time, synced to `personas/{id}` in Firestore along with skill embeddings, and served as **A2A AgentCards**.

| Group | Personas |
|---|---|
| **Process (always seated)** | Moderator · Fact-Checker · Skeptic (devil's advocate) |
| **Evidence** | Researcher · Data Scientist / Statistician · Historian (precedents) · Comparative Analyst (other cities/countries) |
| **Economic** | Macro-Economist · Labour-Market Economist · Business & SME Owner · Finance / Fiscal Analyst |
| **Governance** | Policy Expert · Legal & Regulatory Analyst · Feasibility / Implementation Analyst |
| **Human impact** | Citizen Impact Advocate · Public-Health Expert · Sociologist / Cultural Analyst · Equity & Inclusion Advocate |
| **Systems** | Urban Planner & Infrastructure · Environmental Scientist · Technologist |
| **Values & futures** | Ethicist · Futurist / Scenario Planner |

```yaml
# personas/labour_economist.yaml
id: labour_economist
display_name: Labour-Market Economist
version: 1
group: economic
summary: Models employment, wages, productivity and labour-supply effects.
skills:                       # → A2A AgentSkill[]
  - id: labour_impact
    description: Estimate employment, hours and wage effects of a policy change.
    tags: [employment, productivity, wages, workweek]
    examples: ["What happens to output if the workweek is cut to 4 days?"]
model_tier: reasoning          # reasoning | fast
thinking: { level: high }      # mapped to the model's thinking config
tools: [google_search]         # grounding allowed
stance_dimensions: [economic, feasibility, social]
debate_style: { assertiveness: 0.6, evidence_threshold: high }
system_prompt_ref: prompts/economist.md.j2
arena: { color: "#E3A008", glyph: "coin", orbit: 2 }
```

### 3.2 Dynamic dispatcher / router

The goal is to seat the **smallest council that covers the question's dimensions, with real disagreement built in**.

1. **Decompose** (fast tier, structured output): the query becomes a `QuestionFrame` with the proposition, scope (geo/time), the relevant impact dimensions, key sub-questions and the controversy axes.
2. **Retrieve candidates**: cosine similarity between the frame's embedding and each persona's skill embeddings, giving the top-K = 12.
3. **Plan** (fast tier, structured output): an LLM planner picks the final seats, each with an assigned *mandate* (the sub-question that seat owns), given the candidates, the frame and any recalled precedents.
4. **Enforce constraints** in code, not prompts:
   - Process seats are always present (Moderator, Fact-Checker, Skeptic).
   - 5–9 specialists in total (`budget.max_agents`).
   - **Dimension coverage**: every dimension in the frame is owned by at least one seat.
   - **Diversity**: Maximal Marginal Relevance over persona embeddings, plus at least one seat whose prior stance is likely to oppose the majority.
5. Emit `council.assembled` with seats, mandates and the rationale for each, so the UI can show *why* each agent was summoned.

The router can run again during REPLAN, when an interjection introduces a new dimension and the router summons another specialist mid-debate.

### 3.3 One agent turn: grounded and structured

Each turn runs through the **LLM Gateway** in two phases:

```
Phase A — Grounded reasoning   (tier per persona · thinking on · tools=[google_search])
   in : Briefing (role, mandate, question frame, claims addressed to me, round summary, precedents)
   out: free-text analysis + groundingMetadata{chunks, supports} + thought summary
Phase B — Formalize            (fast tier · response_schema=AgentTurnDraft · no tools)
   in : Phase-A text with numbered evidence [E1..En] pre-extracted from groundingMetadata
   out: AgentTurnDraft (claims reference evidence by index only)
Bind   — server code maps evidence indexes → Citation{url, title, segment, support_confidence}
```

Why two phases: support for combining Search grounding with a `response_schema` differs across Gemini model versions. The gateway exposes a capability flag. When the configured model supports both in one call, Phase B collapses into Phase A. Either way the contract downstream is the same. Phase-A text streams to the client as coalesced `turn.delta` events, which makes the "speaking" feel.

Thought summaries are kept separate from the answer. They drive the arena's "reasoning pulse" and an optional "show reasoning" expander, and they're never treated as claims.

### 3.4 A2A integration

- Every persona is published as an **AgentCard** (`/a2a/{persona}/.well-known/agent-card.json` on `api`), with its skills, input/output modes and the `contracts` schema version.
- The registry has two kinds of entries: `local` (ADK `LlmAgent` in-process) and `remote` (an A2A endpoint). The engine calls both through the same `Specialist` port. For remote agents, the A2A task's `artifacts` must validate against `AgentTurnDraft`, or the turn counts as failed and the agent abstains.
- This lets the council grow without code changes, for example a partner's "Pune Municipal Data agent" or a heavier simulation agent on its own runtime.

### 3.5 Mapping to ADK (implemented: `google-adk` 2.15)

ADK 2.x deprecates `SequentialAgent`, `ParallelAgent` and `LoopAgent` in favour of the graph `Workflow`. The council uses `Workflow`, which expresses the same three patterns and adds per-node timeouts, per-item retries and runtime fan-out. See [`council/debate_loop.py`](../backend/src/panchayat/council/debate_loop.py).

```
     START
       │
     recall ──"replay"──► replay                        (debate-synthesis cache hit)
       │"fresh"
     warm_start ─► plan_council ─► opening_round ∥ ─► fact_check ─► moderator ──"synthesize"─► report ─► commit_memory
                                                         ▲              │"debate"
                                                         └─ rebuttal_round ∥ ◄┘
```

| Pattern | Deprecated primitive | What we use |
|---|---|---|
| Sequence | `SequentialAgent` | Chained graph edges |
| Parallel | `ParallelAgent` (fixed sub-agents) | `node(speak, parallel_worker=True, max_parallel_workers=N)`: one specialist turn per `SpeakerAssignment`, over a seat list **decided at runtime** |
| Loop | `LoopAgent` + `escalate` | Routed back-edge `moderator ─"debate"→ rebuttal_round → fact_check → moderator`, bounded by the Moderator's budget checks |
| Shared state | `session.state` | `session.state["bb"]` (Blackboard), written **only** by serialized nodes. Parallel items read only |

**Latency and token control with 23 personas:**
- **Seat few, speak fewer.** The router seats 4 specialists, 1 guest and 3 process seats. Per rebuttal round, the turn policy picks the top `speakers_per_round` (3), so cost per round stays flat as the registry grows.
- **Rounds run in parallel.** A round takes as long as its slowest non-timed-out turn. `max_parallel_workers` keeps concurrent model calls under free-tier RPM.
- **Per-turn isolation.** Each turn has its own `asyncio.timeout` and barge-in scope, and returns `timeout`/`superseded`/`failed` instead of raising, so one agent never stalls or fails a round.
- **No transcript replay.** Agents run with `include_contents="none"` and receive a compiled briefing (≤ 12 claims on the table, a truncated background, round summary, user constraints), so input tokens per turn stay roughly constant as the debate grows.
- **Two-phase turns.** ADK reports `output_schema_and_tools=False` for current Gemini models, so each turn is grounded research (Search + thinking) followed by a cheap formalize call on the fast tier.

### 3.5.1 What we took from each reference architecture

| Reference | Adopted as |
|---|---|
| **Google ADK** | Graph `Workflow` (above). Persona `LlmAgent`s are created per turn and run via `ctx.run_node`. The `google_search` built-in tool and `after_model_callback` capture grounding metadata. `run_live` + `LiveRequestQueue` power voice. |
| **Stanford Co-STORM** | **Warm start**: grounded background research builds a shared briefing and an evidence pool before anyone speaks. **Dynamic perspectives**: the planner can add guest experts the registry lacks. **Turn policy**: who speaks next is scored by obligations (rebuttals, fact-check flags, user targets), with silence bonuses and repetition penalties. **Moderator injection**: when novelty drops, the Moderator asks a new question from *unused* evidence. **Citation tracking**: session-global `[n]` references. **Human steering**: interjections become top-priority agenda items. ([`council/turn_policy.py`](../backend/src/panchayat/council/turn_policy.py), [`council/moderator.py`](../backend/src/panchayat/council/moderator.py)) |
| **A2A** | One `AgentCard` (a2a-sdk 1.x protobuf) per persona, served at `/a2a/{id}/.well-known/agent-card.json`. The skill's output mode is `application/vnd.panchayat.argument+json`, and the JSON Schema is published in the card: **Claim · Evidence/URL · Confidence · Counter-Target**. ([`agents/cards.py`](../backend/src/panchayat/agents/cards.py), [`contracts/arguments.py`](../backend/src/panchayat/contracts/arguments.py)) |
| **Mem0** | Extract → search → decide (ADD/UPDATE/NOOP) → write, on Firestore Vector Search with Gemini embeddings. Extraction reuses the debate's verified claims, so no extra LLM call is needed. Scoped per visibility. ([`docs/MEMORY_SCHEMA.md`](MEMORY_SCHEMA.md)) |
| **Multimodal Live console** | The browser ⇄ WS ⇄ Live audio loop, with `interrupted` triggering a playback flush. On top of that, the `submit_interjection` tool feeds the council's steering channel, and `urgency=redirect` cancels the in-flight round. ([`voice/barge_in.py`](../backend/src/panchayat/voice/barge_in.py)) |

### 3.6 Multi-provider model routing

The LLM Gateway is provider-agnostic. Non-Gemini models reach ADK through its LiteLLM model adapter. Every provider is called through its **official API** under its terms of service. Consumer chat web UIs are never automated or scraped.

| Provider pool | Used for | Notes |
|---|---|---|
| **Gemini** (free tier) | Researcher, Fact-Checker, Moderator synthesis, embeddings, Live voice | The only pool with Google Search grounding, Live audio and our embedding index. All evidence enters the council through it. |
| **Free-tier open-model APIs** (e.g. Groq, OpenRouter `:free` models, Mistral, Cerebras, GitHub Models) | Specialist rebuttals, cross-examination, formatting | Reason over evidence the Gemini agents already grounded. They don't search themselves. |
| **BYOK** (user's own OpenAI / Anthropic / Gemini / OpenRouter key) | Any seat, as the user chooses | Keys are envelope-encrypted with Cloud KMS, stored per uid, never logged, and used only for that user's sessions. |
| **Local** (Ollama) | Dev and CI with `FAKE_LLM=0` | No quota. |

- **Seat → model assignment** happens at PLAN time from a routing table: persona tier, provider health, remaining quota per provider (global Redis buckets, §8.1) and the user's BYOK keys. Different seats on different model families also gives the council **genuinely different viewpoints**, which a single model playing many roles doesn't.
- **Capability flags per provider/model**: `grounding`, `structured_output`, `json_mode`, `thinking`, `max_context`. Where native structured output is missing, the gateway uses JSON mode, then Pydantic validation, then one repair retry. A turn that still fails validation abstains.
- **Failover**: a 429 or an open circuit on one provider moves the seat to the next pool for that turn. The methodology section of the report records which model spoke each turn.

---

## 4. Deliberation state machine

```
                    ┌───────────┐
                    │  QUEUED   │
                    └─────┬─────┘ lease acquired
                          ▼
                    ┌───────────┐   near-duplicate & fresh precedent?
                    │  RECALL   ├──────────────────────────────┐ (offer "instant replay";
                    └─────┬─────┘                              │  user may re-convene)
                          ▼                                    ▼
                    ┌───────────┐                        ┌───────────┐
          ┌────────►│ ROUTE+PLAN│                        │ REPLAYED  │ (terminal)
          │         └─────┬─────┘                        └───────────┘
          │               ▼
          │         ┌───────────┐  per-agent deadline; quorum ≥ ⌈0.6·N⌉ to proceed
          │         │ RESEARCH ∥│  (round 0: opening statements)
          │         └─────┬─────┘
          │               ▼
          │         ┌───────────┐  Fact-Checker verifies factual claims → verdicts
          │         │  VERIFY   │
          │         └─────┬─────┘
          │               ▼
  REPLAN  │         ┌──────────────┐  Moderator builds the rebuttal agenda from the
 (safe    │    ┌───►│ CROSS-EXAMINE│  debate graph: contested claims → targeted
  point)  │    │    └──────┬───────┘  rebuttals / supports / questions
          │    │           ▼
          │    │    ┌───────────┐  Δstance < ε  OR  round = max_rounds
          │    └────┤ CONVERGE? │  OR  budget exhausted  ───────────┐
          │  no     └─────┬─────┘                                   │
          │               │ interjection pending                    │ yes
          └───────────────┘                                         ▼
                                                              ┌───────────┐
                                                              │ SYNTHESIZE│ Moderator (reasoning tier)
                                                              └─────┬─────┘
                                                                    ▼
                                                              ┌───────────┐ sections streamed
                                                              │  REPORT   │ report.section × k
                                                              └─────┬─────┘
                                                                    ▼
                                                              ┌───────────┐ quality-gated memory write
                                                              │  COMMIT   │
                                                              └─────┬─────┘
                                                                    ▼
                                                              ┌───────────┐
                                                              │ COMPLETED │
                                                              └───────────┘
  Any state ──(unrecoverable / budget hard-stop)──► FAILED (partial report if ≥ RESEARCH done)
  Any state ──(user cancel)──────────────────────► CANCELLED
```

**Safe points** are the boundaries between states and rounds. The engine checkpoints there, drains the inbox, and checks budgets. Interjections with `urgency=redirect` set a cancellation flag. In-flight turns abort at their next `await`, and their partial deltas are marked `superseded`.

**Bounds** (defaults, all per session):

```python
class Budget(BaseModel):
    max_agents: int = 9            # including process seats
    max_rounds: int = 3            # cross-examination rounds
    turn_deadline_s: float = 45    # per agent turn, isolates slow agents
    phase_deadline_s: float = 120
    wall_clock_s: float = 600      # hard stop → synthesize with what we have
    max_output_tokens: int = 400_000
    convergence_epsilon: float = 0.08
    quorum_ratio: float = 0.6
```

**Consensus model.** Every turn carries a `stance` vector over the frame's dimensions (values in [-1, 1]) and a confidence value. Per round, the engine computes:
- `consensus = 1 − weighted_dispersion(stances, weights=confidence × verified_claim_ratio)`
- `delta = ‖mean_stance_r − mean_stance_{r−1}‖`

These numbers drive the consensus gauge, the convergence exit, and the "who moved whom" arcs.

---

## 5. Contracts (typed end to end)

```
contracts (Pydantic v2, authoritative)
   ├──► Gemini response_schema          (AgentTurnDraft, QuestionFrame, CouncilPlan, Verdict, ReportSection…)
   ├──► Firestore document models       (SessionDoc, TurnDoc, PrecedentDoc, ClaimDoc)
   ├──► CouncilEvent envelope           (SSE payloads)
   └──► JSON Schema (build step) ──► packages/contracts-ts: TS types + Zod (generated, committed, CI drift check)
```

### 5.1 Core models (abridged)

```python
class Claim(BaseModel):
    claim_id: str                      # server-assigned, stable
    text: str
    kind: Literal["factual", "causal", "predictive", "normative"]
    confidence: float = Field(ge=0, le=1)
    evidence: list[int] = []           # indexes into the turn's evidence list (LLM-facing)
    citations: list[Citation] = []     # bound server-side from groundingMetadata
    verification: Verification | None = None   # verified | contested | unsupported | unverifiable

class Relation(BaseModel):
    target_turn_id: str
    target_claim_id: str | None = None
    kind: Literal["supports", "rebuts", "qualifies", "questions"]
    strength: float = Field(ge=0, le=1)

class AgentTurn(BaseModel):
    turn_id: str                       # f"{sid}:{round}:{agent_id}" (idempotent)
    agent_id: str
    round: int
    kind: Literal["opening", "rebuttal", "support", "question", "answer", "synthesis"]
    reply_to: list[str] = []           # thread structure
    headline: str                      # ≤ 140 chars, the card title
    body_md: str
    claims: list[Claim]
    relations: list[Relation]          # → debate graph edges → 3D energy arcs
    stance: dict[str, float]           # dimension → [-1, 1]
    status: Literal["ok", "timeout", "failed", "superseded"]

class CouncilEvent(BaseModel):
    v: Literal[1] = 1                  # envelope version
    sid: str
    seq: int                           # gap-free, total order within the session
    ts: datetime
    type: EventType                    # discriminator
    ephemeral: bool = False            # turn.delta etc.: TTL'd, skipped on cold replay
    payload: EventPayload              # discriminated union on `type`
```

### 5.2 Event catalogue

| Type | Drives |
|---|---|
| `session.status` | global phase banner, arena lighting |
| `memory.recalled` | "Prior councils on this" panel |
| `council.assembled` / `plan.revised` | arena node layout, seat roster, mandate tooltips |
| `agent.state` (`idle·thinking·searching·speaking·done·timeout`) | node pulse/glow, typing indicator |
| `turn.delta` *(ephemeral, coalesced ~250 ms)* | streaming card text, speaking waveform |
| `turn.completed` | final thread card, claims list |
| `claim.verified` | fact-check badges, report evidence table |
| `edge.created` | support (cool) / rebuttal (hot) energy arcs, thread cross-links |
| `round.completed` | round dividers, Moderator summary, voice context |
| `consensus.updated` | consensus gauge, arena cohesion (orbit tightening) |
| `interjection.received` | user card in thread, arena "voice of the people" node |
| `report.section` / `report.completed` | progressive report rendering |
| `error` (scoped: agent · phase · session) | degraded-state UI, no global crash |

### 5.3 Intelligence Report

`IntelligenceReport` contains `executive_summary`, `verdict` (outlook plus a confidence band), `scenarios[]` (best/base/worst with triggers), `tradeoffs` (dimension × perspective matrix → radar), `causal_graph` (nodes/edges with polarity and lag → causal breakdown), `consensus` (score, agreements, live disagreements, minority reports), `key_claims[]` with verification and citations, `risks[]`, `recommendations[]`, `open_questions[]`, and `methodology` (council, rounds, models, budget used). Each section is its own schema, so it can stream as `report.section` and render progressively.

---

## 6. Layered memory

```
┌─────────────────────────────── Tier 1 · Working memory (per session) ───────────────────────────────┐
│ DeliberationState (in-process, authoritative while leased)                                          │
│   frame · council · round · turns index · ClaimLedger · DebateGraph · stance history · inbox cursor │
│   rolling round summaries · budget counters                                                         │
│ Durable copy: sessions/{sid} checkpoint at every safe point (+ turns/ subcollection)                │
│ Context compiler → per-agent Briefing (never the raw transcript):                                   │
│   role+mandate · frame · round summary · claims/turns addressed to me · open contested claims ·     │
│   relevant precedents · pending user interjections                                                   │
└─────────────────────────────────────────────────────────────────────────────────────────────────────┘
                                   │ COMMIT (quality-gated)            ▲ RECALL (start + REPLAN)
                                   ▼                                   │
┌──────────────────────────── Tier 2 · Long-term semantic memory (global) ────────────────────────────┐
│ precedents/{pid}   distilled deliberation: canonical question, frame, report summary, consensus,    │
│                    verdict, council, created_at, quality score, embedding[768]                       │
│ claims/{cid}       atomic VERIFIED claims: text, citations, verified_at, volatility class,          │
│                    expires_at, source precedent ids, embedding[768]                                  │
│ Embeddings: Gemini embedding model, task_type RETRIEVAL_DOCUMENT / RETRIEVAL_QUERY,                 │
│             output_dimensionality=768 (L2-normalized), COSINE vector index                          │
└─────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Recall policy**
- `find_nearest` on `precedents` (top 3, distance threshold) and on `claims` (top 20), pre-filtered by `expires_at > now` and `verification == verified`.
- Similarity ≥ 0.95 on a fresh precedent offers **instant replay** of the prior report, with a "re-convene with today's evidence" option.
- Recalled material enters briefings labelled as `PRIOR COUNCIL (date)`. Agents must re-verify claims in the `volatile` class (prices, statistics, current events) before relying on them, and the Fact-Checker enforces this.

**Write policy (anti-poisoning and quality)**
- Commit only if `citation_coverage ≥ 0.7`, `verified_ratio ≥ 0.6`, and the session finished in COMPLETED.
- Only claims with `verification == verified` are promoted to `claims/`. User interjections are never stored as facts. They're stored only as part of the precedent's question context.
- Claims are de-duplicated against existing ones (similarity ≥ 0.92 merges citations and refreshes `verified_at`).
- Volatility classes set the TTL: `stable` (1 y), `slow` (90 d), `volatile` (7 d).

---

## 7. Client architecture (one state layer, two worlds)

```
EventSource (SSE, Last-Event-ID) ──► zod.parse ──► eventQueue ──► rAF-batched dispatch
                                                                       ▼
                     Council Store (Zustand) — normalized, reducer: applyEvent(state, e) → state
       agents{} · turns{} · threads (reply_to tree) · claims{} · edges[] · rounds[] · consensus · report
                     │                                   │                              │
          React selectors (2D)                transient subscribe (3D)          derived selectors
          Thread · Cards · Badges           useFrame reads refs, no re-render    Report charts
```

- **Single reducer, pure and tested.** The same reducer runs in unit tests against recorded event logs (golden-file replays). A recorded session doubles as an **offline demo mode**.
- **3D Arena (R3F)**: instanced meshes for specialist nodes on orbital rings (orbit radius tightens as consensus rises), shader-driven energy arcs (`edge.created`, colour by relation, width by strength), emissive pulse by `agent.state`, and a voice-reactive waveform from the `AnalyserNode` on mic input or Live playback. Animation values are interpolated toward store targets in `useFrame`, so the 60 fps loop never waits on React.
- **Graceful degradation**: at startup a capability probe (WebGL2, `deviceMemory`, `hardwareConcurrency`, `prefers-reduced-motion`) plus drei `PerformanceMonitor` picks the tier at runtime:
  - **Full**: post-processing (bloom), DPR up to 2, particle arcs.
  - **Lite**: no post-processing, DPR 1, line arcs, `frameloop="demand"` when idle.
  - **2D**: SVG/Canvas council ring driven by the same selectors. The 3D bundle is never downloaded (`next/dynamic`, `ssr:false`).
- **Thread view**: Reddit-style nesting from `reply_to`, collapse/expand, stance chips, fact-check badges, citation popovers, and "jump to node in arena" (shared `focusedAgentId` in the store).
- **Report**: rendered progressively from `report.section` events: trade-off radar, causal graph (DAG layout), consensus gauge, scenario cards, and an evidence table.
- **Voice dock**: AudioWorklet capture (16 kHz PCM16) and a playback ring buffer (24 kHz). An `interrupted` message flushes the buffer. Push-to-talk and open-mic modes.

---

## 8. Resilience on Cloud Run

| Concern | Mechanism |
|---|---|
| Worker crash / instance recycle | Cloud Tasks retries (exponential backoff). The job **resumes from the last checkpoint**. Turns are keyed `{round}_{agent}`, so a turn that already finished isn't re-run. The event `seq` resumes from the checkpointed cursor. |
| Duplicate job delivery | Session **lease** (Firestore transaction: `lease_owner`, `lease_expires_at`, heartbeat every 10 s). A second worker finds a live lease and exits 200 (no retry). |
| Slow or stuck agent | `asyncio.timeout(turn_deadline_s)` per turn inside a `TaskGroup` wrapper that **isolates** failures. The agent is marked `timeout`, abstains, and emits `agent.state=timeout`. The phase proceeds once quorum is met. |
| Gemini 429/5xx | Gateway retries with jittered exponential backoff (max 3), honours `Retry-After`, has a **circuit breaker per model tier**, and falls back reasoning → fast tier on an open breaker (noted in methodology). |
| Quota fairness | A per-instance token bucket on concurrent model calls. `orchestrator` max-instances is sized to the project quota. |
| Event duplication | `events/{seq}` written with `create()` (fails if it exists), so retried appends are idempotent. |
| SSE disconnects / 60-min cap | Heartbeat comment every 15 s. The client reconnects with `Last-Event-ID`, the server replays `seq > id` and then tails. Ephemeral deltas older than their TTL are skipped in favour of `turn.completed`. |
| Listener fan-out | One Firestore listener per *session per API instance*, multiplexed to N SSE clients with an in-memory broadcaster. |
| Hard budget stop | Wall-clock or token exhaustion skips straight to SYNTHESIZE with what's available, and the report states that it's partial. |
| Cold starts | `min-instances=1` on `api` and `orchestrator` in prod. Slim image (uv, `python:3.12-slim`, bytecode precompiled). Startup CPU boost on. |
| Graceful shutdown | On SIGTERM the worker checkpoints immediately and releases the lease, so a retried task resumes within seconds. |

### 8.1 Scale layer: load balancing, Redis, caching, rate limiting, sharding

```
                 ┌──────────── Global external HTTPS Load Balancer + Cloud Armor (WAF, per-IP limits) ────────────┐
                 │   Cloud CDN: static assets, public report pages (ISR, revalidate on report.completed)           │
                 └──────┬───────────────────────────────┬───────────────────────────────┬──────────────────────────┘
               serverless NEG                  serverless NEG                  serverless NEG
                        ▼                               ▼                               ▼
                    web (Cloud Run)               api (Cloud Run)                voice (Cloud Run)
                                                        │   ▲
                                      ┌─────────────────▼───┴─────────────────┐
                                      │ Redis (Memorystore, or Upstash on the │◄── orchestrator
                                      │ free path) · keys hash-tagged by {sid}│
                                      └───────────────────────────────────────┘
```

| Concern | Mechanism |
|---|---|
| **Load balancing** | Cloud Run load-balances across instances by itself. In front of it, a global external HTTPS LB with serverless NEGs gives one domain, managed TLS, Cloud CDN, Cloud Armor, and a path to multi-region (identical stacks in two regions; Firestore multi-region). |
| **Rate limiting** | Three layers. **Edge**: Cloud Armor per-IP throttling and bot rules. **App**: a Redis sliding-window limiter per uid and per route (e.g. 5 new deliberations/hour on the free plan, 60 interjections/session). **Model**: **global token buckets per provider/model in Redis**, shared by every orchestrator instance, so free-tier RPM/RPD limits are respected cluster-wide. The per-instance bucket in §8 becomes the local fallback when Redis is unreachable. |
| **Caching** | **CDN**: public reports and static assets. **Redis**: hot session snapshots (fast SSE cold-start instead of a full log replay), finished report JSON, persona registry, and **LLM response cache** keyed by `hash(model, prompt, params)` for deterministic calls (routing, formatting, verification), plus a **grounding cache** keyed by normalized search query with a short TTL. **Semantic cache**: Tier-2 memory (§6) answers near-duplicate questions with instant replay, the biggest single saving. |
| **Live fan-out** | Redis Pub/Sub channel `events:{sid}`: the orchestrator publishes each event after its Firestore append. API instances subscribe instead of each holding Firestore listeners. Firestore stays the durable log and replay source. Redis is only a fast path, so if it drops a message the client's `seq` gap triggers a log re-read. |
| **Sharding** | **Firestore** splits key ranges automatically. We avoid hotspots by using random IDs for top-level docs, per-session subcollections for event logs (one writer each), and **sharded counters** (N shards, summed on read) for public-report views and votes. **Redis**: every session key uses the hash tag `{sid}`, so a Redis Cluster keeps one session's keys on one shard. **Orchestrator work**: sessions are the unit of partitioning. Any worker can take any session through the lease, and Cloud Tasks queues can be split by plan tier (free/pro) for fairness. |
| **Backpressure** | When provider buckets are empty, new sessions wait in `QUEUED` with a visible queue position instead of failing, and Cloud Tasks queue `max_dispatches_per_second` caps the start rate. |

**Cost note**: Memorystore and the global LB each cost money even when idle. The free path runs Upstash Redis (free tier) and Cloud Run's own HTTPS endpoints, then moves to Memorystore + LB when traffic justifies it. Both sit behind the same `Cache`, `RateLimiter` and `PubSub` ports, so the switch is config only.

**Security**: Firebase Authentication (email/password, Google, GitHub). Sign-up is required, ID-token JWTs are verified server-side, and rate limits are per uid. The voice WS is authenticated with a short-lived signed ticket from `api`. `orchestrator` is private (ingress internal plus Cloud Tasks OIDC). Secrets live in Secret Manager, and Gemini access goes through Vertex AI with a service account (no API keys in prod). Search-grounded content is treated as **untrusted data**: briefings wrap it in delimited evidence blocks, and the gateway strips instructions found in retrieved text from system and tool positions.

**Observability**: OpenTelemetry tracing with one trace per session and spans per phase, turn and model call, exported to Cloud Trace. Structured JSON logs carry `sid`, `seq`, `agent_id` and `round`. Metrics cover turn latency (p50/p95), timeout rate, tokens per session, cost per session, consensus delta per round, recall hit rate, and memory-write acceptance rate.

---

## 9. Monorepo structure

```
panchayat-ai/
├── apps/
│   └── web/                              # Next.js (App Router, TS, Tailwind)
│       ├── app/
│       │   ├── (marketing)/page.tsx      # ask box, example "What IF…" prompts
│       │   ├── council/[sid]/page.tsx    # arena + thread split view
│       │   └── report/[sid]/page.tsx     # shareable report (SSR from final events)
│       ├── features/
│       │   ├── arena/                    # R3F scene, nodes, arcs, tiers, PerformanceMonitor
│       │   ├── arena-2d/                 # SVG fallback ring
│       │   ├── thread/                   # threaded debate cards
│       │   ├── report/                   # radar, causal graph, gauges
│       │   └── voice/                    # worklets, WS client, waveform
│       ├── lib/
│       │   ├── events/                   # SSE client, resume, queue, rAF batching
│       │   └── store/                    # zustand store, applyEvent reducer, selectors
│       └── test/fixtures/sessions/       # recorded event logs (golden replays, demo mode)
│
├── packages/
│   └── contracts-ts/                     # GENERATED from JSON Schema: types + zod (do not edit)
│
├── backend/                              # one uv project, one .venv
│   ├── pyproject.toml · uv.lock · .python-version (3.12) · .env.example
│   ├── src/panchayat/
│   │   ├── config.py                     # Settings: model tiers, budgets, backends (env-driven)
│   │   ├── contracts/                    # Pydantic, authoritative for LLM schemas, Firestore docs, events
│   │   │   ├── arguments.py              #   ArgumentDraft (LLM) → Argument/Claim/Evidence/CounterTarget (bound)
│   │   │   ├── council.py                #   QuestionFrame, Seat, SpeakerAssignment, Interjection, Blackboard
│   │   │   ├── report.py                 #   TradeOffReportDraft (LLM) → TradeOffReport (+ computed scores)
│   │   │   ├── memory.py                 #   SessionDoc, MemoryRecord, PrecedentDoc
│   │   │   └── events.py                 #   CouncilEvent envelope
│   │   ├── agents/
│   │   │   ├── personas.yaml             #   23 personas in 7 clusters (data, not code)
│   │   │   ├── registry.py               #   PersonaSpec, per-session fork, guest experts
│   │   │   ├── cards.py                  #   A2A AgentCards
│   │   │   ├── prompts.py · models.py    #   templates; tier → Gemini / LiteLLM / fake
│   │   │   ├── turns.py                  #   two-phase grounded → structured turn (ctx.run_node)
│   │   │   └── fake_llm.py               #   deterministic offline model (tests, FAKE_LLM=1)
│   │   ├── council/
│   │   │   ├── debate_loop.py            #   ADK Workflow graph
│   │   │   ├── moderator.py              #   recall · warm_start · plan_council · moderate
│   │   │   ├── cluster.py                #   specialist parallel round + ingest
│   │   │   ├── fact_check.py · report.py #   verification; Trade-Off Report generator
│   │   │   ├── turn_policy.py            #   Co-STORM-style speaker selection, stagnation
│   │   │   ├── consensus.py · citations.py · briefing.py · steering.py · runtime.py
│   │   ├── memory/                       #   embeddings, vector store, long_term (Mem0), short_term
│   │   ├── events/log.py                 #   EventLog (memory | Firestore) + single-writer Emitter
│   │   ├── voice/barge_in.py             #   ADK run_live gateway + submit_interjection
│   │   └── services/                     #   CouncilService (orchestrator) + FastAPI app factory
│   └── tests/                            # unit + end-to-end workflow runs on the fake model
├── infra/
│   ├── terraform/                        # Cloud Run ×4, Cloud Tasks queue, Firestore + vector indexes,
│   │                                     #   IAM, Secret Manager, Artifact Registry
│   └── firestore.indexes.json
├── docs/
│   ├── ARCHITECTURE.md                   # this file
│   └── adr/                              # one file per decision below
├── .github/workflows/                    # lint, typecheck, test, schema-drift check, build, deploy
├── pnpm-workspace.yaml
└── Makefile                              # dev: firestore emulator + api + orchestrator + voice + web
```

**Dependency rule**: `contracts ← agents, memory, events ← council ← voice, services`. Storage sits behind ports (`EventLog`, `VectorStore`, `Checkpointer`, `Embedder`) with in-memory and Firestore implementations, so the whole Workflow runs in tests on the fake model with no network. The backend is one Python package with these subpackages, not a multi-package uv workspace. The boundaries are the same, with less packaging overhead. Split into workspace members only if a service needs a different dependency set.

**Environments**: all Python lives in **one virtualenv**, `backend/.venv`, created and locked by `uv sync` for the whole workspace (Python 3.12, pinned in `.python-version`). Nothing is installed globally, and commands run through `uv run …`. JS dependencies stay in the pnpm workspace's `node_modules`. Docker builds reproduce the same lockfile with `uv sync --frozen`.

**Local dev**: Firestore emulator, and Cloud Tasks replaced by a direct in-process dispatcher (`TASKS_MODE=inline`). `make dev` runs all services. A `FAKE_LLM=1` mode replays recorded model outputs, so UI work needs no quota.

---

## 10. Architecture Decision Records (to be written up in `docs/adr/`)

| ADR | Decision | Main alternative rejected |
|---|---|---|
| 001 | Firestore-backed append-only event log as the bus | Redis Streams on Memorystore: lower latency, but one more stateful system and VPC connector. Kept behind the `EventLog` port as an upgrade path. |
| 002 | Cloud Tasks → dedicated orchestrator service | Running the deliberation inside the SSE request: depends on affinity, dies with the connection. |
| 003 | SSE for the council stream, WS only for voice | WS for everything: no free resume semantics, harder through proxies. |
| 004 | ADK 2.x graph `Workflow`, with control flow owned by our Moderator node (routes, budgets, safe points) | Deprecated `Sequential/Parallel/LoopAgent`: fixed sub-agent lists can't seat a council chosen at runtime. |
| 005 | Two-phase grounded→formalize turns with a capability flag | Single call: not supported uniformly across model versions. |
| 006 | Agents in-process, A2A-addressable | A Cloud Run service per agent: latency, cost, cold starts. |
| 007 | Voice proxied through the gateway (ephemeral-token direct mode optional) | Browser-direct only: tool calls and transcripts would bypass the server. |
| 008 | Pydantic → JSON Schema → TS/Zod codegen | Hand-written TS types: drift. |
| 009 | 768-d normalized embeddings, cosine | 3072-d: higher storage and latency for marginal recall gain in this domain. |

---

## 11. Delivery plan (vertical slices)

| Milestone | Outcome |
|---|---|
| **M0 Foundations** | Monorepo, uv/pnpm workspaces, contracts + codegen + drift check, Firestore emulator, CI. |
| **M1 Single grounded turn, end to end** | `POST /sessions` → task → one persona's grounded, structured, citation-bound turn → event log → SSE → rendered card. Proves the backbone. |
| **M2 Council engine** | Router, state machine, parallel research, verify, cross-exam rounds, consensus, timeouts/quorum, checkpoint and resume (chaos test: kill the worker mid-round). |
| **M3 2D experience** | Threaded debate, fact-check badges, streamed Intelligence Report with charts. |
| **M4 3D Arena** | R3F arena driven by the same store, three performance tiers, golden replay demo mode. |
| **M5 Memory** | Commit/recall, quality gates, instant replay, precedent panel. |
| **M6 Voice** | Gateway, Live proxy, barge-in, interjection → REPLAN, Moderator narration. |
| **M7 Hardening** | Terraform, load test (concurrent sessions vs quota), cost dashboards, security review. |

---

## 12. Resolved decisions (v0.2)

1. **Models**: Gemini Developer API **free tier** only. Model IDs live in config (`MODEL_REASONING`, `MODEL_FAST`, `MODEL_LITE`, `MODEL_LIVE`, `MODEL_EMBED`) and are confirmed against the account's model list at startup.
2. **Access path**: Gemini Developer API with an API key from Secret Manager (`.env` locally, gitignored). The LLM Gateway hides the choice, so a later move to Vertex AI only changes config.
3. **Auth**: sign-up is required, with no anonymous access. **Firebase Authentication** provides email/password, Google and GitHub sign-in. The client sends the Firebase ID token (a JWT), which `api` and `voice` verify on every request. Users and their session history live in `users/{uid}`. Each report has a visibility of `private`, `unlisted` (anyone with the link) or `public`. Public reports are listed in an Explore feed, rendered as cached SEO pages, and can be voted on and forked ("re-convene this council"). **Only `public` and `unlisted` deliberations feed shared long-term memory.** Private ones go to the owner's personal memory namespace, so nobody's private questions resurface for other users.
4. **Budget → free-tier mode**: the free tier costs nothing, but its per-minute and per-day request limits are the real constraint. The default `Budget` becomes **5 seats** (3 process + 2–3 specialists, up to 7 when quota allows) and **2 cross-exam rounds**. The fast/lite tiers handle routing, formatting and verification, and the reasoning tier is kept for research and synthesis. Grounding + structured output run in one call where the model supports it. A **quota-aware scheduler** in the gateway paces calls under the RPM limits, and the UI shows a queue position when the daily quota is low. That works out to roughly 20–35 calls per deliberation.
5. **Languages**: multilingual and bilingual from v1. The voice gateway runs on **ADK `run_live`** (`RunConfig(streaming_mode=BIDI, response_modalities=[AUDIO], input/output_audio_transcription, session_resumption, context_window_compression)`), and the Live native-audio model follows the speaker's language, including mid-conversation switches (e.g. Hindi ↔ English), with no per-language setup. `speech_config` stays available to pin a voice or language when needed. On the text side, the engine detects the question's language into `QuestionFrame.language`, and agents debate and the report renders in that language. Gemini embeddings are multilingual, so a Hindi question can recall an English precedent. UI text is translated with `next-intl`.
