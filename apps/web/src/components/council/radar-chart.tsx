"use client";

import { motion } from "motion/react";

import type { RadarAxis } from "@/lib/contracts";
import { humanize } from "@/lib/personas";

/**
 * Trade-off radar. Stance in [-1, 1] is mapped to radius [0, 1] (0.5 = neutral ring).
 * The filled shape is the council's net assessment; the dashed ring marks neutrality.
 */
export function RadarChart({ axes, size = 360 }: { axes: RadarAxis[]; size?: number }) {
  const n = axes.length;
  const c = 180;
  const R = 130;
  if (n < 3) return null;
  const pt = (i: number, r: number) => {
    const a = (i / n) * Math.PI * 2 - Math.PI / 2;
    return [c + Math.cos(a) * R * r, c + Math.sin(a) * R * r] as const;
  };
  const shape = axes.map((ax, i) => pt(i, (ax.mean_stance + 1) / 2).join(",")).join(" ");
  const agreement = axes.map((ax, i) => pt(i, ax.agreement).join(",")).join(" ");

  return (
    <svg viewBox="0 0 360 360" width="100%" style={{ maxWidth: size }} className="overflow-visible">
      <defs>
        <radialGradient id="radarFill" cx="50%" cy="50%" r="60%">
          <stop offset="0%" stopColor="#ff5ce1" stopOpacity={0.55} />
          <stop offset="100%" stopColor="#8b5cf6" stopOpacity={0.25} />
        </radialGradient>
      </defs>
      {[0.25, 0.5, 0.75, 1].map((r) => (
        <polygon
          key={r}
          points={axes.map((_, i) => pt(i, r).join(",")).join(" ")}
          fill="none"
          stroke="white"
          strokeOpacity={r === 0.5 ? 0.22 : 0.07}
          strokeDasharray={r === 0.5 ? "3 4" : undefined}
        />
      ))}
      {axes.map((_, i) => {
        const [x, y] = pt(i, 1);
        return <line key={i} x1={c} y1={c} x2={x} y2={y} stroke="white" strokeOpacity={0.07} />;
      })}
      <motion.polygon
        points={agreement}
        fill="none"
        stroke="#5eead4"
        strokeOpacity={0.6}
        strokeWidth={1.2}
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ delay: 0.4 }}
      />
      <motion.polygon
        points={shape}
        fill="url(#radarFill)"
        stroke="#ff5ce1"
        strokeWidth={2}
        initial={{ opacity: 0, scale: 0.6 }}
        animate={{ opacity: 1, scale: 1 }}
        style={{ transformOrigin: "180px 180px", filter: "drop-shadow(0 0 12px rgba(255,92,225,0.4))" }}
        transition={{ type: "spring", stiffness: 70, damping: 16 }}
      />
      {axes.map((ax, i) => {
        const [x, y] = pt(i, (ax.mean_stance + 1) / 2);
        const [lx, ly] = pt(i, 1.2);
        return (
          <g key={ax.dimension}>
            <circle cx={x} cy={y} r={4} fill="#ffd1f7" />
            <text x={lx} y={ly} textAnchor="middle" dominantBaseline="middle" className="fill-foreground font-mono text-[10px] tracking-[0.12em] uppercase">
              {humanize(ax.dimension)}
            </text>
            <text x={lx} y={ly + 13} textAnchor="middle" className={ax.mean_stance >= 0 ? "fill-teal text-[10px]" : "fill-rose text-[10px]"}>
              {ax.mean_stance > 0 ? "+" : ""}
              {ax.mean_stance.toFixed(2)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
