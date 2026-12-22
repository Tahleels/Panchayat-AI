<div align="center">

<a href="https://youtu.be/ek39eDWSCRw"><img src="docs/assets/video.jpg" alt="Watch the Panchayat AI demo on YouTube" width="100%" /></a>
<sub><a href="https://youtu.be/ek39eDWSCRw"><b>▶ Watch the 70-second demo on YouTube</b></a></sub>

# Panchayat AI

### The Living Council

**Ask a “what if”. A council of AI specialists researches it, argues it out and fact-checks each other live, then hands you the trade-offs.**

<p>
  <a href="https://panchayat-ai-nine.vercel.app"><img src="https://img.shields.io/badge/Live%20demo-Open%20the%20council-7f39ff?style=for-the-badge" alt="Live demo" /></a>
  <a href="https://youtu.be/ek39eDWSCRw"><img src="https://img.shields.io/badge/Watch%20the%20demo-70%20sec-e042ff?style=for-the-badge" alt="Watch the demo" /></a>
  <a href="#how-a-council-runs"><img src="https://img.shields.io/badge/How%20it%20works-Read-1d1d1d?style=for-the-badge" alt="How it works" /></a>
</p>

![Python](https://img.shields.io/badge/Python-3.12-1d1d1d?style=flat-square&logo=python&logoColor=white)
![Google ADK](https://img.shields.io/badge/Google_ADK-2.x-7f39ff?style=flat-square&logo=google&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini-3-e042ff?style=flat-square&logo=googlegemini&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-1d1d1d?style=flat-square&logo=nextdotjs&logoColor=white)
![React Three Fiber](https://img.shields.io/badge/R3F-3D_arena-fa8100?style=flat-square&logo=threedotjs&logoColor=white)
![License](https://img.shields.io/badge/License-Apache_2.0-00b2ff?style=flat-square)


</div>

---

A search engine gives you ten links that disagree. Panchayat AI gives you the disagreement itself, structured.

You ask something like *“What if Pune introduced a 4-day workweek for IT companies?”* A Moderator frames it and seats the specialists the question actually needs: a labour economist, a fiscal analyst, a public-health expert, a Skeptic, and a guest expert it invents when nobody on the bench fits. They research with Google Search, make typed claims with cited evidence, rebut each other, and get checked by a Fact-Checker. You can step in mid-debate. When the council converges, you get a **Trade-Off Report** whose confidence score is computed from the debate record, not claimed by a model.

> *Panchayat*: the traditional village council of South Asia, where elders debate a matter in the open before a decision is made.

<div align="center">
<img src="docs/assets/council.webp" alt="A council in session: 3D arena of specialists on the left, the intelligence report with a confidence score and trade-off radar on the right" width="100%" />
</div>

## See it in action

<div align="center">
  <a href="https://youtu.be/ek39eDWSCRw"><img src="docs/assets/demo.gif" alt="A live council debating a 4-day workweek for Pune" width="85%" /></a>
  <br />
  <sub><a href="https://youtu.be/ek39eDWSCRw"><b>Watch the full demo (70 sec)</b></a>: the council convenes, debates live, fact-checks itself and lands a trade-off report.</sub>
</div>

## What makes it different

|  |  |
|---|---|
| **Seated on demand** | 23 specialist personas, from economists and planners to an ethicist and a historian. The Moderator picks the ones whose expertise covers every dimension of *your* question and who will genuinely disagree. |
| **Typed arguments, not chat** | Every turn is a schema: claims, evidence references, confidence, the claims it rebuts, and a stance on each impact dimension. The UI is a projection of that data. |
| **Citations you can trust** | Sources come from Gemini's search grounding metadata, never from model prose. A URL the model writes itself is thrown away. |
| **A Fact-Checker in the room** | Claims are re-verified every round and marked *verified*, *contested*, *unsupported* or *unverifiable*. |
| **You can interrupt** | Add a constraint or challenge an agent mid-debate; the council re-plans at the next safe point. |
| **Confidence is computed** | The final score is built from evidence coverage, fact-check results, agreement and participation, all visible in the report. |
| **The dissent survives** | The strongest minority view is kept in the report, so a confident answer never hides a real risk. |
| **Runs on the free tier** | Calls are paced per model and fail over across Gemini, Gemma and (optionally) OpenRouter when a quota runs out. |

## How a council runs

```mermaid
flowchart LR
    Q([Your question]) --> F[Frame<br/><sub>proposition, dimensions,<br/>sub-questions</sub>]
    F --> P[Seat the council<br/><sub>specialists + guest experts</sub>]
    P --> R[Research<br/><sub>Google Search grounding</sub>]
    R --> D[Debate rounds<br/><sub>claims, rebuttals,<br/>counter-targets</sub>]
    D --> V[Fact-check]
    V --> C{Converged?}
    C -- no --> D
    C -- yes --> S[Trade-Off Report]
    U([You interject]) -. re-plan at a safe point .-> D
```

Every step is appended to an ordered event log. The 3D arena, the debate thread and the report are all pure projections of that log, streamed over Server-Sent Events, so refreshing the page or opening a shared link replays the whole council exactly.

## Architecture

```
apps/web                Next.js 16 · React 19 · Tailwind 4 · React Three Fiber · Zustand · Motion
  └─ council store      one reducer over the CouncilEvent stream (SSE, resumable)
        ▲
        │  POST /v1/sessions · GET /v1/sessions/{id}/events · POST …/interjections
        ▼
backend                 FastAPI · Google ADK 2.x Workflow · Pydantic contracts
  ├─ council/           moderator, debate loop, fact-check, consensus, report, citations
  ├─ agents/            persona registry (YAML → A2A Agent Cards), prompts, model routing
  ├─ memory/            short-term checkpoints, long-term precedents (vector recall)
  └─ events/            append-only event log (in-memory or Firestore)
        │
        ▼
Gemini API              Search grounding · structured output · embeddings · Live (voice)
```

The full design is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and the memory layout is in [docs/MEMORY_SCHEMA.md](docs/MEMORY_SCHEMA.md).

### Model routing

Different calls need different things, so they go to different models:

| Call | Needs | Default model |
|---|---|---|
| Research turns, fact-checks, background briefing | Google Search | `gemini-3.6-flash` |
| Framing, planning, formalizing, moderator questions | JSON only | `gemma-4-31b-it` (separate, larger free quota) |
| Fallbacks when a model is rate-limited or overloaded | — | `gemini-3.5-flash-lite` → `gemma-4-31b-it` → `gemma-4-26b-a4b-it` → OpenRouter |

On Gemini 3+, search and the structured answer go out in **one** request, halving calls per turn. If no search-capable model has quota left, the turn still runs without search instead of the debate failing.

## Quick start

**You need:** Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 20+ with [pnpm](https://pnpm.io), and a free [Gemini API key](https://aistudio.google.com/apikey).

### 1. Backend

```bash
cd backend
cp .env.example .env          # then put your key on the GOOGLE_API_KEY= line
uv sync
uv run uvicorn --factory panchayat.services.app:create_app --port 8080
```

> **No key yet?** Set `FAKE_LLM=1` in `.env` to run a whole council offline with deterministic fake outputs. No API calls, no quota.

### 2. Frontend

```bash
cd apps/web
pnpm install
pnpm dev                      # http://localhost:3000
```

The frontend talks to `http://127.0.0.1:8080` by default; set `NEXT_PUBLIC_API_URL` to point it elsewhere.

### 3. Ask

Open [localhost:3000](http://localhost:3000), type a “what if”, and press **Convene council**.

## Configuration

All settings live in `backend/.env` (see [`.env.example`](backend/.env.example) for every option, with comments). The ones you're most likely to touch:

| Variable | What it does | Default |
|---|---|---|
| `GOOGLE_API_KEY` | Gemini Developer API key | — |
| `OPENROUTER_API_KEY` | Optional extra fallback models | empty (off) |
| `FAKE_LLM` | `1` = offline demo mode | `0` |
| `MODEL_FAST` / `MODEL_STRUCTURED` | Search tier / JSON tier | `gemini-3.6-flash` / `gemma-4-31b-it` |
| `MODEL_FALLBACKS` | Failover order when a model runs out of quota | see above |
| `MODEL_RPM` / `GEMMA_RPM` | Requests per minute per model | `10` / `25` |
| `MAX_SPECIALISTS` / `MAX_ROUNDS` | Council size and length | `4` / `2` |
| `BACKEND` | `memory` or `firestore` | `memory` |
| `CORS_ORIGINS` | Browser origins allowed to call the API | `localhost:3000` |

> On the Gemini free tier a full council takes a few minutes and can hit daily limits. Enabling billing on the key removes the bottleneck; Flash is inexpensive.

## API

| Method | Path | |
|---|---|---|
| `POST` | `/v1/sessions` | Start a council for a question |
| `GET` | `/v1/sessions/{id}/events` | Live event stream (SSE, resumable with `Last-Event-ID`) |
| `POST` | `/v1/sessions/{id}/interjections` | Add a constraint or challenge mid-debate |
| `WS` | `/v1/voice/{id}` | Talk to the Moderator (Gemini Live) |
| `GET` | `/v1/agents` | The persona roster |
| `GET` | `/a2a/{persona}/.well-known/agent-card.json` | A2A Agent Card for each specialist |
| `GET` | `/healthz` | Health check |

Interactive docs are served at `/docs` when the backend is running.

## Development

```bash
# backend
cd backend
uv run pytest -q              # unit, API, end-to-end council and resilience tests
uv run ruff check src tests

# frontend
cd apps/web
pnpm exec tsc --noEmit
pnpm lint
```

The end-to-end tests run a complete council on the fake model, so they need no key and no network.

### Adding a specialist

Personas are data. Add an entry to [`backend/src/panchayat/agents/personas.yaml`](backend/src/panchayat/agents/personas.yaml) with an `id`, `display_name`, `cluster`, a `summary` of its expertise, search `tags` and the impact `dimensions` it covers. The Moderator can seat it from then on, and it gets its own A2A Agent Card. No engine changes.

## Project layout

```
.
├── apps/web/            Next.js frontend: landing page, 3D arena, debate thread, report
├── backend/
│   ├── src/panchayat/   council engine, agents, contracts, memory, API
│   └── tests/
├── docs/                architecture, memory schema, screenshots
└── infra/               Firestore indexes
```

## License

[Apache 2.0](LICENSE)
