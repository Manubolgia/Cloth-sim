// Top-level layout: controls · 2D pattern editor · 3D viewport.
// Drives the full loop (PLAN Phase 4): draft → Simulate → read fit on your body.

import { useEffect, useState } from 'react';
import { PatternEditor } from './editor2d/PatternEditor';
import { Viewport } from './viewport/Viewport';
import { useStore, type HeatmapMode } from './state/store';
import { sidecar, type ConnStatus } from './ws/client';
import type { Fabric } from './contract';
import { saveProjectFile, loadProjectFile, loadAvatarFile } from './tauri';

export default function App() {
  const store = useStore();
  const [conn, setConn] = useState<ConnStatus>('closed');
  const [presets, setPresets] = useState<Record<string, Fabric>>({});

  useEffect(() => {
    sidecar.connect({
      onStatus: (s) => {
        setConn(s);
        if (s === 'open') sidecar.presets().then(setPresets).catch(() => {});
      },
      onFrame: (frame, total, verts) => useStore.getState().pushFrame(frame, total, verts),
      onResult: (output) => useStore.getState().finishSim(output),
      onError: (msg) => useStore.getState().failSim(msg),
    });
  }, []);

  // auto re-sim shortly after edits settle (PLAN: edits auto-re-sim)
  useEffect(() => {
    if (conn !== 'open') return;
    const t = setTimeout(() => runSim(), 600);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [store.panels, store.seams, store.fabric, store.avatar]);

  const runSim = () => {
    if (conn !== 'open') return;
    useStore.getState().beginSim();
    sidecar.run(useStore.getState().toSpec());
  };

  return (
    <div className="app">
      <header className="topbar">
        <strong>FitLab</strong>
        <span className={`conn conn--${conn}`}>sidecar: {conn}</span>
        <div className="spacer" />
        <button onClick={() => useStore.getState().undo()}>Undo</button>
        <button onClick={() => useStore.getState().redo()}>Redo</button>
        <button onClick={() => saveProjectFile(store.saveProject())}>Save</button>
        <button onClick={() => loadProjectFile().then((j) => j && store.loadProject(j))}>Open</button>
        <button className="primary" onClick={runSim} disabled={conn !== 'open'}>
          Simulate ▶
        </button>
      </header>

      <div className="body">
        <aside className="controls">
          <Section title="Measurements (mm)">
            {(
              [
                ['waist_mm', 'Waist'],
                ['hip_mm', 'Hip'],
                ['thigh_mm', 'Thigh'],
                ['inseam_mm', 'Inseam'],
                ['rise_mm', 'Rise'],
                ['ankle_mm', 'Ankle'],
                ['ease_mm', 'Ease'],
              ] as const
            ).map(([key, label]) => (
              <NumberRow
                key={key}
                label={label}
                value={store.measurements[key] ?? 0}
                onChange={(v) => store.setMeasurements({ [key]: v })}
              />
            ))}
            <button onClick={() => store.regenerateBlock()}>Redraft block</button>
          </Section>

          <Section title="Fabric">
            <select
              onChange={(e) => presets[e.target.value] && store.setFabric(presets[e.target.value])}
              defaultValue=""
            >
              <option value="" disabled>
                preset…
              </option>
              {Object.keys(presets)
                .filter((k) => !k.startsWith('_'))
                .map((k) => (
                  <option key={k} value={k}>
                    {k}
                  </option>
                ))}
            </select>
            <NumberRow label="Mass" value={store.fabric.mass} step={0.01} onChange={(v) => store.setFabric({ mass: v })} />
            <NumberRow
              label="Tension"
              value={store.fabric.tension_stiffness}
              onChange={(v) => store.setFabric({ tension_stiffness: v })}
            />
            <NumberRow
              label="Bending"
              value={store.fabric.bending_stiffness}
              step={0.05}
              onChange={(v) => store.setFabric({ bending_stiffness: v })}
            />
          </Section>

          <Section title="Avatar">
            <button onClick={() => loadAvatarFile().then((a) => a && store.setAvatar(a))}>
              Import scan avatar…
            </button>
            <div className="muted">{store.avatar ? `${store.avatar.verts.length} verts` : 'using placeholder body'}</div>
          </Section>

          <Section title="Heatmap">
            {(['strain', 'clearance', 'penetration'] as HeatmapMode[]).map((m) => (
              <label key={m} className="radio">
                <input type="radio" checked={store.heatmap === m} onChange={() => store.setHeatmap(m)} />
                {m}
              </label>
            ))}
          </Section>

          <StatusBlock />
        </aside>

        <main className="editor-pane">
          <PatternEditor />
        </main>

        <section className="viewport-pane">
          <Viewport />
          <Playback />
        </section>
      </div>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="section">
      <h3>{title}</h3>
      {children}
    </div>
  );
}

function NumberRow({
  label,
  value,
  onChange,
  step = 1,
}: {
  label: string;
  value: number;
  onChange: (v: number) => void;
  step?: number;
}) {
  return (
    <label className="numrow">
      <span>{label}</span>
      <input type="number" value={value} step={step} onChange={(e) => onChange(parseFloat(e.target.value))} />
    </label>
  );
}

function StatusBlock() {
  const status = useStore((s) => s.simStatus);
  const err = useStore((s) => s.errorMessage);
  const output = useStore((s) => s.output);
  return (
    <div className="section status">
      <h3>Status</h3>
      <div className={`badge badge--${status}`}>{status}</div>
      {err && <div className="error">{err}</div>}
      {output?.diverged && <div className="error">⚠ sim diverged — fit numbers unreliable</div>}
      {output && !output.diverged && (
        <ul className="metrics">
          <li>max strain: {Math.max(...output.strain).toFixed(2)}</li>
          <li>min clearance: {Math.min(...output.clearance).toFixed(3)} m</li>
          <li>max penetration: {Math.max(...output.penetration).toFixed(3)} m</li>
        </ul>
      )}
    </div>
  );
}

function Playback() {
  const total = useStore((s) => s.totalFrames);
  const idx = useStore((s) => s.frameIndex);
  const setIdx = useStore((s) => s.setFrameIndex);
  if (!total) return null;
  return (
    <div className="playback">
      <input type="range" min={0} max={total} value={idx} onChange={(e) => setIdx(parseInt(e.target.value))} />
      <span>
        frame {idx}/{total}
      </span>
    </div>
  );
}
