"use client";

import { HelpCircle, Mic, UserRound } from "lucide-react";
import { motion } from "motion/react";
import { useMemo } from "react";

import type { Argument } from "@/lib/contracts";
import { humanize } from "@/lib/personas";
import { seatById, turnForClaim, useCouncil, type CouncilState } from "@/lib/store";

import { TurnCard } from "./turn-card";

type Node =
  | { kind: "turn"; turn: Argument; seq: number; children: Node[] }
  | { kind: "interjection"; id: string; seq: number }
  | { kind: "question"; id: string; seq: number };

/** Reddit-style tree: a rebuttal nests under the turn whose claim it targets. */
function buildTree(s: CouncilState): Node[] {
  const roots: Node[] = [];
  const byTurn = new Map<string, Node & { kind: "turn" }>();
  for (const item of s.timeline) {
    if (item.kind !== "turn") {
      roots.push({ kind: item.kind, id: item.id, seq: item.seq });
      continue;
    }
    const turn = s.turns[item.id];
    if (!turn) continue;
    const node = { kind: "turn" as const, turn, seq: item.seq, children: [] as Node[] };
    byTurn.set(turn.turn_id, node);
    const target = turn.counter_targets[0];
    const parent = target ? turnForClaim(s, target.target_claim_id) : undefined;
    const parentNode = parent ? byTurn.get(parent.turn_id) : undefined;
    if (parentNode && parentNode.turn.turn_id !== turn.turn_id) parentNode.children.push(node);
    else roots.push(node);
  }
  return roots;
}

function UserCard({ id }: { id: string }) {
  const ij = useCouncil((s) => s.interjections[id]);
  if (!ij) return null;
  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.98 }}
      animate={{ opacity: 1, scale: 1 }}
      className="relative overflow-hidden rounded-2xl bg-primary/[0.12] p-5 ring-1 ring-primary/35"
    >
      <div className="flex items-center gap-3">
        <span className="grid size-9 place-items-center rounded-full bg-primary text-primary-foreground">
          {ij.source === "voice" ? <Mic className="size-4" /> : <UserRound className="size-4" />}
        </span>
        <div>
          <p className="font-semibold">You stepped into the Panchayat</p>
          <p className="font-mono text-[11px] tracking-[0.03em] uppercase text-primary/80">
            {ij.urgency === "redirect" ? "Redirect — round interrupted" : "Constraint — applied next round"}
            {ij.target_agent ? ` · to ${humanize(ij.target_agent)}` : ""}
          </p>
        </div>
      </div>
      <p className="mt-3 text-[17px] leading-relaxed">“{ij.text}”</p>
    </motion.div>
  );
}

function ModeratorQuestion({ id }: { id: string }) {
  const q = useCouncil((s) => s.questions[id]);
  if (!q) return null;
  return (
    <div className="flex gap-3 rounded-2xl bg-violet/[0.1] p-5 ring-1 ring-violet/30">
      <HelpCircle className="mt-0.5 size-5 shrink-0 text-violet" />
      <div>
        <p className="font-mono text-[11px] tracking-[0.03em] uppercase text-violet">The Moderator opens a new angle</p>
        <p className="mt-1.5 text-[16px] leading-relaxed">{q.question}</p>
      </div>
    </div>
  );
}

function Branch({ node, depth, seats }: { node: Node; depth: number; seats: ReturnType<typeof seatById> }) {
  if (node.kind === "interjection") return <UserCard id={node.id} />;
  if (node.kind === "question") return <ModeratorQuestion id={node.id} />;
  return (
    <div>
      <TurnCard turn={node.turn} seat={seats[node.turn.agent_id]} depth={depth} />
      {node.children.length > 0 && (
        <div className="relative mt-3 ml-4 space-y-3 border-l border-foreground/10 pl-4 md:ml-6 md:pl-6">
          {node.children.map((c) => (
            <Branch key={c.kind === "turn" ? c.turn.turn_id : c.id} node={c} depth={depth + 1} seats={seats} />
          ))}
        </div>
      )}
    </div>
  );
}

export function Thread() {
  const state = useCouncil();
  const tree = useMemo(() => buildTree(state), [state]);
  const seats = useMemo(() => seatById(state), [state]);

  if (tree.length === 0) return <ThreadSkeleton />;
  return (
    <div className="space-y-4">
      {tree.map((n) => (
        <Branch key={n.kind === "turn" ? n.turn.turn_id : n.id} node={n} depth={0} seats={seats} />
      ))}
    </div>
  );
}

function ThreadSkeleton() {
  const phase = useCouncil((s) => s.phase);
  const label =
    phase === "warm_start" ? "Researching the background…" : phase === "debating" ? "Specialists are preparing opening statements…" : "Convening the council…";
  return (
    <div className="space-y-4">
      <p className="eyebrow animate-pulse-soft">{label}</p>
      {[0, 1, 2].map((i) => (
        <div key={i} className="matte rounded-2xl p-6" style={{ opacity: 1 - i * 0.25 }}>
          <div className="flex items-center gap-3">
            <div className="size-9 animate-pulse rounded-full bg-foreground/10" />
            <div className="h-3 w-40 animate-pulse rounded-full bg-foreground/10" />
          </div>
          <div className="mt-5 h-4 w-3/4 animate-pulse rounded-full bg-foreground/10" />
          <div className="mt-3 h-3 w-full animate-pulse rounded-full bg-foreground/[0.06]" />
          <div className="mt-2 h-3 w-5/6 animate-pulse rounded-full bg-foreground/[0.06]" />
        </div>
      ))}
    </div>
  );
}
