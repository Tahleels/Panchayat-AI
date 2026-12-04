"use client";

import { AlertTriangle, ArrowDownRight, ArrowUpRight, Lightbulb, Quote, RotateCcw } from "lucide-react";
import { motion } from "motion/react";

import { NumberTicker } from "@/components/ui/number-ticker";
import type { TradeOffReport } from "@/lib/contracts";
import { VERDICT_STYLE, humanize } from "@/lib/personas";
import { cn } from "@/lib/utils";

import { ScoreBar } from "./consensus-gauge";
import { RadarChart } from "./radar-chart";

const fade = (i: number) => ({
  initial: { opacity: 0, y: 16 },
  animate: { opacity: 1, y: 0 },
  transition: { delay: 0.06 * i, type: "spring" as const, stiffness: 120, damping: 20 },
});

function Section({ eyebrow, title, children, i = 0, className }: { eyebrow: string; title?: string; children: React.ReactNode; i?: number; className?: string }) {
  return (
    <motion.section {...fade(i)} className={cn("matte rounded-[1.6rem] p-6 md:p-8", className)}>
      <p className="eyebrow">{eyebrow}</p>
      {title && <h3 className="mt-3 text-2xl font-semibold tracking-[-0.03em]">{title}</h3>}
      <div className="mt-5">{children}</div>
    </motion.section>
  );
}

export function ReportView({ report, replayedFrom }: { report: TradeOffReport; replayedFrom?: string | null }) {
  const c = report.confidence;
  return (
    <div className="space-y-4">
      {/* -------------------------------------------------- verdict hero */}
      <motion.section {...fade(0)} className="relative overflow-hidden rounded-[1.8rem] bg-primary p-7 text-primary-foreground md:p-10">
        <div aria-hidden className="absolute -top-28 -right-20 size-80 rounded-full opacity-60 blur-3xl" style={{ background: "radial-gradient(circle,#ffd1f7,transparent 60%)" }} />
        <div className="relative flex flex-col gap-8 md:flex-row md:items-end md:justify-between">
          <div className="max-w-2xl">
            <p className="font-mono text-[11px] tracking-[0.18em] uppercase opacity-70">
              Intelligence report{replayedFrom ? " · from a previous council" : ""}
            </p>
            <h2 className="mt-3 text-3xl leading-[1.05] font-semibold tracking-[-0.04em] md:text-[2.6rem]">{report.verdict}</h2>
            <p className="mt-4 text-[16px] leading-relaxed opacity-85">{report.executive_summary}</p>
          </div>
          <div className="shrink-0 text-right">
            <div className="text-7xl leading-none font-semibold tracking-[-0.06em] tabular-nums">
              <NumberTicker value={Math.round(c.overall * 100)} className="!text-primary-foreground" />
              <span className="text-4xl">%</span>
            </div>
            <p className="mt-2 font-mono text-[11px] tracking-[0.16em] uppercase opacity-70">Confidence</p>
          </div>
        </div>
        {replayedFrom && (
          <p className="relative mt-6 inline-flex items-center gap-2 rounded-full bg-black/15 px-3 py-1.5 font-mono text-[11px] tracking-[0.1em] uppercase">
            <RotateCcw className="size-3.5" /> Answered instantly from memory
          </p>
        )}
      </motion.section>

      {/* -------------------------------------------------- radar + confidence */}
      <div className="grid gap-4 lg:grid-cols-[1.2fr_1fr]">
        <Section eyebrow="Trade-off radar" title="Where the council lands" i={1}>
          <div className="flex justify-center py-2">
            <RadarChart axes={report.radar} />
          </div>
          <p className="mt-2 text-center font-mono text-[10px] tracking-[0.12em] uppercase text-muted-foreground">
            <span className="text-primary">■</span> net stance &nbsp; <span className="text-teal">—</span> agreement &nbsp; ┄ neutral
          </p>
        </Section>
        <Section eyebrow="Why this confidence" title="Computed, not claimed" i={2}>
          <div className="space-y-5">
            <ScoreBar label="Evidence coverage" value={c.evidence_coverage} hint="Factual & causal claims with at least one citation" />
            <ScoreBar label="Verified by fact-check" value={c.verified_ratio} hint="Share of checked claims judged verified" />
            <ScoreBar label="Agreement" value={c.agreement} hint="1 − weighted stance dispersion in the final round" />
            <ScoreBar label="Participation" value={c.participation} hint="Scheduled turns that completed" />
          </div>
          <div className="mt-7">
            <p className="eyebrow">Consensus by round</p>
            <div className="mt-3 flex h-16 items-end gap-2">
              {report.consensus_trajectory.map((v, i) => (
                <div key={i} className="flex h-full flex-1 flex-col items-center gap-1.5">
                  <div className="relative w-full flex-1">
                    <motion.div
                      className="absolute inset-x-0 bottom-0 rounded-t-md bg-gradient-to-t from-violet/60 to-primary"
                      initial={{ height: 0 }}
                      animate={{ height: `${Math.max(6, v * 100)}%` }}
                      transition={{ delay: 0.3 + i * 0.08, type: "spring", stiffness: 80, damping: 16 }}
                    />
                  </div>
                  <span className="font-mono text-[9px] text-muted-foreground">R{i}</span>
                </div>
              ))}
            </div>
          </div>
        </Section>
      </div>

      {/* -------------------------------------------------- trade-offs */}
      <Section eyebrow="Trade-offs" title="What you gain, what it costs" i={3}>
        <div className="grid gap-3 md:grid-cols-2">
          {report.tradeoffs.map((t) => (
            <div key={t.dimension} className="rounded-2xl bg-white/[0.03] p-5 ring-1 ring-white/[0.07]">
              <p className="font-mono text-[11px] tracking-[0.14em] uppercase text-primary">{humanize(t.dimension)}</p>
              <div className="mt-3 space-y-2.5 text-[15px] leading-relaxed">
                <p className="flex gap-2"><ArrowUpRight className="mt-1 size-4 shrink-0 text-teal" />{t.upside}</p>
                <p className="flex gap-2"><ArrowDownRight className="mt-1 size-4 shrink-0 text-rose" />{t.downside}</p>
              </div>
              <div className="mt-4 flex flex-wrap gap-1.5 text-[12px]">
                {t.who_benefits.map((w) => <span key={`b${w}`} className="rounded-full bg-teal/10 px-2.5 py-1 text-teal ring-1 ring-teal/25">{w}</span>)}
                {t.who_bears_cost.map((w) => <span key={`c${w}`} className="rounded-full bg-rose/10 px-2.5 py-1 text-rose ring-1 ring-rose/25">{w}</span>)}
              </div>
            </div>
          ))}
        </div>
      </Section>

      {/* -------------------------------------------------- scenarios */}
      <Section eyebrow="Scenarios" title="How it could play out" i={4}>
        <div className="grid gap-3 md:grid-cols-3">
          {report.scenarios.map((s) => (
            <div key={s.name} className="flex flex-col rounded-2xl bg-white/[0.03] p-5 ring-1 ring-white/[0.07]">
              <div className="flex items-baseline justify-between">
                <p className="text-lg font-semibold capitalize tracking-[-0.02em]">{s.name}</p>
                <p className="font-mono text-sm tabular-nums text-primary">{Math.round(s.likelihood * 100)}%</p>
              </div>
              <p className="mt-2 flex-1 text-[14px] leading-relaxed text-foreground/75">{s.narrative}</p>
              {s.triggers.length > 0 && (
                <p className="mt-3 font-mono text-[10px] tracking-[0.1em] uppercase text-muted-foreground">
                  Triggers: {s.triggers.join(" · ")}
                </p>
              )}
            </div>
          ))}
        </div>
      </Section>

      <div className="grid gap-4 lg:grid-cols-2">
        <Section eyebrow="Recommendations" i={5}>
          <ul className="space-y-3">
            {report.recommendations.map((r) => (
              <li key={r} className="flex gap-3 text-[15px] leading-relaxed"><Lightbulb className="mt-0.5 size-4 shrink-0 text-apricot" />{r}</li>
            ))}
          </ul>
          {report.open_questions.length > 0 && (
            <>
              <p className="eyebrow mt-7">Still open</p>
              <ul className="mt-3 space-y-2 text-[14px] text-foreground/70">
                {report.open_questions.map((q) => <li key={q}>— {q}</li>)}
              </ul>
            </>
          )}
        </Section>
        {report.minority_report && (
          <Section eyebrow="Minority report" i={6}>
            <div className="flex gap-3">
              <AlertTriangle className="mt-1 size-5 shrink-0 text-apricot" />
              <p className="text-[16px] leading-relaxed">{report.minority_report}</p>
            </div>
          </Section>
        )}
      </div>

      {/* -------------------------------------------------- evidence */}
      {(report.key_claims.length > 0 || report.citations.length > 0) && (
        <Section eyebrow="Evidence" title="What held up" i={7}>
          <ul className="space-y-2.5">
            {report.key_claims.map((k) => (
              <li key={k.claim_id} className="flex items-start gap-3 rounded-xl bg-white/[0.03] px-4 py-3 ring-1 ring-white/[0.06]">
                <Quote className="mt-1 size-4 shrink-0 text-muted-foreground" />
                <div className="flex-1 text-[15px] leading-relaxed">
                  {k.text}
                  <span className="ml-2 font-mono text-[10px] uppercase tracking-[0.1em] text-muted-foreground">— {humanize(k.agent_id)}</span>
                </div>
                {k.verification && (
                  <span className={cn("shrink-0 rounded-full px-2 py-0.5 font-mono text-[10px] uppercase tracking-[0.1em] ring-1", VERDICT_STYLE[k.verification.verdict]?.className)}>
                    {VERDICT_STYLE[k.verification.verdict]?.label}
                  </span>
                )}
              </li>
            ))}
          </ul>
          {report.citations.length > 0 && (
            <ol className="mt-6 grid gap-x-6 gap-y-2 text-[13px] md:grid-cols-2">
              {report.citations.map((e) => (
                <li key={e.ref} className="flex gap-2 truncate">
                  <span className="font-mono text-primary">[{e.ref}]</span>
                  <a href={e.url} target="_blank" rel="noreferrer" className="truncate text-foreground/75 underline-offset-4 hover:text-foreground hover:underline">
                    {e.title}
                  </a>
                </li>
              ))}
            </ol>
          )}
        </Section>
      )}
    </div>
  );
}
