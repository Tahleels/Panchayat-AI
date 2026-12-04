"use client";

import { Mic, Network, ScrollText, ShieldCheck, Sparkles } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";

import { cn } from "@/lib/utils";

const STEPS = [
  {
    icon: Sparkles,
    title: "Convene",
    caption: "The right minds, seated",
    body: "A warm-start researcher gathers live evidence, then the Moderator seats the specialists your question actually needs, and invents a guest expert when none fits.",
  },
  {
    icon: Network,
    title: "Debate",
    caption: "Argued, not averaged",
    body: "Specialists research in parallel and rebut each other claim by claim. A Skeptic attacks any consensus that comes too easily.",
  },
  {
    icon: ShieldCheck,
    title: "Fact-check",
    caption: "Every claim on trial",
    body: "Citations come straight from Google Search grounding, never typed by a model. A Fact-Checker re-verifies the riskiest claims every round.",
  },
  {
    icon: Mic,
    title: "Step in",
    caption: "Interrupt the Panchayat",
    body: "Speak up mid-debate in any language. Your constraint lands in the council's memory, the round stops, and the room pivots around you.",
  },
  {
    icon: ScrollText,
    title: "Report",
    caption: "Trade-offs you can audit",
    body: "Verdict, scenarios and a minority report, with a confidence score computed from the debate record rather than claimed by a model.",
  },
];

/** Step list on the left (active line in ink, the rest greyed), detail card on fabric to the right. */
export function HowItWorks() {
  const [active, setActive] = useState(0);
  const step = STEPS[active]!;
  const Icon = step.icon;

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="matte flex flex-col justify-between gap-10 rounded-2xl p-7 md:p-10">
        <p className="eyebrow">The whole deliberation in one place</p>
        <ol className="flex flex-col" role="tablist" aria-label="How a council runs">
          {STEPS.map((s, i) => (
            <li key={s.title}>
              <button
                role="tab"
                aria-selected={i === active}
                onClick={() => setActive(i)}
                onMouseEnter={() => setActive(i)}
                className={cn(
                  "min-h-11 w-full text-left font-heading text-[clamp(1.9rem,3.6vw,2.6rem)] leading-[1.15] font-medium tracking-[-0.03em] transition-colors duration-300",
                  i === active ? "text-foreground" : "text-foreground/30 hover:text-foreground/55",
                )}
              >
                {s.title}
              </button>
            </li>
          ))}
        </ol>
        <div className="flex flex-wrap gap-2">
          <a href="#ask" className="pill-primary">Ask a question</a>
          <a href="#council" className="pill-ghost">Meet the council</a>
        </div>
      </div>

      <div className="dark fabric relative flex min-h-[420px] flex-col justify-end overflow-hidden rounded-2xl p-7 md:p-10">
        <AnimatePresence mode="wait">
          <motion.div
            key={step.title}
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -10 }}
            transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
            className="flex flex-col gap-5"
          >
            <span className="grid size-14 place-items-center rounded-2xl bg-quartz text-vinyl">
              <Icon className="size-6" />
            </span>
            <p className="eyebrow">0{active + 1} / 0{STEPS.length}</p>
            <h3 className="max-w-md text-[clamp(1.8rem,3vw,2.5rem)] leading-[1] font-semibold">{step.caption}</h3>
            <p className="max-w-lg text-[18px] leading-[1.4] text-foreground/80">{step.body}</p>
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  );
}
