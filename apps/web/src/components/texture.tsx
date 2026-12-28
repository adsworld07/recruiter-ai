import { useId } from "react";

/**
 * Painted grain: a soft light sweep, a cloudy
 * fractal-noise layer and fine film grain, all drawn by SVG filters at render time.
 * Original artwork in code; no image files. In the product it appears on sign-in,
 * public pages and empty states only (D87); never on a work screen.
 */
const TONES = {
  slate: { base: "#2c3633", light: "#a9b8b3", deep: "#141a18" },
  umber: { base: "#2b2622", light: "#9b8e7c", deep: "#15120f" },
  graphite: { base: "#1d1c1b", light: "#8a8781", deep: "#0f0e0d" },
  stone: { base: "#5d5a54", light: "#d6d2ca", deep: "#2a2825" },
} as const;

export type Tone = keyof typeof TONES;

export function Texture({ tone = "slate", seed = 7, sweepX = 0.22, sweepY = 0.05 }: { tone?: Tone; seed?: number; sweepX?: number; sweepY?: number }) {
  const t = TONES[tone];
  const id = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  return (
    <svg className="texture" aria-hidden="true" focusable="false" preserveAspectRatio="none">
      <defs>
        <radialGradient id={`sw${id}`} cx={sweepX} cy={sweepY} r="0.8">
          <stop offset="0" stopColor={t.light} stopOpacity="0.9" />
          <stop offset="0.45" stopColor={t.light} stopOpacity="0.32" />
          <stop offset="1" stopColor={t.light} stopOpacity="0" />
        </radialGradient>
        <linearGradient id={`dk${id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0.5" stopColor={t.deep} stopOpacity="0" />
          <stop offset="1" stopColor={t.deep} stopOpacity="0.55" />
        </linearGradient>
        <filter id={`cl${id}`} x="0" y="0" width="100%" height="100%">
          <feTurbulence type="fractalNoise" baseFrequency="0.011 0.019" numOctaves="4" seed={seed} />
          <feColorMatrix values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1.4 -0.45" />
        </filter>
        <filter id={`gr${id}`} x="0" y="0" width="100%" height="100%">
          <feTurbulence type="fractalNoise" baseFrequency="0.85" numOctaves="2" seed={seed + 3} stitchTiles="stitch" />
          <feColorMatrix values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 0 0.55 -0.2" />
        </filter>
      </defs>
      <rect width="100%" height="100%" fill={t.base} />
      <rect width="100%" height="100%" fill={`url(#sw${id})`} />
      <rect width="100%" height="100%" fill={t.light} filter={`url(#cl${id})`} opacity="0.55" />
      <rect width="100%" height="100%" fill={`url(#dk${id})`} />
      <rect width="100%" height="100%" filter={`url(#gr${id})`} />
    </svg>
  );
}
