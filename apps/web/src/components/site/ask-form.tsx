"use client";

import { ArrowUpRight, Loader2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { BorderBeam } from "@/components/ui/border-beam";
import { createSession } from "@/lib/api";
import { cn } from "@/lib/utils";

const EXAMPLES = [
  "What if Pune introduced a 4-day workweek?",
  "What if Mumbai banned private cars in the city centre?",
  "What if India made coding mandatory from class 3?",
  "What if Bengaluru taxed every empty apartment?",
];

export function AskForm({ className }: { className?: string }) {
  const router = useRouter();
  const [question, setQuestion] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  const submit = (q: string) => {
    const text = q.trim();
    if (text.length < 8) {
      setError("Ask a full question, e.g. “What if …?”");
      return;
    }
    setError(null);
    startTransition(async () => {
      try {
        const { sid } = await createSession(text);
        router.push(`/council/${sid}`);
      } catch (e) {
        setError(e instanceof Error ? `Couldn't reach the council (${e.message}). Is the backend running?` : String(e));
      }
    });
  };

  return (
    <div className={cn("w-full", className)}>
      <form
        onSubmit={(e) => { e.preventDefault(); submit(question); }}
        className="matte-strong relative overflow-hidden rounded-[1.75rem] p-2"
      >
        <BorderBeam size={180} duration={9} colorFrom="#ff5ce1" colorTo="#8b5cf6" borderWidth={1.5} />
        <textarea
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(question); }
          }}
          rows={2}
          maxLength={1000}
          placeholder="What if…"
          aria-label="Your question for the council"
          className="block w-full resize-none bg-transparent px-5 pt-4 pb-2 text-lg leading-relaxed text-foreground placeholder:text-muted-foreground/60 focus:outline-none md:text-xl"
        />
        <div className="flex items-center justify-between gap-3 px-3 pb-2">
          <span className="eyebrow hidden sm:block">Grounded · Fact-checked · Multilingual</span>
          <button type="submit" disabled={pending} className="pill-primary ml-auto">
            {pending ? <Loader2 className="size-4 animate-spin" /> : null}
            {pending ? "Convening" : "Convene council"}
            {!pending && <ArrowUpRight className="size-4" />}
          </button>
        </div>
      </form>
      {error && <p className="mt-3 px-2 text-sm text-rose">{error}</p>}
      <div className="mt-5 flex flex-wrap gap-2">
        {EXAMPLES.map((q) => (
          <button
            key={q}
            type="button"
            onClick={() => { setQuestion(q); submit(q); }}
            disabled={pending}
            className="rounded-full bg-white/[0.04] px-4 py-2 text-left text-sm text-muted-foreground ring-1 ring-white/10 transition-colors hover:bg-white/[0.08] hover:text-foreground"
          >
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}
