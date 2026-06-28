// Canonical data contract — TS mirror of sidecar/contract.py (PLAN §5).
// Keep these in lockstep with the Python dataclasses; the WebSocket protocol
// exchanges exactly these shapes.

export type Vec2 = [number, number];
export type Vec3 = [number, number, number];

export interface Panel {
  id: string;
  outline_mm: Vec2[]; // closed CCW polygon, millimetres
  location?: Vec3; // metres
  rotation_euler?: Vec3; // radians
  pin_group?: number[]; // outline indices to pin (e.g. waistband)
  pre_bend?: number | null; // cylindrical pre-wrap radius, metres
}

export interface Seam {
  panel_a: string;
  edge_a: [number, number]; // outline index range on A
  panel_b: string;
  edge_b: [number, number]; // outline index range on B
  flip: boolean; // reverse arc-length pairing (fixes seam twist)
}

export interface Fabric {
  mass: number;
  tension_stiffness: number;
  bending_stiffness: number;
  shear_stiffness: number;
  air_damping: number;
}

export interface Sim {
  frames: number;
  gravity_ramp_end: number;
  quality: number;
  collision_quality: number;
  sewing_force: number;
  target_edge_mm: number;
  self_collision: boolean;
  velocity_cap: number;
}

export interface Avatar {
  verts: Vec3[]; // metres
  faces: Vec3[]; // int triples
}

export interface Spec {
  panels: Panel[];
  seams: Seam[];
  fabric: Fabric;
  sim: Sim;
  avatar?: Avatar | null;
}

export interface Output {
  vertices: Vec3[];
  faces: Vec3[];
  strain: number[];
  clearance: number[];
  penetration: number[];
  diverged: boolean;
  message: string;
}

// ---- WebSocket protocol -------------------------------------------------- //
export type ClientMessage =
  | { type: 'run'; id: string; spec: Spec }
  | { type: 'cancel'; id: string }
  | { type: 'presets' }
  | { type: 'ping' };

export type ServerMessage =
  | { type: 'frame'; id: string; frame: number; total: number; vertices: Vec3[] }
  | { type: 'result'; id: string; output: Output }
  | { type: 'presets'; data: Record<string, Fabric> }
  | { type: 'error'; id?: string; message: string }
  | { type: 'pong' };

// ---- Defaults ------------------------------------------------------------ //
export const DEFAULT_FABRIC: Fabric = {
  mass: 0.32,
  tension_stiffness: 18.0,
  bending_stiffness: 0.8,
  shear_stiffness: 6.0,
  air_damping: 1.0,
};

export const DEFAULT_SIM: Sim = {
  frames: 60,
  gravity_ramp_end: 20,
  quality: 10,
  collision_quality: 4,
  sewing_force: 1.5,
  target_edge_mm: 18.0,
  self_collision: true,
  velocity_cap: 5.0,
};
