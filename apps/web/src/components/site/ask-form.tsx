"use client";

import { ArrowUpRight, Loader2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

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
        className="matte-strong flex flex-col gap-2 rounded-[1.5rem] p-2 text-left sm:flex-row sm:items-end"
      >
        <label htmlFor="ask" className="sr-only">Your question for the council</label>
        <textarea
          id="ask"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(question); }
          }}
          rows={2}
          maxLength={1000}
          placeholder="What if…"
          className="block min-h-14 w-full flex-1 resize-none bg-transparent px-4 pt-3 pb-1 text-[20px] leading-[1.25] tracking-[-0.03em] text-foreground placeholder:text-foreground/45 focus:outline-none"
        />
        <button type="submit" disabled={pending} className="pill-primary m-1 shrink-0">
          {pending ? <Loader2 className="size-4 animate-spin" /> : null}
          {pending ? "Convening" : "Convene council"}
          {!pending && <ArrowUpRight className="size-4" />}
        </button>
      </form>
      {error && <p role="alert" className="mt-3 px-2 text-[15px] text-rose">{error}</p>}
      <div className="mt-4 grid gap-2 sm:grid-cols-2">
        {EXAMPLES.map((q) => (
          <button
            key={q}
            type="button"
            onClick={() => { setQuestion(q); submit(q); }}
            disabled={pending}
            className="min-h-11 rounded-full bg-foreground/[0.06] px-4 py-2 text-center text-balance sm:truncate sm:py-0 text-[15px] tracking-[-0.02em] text-foreground/80 transition-colors hover:bg-foreground/[0.12] hover:text-foreground"
          >
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}
