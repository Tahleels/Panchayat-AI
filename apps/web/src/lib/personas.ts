// Visual identity for clusters and seats. Colors are CSS color strings usable in both DOM and three.js.

// Material palette (quartz, glass, bakelite, led, clay, phosphor, brass) — bright enough to glow on vinyl.
export const CLUSTER_COLORS: Record<string, string> = {
  process: "#e042ff", // quartz
  evidence: "#00b2ff", // glass
  economic: "#fa8100", // bakelite
  governance: "#9563ff", // led, lifted for dark scenes
  human: "#ff5a6e", // clay, softened
  systems: "#7cd941", // phosphor
  values: "#f7d800", // brass
  guest: "#e8e2da", // limestone
};

/** Darkened variant of an accent for text/strokes on limestone or white (keeps hue, gains contrast). */
export const ink = (color: string, amount = 58) => `color-mix(in oklab, ${color} ${amount}%, #1d1d1d)`;

export const clusterColor = (cluster?: string) => CLUSTER_COLORS[cluster ?? ""] ?? "#d4d4d8";

export const CLUSTER_LABEL: Record<string, string> = {
  process: "Process",
  evidence: "Evidence",
  economic: "Economic",
  governance: "Governance",
  human: "Human impact",
  systems: "Systems",
  values: "Values & futures",
  guest: "Guest expert",
};

export function initials(name: string) {
  return name
    .replace(/[^A-Za-z& ]/g, " ")
    .split(/\s+/)
    .filter((w) => w && w !== "&")
    .slice(0, 2)
    .map((w) => w[0]!.toUpperCase())
    .join("");
}

export const RELATION_COLORS: Record<string, string> = {
  supports: "#7cd941",
  rebuts: "#e042ff",
  qualifies: "#fa8100",
  questions: "#00b2ff",
};

export const VERDICT_STYLE: Record<string, { label: string; className: string }> = {
  verified: { label: "Verified", className: "bg-teal/15 text-teal ring-teal/30" },
  contested: { label: "Contested", className: "bg-apricot/15 text-apricot ring-apricot/30" },
  unsupported: { label: "Unsupported", className: "bg-rose/15 text-rose ring-rose/30" },
  unverifiable: { label: "Unverifiable", className: "bg-foreground/5 text-muted-foreground ring-foreground/10" },
};

export const humanize = (s: string) => s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
