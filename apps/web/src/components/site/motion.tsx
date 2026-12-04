"use client";

import {
  motion,
  useMotionValue,
  useReducedMotion,
  useScroll,
  useSpring,
  useTransform,
  type MotionValue,
} from "motion/react";
import { Fragment, createContext, useContext, useEffect, useRef, type CSSProperties, type ReactNode } from "react";

import { cn } from "@/lib/utils";

const EASE = [0.22, 1, 0.36, 1] as const;

/* ------------------------------------------------------------------ pointer field
   One pointer listener per field; every tile inside reads it at its own depth. Values are -1..1 from
   the field's centre, spring-smoothed so tiles glide rather than track the cursor 1:1. */

type Pointer = { x: MotionValue<number>; y: MotionValue<number> };
const PointerCtx = createContext<Pointer | null>(null);

export function PointerField({ children, className, style }: { children: ReactNode; className?: string; style?: CSSProperties }) {
  const ref = useRef<HTMLDivElement>(null);
  const reduce = useReducedMotion();
  const rawX = useMotionValue(0);
  const rawY = useMotionValue(0);
  const x = useSpring(rawX, { stiffness: 60, damping: 18, mass: 0.6 });
  const y = useSpring(rawY, { stiffness: 60, damping: 18, mass: 0.6 });

  useEffect(() => {
    if (reduce) return;
    const el = ref.current;
    if (!el) return;
    const move = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      rawX.set(((e.clientX - r.left) / r.width) * 2 - 1);
      rawY.set(((e.clientY - r.top) / r.height) * 2 - 1);
    };
    const leave = () => { rawX.set(0); rawY.set(0); };
    window.addEventListener("pointermove", move, { passive: true });
    document.addEventListener("pointerleave", leave);
    return () => {
      window.removeEventListener("pointermove", move);
      document.removeEventListener("pointerleave", leave);
    };
  }, [reduce, rawX, rawY]);

  return (
    <PointerCtx.Provider value={{ x, y }}>
      <div ref={ref} className={className} style={style}>
        {children}
      </div>
    </PointerCtx.Provider>
  );
}

/** A floating block that drifts with the pointer (depth in px) and with scroll; its picture moves a
 *  little further than the block, so the object seems to sit inside it. */
export function Tile({
  depth = 24,
  scroll = 0,
  tilt = 3,
  className,
  style,
  children,
}: {
  depth?: number;
  scroll?: number;
  tilt?: number;
  className?: string;
  style?: CSSProperties;
  children?: ReactNode;
}) {
  const p = useContext(PointerCtx);
  const reduce = useReducedMotion();
  const zero = useMotionValue(0);
  const px = p?.x ?? zero;
  const py = p?.y ?? zero;
  const { scrollY } = useScroll();

  const x = useTransform(px, (v) => (reduce ? 0 : v * depth));
  const drift = useTransform(scrollY, (v) => (reduce ? 0 : v * scroll));
  const y = useTransform([py, drift] as MotionValue<number>[], ([v, d]: number[]) => (reduce ? 0 : v * depth + d));
  const rotate = useTransform(px, (v) => (reduce ? 0 : v * tilt));
  const ix = useTransform(px, (v) => (reduce ? 0 : v * depth * 0.6));
  const iy = useTransform(py, (v) => (reduce ? 0 : v * depth * 0.6));

  return (
    <motion.div
      aria-hidden
      className={cn("mosaic", className)}
      style={{ ...style, x, y, rotate, animation: "none" }}
      initial={reduce ? false : { opacity: 0, scale: 0.86 }}
      animate={{ opacity: 1, scale: 1 }}
      transition={{ duration: 1.1, ease: EASE, delay: 0.35 + Math.abs(depth) / 120 }}
    >
      <motion.div className="absolute inset-0" style={{ x: ix, y: iy }}>
        {children}
      </motion.div>
    </motion.div>
  );
}

/* ------------------------------------------------------------------ text */

/** Headline that rises word by word out of a mask. Line breaks: pass lines as an array. */
export function SplitText({
  lines,
  className,
  as = "h1",
  delay = 0,
  inView = false,
}: {
  lines: string[];
  className?: string;
  as?: "h1" | "h2" | "p";
  delay?: number;
  inView?: boolean;
}) {
  const reduce = useReducedMotion();
  const Tag = motion[as];
  let i = 0;
  const trigger = inView
    ? { initial: "hidden" as const, whileInView: "show" as const, viewport: { once: true, amount: 0.6 } }
    : { initial: "hidden" as const, animate: "show" as const };

  return (
    <Tag className={className} aria-label={lines.join(" ")} {...(reduce ? {} : trigger)}>
      {lines.map((line, li) => (
        <span key={li} aria-hidden className="block">
          {line.split(" ").map((word, wi) => {
            const n = i++;
            return (
              <Fragment key={wi}>
              <span className="inline-block overflow-hidden pb-[0.08em] align-bottom">
                <motion.span
                  className="inline-block will-change-transform"
                  variants={{
                    hidden: { y: "105%", rotate: 4, opacity: 0 },
                    show: { y: "0%", rotate: 0, opacity: 1, transition: { duration: 0.9, ease: EASE, delay: delay + n * 0.075 } },
                  }}
                >
                  {word}
                </motion.span>
              </span>
              {wi < line.split(" ").length - 1 ? " " : null}
              </Fragment>
            );
          })}
        </span>
      ))}
    </Tag>
  );
}

/** Fade-and-rise on first scroll into view. */
export function Reveal({
  children,
  className,
  delay = 0,
  y = 28,
  as = "div",
}: {
  children: ReactNode;
  className?: string;
  delay?: number;
  y?: number;
  as?: "div" | "li" | "section";
}) {
  const reduce = useReducedMotion();
  const Tag = motion[as];
  if (reduce) return <Tag className={className}>{children}</Tag>;
  return (
    <Tag
      className={className}
      initial={{ opacity: 0, y, filter: "blur(6px)" }}
      whileInView={{ opacity: 1, y: 0, filter: "blur(0px)" }}
      viewport={{ once: true, amount: 0.25 }}
      transition={{ duration: 0.9, ease: EASE, delay }}
    >
      {children}
    </Tag>
  );
}

/** A card that leans toward the pointer while hovered. */
export function TiltCard({ children, className }: { children: ReactNode; className?: string }) {
  const reduce = useReducedMotion();
  const rx = useSpring(0, { stiffness: 150, damping: 15 });
  const ry = useSpring(0, { stiffness: 150, damping: 15 });
  return (
    <motion.div
      className={className}
      style={{ rotateX: rx, rotateY: ry, transformPerspective: 900 }}
      whileHover={reduce ? undefined : { y: -6 }}
      onPointerMove={(e) => {
        if (reduce || e.pointerType !== "mouse") return;
        const r = e.currentTarget.getBoundingClientRect();
        ry.set(((e.clientX - r.left) / r.width - 0.5) * 10);
        rx.set(-((e.clientY - r.top) / r.height - 0.5) * 10);
      }}
      onPointerLeave={() => { rx.set(0); ry.set(0); }}
    >
      {children}
    </motion.div>
  );
}

/** Endless horizontal ticker (pauses on hover). Children are rendered twice for a seamless loop. */
export function Marquee({ children, className, seconds = 28 }: { children: ReactNode; className?: string; seconds?: number }) {
  return (
    <div className={cn("group relative flex overflow-hidden [mask-image:linear-gradient(90deg,transparent,#000_12%,#000_88%,transparent)]", className)}>
      {[0, 1].map((k) => (
        <div
          key={k}
          aria-hidden={k === 1}
          className="flex shrink-0 animate-[marquee_var(--d)_linear_infinite] items-center gap-x-12 pr-12 group-hover:[animation-play-state:paused] motion-reduce:animate-none"
          style={{ "--d": `${seconds}s` } as CSSProperties}
        >
          {children}
        </div>
      ))}
    </div>
  );
}
