import Link from "next/link";

import { API_URL } from "@/lib/api";
import { cn } from "@/lib/utils";

const LINKS = [
  ["/#how", "How it works"],
  ["/#council", "The council"],
  ["/#report", "Report"],
] as const;

/** Top bar. Inherits its ink from the section it sits in (white on the fabric hero, vinyl on limestone). */
export function Nav({ className }: { className?: string }) {
  return (
    <header className={cn("relative z-20 mx-auto flex w-full max-w-[1440px] items-center justify-between gap-6 px-4 py-4 md:px-10", className)}>
      <Link href="/" className="group flex min-h-11 items-center gap-2.5" aria-label="Panchayat home">
        <CouncilMark className="size-7 transition-transform duration-500 group-hover:rotate-[30deg]" />
        <span className="font-heading text-[26px] leading-none font-semibold tracking-[-0.04em]">Panchayat</span>
      </Link>
      <nav className="hidden items-center lg:flex" aria-label="Primary">
        {LINKS.map(([href, label]) => (
          <Link key={href} href={href} className="inline-flex min-h-11 items-center px-5 font-mono text-[12px] tracking-[0.03em] uppercase opacity-90 transition-opacity hover:opacity-100">
            {label}
          </Link>
        ))}
      </nav>
      <div className="flex items-center gap-2">
        <a href={`${API_URL}/docs`} target="_blank" rel="noreferrer" className="pill-light hidden sm:inline-flex">API docs</a>
        <Link href="/#ask" className="pill-primary">Ask the council</Link>
      </div>
    </header>
  );
}

/** Twelve seats around a centre: the council, as a glyph. */
export function CouncilMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden>
      {Array.from({ length: 12 }, (_, k) => {
        const a = (k / 12) * Math.PI * 2 - Math.PI / 2;
        return <circle key={k} cx={16 + Math.cos(a) * 12} cy={16 + Math.sin(a) * 12} r={2.1} fill="currentColor" opacity={k % 3 === 0 ? 1 : 0.55} />;
      })}
      <circle cx={16} cy={16} r={4.6} fill="var(--quartz)" />
    </svg>
  );
}
