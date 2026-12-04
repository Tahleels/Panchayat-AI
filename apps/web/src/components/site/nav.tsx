import Link from "next/link";

import { API_URL } from "@/lib/api";

export function Nav() {
  return (
    <header className="relative z-20 mx-auto flex w-full max-w-7xl items-center justify-between px-6 py-6 md:px-10">
      <Link href="/" className="group flex items-center gap-3">
        <span className="relative grid size-9 place-items-center rounded-full bg-primary/15 ring-1 ring-primary/40">
          <span className="size-3 rounded-full bg-primary shadow-[0_0_18px_4px] shadow-primary/60 transition-transform group-hover:scale-125" />
        </span>
        <span className="text-[22px] font-semibold tracking-[-0.03em]">Panchayat</span>
      </Link>
      <nav className="hidden items-center gap-10 md:flex">
        {[
          ["#how", "How it works"],
          ["#council", "The council"],
          ["#report", "Report"],
        ].map(([href, label]) => (
          <a key={href} href={href} className="font-mono text-[13px] tracking-[0.14em] uppercase text-foreground/80 transition-colors hover:text-foreground">
            {label}
          </a>
        ))}
      </nav>
      <div className="flex items-center gap-3">
        <a href={`${API_URL}/docs`} target="_blank" rel="noreferrer" className="pill-ghost hidden h-10 sm:inline-flex">API</a>
        <a href="#ask" className="pill-primary h-10">Ask</a>
      </div>
    </header>
  );
}
