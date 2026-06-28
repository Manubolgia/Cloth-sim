// Per-vertex colour ramps for the fit heatmaps (PLAN Phase 3).
// Mirrors garment_core.strain_to_rgba so the viewport matches the baked glTF.

import type { HeatmapMode } from '../state/store';

export function rampColor(mode: HeatmapMode, value: number): [number, number, number] {
  switch (mode) {
    case 'strain':
      return strainRamp(value);
    case 'clearance':
      return clearanceRamp(value);
    case 'penetration':
      return penetrationRamp(value);
  }
}

// blue (slack) → grey (neutral) → red (tight)
function strainRamp(s: number, lo = -0.15, hi = 0.15): [number, number, number] {
  const t = clamp01((s - lo) / (hi - lo));
  const r = t;
  const b = 1 - t;
  const g = 1 - Math.abs(2 * t - 1) * 0.6;
  return [r, g, b];
}

// signed distance to body: green = good gap, yellow = snug, red = touching
function clearanceRamp(c: number, snug = 0.02): [number, number, number] {
  if (c < 0) return [0.9, 0.0, 0.9]; // inside body — magenta (shouldn't happen)
  const t = clamp01(c / snug);
  return [1 - t, 0.4 + 0.6 * t, 0.2];
}

// penetration depth: black (none) → bright magenta (deep)
function penetrationRamp(p: number, maxDepth = 0.03): [number, number, number] {
  const t = clamp01(p / maxDepth);
  return [0.6 + 0.4 * t, 0.0, 0.6 + 0.4 * t];
}

function clamp01(x: number): number {
  return Math.max(0, Math.min(1, x));
}
