// 2D pattern editor (PLAN Phase 4): draw/edit panel outlines, label boundary
// segments, define seam pairs. SVG canvas in millimetre space.

import { useRef, useState } from 'react';
import { useStore } from '../state/store';
import type { Vec2 } from '../contract';

type EdgePick = { panel: string; i: number; j: number } | null;

const PAD = 60;

export function PatternEditor() {
  const panels = useStore((s) => s.panels);
  const seams = useStore((s) => s.seams);
  const selected = useStore((s) => s.selectedPanel);
  const selectPanel = useStore((s) => s.selectPanel);
  const updatePanel = useStore((s) => s.updatePanel);
  const addSeam = useStore((s) => s.addSeam);
  const removeSeam = useStore((s) => s.removeSeam);

  const svgRef = useRef<SVGSVGElement>(null);
  const [drag, setDrag] = useState<{ panel: string; idx: number } | null>(null);
  const [edgeA, setEdgeA] = useState<EdgePick>(null);

  // world bounds across all panels (mm), flip Y so up is up
  const all = panels.flatMap((p) => p.outline_mm);
  const xs = all.map((p) => p[0]);
  const ys = all.map((p) => p[1]);
  const minX = Math.min(...xs, 0);
  const maxX = Math.max(...xs, 100);
  const minY = Math.min(...ys, 0);
  const maxY = Math.max(...ys, 100);
  const w = maxX - minX + 2 * PAD;
  const h = maxY - minY + 2 * PAD;

  const toScreen = (p: Vec2): Vec2 => [p[0] - minX + PAD, maxY - p[1] + PAD];
  const fromScreen = (sx: number, sy: number): Vec2 => [sx - PAD + minX, maxY - (sy - PAD)];

  const onPointerMove = (e: React.PointerEvent) => {
    if (!drag || !svgRef.current) return;
    const rect = svgRef.current.getBoundingClientRect();
    const scale = w / rect.width;
    const sx = (e.clientX - rect.left) * scale;
    const sy = (e.clientY - rect.top) * scale;
    const pt = fromScreen(sx, sy);
    const panel = panels.find((p) => p.id === drag.panel)!;
    const outline = panel.outline_mm.map((v, i) => (i === drag.idx ? pt : v));
    updatePanel(drag.panel, { outline_mm: outline });
  };

  const pickEdge = (panel: string, i: number, j: number) => {
    if (!edgeA) {
      setEdgeA({ panel, i, j });
      return;
    }
    if (edgeA.panel === panel) {
      setEdgeA({ panel, i, j }); // re-pick A on the same panel
      return;
    }
    addSeam({
      panel_a: edgeA.panel,
      edge_a: [edgeA.i, edgeA.j],
      panel_b: panel,
      edge_b: [i, j],
      flip: false,
    });
    setEdgeA(null);
  };

  return (
    <div className="editor2d">
      <div className="editor2d__hint">
        {edgeA
          ? `Seam: picked edge on ${edgeA.panel}. Click an edge on another panel to pair.`
          : 'Drag vertices to edit · click an edge then another panel’s edge to make a seam.'}
      </div>
      <svg
        ref={svgRef}
        viewBox={`0 0 ${w} ${h}`}
        className="editor2d__svg"
        onPointerMove={onPointerMove}
        onPointerUp={() => setDrag(null)}
      >
        {/* grid every 100mm */}
        {gridLines(w, h)}

        {panels.map((panel) => {
          const pts = panel.outline_mm.map(toScreen);
          const isSel = panel.id === selected;
          return (
            <g key={panel.id} className={isSel ? 'panel panel--sel' : 'panel'}>
              <polygon
                points={pts.map((p) => p.join(',')).join(' ')}
                onPointerDown={() => selectPanel(panel.id)}
                fill={isSel ? 'rgba(80,140,255,0.12)' : 'rgba(120,120,120,0.06)'}
                stroke={isSel ? '#3a7bff' : '#777'}
                strokeWidth={2}
              />
              {/* edges (clickable for seams) */}
              {pts.map((p, i) => {
                const j = (i + 1) % pts.length;
                const q = pts[j];
                const picked = edgeA && edgeA.panel === panel.id && edgeA.i === i && edgeA.j === j;
                return (
                  <line
                    key={`e${i}`}
                    x1={p[0]}
                    y1={p[1]}
                    x2={q[0]}
                    y2={q[1]}
                    stroke={picked ? '#ff8a00' : 'transparent'}
                    strokeWidth={10}
                    style={{ cursor: 'pointer' }}
                    onClick={() => pickEdge(panel.id, i, j)}
                  />
                );
              })}
              {/* vertices */}
              {pts.map((p, i) => (
                <circle
                  key={`v${i}`}
                  cx={p[0]}
                  cy={p[1]}
                  r={6}
                  fill={isSel ? '#3a7bff' : '#999'}
                  style={{ cursor: 'grab' }}
                  onPointerDown={() => {
                    selectPanel(panel.id);
                    setDrag({ panel: panel.id, idx: i });
                  }}
                />
              ))}
              <text x={pts[0][0]} y={pts[0][1] - 10} className="panel__label">
                {panel.id}
              </text>
            </g>
          );
        })}
      </svg>

      <div className="seamlist">
        <h4>Seams ({seams.length})</h4>
        <ul>
          {seams.map((s, i) => (
            <li key={i}>
              {s.panel_a}[{s.edge_a.join('→')}] ↔ {s.panel_b}[{s.edge_b.join('→')}]
              {s.flip ? ' (flip)' : ''}
              <button onClick={() => removeSeam(i)}>✕</button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function gridLines(w: number, h: number) {
  const lines = [];
  for (let x = 0; x <= w; x += 100) {
    lines.push(<line key={`gx${x}`} x1={x} y1={0} x2={x} y2={h} stroke="#eee" strokeWidth={1} />);
  }
  for (let y = 0; y <= h; y += 100) {
    lines.push(<line key={`gy${y}`} x1={0} y1={y} x2={w} y2={y} stroke="#eee" strokeWidth={1} />);
  }
  return lines;
}
