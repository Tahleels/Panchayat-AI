import { BookOpenCheck, Mic, Network, ScrollText, ShieldCheck, Sparkles } from "lucide-react";

import { DemoArena } from "@/components/arena/demo-arena";
import { AskForm } from "@/components/site/ask-form";
import { Nav } from "@/components/site/nav";
import { AnimatedShinyText } from "@/components/ui/animated-shiny-text";
import { MagicCard } from "@/components/ui/magic-card";
import { CLUSTER_COLORS, CLUSTER_LABEL } from "@/lib/personas";

const STEPS = [
  {
    icon: Sparkles,
    eyebrow: "01 — Convene",
    title: "The right minds, seated",
    body: "A warm-start researcher gathers live evidence, then the Moderator seats the specialists your question actually needs — and invents a guest expert when none fits.",
  },
  {
    icon: Network,
    eyebrow: "02 — Debate",
    title: "Argued, not averaged",
    body: "Specialists research in parallel, rebut each other claim-by-claim and are steered away from repetition. A Skeptic attacks any consensus that comes too easily.",
  },
  {
    icon: ShieldCheck,
    eyebrow: "03 — Verify",
    title: "Every claim on trial",
    body: "Citations come straight from Google Search grounding — never typed by a model. A Fact-Checker re-verifies the riskiest claims every round.",
  },
  {
    icon: Mic,
    eyebrow: "04 — Step in",
    title: "Interrupt the Panchayat",
    body: "Speak up mid-debate in any language. Your constraint lands in the council's memory, the round stops, and the room pivots around you.",
  },
];

export default function Home() {
  return (
    <main className="relative flex-1 overflow-x-clip">
      <Nav />

      {/* ------------------------------------------------------------ hero */}
      <section id="ask" className="relative mx-auto flex max-w-7xl flex-col items-center px-6 pt-16 pb-28 text-center md:px-10 md:pt-24">
        <div
          aria-hidden
          className="tile left-[4%] top-[34%] hidden size-28 md:block"
          style={{ background: "linear-gradient(160deg,#f2b25c,#b8673a 70%,#8a3f4f)", ["--tilt" as string]: "-4deg" }}
        />
        <div
          aria-hidden
          className="tile -right-10 top-[12%] hidden h-72 w-60 rounded-2xl lg:block"
          style={{ background: "radial-gradient(circle at 30% 20%,#b388ff,#7c3aed 55%,#4c1d95)", ["--tilt" as string]: "3deg", animationDelay: "-3s" }}
        />

        <div className="relative z-10 mb-8 inline-flex items-center rounded-full bg-white/[0.04] px-4 py-1.5 ring-1 ring-white/10">
          <AnimatedShinyText className="font-mono text-[12px] tracking-[0.16em] uppercase">
            ✦ The living council of collective intelligence
          </AnimatedShinyText>
        </div>

        <h1 className="relative z-10 max-w-5xl text-[clamp(3rem,8.5vw,7.5rem)] leading-[0.92] font-semibold tracking-[-0.055em] text-balance">
          Twenty minds.
          <br />
          One question.
        </h1>
        <p className="relative z-10 mt-8 max-w-2xl text-lg leading-relaxed text-foreground/80 md:text-[1.35rem] md:leading-[1.5]">
          Skip the rabbit hole of conflicting search results. Ask a “what if” and watch a council of AI specialists
          research, argue and fact-check it live — then hand you the trade-offs.
        </p>

        <AskForm className="relative z-10 mt-12 max-w-3xl" />
      </section>

      {/* ------------------------------------------------------------ council */}
      <section id="council" className="relative mx-auto max-w-7xl px-6 pb-28 md:px-10">
        <div className="matte relative grid overflow-hidden rounded-[2rem] lg:grid-cols-[1.25fr_1fr]">
          <div className="relative h-[420px] md:h-[560px]">
            <DemoArena />
            <div className="pointer-events-none absolute inset-x-0 bottom-0 h-24 bg-gradient-to-t from-[#1b1220]/70 to-transparent" />
          </div>
          <div className="flex flex-col justify-center gap-8 border-t border-white/5 p-8 md:p-12 lg:border-t-0 lg:border-l">
            <div>
              <p className="eyebrow">The council</p>
              <h2 className="mt-4 text-4xl leading-[1.02] font-semibold tracking-[-0.04em] md:text-5xl">
                23 specialists.
                <br />
                Seated on demand.
              </h2>
              <p className="mt-5 text-foreground/75 leading-relaxed">
                Economists, planners, ethicists, historians, a Skeptic and a Fact-Checker — each published as an A2A
                Agent Card and arguing in a typed schema of claims, evidence, confidence and counter-targets.
              </p>
            </div>
            <ul className="grid grid-cols-2 gap-x-6 gap-y-3">
              {Object.entries(CLUSTER_LABEL).map(([k, label]) => (
                <li key={k} className="flex items-center gap-3 font-mono text-[12px] tracking-[0.12em] uppercase text-foreground/80">
                  <span className="size-2.5 rounded-full" style={{ background: CLUSTER_COLORS[k], boxShadow: `0 0 12px ${CLUSTER_COLORS[k]}` }} />
                  {label}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      {/* ------------------------------------------------------------ how it works */}
      <section id="how" className="mx-auto max-w-7xl px-6 pb-28 md:px-10">
        <p className="eyebrow">How it works</p>
        <h2 className="mt-4 max-w-3xl text-4xl leading-[1.02] font-semibold tracking-[-0.04em] md:text-6xl">
          A Reddit thread, if Reddit had receipts.
        </h2>
        <div className="mt-12 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          {STEPS.map(({ icon: Icon, eyebrow, title, body }) => (
            <MagicCard
              key={title}
              className="rounded-[1.5rem]"
              gradientFrom="#e33cff"
              gradientTo="#7c3aed"
              gradientColor="#3a1f45"
              gradientOpacity={0.6}
            >
              <div className="flex h-full flex-col gap-5 p-7">
                <span className="grid size-11 place-items-center rounded-full bg-primary/12 ring-1 ring-primary/30">
                  <Icon className="size-5 text-primary" />
                </span>
                <p className="eyebrow">{eyebrow}</p>
                <h3 className="text-2xl font-semibold tracking-[-0.03em]">{title}</h3>
                <p className="text-[15px] leading-relaxed text-foreground/70">{body}</p>
              </div>
            </MagicCard>
          ))}
        </div>
      </section>

      {/* ------------------------------------------------------------ report teaser */}
      <section id="report" className="mx-auto max-w-7xl px-6 pb-32 md:px-10">
        <div className="relative overflow-hidden rounded-[2rem] bg-primary p-10 text-primary-foreground md:p-16">
          <div
            aria-hidden
            className="absolute -top-24 -right-24 size-96 rounded-full opacity-60 blur-3xl"
            style={{ background: "radial-gradient(circle, #ffd1f7, transparent 60%)" }}
          />
          <div className="relative grid gap-10 md:grid-cols-[1.4fr_1fr] md:items-end">
            <div>
              <p className="font-mono text-[12px] tracking-[0.18em] uppercase opacity-70">The intelligence report</p>
              <h2 className="mt-4 text-4xl leading-[1.02] font-semibold tracking-[-0.045em] md:text-6xl">
                Trade-offs, scenarios and a confidence score you can audit.
              </h2>
            </div>
            <ul className="space-y-3 text-[15px] font-medium">
              {[
                [ScrollText, "Verdict, scenarios and a minority report"],
                [BookOpenCheck, "Every number computed from the debate record"],
                [Network, "Memory: similar questions answered instantly"],
              ].map(([Icon, text]) => {
                const I = Icon as typeof ScrollText;
                return (
                  <li key={text as string} className="flex items-center gap-3">
                    <I className="size-5 opacity-80" /> {text as string}
                  </li>
                );
              })}
            </ul>
          </div>
        </div>
      </section>

      <footer className="mx-auto flex w-full max-w-7xl items-center justify-between px-6 pb-10 font-mono text-[11px] tracking-[0.16em] uppercase text-muted-foreground md:px-10">
        <span>Panchayat AI</span>
        <span>Gemini · ADK · A2A · Firestore</span>
      </footer>
    </main>
  );
}
