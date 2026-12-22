"use client";

import Lenis from "lenis";
import { cancelFrame, frame } from "motion/react";
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useRef, type ReactNode, type RefObject } from "react";

import "lenis/dist/lenis.css";

/** Exponential ease-out: starts fast, settles slowly, so the page feels weighted rather than laggy. */
const easeOutExpo = (t: number) => Math.min(1, 1.001 - Math.pow(2, -10 * t));

/**
 * Smooth wheel scrolling for the whole site.
 *
 * - Only the mouse wheel is smoothed; touch and trackpads keep their native momentum (syncTouch off).
 * - Lenis is advanced from Motion's frame loop, the same loop that drives useScroll and every
 *   scroll-linked animation, so scroll position and animations update together each frame.
 * - Same-page #links glide to their section; a new page starts at the top instantly.
 * - Inner scroll areas (debate thread, report) scroll natively via allowNestedScroll.
 * - Reduced-motion users get native scrolling.
 */
export function SmoothScroll({ children }: { children: ReactNode }) {
  const lenis = useRef<Lenis | null>(null);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const instance = new Lenis({
      // Continuous easing: each frame closes 5.5% of the gap to the target, so consecutive wheel
      // notches merge into one long glide instead of restarting a fixed-length animation.
      // Lower = heavier and silkier (0.05 is very floaty, 0.1 is snappy).
      lerp: 0.055,
      wheelMultiplier: 0.85,
      syncTouch: false,
      autoRaf: false,
      allowNestedScroll: true,
      stopInertiaOnNavigate: true,
    });

    const tick = ({ timestamp }: { timestamp: number }) => instance.raf(timestamp);
    frame.update(tick, true);

    // Keyboard glides too, matching the wheel.
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
      const t = e.target as HTMLElement | null;
      if (t?.closest("input, textarea, select, [contenteditable=''], [contenteditable='true'], [role='tablist'], [role='slider']")) return;
      const page = window.innerHeight * 0.85;
      const now = instance.targetScroll;
      const moves: Record<string, [number, number]> = {
        ArrowDown: [now + 140, 0.8],
        ArrowUp: [now - 140, 0.8],
        PageDown: [now + page, 1.3],
        PageUp: [now - page, 1.3],
        " ": [now + (e.shiftKey ? -page : page), 1.3],
        Home: [0, 1.8],
        End: [instance.limit, 1.8],
      };
      const move = moves[e.key];
      if (!move) return;
      if (e.key === " " && t?.closest("button, a, summary, [role='button']")) return; // space activates controls
      // Leave keys alone when focus sits inside an element that scrolls on its own.
      for (let el = t; el && el !== document.body; el = el.parentElement) {
        const s = getComputedStyle(el).overflowY;
        if ((s === "auto" || s === "scroll") && el.scrollHeight > el.clientHeight) return;
      }
      e.preventDefault();
      instance.scrollTo(move[0], { duration: move[1], easing: easeOutExpo });
    };
    window.addEventListener("keydown", onKey);

    // Same-page #links (including Next <Link href="/#x">) glide to their section. Capture phase, so
    // Next's own instant hash jump never starts and the two don't fight.
    const onClick = (e: MouseEvent) => {
      if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = (e.target as HTMLElement | null)?.closest("a[href*='#']");
      if (!(a instanceof HTMLAnchorElement) || a.target === "_blank") return;
      const url = new URL(a.href);
      if (url.origin !== location.origin || url.pathname !== location.pathname || !url.hash) return;
      const el = document.getElementById(decodeURIComponent(url.hash.slice(1)));
      if (!el) return;
      e.preventDefault();
      e.stopPropagation();
      history.pushState(null, "", url.hash);
      instance.scrollTo(el, { offset: -16, duration: 1.8, easing: easeOutExpo });
    };
    document.addEventListener("click", onClick, true);

    lenis.current = instance;
    return () => {
      window.removeEventListener("keydown", onKey);
      document.removeEventListener("click", onClick, true);
      cancelFrame(tick);
      instance.destroy();
      lenis.current = null;
    };
  }, []);

  return (
    <>
      {children}
      {/* The pathname is only known at request time, so it sits in its own Suspense boundary:
          the page itself still prerenders. */}
      <Suspense fallback={null}>
        <ScrollToTopOnNavigate lenis={lenis} />
      </Suspense>
    </>
  );
}

/** A new page starts at the top, instantly: a glide there would look broken. */
function ScrollToTopOnNavigate({ lenis }: { lenis: RefObject<Lenis | null> }) {
  const pathname = usePathname();
  useEffect(() => {
    lenis.current?.scrollTo(0, { immediate: true, force: true });
  }, [pathname, lenis]);
  return null;
}
