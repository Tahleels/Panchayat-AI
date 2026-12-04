"use client";

import { ArrowUp, Loader2, Mic, Zap } from "lucide-react";
import { useState, useTransition } from "react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { sendInterjection } from "@/lib/api";
import { cn } from "@/lib/utils";

export function InterjectionBar({ sid, disabled }: { sid: string; disabled: boolean }) {
  const [text, setText] = useState("");
  const [redirect, setRedirect] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [pending, start] = useTransition();

  const submit = () => {
    const t = text.trim();
    if (t.length < 2) return;
    start(async () => {
      try {
        const r = await sendInterjection(sid, t, redirect ? "redirect" : "normal");
        setText("");
        setNote(redirect && r.turns_interrupted ? `Interrupted ${r.turns_interrupted} speaker(s) — the council is pivoting.` : "Noted — the council will take it into account next round.");
      } catch (e) {
        setNote(e instanceof Error && e.message.startsWith("404") ? "The debate has already ended." : "Couldn't reach the council.");
      }
      setTimeout(() => setNote(null), 5000);
    });
  };

  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-0 z-30 px-4 pb-5 md:px-8">
      <div className="pointer-events-auto mx-auto max-w-3xl">
        {note && <p className="mb-2 text-center font-mono text-[11px] tracking-[0.03em] uppercase text-primary">{note}</p>}
        <form
          onSubmit={(e) => { e.preventDefault(); submit(); }}
          className={cn("matte-strong flex items-center gap-2 rounded-full p-2 pl-3 transition-opacity", disabled && "opacity-60")}
        >
          <Tooltip>
            <TooltipTrigger asChild>
              <button type="button" disabled className="grid size-10 shrink-0 place-items-center rounded-full bg-foreground/[0.06] text-muted-foreground ring-1 ring-foreground/10">
                <Mic className="size-4" />
              </button>
            </TooltipTrigger>
            <TooltipContent>Voice barge-in — coming in the next build</TooltipContent>
          </Tooltip>
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            disabled={disabled || pending}
            placeholder={disabled ? "The debate has ended" : "Step into the Panchayat — add a constraint, challenge a claim…"}
            className="min-w-0 flex-1 bg-transparent px-2 text-[15px] placeholder:text-muted-foreground/70 focus:outline-none"
          />
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                disabled={disabled}
                onClick={() => setRedirect((r) => !r)}
                aria-pressed={redirect}
                className={cn(
                  "hidden h-10 shrink-0 items-center gap-1.5 rounded-full px-3.5 font-mono text-[11px] tracking-[0.03em] uppercase ring-1 transition-colors sm:inline-flex",
                  redirect ? "bg-apricot/20 text-apricot ring-apricot/40" : "bg-foreground/[0.04] text-muted-foreground ring-foreground/10 hover:text-foreground",
                )}
              >
                <Zap className="size-3.5" /> Redirect
              </button>
            </TooltipTrigger>
            <TooltipContent>Stop the current round and pivot immediately</TooltipContent>
          </Tooltip>
          <button type="submit" disabled={disabled || pending || text.trim().length < 2} className="grid size-10 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground transition-all hover:brightness-110 disabled:opacity-40">
            {pending ? <Loader2 className="size-4 animate-spin" /> : <ArrowUp className="size-4" />}
          </button>
        </form>
      </div>
    </div>
  );
}
