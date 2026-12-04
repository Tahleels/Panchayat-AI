import { ArrowUpRight, BookOpenCheck, Network, ScrollText } from "lucide-react";
import Image from "next/image";

import { DemoArena } from "@/components/arena/demo-arena";
import { AskForm } from "@/components/site/ask-form";
import { HowItWorks } from "@/components/site/how-it-works";
import { Marquee, PointerField, Reveal, SplitText, TiltCard, Tile } from "@/components/site/motion";
import { CouncilMark, Nav } from "@/components/site/nav";
import { NumberTicker } from "@/components/ui/number-ticker";
import { CLUSTER_COLORS, CLUSTER_LABEL } from "@/lib/personas";

const STACK = ["Gemini", "Google ADK", "A2A", "Firestore", "Cloud Run", "Search grounding"];

const STATS: [number, string, string][] = [
  [23, "", "specialist personas on call"],
  [5, "", "claims re-verified every round"],
  [3, " min", "from question to report"],
  [100, "%", "citations from live search"],
];

export default function Home() {
  return (
    <main className="flex-1 overflow-x-clip">
      {/* ------------------------------------------------------------ hero: woven fabric */}
      <section id="ask" className="dark fabric relative isolate min-h-[820px] overflow-hidden text-foreground">
        <Nav />
        <PointerField className="absolute inset-0">

        {/* mosaic: material blocks holding rendered objects */}
          <Tile depth={-38} scroll={0.12} tilt={-6} className="top-[230px] left-[5.5%] hidden size-[118px] md:block" style={{ background: "linear-gradient(170deg,#f0a45a,#c2713a 55%,#8c4a3b)" }} />
          <Tile depth={26} scroll={-0.08} className="top-[72px] -right-6 hidden h-[330px] w-[230px] lg:block" style={{ background: "linear-gradient(180deg,#7f39ff 50%,#d9c8ff)" }}>
            <Image src="/textures/medallion.webp" alt="" width={720} height={720} priority className="top-[22px] left-[40px] h-auto w-[300px]" />
          </Tile>
          <Tile depth={18} scroll={-0.16} tilt={2} className="-bottom-10 -left-4 hidden h-[230px] w-[470px] md:block" style={{ background: "linear-gradient(180deg,#e042ff 60%,#e042ff00)" }}>
            <Image src="/textures/tablet.webp" alt="" width={820} height={560} className="top-[34px] left-[50px] h-auto w-[400px]" />
          </Tile>
          <Tile depth={-52} scroll={0.2} tilt={8} className="top-[520px] right-[9%] hidden size-[64px] rounded-xl lg:block" style={{ background: "linear-gradient(160deg,#00b2ff,#0a5fa8)" }} />
          <Tile depth={44} scroll={0.05} tilt={-4} className="top-[150px] left-[20%] hidden size-[38px] rounded-lg xl:block" style={{ background: "linear-gradient(160deg,#f7f300,#e0a800)" }} />
        </PointerField>

        <div className="relative z-10 mx-auto flex max-w-[1060px] flex-col items-center px-4 pt-[clamp(3rem,9vh,6.5rem)] pb-52 text-center md:px-10">
          <SplitText lines={["Twenty minds.", "One question."]} delay={0.1} className="display text-[clamp(3.25rem,8.6vw,6.25rem)]" />
          <Reveal delay={0.55} y={18} className="mt-7 max-w-[660px] text-[clamp(1.05rem,1.6vw,1.25rem)] leading-[1.28] font-medium">
            Skip the rabbit hole of conflicting search results. Ask a “what if” and a council of AI specialists
            researches, argues and fact-checks it live, then hands you the trade-offs.
          </Reveal>
          <Reveal delay={0.75} y={24} className="mt-10 w-full max-w-[760px]">
            <AskForm />
          </Reveal>
        </div>
      </section>

      {/* ------------------------------------------------------------ the council */}
      <section id="council" className="mx-auto max-w-[1440px] px-4 pt-20 md:px-10">
        <Reveal className="matte grid overflow-hidden rounded-2xl lg:grid-cols-[0.9fr_1.1fr]">
          <div className="flex flex-col justify-center gap-8 p-8 md:p-14">
            <div>
              <p className="eyebrow">The council</p>
              <SplitText as="h2" inView lines={["23 specialists.", "Seated on demand."]} className="display mt-5 text-[clamp(2.4rem,4.6vw,4rem)]" />
              <p className="mt-6 max-w-md text-[18px] leading-[1.4] text-muted-foreground">
                Economists, planners, ethicists, historians, a Skeptic and a Fact-Checker. Each one is published as an
                A2A Agent Card and argues in a typed schema of claims, evidence, confidence and counter-targets.
              </p>
            </div>
            <ul className="grid grid-cols-2 gap-x-6 gap-y-3.5">
              {Object.entries(CLUSTER_LABEL).map(([k, label]) => (
                <li key={k} className="flex items-center gap-3 font-mono text-[12px] tracking-[0.03em] uppercase">
                  <span className="size-3 rounded-full ring-1 ring-foreground/10" style={{ background: CLUSTER_COLORS[k] }} />
                  {label}
                </li>
              ))}
            </ul>
          </div>
          <div className="bg-quartz p-3 md:p-5" style={{ background: "linear-gradient(180deg,#e042ff 55%,#7f39ff)" }}>
            <div className="dark fabric fabric-night relative h-[420px] overflow-hidden rounded-xl md:h-[540px]">
              <DemoArena />
              <span className="eyebrow absolute top-5 left-5">Live arena · demo</span>
            </div>
          </div>
        </Reveal>

        {/* stack row */}
        <div className="mt-20 text-center">
          <p className="eyebrow">Built on Google&apos;s agent stack</p>
          <Marquee className="mx-auto mt-8 max-w-5xl">
            {STACK.map((s) => (
              <span key={s} className="flex shrink-0 items-center gap-2.5 font-heading text-[22px] font-semibold tracking-[-0.03em] whitespace-nowrap text-foreground/45">
                <CouncilMark className="size-5 opacity-60" />
                {s}
              </span>
            ))}
          </Marquee>
        </div>
      </section>

      {/* ------------------------------------------------------------ how it works */}
      <section id="how" className="mx-auto max-w-[1440px] px-4 pt-24 md:px-10">
        <HowItWorks />

        <dl className="mt-24 grid grid-cols-2 gap-y-12 border-t border-foreground/10 pt-12 lg:grid-cols-4">
          {STATS.map(([n, suffix, label], i) => (
            <Reveal key={label} delay={i * 0.08} className="px-2">
              <dd className="display text-[clamp(3rem,6vw,4.5rem)]">
                <NumberTicker value={n} className="text-foreground" />
                {suffix}
              </dd>
              <dt className="mt-3 text-[16px] font-medium tracking-[-0.03em] text-muted-foreground">{label}</dt>
            </Reveal>
          ))}
        </dl>
      </section>

      {/* ------------------------------------------------------------ report band */}
      <section id="report" className="dark fabric fabric-slate mt-28 overflow-hidden">
        <div className="mx-auto max-w-[1440px] px-4 py-24 md:px-10">
          <div className="mx-auto max-w-3xl text-center">
            <p className="eyebrow">The intelligence report</p>
            <SplitText as="h2" inView lines={["Trade-offs you can audit."]} className="display mt-5 text-[clamp(2.4rem,4.6vw,4rem)]" />
            <p className="mt-5 text-[18px] text-foreground/75">Every number is computed from the debate record. Nothing is claimed by a model.</p>
          </div>
          <div className="mt-14 grid gap-4 md:grid-cols-3">
            {[
              [ScrollText, "Verdict", "A one-line answer with a confidence score you can break down into coverage, verification and agreement."],
              [BookOpenCheck, "Scenarios", "Best, base and worst cases with probabilities, the triggers that tip between them, and who wins or pays."],
              [Network, "Minority report", "The strongest dissent survives into the report, so a confident answer never hides a real risk."],
            ].map(([Icon, title, body], i) => {
              const I = Icon as typeof ScrollText;
              return (
                <Reveal key={title as string} delay={i * 0.12}>
                  <TiltCard className="matte flex h-full flex-col gap-5 rounded-2xl p-7">
                    <I className="size-6 text-quartz" />
                    <h3 className="text-[28px] leading-none">{title as string}</h3>
                    <p className="text-[16px] leading-[1.45] text-foreground/75">{body as string}</p>
                  </TiltCard>
                </Reveal>
              );
            })}
          </div>
        </div>
      </section>

      {/* ------------------------------------------------------------ CTA band */}
      <section className="relative overflow-hidden pt-24 pb-28" style={{ background: "linear-gradient(var(--bakelite) 55%, var(--limestone) 100%)" }}>
        <div className="mx-auto flex max-w-3xl flex-col items-center px-4 text-center">
          <SplitText as="h2" inView lines={["Bring the council", "a question."]} className="display text-[clamp(2.6rem,5.4vw,4.5rem)] text-vinyl" />
          <p className="mt-5 max-w-xl text-[18px] font-medium text-vinyl/80">
            Policy, product, city or career. If it starts with “what if”, the Panchayat will argue it out.
          </p>
          <div className="mt-9 flex flex-wrap justify-center gap-2">
            <a href="#ask" className="pill-light">
              Convene a council <ArrowUpRight className="size-4" />
            </a>
          </div>
        </div>
      </section>

      <footer className="mx-auto flex w-full max-w-[1440px] flex-wrap items-center justify-between gap-4 px-4 pt-4 pb-10 md:px-10">
        <span className="flex items-center gap-2.5 font-heading text-[20px] font-semibold tracking-[-0.04em]">
          <CouncilMark className="size-5" /> Panchayat
        </span>
        <span className="eyebrow">Gemini · ADK · A2A · Firestore</span>
      </footer>
    </main>
  );
}
