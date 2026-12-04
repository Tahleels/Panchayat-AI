"use client";

import { motion } from "motion/react";

/** Half-ring gauge. ``value`` in [0, 1]. */
export function ConsensusGauge({ value, label = "Consensus", size = 132 }: { value: number | null; label?: string; size?: number }) {
  const v = Math.max(0, Math.min(1, value ?? 0));
  const r = 52;
  const len = Math.PI * r;
  return (
    <div className="relative" style={{ width: size, height: size * 0.62 }}>
      <svg viewBox="0 0 132 82" className="h-full w-full overflow-visible">
        <defs>
          <linearGradient id="gauge" x1="0" x2="1">
            <stop offset="0%" stopColor="#7f39ff" />
            <stop offset="100%" stopColor="#e042ff" />
          </linearGradient>
        </defs>
        <path d="M14 70 A52 52 0 0 1 118 70" fill="none" stroke="currentColor" strokeOpacity={0.12} strokeWidth={10} strokeLinecap="round" />
        <motion.path
          d="M14 70 A52 52 0 0 1 118 70"
          fill="none"
          stroke="url(#gauge)"
          strokeWidth={10}
          strokeLinecap="round"
          strokeDasharray={len}
          initial={{ strokeDashoffset: len }}
          animate={{ strokeDashoffset: len * (1 - v) }}
          transition={{ type: "spring", stiffness: 60, damping: 18 }}
          style={{ filter: "drop-shadow(0 0 8px rgba(255,92,225,0.45))" }}
        />
      </svg>
      <div className="absolute inset-x-0 bottom-0 flex flex-col items-center">
        <span className="text-2xl font-semibold tabular-nums tracking-[-0.03em]">
          {value == null ? "—" : `${Math.round(v * 100)}%`}
        </span>
        <span className="eyebrow !text-[11px]">{label}</span>
      </div>
    </div>
  );
}

/** Thin labelled bar for score breakdowns. */
export function ScoreBar({ label, value, hint }: { label: string; value: number; hint?: string }) {
  return (
    <div className="space-y-1.5" title={hint}>
      <div className="flex items-baseline justify-between">
        <span className="font-mono text-[11px] tracking-[0.03em] uppercase text-muted-foreground">{label}</span>
        <span className="text-sm font-medium tabular-nums">{Math.round(value * 100)}%</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-foreground/[0.07]">
        <motion.div
          className="h-full rounded-full bg-gradient-to-r from-violet to-primary"
          initial={{ width: 0 }}
          animate={{ width: `${Math.max(2, value * 100)}%` }}
          transition={{ type: "spring", stiffness: 70, damping: 20 }}
        />
      </div>
    </div>
  );
}
