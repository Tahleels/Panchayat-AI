"use client";

import { useEffect, useState } from "react";

import type { AgentState, Seat } from "@/lib/contracts";
import type { Edge } from "@/lib/store";

import { Arena } from "./arena";

const DEMO_SEATS: Seat[] = [
  ["moderator", "Moderator", "process"],
  ["fact_checker", "Fact-Checker", "process"],
  ["skeptic", "Skeptic", "process"],
  ["labour_economist", "Labour Economist", "economic"],
  ["urban_planner", "Urban Planner", "systems"],
  ["public_health_expert", "Public Health", "human"],
  ["policy_expert", "Policy Expert", "governance"],
  ["historian", "Historian", "evidence"],
  ["ethicist", "Ethicist", "values"],
].map(([persona_id, display_name, cluster]) => ({ persona_id, display_name, cluster, mandate: "", is_guest: false }));

const SPEAKERS = DEMO_SEATS.filter((s) => !["moderator", "fact_checker"].includes(s.persona_id)).map((s) => s.persona_id);
const RELATIONS = ["supports", "rebuts", "rebuts", "qualifies"] as const;

/** Self-running arena for the landing page: agents light up and argue on a loop. */
export function DemoArena() {
  const [states, setStates] = useState<Record<string, AgentState>>({});
  const [edges, setEdges] = useState<Edge[]>([]);
  const [consensus, setConsensus] = useState(0.2);

  useEffect(() => {
    let seq = 0;
    const id = setInterval(() => {
      seq += 1;
      const a = SPEAKERS[Math.floor(Math.random() * SPEAKERS.length)]!;
      let b = SPEAKERS[Math.floor(Math.random() * SPEAKERS.length)]!;
      if (b === a) b = SPEAKERS[(SPEAKERS.indexOf(a) + 2) % SPEAKERS.length]!;
      setStates((s) => ({
        ...Object.fromEntries(Object.entries(s).map(([k, v]) => [k, v === "thinking" ? "done" : v])),
        [a]: "thinking",
        moderator: seq % 5 === 0 ? "thinking" : "idle",
      }));
      setEdges((e) => [
        ...e.slice(-12),
        {
          id: `${seq}`, seq, round: 0, fromAgent: a, target_agent_id: b, target_claim_id: "",
          relation: RELATIONS[seq % RELATIONS.length]!, strength: 0.4 + Math.random() * 0.6, reason: "",
        },
      ]);
      setConsensus((c) => (c > 0.75 ? 0.15 : c + 0.04));
    }, 1300);
    return () => clearInterval(id);
  }, []);

  return <Arena seats={DEMO_SEATS} agentStates={states} edges={edges} consensus={consensus} showLabels interactive={false} />;
}
