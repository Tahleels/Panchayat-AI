// Visual identity for clusters and seats. Colors are CSS color strings usable in both DOM and three.js.

export const CLUSTER_COLORS: Record<string, string> = {
  process: "#f472ff", // magenta
  evidence: "#8ab4ff", // periwinkle
  economic: "#ffb86b", // apricot
  governance: "#a78bfa", // violet
  human: "#ff8fab", // rose
  systems: "#5eead4", // teal
  values: "#fde68a", // pale gold
  guest: "#e5e7eb", // silver
};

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
  supports: "#5eead4",
  rebuts: "#ff4fd8",
  qualifies: "#ffb86b",
  questions: "#a78bfa",
};

export const VERDICT_STYLE: Record<string, { label: string; className: string }> = {
  verified: { label: "Verified", className: "bg-teal/15 text-teal ring-teal/30" },
  contested: { label: "Contested", className: "bg-apricot/15 text-apricot ring-apricot/30" },
  unsupported: { label: "Unsupported", className: "bg-rose/15 text-rose ring-rose/30" },
  unverifiable: { label: "Unverifiable", className: "bg-white/5 text-muted-foreground ring-white/10" },
};

export const humanize = (s: string) => s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
