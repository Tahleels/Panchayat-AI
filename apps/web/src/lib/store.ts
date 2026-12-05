"use client";

import { create } from "zustand";

import type {
  AgentState,
  Argument,
  Claim,
  CouncilEvent,
  CounterTarget,
  Evidence,
  Interjection,
  QuestionFrame,
  ResilienceTelemetry,
  RoundSummary,
  Seat,
  TradeOffReport,
} from "./contracts";

export type SessionStatus = "idle" | "connecting" | "running" | "completed" | "failed" | "replayed";

export interface Edge extends CounterTarget {
  id: string;
  fromAgent: string;
  round: number;
  seq: number;
}

export interface ThreadItem {
  kind: "turn" | "interjection" | "question";
  id: string;
  seq: number;
}

export interface CouncilState {
  sid: string | null;
  status: SessionStatus;
  phase: string;
  lastSeq: number;
  frame: QuestionFrame | null;
  seats: Seat[];
  rationale: string;
  agentStates: Record<string, AgentState>;
  turns: Record<string, Argument>;
  claims: Record<string, Claim>;
  edges: Edge[];
  rounds: RoundSummary[];
  consensus: number | null;
  perDimension: Record<string, { mean: number; agreement: number }>;
  interjections: Record<string, Interjection>;
  questions: Record<string, { question: string; round: number; addressed_to: string[] }>;
  timeline: ThreadItem[];
  report: TradeOffReport | null;
  replayedFrom: string | null;
  recalled: { findings: { text: string; similarity: number }[]; precedent: { question: string; similarity: number } | null } | null;
  memory: { committed: boolean; reason: string; ops: string[] } | null;
  resilience: ResilienceTelemetry | null;
  errors: string[];
  currentRound: number;
}

export const initialState = (sid: string | null = null): CouncilState => ({
  sid,
  status: sid ? "connecting" : "idle",
  phase: "",
  lastSeq: 0,
  frame: null,
  seats: [],
  rationale: "",
  agentStates: {},
  turns: {},
  claims: {},
  edges: [],
  rounds: [],
  consensus: null,
  perDimension: {},
  interjections: {},
  questions: {},
  timeline: [],
  report: null,
  replayedFrom: null,
  recalled: null,
  memory: null,
  resilience: null,
  errors: [],
  currentRound: 0,
});

/** Pure reducer: every UI surface (arena, thread, report) is a projection of the event log. */
export function applyEvent(s: CouncilState, e: CouncilEvent): CouncilState {
  if (e.seq <= s.lastSeq) return s; // idempotent under SSE reconnect/replay
  const p = e.payload;
  const next: CouncilState = { ...s, lastSeq: e.seq };

  switch (e.type) {
    case "session.status": {
      const status = p.status as string;
      if (status === "running") next.status = "running";
      if (status === "completed" || status === "failed" || status === "replayed") next.status = status;
      if (p.phase) next.phase = p.phase;
      if (p.memory) next.memory = p.memory;
      break;
    }
    case "memory.recalled":
      next.recalled = { findings: p.findings ?? [], precedent: p.precedent ?? null };
      next.phase = "warm_start";
      break;
    case "council.assembled":
      next.seats = p.seats;
      next.rationale = p.rationale ?? "";
      next.frame = p.frame ?? s.frame;
      next.phase = "debating";
      next.agentStates = Object.fromEntries((p.seats as Seat[]).map((x) => [x.persona_id, "idle" as AgentState]));
      if (p.resilience) next.resilience = p.resilience as ResilienceTelemetry;
      break;
    case "plan.revised":
      next.seats = [...s.seats, ...(p.added as Seat[])];
      next.agentStates = { ...s.agentStates, ...Object.fromEntries((p.added as Seat[]).map((x) => [x.persona_id, "idle"])) };
      break;
    case "agent.state":
      next.agentStates = { ...s.agentStates, [p.agent_id]: p.state };
      next.currentRound = Math.max(s.currentRound, p.round ?? 0);
      break;
    case "turn.completed": {
      const t = p.turn as Argument;
      next.turns = { ...s.turns, [t.turn_id]: t };
      if (t.claims.length) {
        next.claims = { ...s.claims, ...Object.fromEntries(t.claims.map((c) => [c.claim_id, c])) };
      }
      next.timeline = [...s.timeline, { kind: "turn", id: t.turn_id, seq: e.seq }];
      break;
    }
    case "claim.verified": {
      const c = s.claims[p.claim_id];
      if (c) {
        const verification = { verdict: p.verdict, rationale: p.rationale, evidence: p.evidence as Evidence[], checked_round: p.checked_round };
        next.claims = { ...s.claims, [c.claim_id]: { ...c, verification } };
      }
      break;
    }
    case "edge.created": {
      const src = (p.source_claim_id as string | null) ?? "";
      const fromAgent = src ? (s.claims[src]?.agent_id ?? src.split("-").slice(1, -2).join("-")) : "";
      next.edges = [...s.edges, { ...(p as CounterTarget), id: `${e.seq}`, fromAgent, round: s.currentRound, seq: e.seq }];
      break;
    }
    case "round.completed":
      next.rounds = [...s.rounds, p as RoundSummary];
      next.consensus = p.consensus;
      break;
    case "consensus.updated":
      next.consensus = p.consensus;
      next.perDimension = p.per_dimension ?? {};
      break;
    case "interjection.received": {
      const ij = p as Interjection;
      next.interjections = { ...s.interjections, [ij.interjection_id]: ij };
      next.timeline = [...s.timeline, { kind: "interjection", id: ij.interjection_id, seq: e.seq }];
      break;
    }
    case "moderator.question": {
      const id = `q${e.seq}`;
      next.questions = { ...s.questions, [id]: { question: p.question, round: s.currentRound, addressed_to: p.addressed_to ?? [] } };
      next.timeline = [...s.timeline, { kind: "question", id, seq: e.seq }];
      break;
    }
    case "resilience.updated":
      next.resilience = p as ResilienceTelemetry;
      break;
    case "report.completed":
      next.report = p.report as TradeOffReport;
      // A replayed precedent has no rounds; take the final consensus from the report itself.
      if (next.consensus == null) next.consensus = next.report.consensus_trajectory?.at(-1) ?? null;
      next.replayedFrom = p.replayed_from ?? null;
      next.phase = "report";
      break;
    case "error":
      next.errors = [...s.errors, `${p.scope ?? "session"}: ${p.message ?? "error"}`];
      break;
  }
  return next;
}

interface CouncilStore extends CouncilState {
  reset: (sid: string | null) => void;
  ingest: (events: CouncilEvent[]) => void;
  setStatus: (status: SessionStatus) => void;
}

export const useCouncil = create<CouncilStore>((set) => ({
  ...initialState(),
  reset: (sid) => set(() => initialState(sid)),
  ingest: (events) =>
    set((s) => {
      let state: CouncilState = s;
      for (const e of events) state = applyEvent(state, e);
      return state;
    }),
  setStatus: (status) => set({ status }),
}));

// ------------------------------------------------------------------ selectors

export const seatById = (s: CouncilState) => Object.fromEntries(s.seats.map((x) => [x.persona_id, x]));

/** Turn that owns a claim id (c-{agent}-{round}-{i} → {sid}:{round}:{agent}). */
export function turnForClaim(s: CouncilState, claimId: string): Argument | undefined {
  const c = s.claims[claimId];
  if (!c || !s.sid) return undefined;
  return s.turns[`${s.sid}:${c.round}:${c.agent_id}`];
}

export const isTerminal = (status: SessionStatus) => status === "completed" || status === "failed" || status === "replayed";
