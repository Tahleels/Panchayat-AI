// Mirrors backend/src/panchayat/contracts/*. Keep in sync (codegen from JSON Schema is planned).

export type ClaimKind = "factual" | "causal" | "predictive" | "normative";
export type RelationKind = "supports" | "rebuts" | "qualifies" | "questions";
export type VerdictKind = "verified" | "contested" | "unsupported" | "unverifiable";
export type TurnStatus = "ok" | "timeout" | "failed" | "superseded";
export type AgentState = "idle" | "thinking" | "searching" | "speaking" | "done" | "timeout" | "superseded";

export interface Evidence {
  ref: number;
  url: string;
  title: string;
  snippet?: string | null;
  support_confidence?: number | null;
}

export interface Verification {
  verdict: VerdictKind;
  rationale: string;
  evidence: Evidence[];
  checked_round: number;
}

export interface Claim {
  claim_id: string;
  agent_id: string;
  round: number;
  text: string;
  kind: ClaimKind;
  confidence: number;
  evidence: Evidence[];
  verification?: Verification | null;
}

export interface CounterTarget {
  source_claim_id?: string | null;
  target_claim_id: string;
  target_agent_id: string;
  relation: RelationKind;
  strength: number;
  reason: string;
}

export interface Argument {
  turn_id: string;
  agent_id: string;
  round: number;
  kind: "opening" | "rebuttal";
  status: TurnStatus;
  headline: string;
  body: string;
  claims: Claim[];
  counter_targets: CounterTarget[];
  stance: Record<string, number>;
  directive?: string | null;
  model?: string | null;
  latency_ms?: number | null;
}

export interface Seat {
  persona_id: string;
  display_name: string;
  mandate: string;
  cluster: string;
  is_guest: boolean;
}

export interface QuestionFrame {
  question: string;
  proposition: string;
  language: string;
  geography?: string | null;
  horizon?: string | null;
  dimensions: string[];
  sub_questions: string[];
  controversy_axes: string[];
}

export interface RoundSummary {
  round: number;
  consensus: number;
  delta: number | null;
  novelty: number;
  speakers: string[];
  timed_out: string[];
  superseded: string[];
  moderator_note: string;
}

export interface Interjection {
  interjection_id: string;
  session_id: string;
  text: string;
  kind: "constraint" | "question" | "challenge" | "new_angle";
  urgency: "normal" | "redirect";
  target_agent?: string | null;
  source: "voice" | "text";
  created_at: string;
}

export interface ConfidenceBreakdown {
  evidence_coverage: number;
  verified_ratio: number;
  agreement: number;
  participation: number;
  overall: number;
}

export interface RadarAxis {
  dimension: string;
  mean_stance: number;
  agreement: number;
  by_agent: Record<string, number>;
}

export interface TradeOff {
  dimension: string;
  upside: string;
  downside: string;
  who_benefits: string[];
  who_bears_cost: string[];
  claim_ids: string[];
}

export interface Scenario {
  name: string;
  narrative: string;
  triggers: string[];
  likelihood: number;
}

export interface TradeOffReport {
  session_id: string;
  question: string;
  language: string;
  executive_summary: string;
  verdict: string;
  tradeoffs: TradeOff[];
  scenarios: Scenario[];
  recommendations: string[];
  open_questions: string[];
  minority_report?: string | null;
  confidence: ConfidenceBreakdown;
  radar: RadarAxis[];
  consensus_trajectory: number[];
  key_claims: Claim[];
  citations: Evidence[];
  council: string[];
  rounds: number;
}

export interface ResilienceFailover {
  from: string;
  to: string;
  reason: string;
}

export interface ResilienceTelemetry {
  tier: string;
  search_calls: number;
  saved_calls: number;
  json_calls: number;
  embed_calls: number;
  cache_hits: number;
  models_used: Record<string, number>;
  retrieval_sources: string[];
  failovers: ResilienceFailover[];
}

export const EVENT_TYPES = [
  "session.status",
  "memory.recalled",
  "council.assembled",
  "plan.revised",
  "agent.state",
  "turn.completed",
  "claim.verified",
  "edge.created",
  "round.completed",
  "consensus.updated",
  "interjection.received",
  "moderator.question",
  "resilience.updated",
  "report.completed",
  "error",
] as const;
export type EventType = (typeof EVENT_TYPES)[number];

export interface CouncilEvent {
  v: 1;
  sid: string;
  seq: number;
  ts: string;
  type: EventType;
  ephemeral: boolean;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  payload: Record<string, any>;
}
