"use client";
import { useEffect, useRef } from "react";

export type OrbState = "idle" | "listening" | "thinking" | "speaking";
const LOOK: Record<OrbState, { amp: number; speed: number; spin: number; hue: number }> = {
  idle: { amp: 0.05, speed: 0.5, spin: 0.05, hue: 0 }, listening: { amp: 0.1, speed: 1.3, spin: 0.2, hue: 1 },
  thinking: { amp: 0.14, speed: 2.6, spin: 1.2, hue: 2 }, speaking: { amp: 0.09, speed: 1.7, spin: 0.35, hue: 3 },
};
const PALETTE = [["#35e0b2", "#4aa8ff", "#8b7bff"], ["#3dd6ff", "#35e0b2", "#4a7bff"], ["#a78bfa", "#f472b6", "#4aa8ff"], ["#35e0b2", "#7cf0ff", "#ffd36b"]];

/** A Siri-style orb: three soft blobs that breathe when idle, ripple with the mic level when listening, swirl when thinking and pulse with speech. */
export function Orb({ state, level, size = 180 }: { state: OrbState; level: React.MutableRefObject<number>; size?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const live = useRef({ amp: 0.05, speed: 0.5, spin: 0.05, t: 0, rot: 0, smooth: 0 });
  const st = useRef<OrbState>(state);
  st.current = state;
  useEffect(() => {
    const cv = ref.current; if (!cv) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    cv.width = size * dpr; cv.height = size * dpr;
    const g = cv.getContext("2d"); if (!g) return;
    g.scale(dpr, dpr);
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    let raf = 0, last = performance.now();
    const draw = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000); last = now;
      const L = LOOK[st.current], s = live.current;
      const k = 1 - Math.pow(0.001, dt);                       // ease the look towards the current state
      s.amp += (L.amp - s.amp) * k; s.speed += (L.speed - s.speed) * k; s.spin += (L.spin - s.spin) * k;
      s.smooth += (level.current - s.smooth) * (1 - Math.pow(0.0005, dt));
      s.t += dt * s.speed; s.rot += dt * s.spin;
      const c = size / 2, R = size * 0.3, boost = (st.current === "listening" || st.current === "speaking") ? s.smooth * 0.35 : 0;
      g.clearRect(0, 0, size, size);
      g.globalCompositeOperation = "lighter";
      const pal = PALETTE[L.hue];
      for (let layer = 0; layer < 3; layer++) {
        const phase = layer * 2.1, wob = s.amp + boost * (1 - layer * 0.2);
        g.beginPath();
        for (let i = 0; i <= 96; i++) {
          const a = (i / 96) * Math.PI * 2 + s.rot * (layer % 2 ? -1 : 1);
          const r = R * (1 + wob * Math.sin(a * (3 + layer) + s.t * (1 + layer * 0.3) + phase) + wob * 0.6 * Math.sin(a * (2 + layer) - s.t * 1.3));
          const x = c + Math.cos(a) * r * (1 + 0.05 * layer), y = c + Math.sin(a) * r;
          i ? g.lineTo(x, y) : g.moveTo(x, y);
        }
        g.closePath();
        const grad = g.createRadialGradient(c - R * 0.3, c - R * 0.3, R * 0.1, c, c, R * 1.5);
        grad.addColorStop(0, pal[layer] + "ee"); grad.addColorStop(1, pal[(layer + 1) % 3] + "33");
        g.fillStyle = grad; g.fill();
      }
      g.globalCompositeOperation = "source-over";
      const glow = g.createRadialGradient(c, c, R * 0.2, c, c, size * 0.5);
      glow.addColorStop(0, "rgba(255,255,255,.18)"); glow.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = glow; g.fillRect(0, 0, size, size);
      if (!still) raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [size, level]);
  return <canvas ref={ref} className={`orb orb-${state}`} style={{ width: size, height: size }} aria-hidden="true" />;
}
