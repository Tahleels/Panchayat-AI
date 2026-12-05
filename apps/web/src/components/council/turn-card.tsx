"use client";

import { CornerDownRight, ExternalLink, Hourglass, Scissors, XCircle } from "lucide-react";
import { motion } from "motion/react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Argument, Claim, Seat } from "@/lib/contracts";
import { RELATION_COLORS, VERDICT_STYLE, clusterColor, humanize, initials } from "@/lib/personas";
import { useCouncil } from "@/lib/store";
import { cn } from "@/lib/utils";

export function Avatar({ seat, size = 36 }: { seat?: Seat; size?: number }) {
  const color = clusterColor(seat?.cluster);
  return (
    <span
      className="grid shrink-0 place-items-center rounded-full font-mono text-[11px] font-semibold text-vinyl"
      style={{ width: size, height: size, background: color, boxShadow: `0 0 0 3px ${color}26` }}
    >
      {seat ? initials(seat.display_name) : "?"}
    </span>
  );
}

function StanceStrip({ stance }: { stance: Record<string, number> }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {Object.entries(stance).map(([d, v]) => (
        <span
          key={d}
          className="inline-flex items-center gap-1.5 rounded-full bg-foreground/[0.04] px-2.5 py-1 font-mono text-[11px] tracking-[0.03em] uppercase ring-1 ring-foreground/10"
        >
          <span className="text-muted-foreground">{humanize(d)}</span>
          <span className={cn("tabular-nums", v > 0.15 ? "text-teal" : v < -0.15 ? "text-rose" : "text-foreground/70")}>
            {v > 0 ? "+" : ""}
            {v.toFixed(2)}
          </span>
        </span>
      ))}
    </div>
  );
}

function ClaimRow({ claim }: { claim: Claim }) {
  const live = useCouncil((s) => s.claims[claim.claim_id]) ?? claim;
  const verdict = live.verification ? VERDICT_STYLE[live.verification.verdict] : null;
  return (
    <li className="group rounded-xl bg-foreground/[0.025] px-3.5 py-3 ring-1 ring-foreground/[0.06] transition-colors hover:bg-foreground/[0.04]">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-[11px] tracking-[0.03em] uppercase text-muted-foreground">{live.kind}</span>
        <span className="h-1 w-14 overflow-hidden rounded-full bg-foreground/10" title={`Confidence ${Math.round(live.confidence * 100)}%`}>
          <span className="block h-full rounded-full bg-primary/80" style={{ width: `${live.confidence * 100}%` }} />
        </span>
        {verdict && (
          <Tooltip>
            <TooltipTrigger asChild>
              <span className={cn("rounded-full px-2 py-0.5 font-mono text-[11px] tracking-[0.03em] uppercase ring-1", verdict.className)}>
                {verdict.label}
              </span>
            </TooltipTrigger>
            <TooltipContent className="max-w-xs">{live.verification?.rationale}</TooltipContent>
          </Tooltip>
        )}
      </div>
      <p className="mt-1.5 text-[15px] leading-relaxed text-foreground/90">
        {live.text}
        {live.evidence.map((e) => (
          <a
            key={e.ref}
            href={e.url}
            target="_blank"
            rel="noreferrer"
            title={e.title}
            className="ml-1 inline-flex -translate-y-0.5 items-center rounded-md bg-primary/12 px-1.5 font-mono text-[11px] text-primary ring-1 ring-primary/25 transition-colors hover:bg-primary/25"
          >
            {e.ref}
          </a>
        ))}
      </p>
    </li>
  );
}

export function TurnCard({ turn, seat, depth = 0 }: { turn: Argument; seat?: Seat; depth?: number }) {
  const seats = useCouncil((s) => s.seats);
  const name = seat?.display_name ?? humanize(turn.agent_id);

  if (turn.status !== "ok") {
    const Icon = turn.status === "superseded" ? Scissors : turn.status === "timeout" ? Hourglass : XCircle;
    const msg =
      turn.status === "superseded" ? "was interrupted — the council pivoted to your input"
      : turn.status === "timeout" ? "ran out of time this round"
      : "couldn't complete this turn";
    return (
      <div className="flex items-center gap-3 rounded-2xl px-4 py-3 text-sm text-muted-foreground ring-1 ring-foreground/[0.06] ring-dashed">
        <Icon className="size-4" />
        <span><span className="text-foreground/80">{name}</span> {msg}</span>
        <span className="ml-auto font-mono text-[11px] tracking-[0.03em] uppercase">Round {turn.round}</span>
      </div>
    );
  }

  return (
    <motion.article
      initial={{ opacity: 0, y: 12, filter: "blur(4px)" }}
      animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
      transition={{ type: "spring", stiffness: 140, damping: 20 }}
      className={cn("matte rounded-2xl p-5 md:p-6", depth > 0 && "rounded-2xl")}
      id={`turn-${turn.agent_id}-${turn.round}`}
    >
      <header className="flex items-start gap-3">
        <Avatar seat={seat} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <span className="font-semibold tracking-[-0.01em]">{name}</span>
            {seat?.is_guest && <span className="rounded-full bg-foreground/10 px-2 py-0.5 font-mono text-[11px] tracking-[0.03em] uppercase">Guest</span>}
            <span className="font-mono text-[11px] tracking-[0.03em] uppercase text-muted-foreground">
              {turn.kind === "opening" ? "Opening" : `Round ${turn.round}`}
              {turn.latency_ms ? ` · ${(turn.latency_ms / 1000).toFixed(1)}s` : ""}
              {turn.model ? ` · ${turn.model.replace("openrouter/", "")}` : ""}
            </span>
          </div>
          {turn.counter_targets.length > 0 && (
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {turn.counter_targets.map((ct) => {
                const target = seats.find((s) => s.persona_id === ct.target_agent_id);
                return (
                  <Tooltip key={`${ct.target_claim_id}-${ct.relation}`}>
                    <TooltipTrigger asChild>
                      <span
                        className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-mono text-[11px] tracking-[0.08em] uppercase ring-1"
                        style={{ color: RELATION_COLORS[ct.relation], boxShadow: `inset 0 0 0 1px ${RELATION_COLORS[ct.relation]}40`, background: `${RELATION_COLORS[ct.relation]}12` }}
                      >
                        <CornerDownRight className="size-3" />
                        {ct.relation} {target?.display_name ?? humanize(ct.target_agent_id)}
                      </span>
                    </TooltipTrigger>
                    <TooltipContent className="max-w-xs">{ct.reason}</TooltipContent>
                  </Tooltip>
                );
              })}
            </div>
          )}
        </div>
      </header>

      <h3 className="mt-4 text-xl leading-snug font-semibold tracking-[-0.025em] text-balance">{turn.headline}</h3>
      <div className="mt-2.5 space-y-3 text-[15px] leading-relaxed text-foreground/75">
        {turn.body.split(/\n{2,}/).map((para, i) => (
          <p key={i}>{para.replace(/\*\*/g, "")}</p>
        ))}
      </div>

      {turn.claims.length > 0 && (
        <ul className="mt-4 space-y-2">
          {turn.claims.map((c) => (
            <ClaimRow key={c.claim_id} claim={c} />
          ))}
        </ul>
      )}

      <footer className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <StanceStrip stance={turn.stance} />
        {turn.claims.some((c) => c.evidence.length) && (
          <span className="inline-flex items-center gap-1 font-mono text-[11px] tracking-[0.03em] uppercase text-muted-foreground">
            <ExternalLink className="size-3" /> Grounded
          </span>
        )}
      </footer>
    </motion.article>
  );
}
