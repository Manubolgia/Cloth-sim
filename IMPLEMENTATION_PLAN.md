# Custom-Fit Pants Designer — Implementation Plan

A local desktop app that drafts pant patterns, drapes them on *your own* true-scale
body via Blender's cloth solver, and shows where they pull tight / sag / twist — so
you iterate the pattern before cutting fabric.

This is the full plan. `garment_core.py` (delivered separately) is only the seed of
Phase 1, and it has known gaps — every one is listed in §8 with where it gets fixed.

---

## 1. Goal & definition of done

You can: **scan your body → draft a pant block in-app → simulate it on your true-scale
avatar → read calibrated fit heatmaps → iterate → export a true-scale pattern with seam
allowances → sew.** "Done" = the simulated fit of a garment you *already own* matches the
real thing within tolerance, so you trust the sim as a fit reference.

Honest framing kept from our earlier discussion: fitted pants are the *hard* case for any
cloth solver (tube topology, tight contact, crotch collision), and the sim is a **guide,
not gospel** — your first physical muslin toile stays in the loop.

---

## 2. Architecture (locked)

```
┌─────────────────────────── Tauri desktop app (local, no cloud) ───────────────────────────┐
│                                                                                            │
│   React + react-three-fiber                          Rust shell (src-tauri)                │
│   ┌─────────────────┐  ┌─────────────────┐           - native window                       │
│   │ 2D pattern editor│  │ 3D viewport      │           - file system / project save        │
│   │ panels + seams   │  │ garment+heatmaps │           - launches & supervises sidecar     │
│   └────────┬─────────┘  └────────▲────────┘                                                 │
│            │  contract.ts (shared types)  │                                                 │
└────────────┼───────────────────────────────┼──────────────────────────────────────────────┘
             │            local WebSocket     │  (spec in → streamed frames + metrics out)
┌────────────▼───────────────────────────────┴──────────────────────────────────────────────┐
│                       Python sidecar  (holds Blender WARM via `bpy` module)                 │
│   io → build → solve (cloth+collision+sewing, frame-step bake) → analyze (strain+clearance) │
└────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Why batch, made to feel live:** you iterate *patterns*, not puppeteer cloth, so the loop
is submit→view. It feels live because the bpy worker stays warm (no Blender restart),
edits auto-re-sim, and each simulated frame streams to the viewport so the drape visibly
settles. Cleaner fit metrics too, since you measure a fully settled state.

---

## 3. Repository structure

```
fitlab/
├── sidecar/                     # Python: solver + service
│   ├── garment_core.py          # the solver  ← delivered (Phase 1 seed)
│   ├── api.py                   # warm bpy worker + WebSocket service
│   ├── avatar.py                # scan import, scale calibration, cleanup
│   ├── calibrate.py             # Stage 0 fabric-calibration harness
│   ├── export_pattern.py        # settled/flat panels → SVG with seam allowance
│   ├── fabrics.json             # calibrated fabric presets
│   ├── tests/synthetic.py       # cylinder + 2-panel tube smoke test
│   └── requirements.txt         # bpy==<pin>, numpy, scipy, trimesh, triangle …
├── app/                         # Tauri + web front-end
│   ├── src-tauri/               # Rust shell, sidecar launch, fs access
│   └── src/
│       ├── contract.ts          # TS mirror of the data contract (§5)
│       ├── ws/                  # websocket client
│       ├── editor2d/            # pattern canvas, seam tagging
│       └── viewport/            # r3f garment + heatmap shading
├── projects/                    # saved designs (avatar + panels + seams + fabric)
└── README.md
```

---

## 4. Environment & dependencies

- **Python** pinned to the CPython that the chosen `bpy` wheel targets (Blender 4.x → a
  specific 3.11.x). Pin *both* Blender and Python versions; mismatches are the #1 install pain.
- `pip install bpy==<blender_version>` (~1 GB), `numpy`, `scipy`, `trimesh` (scan IO),
  `triangle` (constrained meshing, Phase 1), optionally `open3d` (scan cleanup).
- **Node 20+** and the **Rust toolchain** for Tauri.
- Sidecar launch: for a personal tool, run a local venv directly (skip a polished installer).
  Bundling bpy inside a shipped Tauri sidecar is fiddly — deferred until/if you distribute.
- ⚠ A handful of cloth RNA attribute names drift across Blender versions (flagged in the
  code). Verify them once in your build via right-click → "Copy Full Data Path".

---

## 5. Data contract (canonical — Python dataclasses ↔ TS types)

```
Panel   { id, outline_mm:[(x,y)…], location, rotation_euler, pin_group?:[idx…] }
Seam    { panel_a, edge_a:(i,j), panel_b, edge_b:(i,j), flip }
Fabric  { mass, tension_stiffness, bending_stiffness }      # presets = calibrated instances
Sim     { frames, gravity_ramp_end, quality, collision_quality, sewing_force }
Avatar  { verts, faces }                                    # true-scale metres
Output  { vertices, faces, strain[/vert], clearance[/vert], penetration[/vert], diverged:bool }
```

`pin_group`, `penetration`, and `diverged` are additions beyond the current
`garment_core.py` — see §8.

---

## 6. Phased roadmap

Each phase has a deliverable and an acceptance test ("done when"). **Critical path for
*development*:** Phases 0–4 can be built against a synthetic/placeholder avatar in
parallel with the scan work. **Critical path for *real-world accuracy*:** Phases 5 (scan)
and 7 (calibration) — without them the fit is geometrically plausible but not yet trustworthy
against your actual body and fabric.

### Phase 0 — De-risk the solver (synthetic)
Build `tests/synthetic.py`: a cylinder "avatar" + two rectangular panels seamed into a tube,
plus a pinned top ring. Run `garment_core.py` against it.
**Done when:** the tube sews shut around the cylinder, hangs from the pinned ring without
falling, doesn't tunnel through or explode, and strain/clearance come back finite and sane.

### Phase 1 — Complete the solver core
`garment_core.py` exists; close its gaps (§8):
- **Pinning** — pin the waistband vertex group so the garment hangs from the waist instead
  of dropping off. (Highest priority — without this nothing fits.)
- **Constrained meshing** — replace grid+Delaunay with constrained triangulation honoring
  the outline edges at a target edge length (`triangle` lib).
- **Arrangement / pre-bend** — cylindrically pre-wrap tube panels and position them near
  the limb so they don't self-intersect before sewing.
- **Signed clearance** — detect cloth *inside* the body (penetration) vs. merely close.
- **Robustness** — detect NaN/explosion, cap velocities, surface errors, log.
- **Viewport output** — also emit a glTF with per-vertex colour baked from the metrics.

**Done when:** a real pant block (front leg, back leg, waistband) sews and drapes on a
placeholder avatar, hangs from the waist, shows no penetration, and the heatmaps are meaningful.

### Phase 2 — Sidecar service
`api.py`: warm bpy worker (Blender loaded once), WebSocket API (submit spec → stream frames →
return metrics), incremental re-sim on panel edits, job cancellation.
**Done when:** the front-end calls `run()` over WS and gets streamed frames + final metrics
in ~1–2 s for a pant-sized mesh.

### Phase 3 — Viewport
r3f scene: load avatar + settled garment, heatmap shader (strain colour ramp; toggle to
clearance), orbit camera, playback of the streamed drape, penetration highlight.
**Done when:** you can rotate the body, watch the garment settle, and read tight/loose by colour.

### Phase 4 — 2D pattern editor (you chose full in-app)
Canvas to draw/edit panel outlines (lines + Bézier), label boundary segments, define seam
pairs (click edge A → edge B, set `flip`), measurement-driven parametric blocks (optionally
import Freesewing/DXF as a starting point), undo/redo, live export to the contract, project
save/load.
**Done when:** you can draft a pant block from scratch, tag seams, hit Simulate, and see it
on your body — the full loop, in-app.

### Phase 5 — Scan → avatar
`avatar.py`: import scan (obj/ply/glb via trimesh); **scale calibration** (a reference object
of known size, or a known body measurement → uniform scale to true metres); cleanup (decimate,
fill holes, make manifold, smooth scanner noise, fix normals); optional skin-surface extraction
(offset inward past clothing/hair bulk); A-pose orientation + ground alignment.
**Done when:** your iPhone scan becomes a clean, true-scale, manifold collision avatar.

### Phase 6 — Export to fabric
`export_pattern.py`: flatten the pattern pieces (with fit changes applied) to planar shapes,
add seam allowances, lay out on pages, export SVG/PDF in mm with notches/alignment markers
(the "Seams to Sewing Pattern" approach, integrated).
**Done when:** you can print true-scale pieces with seam allowances and cut fabric.

### Phase 7 — Calibration & polish
`calibrate.py`: simulate a garment you already own, compare to reality, fit the fabric params,
save as a preset; build the fabric library; automate arrangement further; performance pass.
**Done when:** the sim's predicted fit matches a known real garment within tolerance, and
fabric presets are reusable.

---

## 7. Risk register (the genuinely hard problems)

| Risk | Mitigation | Fallback |
|---|---|---|
| Fitted pants are the hard case (tubes, tight contact, crotch) | Pinning + good arrangement + high collision quality | Iterate at looser ease first, tighten later |
| Self-collision blow-ups / tunnelling | Gravity ramp, modest stiffness, high `collision_quality`, velocity caps | Lower mesh res / disable self-collision early |
| Poor panel meshing | Constrained Delaunay at controlled edge length | — |
| Seam twist / wrong correspondence | Arc-length pairing + manual `flip` + alignment markers in UI | Per-seam direction fix |
| Sim ≠ reality | Stage 0 calibration; always sew a muslin toile first | Treat sim as relative guide |
| bpy bundling / version skew | Pin Blender + Python; run venv for personal use | Headless Blender subprocess instead of module |
| Build/read vertex-order coupling | No topology-changing modifiers; assert vertex count on read | Stable index map |

---

## 8. Corners cut in `garment_core.py` — and where each is fixed

This is the honest accounting.

| Cut corner | Impact | Fixed in |
|---|---|---|
| **No waistband pinning** | Pants slide off under gravity — non-functional for pants | **Phase 1 (highest priority)** |
| Grid + Delaunay meshing (unconstrained) | Outline edges can be crossed; coarse sim mesh | Phase 1 (constrained mesh) |
| Arc-length seam pairing | Curved seams can twist | Phase 1 + Phase 4 (UI flip/markers) |
| Unsigned clearance only | Can't tell if cloth is *inside* the body | Phase 1 (signed/penetration) |
| Dropped panel pre-bend / arrangement | Tube panels may self-intersect or fail to sew | Phase 1 (arrangement) |
| Fabric params are unitless proxies | Fit numbers aren't real-world accurate yet | Phase 7 (calibration) |
| `npz` output only | Viewport needs a colour-baked mesh | Phase 1/2 (glTF + vertex colours) |
| No divergence/error handling, no logging | Silent bad sims | Phase 1 (robustness) |
| No tests | Regressions go unnoticed | Phase 0 (synthetic harness) |
| ⚠ unverified RNA names (`use_sewing_springs`, `sewing_force_max`, `effector_weights`) | May raise `AttributeError` on your Blender version | Verify once at Phase 0 |

---

## 9. Suggested immediate next steps

1. **Phase 0 synthetic test + waist pinning** — the fastest way to a *working* (not just
   well-formed) pipeline, and it closes the single most important corner.
2. Phase 2 WebSocket service, then Phase 3 viewport — so you can *see* results.
3. Phase 4 editor and Phase 5 scan can then proceed against a working core.
