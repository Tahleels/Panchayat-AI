"use client";

import { RELATION_COLORS, clusterColor, initials } from "@/lib/personas";

import type { ArenaProps } from "./arena-scene";

/** SVG fallback for devices without WebGL. Same props, same store, no GPU. */
export function Arena2D({ seats, agentStates, edges, consensus, focusedId, onSelect }: ArenaProps) {
  const outer = seats.filter((s) => s.persona_id !== "moderator");
  const r = 150 - (consensus ?? 0) * 40;
  const pos = Object.fromEntries(
    outer.map((s, i) => {
      const a = (i / Math.max(1, outer.length)) * Math.PI * 2 - Math.PI / 2;
      return [s.persona_id, [200 + Math.cos(a) * r, 200 + Math.sin(a) * r]];
    }),
  ) as Record<string, [number, number]>;
  pos.moderator = [200, 200];

  return (
    <svg viewBox="0 0 400 400" className="h-full w-full">
      <circle cx={200} cy={200} r={r} fill="none" stroke="white" strokeOpacity={0.08} />
      {edges.slice(-14).map((e) => {
        const a = pos[e.fromAgent];
        const b = pos[e.target_agent_id];
        if (!a || !b) return null;
        return (
          <path
            key={e.id}
            d={`M${a[0]},${a[1]} Q200,200 ${b[0]},${b[1]}`}
            fill="none"
            stroke={RELATION_COLORS[e.relation]}
            strokeWidth={1 + e.strength * 2}
            strokeOpacity={0.7}
            strokeDasharray="6 4"
          />
        );
      })}
      <circle cx={200} cy={200} r={22} fill="#e33cff" opacity={0.85} />
      {outer.map((s) => {
        const [x, y] = pos[s.persona_id]!;
        const st = agentStates[s.persona_id];
        const active = st === "thinking" || st === "speaking";
        return (
          <g key={s.persona_id} onClick={() => onSelect?.(s.persona_id)} className="cursor-pointer">
            <circle cx={x} cy={y} r={focusedId === s.persona_id ? 17 : 14} fill={clusterColor(s.cluster)}
              opacity={st === "timeout" || st === "superseded" ? 0.25 : active ? 1 : 0.75}>
              {active && <animate attributeName="opacity" values="0.5;1;0.5" dur="1.2s" repeatCount="indefinite" />}
            </circle>
            <text x={x} y={y + 4} textAnchor="middle" className="fill-[#1b1220] font-mono text-[11px] font-semibold">
              {initials(s.display_name)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
