"use client";

import dynamic from "next/dynamic";
import { useSyncExternalStore } from "react";

import type { ArenaProps } from "./arena-scene";
import { Arena2D } from "./arena-2d";

const ArenaCanvas = dynamic(() => import("./arena-scene"), {
  ssr: false,
  loading: () => <ArenaPlaceholder />,
});

type Tier = "full" | "lite" | "2d";

function detectTier(): Tier {
  try {
    const c = document.createElement("canvas");
    if (!(c.getContext("webgl2") || c.getContext("webgl"))) return "2d";
  } catch {
    return "2d";
  }
  const nav = navigator as Navigator & { deviceMemory?: number };
  const lowPower = (nav.deviceMemory ?? 8) <= 4 || (navigator.hardwareConcurrency ?? 8) <= 4;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  return lowPower || reduced ? "lite" : "full";
}

let cachedTier: Tier | null = null;
const subscribe = () => () => {};
const getTier = () => (cachedTier ??= detectTier());
const getServerTier = (): Tier | null => null;

function ArenaPlaceholder() {
  return (
    <div className="flex h-full w-full items-center justify-center">
      <div className="size-24 animate-pulse rounded-full bg-primary/20 blur-xl" />
    </div>
  );
}

/** 3D council arena with automatic degradation: full → lite (no particles, DPR 1) → 2D SVG. */
export function Arena(props: ArenaProps & { interactive?: boolean }) {
  const tier = useSyncExternalStore(subscribe, getTier, getServerTier);
  if (tier === null) return <ArenaPlaceholder />;
  if (tier === "2d") return <Arena2D {...props} />;
  return <ArenaCanvas {...props} quality={tier} />;
}
