"use client";

import { Line, OrbitControls, QuadraticBezierLine, Sparkles } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { createContext, useContext, useMemo, useRef } from "react";
import * as THREE from "three";

import type { AgentState, Seat } from "@/lib/contracts";
import { RELATION_COLORS, clusterColor, initials } from "@/lib/personas";
import type { Edge } from "@/lib/store";

export interface ArenaProps {
  seats: Seat[];
  agentStates: Record<string, AgentState>;
  edges: Edge[];
  consensus: number | null;
  focusedId?: string | null;
  onSelect?: (personaId: string) => void;
  showLabels?: boolean;
  quality?: "full" | "lite";
}

type Vec3 = [number, number, number];

/** Node objects (3D) and their label elements (DOM), joined each frame by LabelProjector. */
interface LabelRegistry {
  nodes: Map<string, THREE.Object3D>;
  labels: Map<string, HTMLDivElement>;
}
const LabelCtx = createContext<LabelRegistry | null>(null);
const OUTER = 3.6;
const INNER = 1.45;

function layout(seats: Seat[], consensus: number | null): Record<string, Vec3> {
  const pos: Record<string, Vec3> = {};
  const outer = seats.filter((s) => s.persona_id !== "moderator" && s.persona_id !== "fact_checker");
  // Orbit tightens as the council converges.
  const r = OUTER - (consensus ?? 0) * 1.1;
  outer.forEach((s, i) => {
    const a = (i / Math.max(1, outer.length)) * Math.PI * 2 - Math.PI / 2;
    pos[s.persona_id] = [Math.cos(a) * r, Math.sin(i * 1.7) * 0.25, Math.sin(a) * r];
  });
  pos.moderator = [0, 0, 0];
  pos.fact_checker = [INNER * Math.cos(Math.PI / 5), 0.9, INNER * Math.sin(Math.PI / 5)];
  return pos;
}

// ------------------------------------------------------------------ nodes

function Node({
  seat, state, position, focused, onSelect,
}: {
  seat: Seat; state: AgentState; position: Vec3; focused: boolean; onSelect?: (id: string) => void;
}) {
  const group = useRef<THREE.Group>(null);
  const core = useRef<THREE.MeshStandardMaterial>(null);
  const halo = useRef<THREE.Mesh>(null);
  const target = useMemo(() => new THREE.Vector3(...position), [position]);
  const color = useMemo(() => new THREE.Color(clusterColor(seat.cluster)), [seat.cluster]);
  const grey = useMemo(() => new THREE.Color("#5b5161"), []);
  const registry = useContext(LabelCtx);

  useFrame(({ clock }, dt) => {
    const t = clock.elapsedTime;
    if (!group.current || !core.current || !halo.current) return;
    group.current.position.lerp(target, 1 - Math.exp(-dt * 3));
    const active = state === "thinking" || state === "searching" || state === "speaking";
    const dead = state === "timeout" || state === "superseded";
    const pulse = active ? 0.5 + 0.5 * Math.sin(t * 6 + position[0]) : 0;
    core.current.emissiveIntensity = THREE.MathUtils.lerp(
      core.current.emissiveIntensity, dead ? 0.05 : active ? 0.9 + pulse * 1.6 : state === "done" ? 0.6 : 0.35, 0.15,
    );
    core.current.color.lerp(dead ? grey : color, 0.1);
    const s = (focused ? 1.25 : 1) * (1 + pulse * 0.12);
    group.current.scale.lerp(new THREE.Vector3(s, s, s), 0.15);
    const hm = halo.current.material as THREE.MeshBasicMaterial;
    hm.opacity = THREE.MathUtils.lerp(hm.opacity, dead ? 0 : active ? 0.16 + pulse * 0.2 : focused ? 0.18 : 0.035, 0.12);
    halo.current.scale.setScalar(1 + pulse * 0.35);
  });

  return (
    <group
      ref={(g) => {
        group.current = g;
        if (g) registry?.nodes.set(seat.persona_id, g);
        else registry?.nodes.delete(seat.persona_id);
      }}
      position={position}
    >
      <mesh
        onClick={(e) => { e.stopPropagation(); onSelect?.(seat.persona_id); }}
        onPointerOver={() => (document.body.style.cursor = "pointer")}
        onPointerOut={() => (document.body.style.cursor = "")}
      >
        <sphereGeometry args={[0.3, 48, 48]} />
        <meshStandardMaterial ref={core} color={color} emissive={color} emissiveIntensity={0.35} roughness={0.55} metalness={0.15} />
      </mesh>
      <mesh ref={halo}>
        <sphereGeometry args={[0.5, 32, 32]} />
        <meshBasicMaterial color={color} transparent opacity={0.08} blending={THREE.AdditiveBlending} depthWrite={false} />
      </mesh>
    </group>
  );
}

function ModeratorCore({ state }: { state: AgentState }) {
  const shell = useRef<THREE.Mesh>(null);
  const inner = useRef<THREE.MeshStandardMaterial>(null);
  useFrame(({ clock }, dt) => {
    if (!shell.current || !inner.current) return;
    shell.current.rotation.y += dt * 0.25;
    shell.current.rotation.x += dt * 0.11;
    const busy = state === "thinking" || state === "speaking";
    inner.current.emissiveIntensity = 1.2 + Math.sin(clock.elapsedTime * (busy ? 5 : 1.4)) * (busy ? 0.8 : 0.35);
  });
  return (
    <group>
      <mesh ref={shell}>
        <icosahedronGeometry args={[0.85, 1]} />
        <meshBasicMaterial color="#f472ff" wireframe transparent opacity={0.35} />
      </mesh>
      <mesh>
        <sphereGeometry args={[0.42, 64, 64]} />
        <meshStandardMaterial ref={inner} color="#ff5ce1" emissive="#e33cff" emissiveIntensity={1.4} roughness={0.35} />
      </mesh>
      <mesh>
        <sphereGeometry args={[1.25, 32, 32]} />
        <meshBasicMaterial color="#e33cff" transparent opacity={0.06} blending={THREE.AdditiveBlending} depthWrite={false} />
      </mesh>
    </group>
  );
}

// ------------------------------------------------------------------ energy arcs

function Arc({ from, to, relation, strength, age }: { from: Vec3; to: Vec3; relation: string; strength: number; age: number }) {
  const ref = useRef<THREE.Object3D & { material: { dashOffset: number; opacity: number } }>(null);
  const mid: Vec3 = [(from[0] + to[0]) / 2, 1.4 + strength * 1.2, (from[2] + to[2]) / 2];
  const fade = Math.max(0.15, 1 - age / 14);
  useFrame((_, dt) => {
    if (ref.current) ref.current.material.dashOffset -= dt * (0.6 + strength);
  });
  return (
    <QuadraticBezierLine
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      ref={ref as any}
      start={from}
      end={to}
      mid={mid}
      color={RELATION_COLORS[relation] ?? "#ffffff"}
      lineWidth={1 + strength * 2.2}
      dashed
      dashScale={6}
      dashSize={0.6}
      gapSize={0.35}
      transparent
      opacity={0.85 * fade}
    />
  );
}

function OrbitRing({ radius }: { radius: number }) {
  const ref = useRef<THREE.Group>(null);
  const pts = useMemo(
    () => Array.from({ length: 129 }, (_, i) => {
      const a = (i / 128) * Math.PI * 2;
      return [Math.cos(a), 0, Math.sin(a)] as Vec3;
    }),
    [],
  );
  useFrame((_, dt) => {
    if (!ref.current) return;
    const s = THREE.MathUtils.lerp(ref.current.scale.x, radius, 1 - Math.exp(-dt * 3));
    ref.current.scale.set(s, 1, s);
  });
  return (
    <group ref={ref} scale={[radius, 1, radius]}>
      <Line points={pts} color="#ffffff" lineWidth={1} transparent opacity={0.08} />
    </group>
  );
}

function LabelProjector() {
  const registryRef = useRef(useContext(LabelCtx));
  const v = useMemo(() => new THREE.Vector3(), []);
  const camPos = useMemo(() => new THREE.Vector3(), []);
  useFrame(({ camera, size }) => {
    const registry = registryRef.current;
    if (!registry) return;
    camera.getWorldPosition(camPos);
    for (const [id, el] of registry.labels) {
      const obj = registry.nodes.get(id);
      if (!obj) { el.style.opacity = "0"; continue; }
      obj.getWorldPosition(v);
      const dist = v.distanceTo(camPos);
      v.project(camera);
      const half = (el.offsetWidth / 2) * 1.0 + 8; // keep the whole label inside the panel
      const x = THREE.MathUtils.clamp(((v.x + 1) / 2) * size.width, half, Math.max(half, size.width - half));
      const y = ((1 - v.y) / 2) * size.height + 26;
      const scale = THREE.MathUtils.clamp(8.5 / dist, 0.72, 1.0);
      el.style.transform = `translate(${x}px, ${y}px) translate(-50%, 0) scale(${scale.toFixed(3)})`;
      el.style.opacity = v.z < 1 ? "1" : "0";
      el.style.zIndex = String(Math.round(1000 - dist * 10));
    }
  });
  return null;
}

/** Pull the camera back on narrow containers so the whole orbit always fits. */
function FitCamera() {
  useFrame((state) => {
    const { camera, size } = state;
    const aspect = size.width / Math.max(1, size.height);
    const z = 8.2 / Math.min(1, Math.max(0.55, aspect / 1.25));
    camera.position.z = THREE.MathUtils.lerp(camera.position.z, z, 0.1);
    camera.position.y = z * 0.42;
    camera.lookAt(0, 0, 0);
  });
  return null;
}

function Scene({ seats, agentStates, edges, consensus, focusedId, onSelect, quality = "full" }: ArenaProps) {
  const world = useRef<THREE.Group>(null);
  const pos = useMemo(() => layout(seats, consensus), [seats, consensus]);
  useFrame((_, dt) => {
    if (world.current) world.current.rotation.y += dt * 0.045;
  });
  const recent = edges.slice(-18);
  const latestSeq = edges.at(-1)?.seq ?? 0;

  return (
    <>
      <ambientLight intensity={0.35} />
      <pointLight position={[0, 0.5, 0]} intensity={18} color="#e33cff" distance={9} />
      <directionalLight position={[4, 6, 3]} intensity={0.9} color="#ffe7f6" />
      <group ref={world}>
        <OrbitRing radius={OUTER - (consensus ?? 0) * 1.1} />
        <OrbitRing radius={INNER} />
        {seats.some((s) => s.persona_id === "moderator") || seats.length === 0 ? (
          <ModeratorCore state={agentStates.moderator ?? "idle"} />
        ) : null}
        {seats
          .filter((s) => s.persona_id !== "moderator")
          .map((s) => (
            <Node
              key={s.persona_id}
              seat={s}
              state={agentStates[s.persona_id] ?? "idle"}
              position={pos[s.persona_id] ?? [0, 0, 0]}
              focused={focusedId === s.persona_id}
              onSelect={onSelect}
            />
          ))}
        {recent.map((e) => {
          const a = pos[e.fromAgent];
          const b = pos[e.target_agent_id];
          if (!a || !b) return null;
          return <Arc key={e.id} from={a} to={b} relation={e.relation} strength={e.strength} age={(latestSeq - e.seq) / 3} />;
        })}
      </group>
      <LabelProjector />
      {quality === "full" && <Sparkles count={70} scale={[12, 5, 12]} size={2.2} speed={0.25} opacity={0.5} color="#f0b8ff" />}
    </>
  );
}

export default function ArenaCanvas(props: ArenaProps & { interactive?: boolean }) {
  const { interactive = true, quality = "full", showLabels = true, seats, agentStates, focusedId } = props;
  const registry = useMemo<LabelRegistry>(() => ({ nodes: new Map(), labels: new Map() }), []);
  return (
    <LabelCtx.Provider value={registry}>
      <div className="relative h-full w-full">
        <Canvas
          dpr={quality === "full" ? [1, 1.75] : 1}
          camera={{ position: [0, 3.4, 8.2], fov: 42 }}
          gl={{ antialias: true, alpha: true, powerPreference: "high-performance" }}
          style={{ background: "transparent" }}
        >
          <LabelCtx.Provider value={registry}>
            <Scene {...props} />
            {interactive ? (
              <OrbitControls enablePan={false} enableZoom={false} enableDamping minPolarAngle={Math.PI / 4} maxPolarAngle={Math.PI / 2.1} rotateSpeed={0.5} />
            ) : (
              <FitCamera />
            )}
          </LabelCtx.Provider>
        </Canvas>
        {showLabels && (
          <div className="pointer-events-none absolute inset-0 overflow-hidden">
            {seats
              .filter((s) => s.persona_id !== "moderator")
              .map((s) => {
                const st = agentStates[s.persona_id];
                const dead = st === "timeout" || st === "superseded";
                return (
                  <div
                    key={s.persona_id}
                    ref={(el) => {
                      if (el) registry.labels.set(s.persona_id, el);
                      else registry.labels.delete(s.persona_id);
                    }}
                    className="absolute top-0 left-0 origin-top whitespace-nowrap rounded-full px-2.5 py-1 font-mono text-[11px] tracking-[0.14em] uppercase opacity-0 backdrop-blur-md will-change-transform"
                    style={{
                      background: "rgba(30,20,36,0.7)",
                      boxShadow: `inset 0 0 0 1px ${focusedId === s.persona_id ? clusterColor(s.cluster) : "rgba(255,255,255,0.1)"}`,
                      color: dead ? "#8b7f90" : "#f5eef7",
                    }}
                  >
                    <span style={{ color: clusterColor(s.cluster) }}>{initials(s.display_name)}</span>&nbsp;&nbsp;{s.display_name}
                  </div>
                );
              })}
          </div>
        )}
      </div>
    </LabelCtx.Provider>
  );
}
