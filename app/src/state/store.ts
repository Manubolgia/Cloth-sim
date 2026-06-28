// Project state (PLAN Phase 4): panels, seams, fabric, sim, avatar, sim result,
// plus undo/redo and project save/load. Uses zustand.

import { create } from 'zustand';
import type { Panel, Seam, Fabric, Sim, Avatar, Output, Spec } from '../contract';
import { DEFAULT_FABRIC, DEFAULT_SIM } from '../contract';
import { draftPantBlock, DEFAULT_MEASUREMENTS, type BodyMeasurements } from '../editor2d/pantBlock';

export type HeatmapMode = 'strain' | 'clearance' | 'penetration';
export type SimStatus = 'idle' | 'running' | 'done' | 'error';

interface Doc {
  panels: Panel[];
  seams: Seam[];
  fabric: Fabric;
  sim: Sim;
}

interface ProjectState extends Doc {
  measurements: BodyMeasurements;
  avatar: Avatar | null;

  // runtime (not part of undo history)
  output: Output | null;
  liveFrame: number[][] | null; // streamed vertices for playback
  frameIndex: number;
  totalFrames: number;
  simStatus: SimStatus;
  errorMessage: string;
  heatmap: HeatmapMode;
  selectedPanel: string | null;

  // history
  _past: Doc[];
  _future: Doc[];

  // actions
  setMeasurements: (m: Partial<BodyMeasurements>) => void;
  regenerateBlock: () => void;
  updatePanel: (id: string, patch: Partial<Panel>) => void;
  addSeam: (seam: Seam) => void;
  removeSeam: (index: number) => void;
  setFabric: (f: Partial<Fabric>) => void;
  setSim: (s: Partial<Sim>) => void;
  setAvatar: (a: Avatar | null) => void;
  selectPanel: (id: string | null) => void;
  setHeatmap: (h: HeatmapMode) => void;

  // sim lifecycle
  beginSim: () => void;
  pushFrame: (frame: number, total: number, verts: number[][]) => void;
  finishSim: (output: Output) => void;
  failSim: (message: string) => void;
  setFrameIndex: (i: number) => void;

  // history + persistence
  undo: () => void;
  redo: () => void;
  toSpec: () => Spec;
  loadProject: (json: string) => void;
  saveProject: () => string;
}

const snapshot = (s: ProjectState): Doc => ({
  panels: structuredClone(s.panels),
  seams: structuredClone(s.seams),
  fabric: { ...s.fabric },
  sim: { ...s.sim },
});

export const useStore = create<ProjectState>((set, get) => {
  const initial = draftPantBlock(DEFAULT_MEASUREMENTS);

  // commit current doc to history before a mutation
  const commit = (mutate: (s: ProjectState) => Partial<ProjectState>) =>
    set((s) => ({ _past: [...s._past, snapshot(s)], _future: [], ...mutate(s) }));

  return {
    panels: initial.panels,
    seams: initial.seams,
    fabric: { ...DEFAULT_FABRIC },
    sim: { ...DEFAULT_SIM },
    measurements: { ...DEFAULT_MEASUREMENTS },
    avatar: null,

    output: null,
    liveFrame: null,
    frameIndex: 0,
    totalFrames: 0,
    simStatus: 'idle',
    errorMessage: '',
    heatmap: 'strain',
    selectedPanel: initial.panels[0]?.id ?? null,

    _past: [],
    _future: [],

    setMeasurements: (m) => set((s) => ({ measurements: { ...s.measurements, ...m } })),
    regenerateBlock: () =>
      commit((s) => {
        const block = draftPantBlock(s.measurements);
        return { panels: block.panels, seams: block.seams, selectedPanel: block.panels[0]?.id ?? null };
      }),

    updatePanel: (id, patch) =>
      commit((s) => ({
        panels: s.panels.map((p) => (p.id === id ? { ...p, ...patch } : p)),
      })),

    addSeam: (seam) => commit((s) => ({ seams: [...s.seams, seam] })),
    removeSeam: (index) => commit((s) => ({ seams: s.seams.filter((_, i) => i !== index) })),
    setFabric: (f) => commit((s) => ({ fabric: { ...s.fabric, ...f } })),
    setSim: (sim) => commit((s) => ({ sim: { ...s.sim, ...sim } })),

    setAvatar: (a) => set({ avatar: a }),
    selectPanel: (id) => set({ selectedPanel: id }),
    setHeatmap: (h) => set({ heatmap: h }),

    beginSim: () => set({ simStatus: 'running', liveFrame: null, frameIndex: 0, errorMessage: '' }),
    pushFrame: (frame, total, verts) =>
      set({ liveFrame: verts, frameIndex: frame, totalFrames: total }),
    finishSim: (output) =>
      set({ simStatus: 'done', output, frameIndex: get().totalFrames }),
    failSim: (message) => set({ simStatus: 'error', errorMessage: message }),
    setFrameIndex: (i) => set({ frameIndex: i }),

    undo: () =>
      set((s) => {
        if (!s._past.length) return {};
        const prev = s._past[s._past.length - 1];
        return {
          _past: s._past.slice(0, -1),
          _future: [snapshot(s), ...s._future],
          ...prev,
        };
      }),
    redo: () =>
      set((s) => {
        if (!s._future.length) return {};
        const next = s._future[0];
        return {
          _past: [...s._past, snapshot(s)],
          _future: s._future.slice(1),
          ...next,
        };
      }),

    toSpec: () => {
      const s = get();
      return { panels: s.panels, seams: s.seams, fabric: s.fabric, sim: s.sim, avatar: s.avatar };
    },

    saveProject: () => {
      const s = get();
      return JSON.stringify(
        {
          version: 1,
          measurements: s.measurements,
          panels: s.panels,
          seams: s.seams,
          fabric: s.fabric,
          sim: s.sim,
          avatar: s.avatar,
        },
        null,
        2,
      );
    },

    loadProject: (json) => {
      const d = JSON.parse(json);
      set({
        measurements: d.measurements ?? DEFAULT_MEASUREMENTS,
        panels: d.panels ?? [],
        seams: d.seams ?? [],
        fabric: { ...DEFAULT_FABRIC, ...d.fabric },
        sim: { ...DEFAULT_SIM, ...d.sim },
        avatar: d.avatar ?? null,
        _past: [],
        _future: [],
        output: null,
        simStatus: 'idle',
        selectedPanel: d.panels?.[0]?.id ?? null,
      });
    },
  };
});
