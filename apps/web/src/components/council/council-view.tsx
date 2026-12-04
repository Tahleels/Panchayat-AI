"use client";

import { ArrowLeft, CircleAlert, Database } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useMemo, useRef, useState } from "react";

import { Arena } from "@/components/arena/arena";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CLUSTER_LABEL, clusterColor, humanize } from "@/lib/personas";
import { isTerminal, useCouncil } from "@/lib/store";
import { useCouncilStream } from "@/lib/use-council-stream";
import { cn } from "@/lib/utils";

import { ConsensusGauge } from "./consensus-gauge";
import { InterjectionBar } from "./interjection-bar";
import { ReportView } from "./report-view";
import { Thread } from "./thread";
import { Avatar } from "./turn-card";

const PHASES = [
  ["warm_start", "Research"],
  ["debating", "Debate"],
  ["synthesizing", "Synthesis"],
  ["report", "Report"],
] as const;

function PhaseRail() {
  const phase = useCouncil((s) => s.phase);
  const status = useCouncil((s) => s.status);
  const idx = status === "completed" || status === "replayed" ? PHASES.length : PHASES.findIndex(([k]) => k === phase);
  return (
    <ol className="flex items-center gap-2">
      {PHASES.map(([k, label], i) => (
        <li key={k} className="flex items-center gap-2">
          <span
            className={cn(
              "inline-flex items-center gap-2 rounded-full px-3 py-1.5 font-mono text-[10px] tracking-[0.14em] uppercase ring-1 transition-colors",
              i < idx ? "bg-white/[0.06] text-foreground/80 ring-white/10"
              : i === idx ? "bg-primary/15 text-primary ring-primary/40"
              : "text-muted-foreground/60 ring-white/[0.06]",
            )}
          >
            {i === idx && <span className="size-1.5 animate-pulse rounded-full bg-primary" />}
            {label}
          </span>
          {i < PHASES.length - 1 && <span className="hidden h-px w-4 bg-white/10 sm:block" />}
        </li>
      ))}
    </ol>
  );
}

function Roster({ focusedId, onFocus }: { focusedId: string | null; onFocus: (id: string) => void }) {
  const seats = useCouncil((s) => s.seats);
  const states = useCouncil((s) => s.agentStates);
  if (!seats.length) return null;
  return (
    <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
      {seats.map((s) => {
        const st = states[s.persona_id];
        const active = st === "thinking" || st === "speaking" || st === "searching";
        return (
          <button
            key={s.persona_id}
            onClick={() => onFocus(s.persona_id)}
            title={s.mandate}
            className={cn(
              "flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-left transition-colors hover:bg-white/[0.05]",
              focusedId === s.persona_id && "bg-white/[0.06] ring-1 ring-white/10",
            )}
          >
            <Avatar seat={s} size={26} />
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[13px] font-medium">{s.display_name}</span>
              <span className="block truncate font-mono text-[9px] tracking-[0.12em] uppercase" style={{ color: clusterColor(s.cluster) }}>
                {s.is_guest ? "Guest expert" : CLUSTER_LABEL[s.cluster] ?? s.cluster}
              </span>
            </span>
            <span
              className={cn(
                "size-2 rounded-full",
                active ? "animate-pulse bg-primary" : st === "done" ? "bg-teal/80" : st === "timeout" || st === "superseded" ? "bg-rose/60" : "bg-white/15",
              )}
            />
          </button>
        );
      })}
    </div>
  );
}

function RoundsLog() {
  const rounds = useCouncil((s) => s.rounds);
  if (!rounds.length) return null;
  return (
    <ol className="space-y-2">
      {rounds.map((r) => (
        <li key={r.round} className="flex items-start gap-3 text-[13px]">
          <span className="mt-0.5 rounded-md bg-white/[0.05] px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground ring-1 ring-white/10">
            R{r.round}
          </span>
          <span className="flex-1 text-foreground/75">
            {r.speakers.length} spoke · consensus <span className="tabular-nums text-foreground">{Math.round(r.consensus * 100)}%</span>
            {r.delta != null && <span className="text-muted-foreground"> (Δ {r.delta.toFixed(2)})</span>}
            {r.moderator_note && <span className="block text-muted-foreground">{r.moderator_note}</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}

function Council({ sid }: { sid: string }) {
  useCouncilStream(sid);
  const status = useCouncil((s) => s.status);
  const frame = useCouncil((s) => s.frame);
  const seats = useCouncil((s) => s.seats);
  const agentStates = useCouncil((s) => s.agentStates);
  const edges = useCouncil((s) => s.edges);
  const consensus = useCouncil((s) => s.consensus);
  const report = useCouncil((s) => s.report);
  const replayedFrom = useCouncil((s) => s.replayedFrom);
  const recalled = useCouncil((s) => s.recalled);
  const errors = useCouncil((s) => s.errors);
  const memory = useCouncil((s) => s.memory);

  const [tab, setTab] = useState("debate");
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const switched = useRef(false);

  useEffect(() => {
    if (report && !switched.current) {
      switched.current = true;
      setTab("report");
    }
  }, [report]);

  const focus = (id: string) => {
    setFocusedId(id);
    document.getElementById(`turn-${id}-0`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  const question = frame?.question ?? report?.question;
  const arenaSeats = useMemo(() => seats, [seats]);

  return (
    <main className="relative mx-auto w-full max-w-[1500px] flex-1 px-4 pb-36 md:px-8">
      {/* -------------------------------------------------- header */}
      <header className="flex flex-col gap-5 py-6 md:flex-row md:items-center md:justify-between">
        <div className="flex min-w-0 items-center gap-4">
          <Link href="/" className="grid size-10 shrink-0 place-items-center rounded-full bg-white/[0.05] ring-1 ring-white/10 transition-colors hover:bg-white/10" aria-label="Back">
            <ArrowLeft className="size-4" />
          </Link>
          <div className="min-w-0">
            <p className="eyebrow">Council in session</p>
            <h1 className="mt-1 truncate text-xl font-semibold tracking-[-0.03em] md:text-2xl">{question ?? "Convening…"}</h1>
          </div>
        </div>
        <PhaseRail />
      </header>

      {errors.length > 0 && status === "failed" && (
        <div className="mb-4 flex items-center gap-3 rounded-2xl bg-rose/10 px-4 py-3 text-sm text-rose ring-1 ring-rose/30">
          <CircleAlert className="size-4 shrink-0" /> The council stopped. {errors.at(-1)?.replace(/^session:\s*/, "")}.
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
        {/* -------------------------------------------------- arena column */}
        <aside className="lg:sticky lg:top-4 lg:h-[calc(100vh-2rem)] lg:self-start">
          <div className="matte flex h-full flex-col overflow-hidden rounded-[1.8rem]">
            <div className="relative h-[340px] shrink-0 md:h-[420px] lg:h-auto lg:flex-1 lg:min-h-[320px]">
              <Arena
                seats={arenaSeats}
                agentStates={agentStates}
                edges={edges}
                consensus={consensus}
                focusedId={focusedId}
                onSelect={focus}
              />
              <div className="pointer-events-none absolute top-4 right-4">
                <ConsensusGauge value={consensus} />
              </div>
              {frame && (
                <div className="pointer-events-none absolute top-4 left-4 flex max-w-[55%] flex-wrap gap-1.5">
                  {frame.dimensions.map((d) => (
                    <span key={d} className="rounded-full bg-black/20 px-2.5 py-1 font-mono text-[9px] tracking-[0.12em] uppercase text-foreground/70 ring-1 ring-white/10 backdrop-blur">
                      {humanize(d)}
                    </span>
                  ))}
                </div>
              )}
            </div>
            <div className="scrollbar-thin max-h-[42vh] space-y-5 overflow-y-auto border-t border-white/[0.06] p-4 md:p-5">
              <Roster focusedId={focusedId} onFocus={focus} />
              <RoundsLog />
              {recalled && (recalled.findings.length > 0 || recalled.precedent) && (
                <div className="rounded-xl bg-violet/[0.08] p-3 text-[12px] ring-1 ring-violet/25">
                  <p className="flex items-center gap-1.5 font-mono text-[10px] tracking-[0.12em] uppercase text-violet">
                    <Database className="size-3" /> Recalled from earlier councils
                  </p>
                  {recalled.precedent && <p className="mt-1.5 text-foreground/80">Similar question: “{recalled.precedent.question}”</p>}
                  {recalled.findings.length > 0 && <p className="mt-1 text-muted-foreground">{recalled.findings.length} verified findings reused</p>}
                </div>
              )}
              {memory && (
                <p className="font-mono text-[10px] tracking-[0.12em] uppercase text-muted-foreground">
                  Memory: {memory.committed ? `saved (${memory.ops.length} findings)` : `not saved — ${memory.reason}`}
                </p>
              )}
            </div>
          </div>
        </aside>

        {/* -------------------------------------------------- debate / report column */}
        <section className="min-w-0">
          <Tabs value={tab} onValueChange={setTab}>
            <TabsList className="mb-5 h-11 rounded-full bg-white/[0.04] p-1 ring-1 ring-white/10">
              <TabsTrigger value="debate" className="rounded-full px-5 font-mono text-[11px] tracking-[0.14em] uppercase data-[state=active]:bg-white/10">
                Debate
              </TabsTrigger>
              <TabsTrigger value="report" disabled={!report} className="rounded-full px-5 font-mono text-[11px] tracking-[0.14em] uppercase data-[state=active]:bg-primary data-[state=active]:text-primary-foreground">
                Report {!report && status === "running" ? "· pending" : ""}
              </TabsTrigger>
            </TabsList>
            <TabsContent value="debate">
              <Thread />
            </TabsContent>
            <TabsContent value="report">{report && <ReportView report={report} replayedFrom={replayedFrom} />}</TabsContent>
          </Tabs>
        </section>
      </div>

      {!isTerminal(status) && <InterjectionBar sid={sid} disabled={!seats.length} />}
    </main>
  );
}

export function CouncilView({ params }: { params: Promise<{ sid: string }> }) {
  const { sid } = use(params);
  return <Council sid={sid} />;
}
