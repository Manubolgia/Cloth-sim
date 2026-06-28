# FitLab — Custom-Fit Pants Designer

A **local** desktop app that drafts pant patterns, drapes them on *your own*
true-scale body via Blender's cloth solver, and shows where they pull tight /
sag / twist — so you iterate the pattern before cutting fabric.

> Honest framing: fitted pants are the *hard* case for any cloth solver (tube
> topology, tight contact, crotch collision). The sim is a **guide, not gospel** —
> your first physical muslin toile stays in the loop. See
> [`IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md).

---

## What this is

```
React + react-three-fiber  ──contract──  Python sidecar (warm Blender bpy)
  2D pattern editor                         io → build → solve (cloth +
  3D viewport + heatmaps      WebSocket      collision + sewing) → analyze
  Tauri (Rust) desktop shell  ◀────────▶     (strain + signed clearance)
```

You iterate *patterns*, not cloth, so the loop is submit → view. It feels live
because the bpy worker stays warm (no Blender restart), edits auto-re-sim, and
each simulated frame streams to the viewport so the drape visibly settles.

## Repository layout

```
sidecar/                  Python: solver + service
  contract.py             data contract (dataclasses ↔ contract.ts)
  geometry.py             meshing · arrangement · seam pairing · fit analysis (pure, tested)
  garment_core.py         the cloth solver (bpy) — assembly is pure & tested
  api.py                  warm bpy worker + WebSocket service
  avatar.py               scan → clean, true-scale collision avatar
  calibrate.py            Stage-0 fabric calibration harness
  export_pattern.py       settled/flat panels → printable SVG w/ seam allowance
  fabrics.json            fabric presets
  tests/                  synthetic.py (Phase-0 harness) + test_geometry.py
  requirements.txt
app/                      Tauri + web front-end
  src/contract.ts         TS mirror of the data contract
  src/ws/                 websocket client
  src/editor2d/           pattern canvas, seam tagging, parametric block
  src/viewport/           r3f garment + heatmap shading
  src/state/              project store, undo/redo, save/load
  src-tauri/              Rust shell: window, fs, sidecar supervision
projects/                 saved designs (example included)
```

## Status against the plan

| Phase | Deliverable | State |
|---|---|---|
| 0 | Synthetic de-risk harness | ✅ `tests/synthetic.py` (pure checks run anywhere; full bake needs bpy) |
| 1 | Complete solver core | ✅ pinning · constrained meshing · arrangement/pre-bend · signed clearance · robustness · glTF colour output |
| 2 | Sidecar WebSocket service | ✅ `api.py` warm worker, streamed frames, cancellation |
| 3 | Viewport | ✅ avatar + garment, strain/clearance/penetration heatmaps, drape playback |
| 4 | 2D pattern editor | ✅ draggable outlines, seam tagging, parametric block, undo/redo, save/load |
| 5 | Scan → avatar | ✅ `avatar.py` import · scale calibration · cleanup · skin offset · ground align |
| 6 | Export to fabric | ✅ `export_pattern.py` seam allowance + tiled SVG with notches |
| 7 | Calibration & polish | ✅ `calibrate.py` harness + preset library (you supply the reference garment) |

Everything that does **not** need Blender is unit-tested and runs today:

```bash
cd sidecar
python tests/test_geometry.py     # 9 geometry/analysis tests
python tests/synthetic.py         # Phase-0 harness (pure path)
```

The cloth bake itself needs the Blender Python module (`bpy`) — see **User tasks**.

---

## Quickstart (development)

```bash
# 1. Python sidecar
cd sidecar
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt        # installs bpy (~1 GB) + numpy/scipy/trimesh/triangle/rtree/websockets
python api.py                          # serves ws://127.0.0.1:8765

# 2. Front-end (new terminal)
cd app
npm install
npm run dev                            # browser UI at http://localhost:1420

# 3. (optional) full desktop app — launches & supervises the sidecar for you
cd app
npm run tauri dev
```

In the browser/desktop UI: set your measurements → **Redraft block** → the panels
appear in the 2D editor and the drape streams into the 3D viewport. Edit panels,
tag seams, toggle the strain / clearance / penetration heatmap, and iterate.

---

## ⚠ User tasks — detailed instructions

These are the steps only you can do (they need your machine, your body, your
fabric, or a one-time version check). Everything else is implemented.

### 1. Install Blender as a Python module (`bpy`) — required for the actual sim

The geometry, meshing, analysis, editor, and viewport all run without it, but
the **cloth bake** needs Blender's solver.

1. **Match Python to the bpy wheel.** Blender 4.2 LTS ships a `bpy` wheel built
   for **CPython 3.11**. Create the venv with Python 3.11 specifically:
   ```bash
   python3.11 -m venv sidecar/.venv
   source sidecar/.venv/bin/activate
   ```
   A Python/Blender version mismatch is the #1 install failure (PLAN §4).
2. Install: `pip install -r sidecar/requirements.txt`. If pip can't find a `bpy`
   wheel for your interpreter, your Python version is wrong — recreate the venv
   with 3.11.
3. Verify: `python -c "import bpy; print(bpy.app.version_string)"`.
4. **Fallback** if the wheel won't cooperate: install desktop Blender and run the
   sidecar with its bundled Python (`/path/to/blender --background --python
   sidecar/api.py`). The plan flags this headless-subprocess route as the
   supported fallback to the module.

### 2. Verify the drift-prone cloth RNA names — one time, ~5 minutes

A few Blender cloth attributes change names across versions. They're set
defensively in `garment_core.py` (try/except + log warnings), but confirm them
for *your* build so sewing/pinning behave:

1. Open desktop Blender (same version as your `bpy`), add a plane, give it a
   **Cloth** modifier.
2. For each of these, right-click the field → **Copy Full Data Path** and check
   it matches what `garment_core.py` uses (search the file for `VERIFY`):
   - `cloth.settings.use_sewing_springs`
   - `cloth.settings.sewing_force_max`
   - the edge **sewing** flag (`MeshEdge.use_sewing`)
   - `effector_weights` (gravity) if you customise force fields
3. If a name differs, update the corresponding line in `garment_core.py`
   (`_configure_cloth` / `_add_seams`). Run `python tests/synthetic.py` — with
   bpy installed it now runs the full bake and asserts the tube hangs from the
   pin, doesn't tunnel, and returns sane strain/clearance.

### 3. Scan and calibrate your avatar — required for *trustworthy* fit

1. Capture a body scan with an iPhone (e.g. Polycam / Scaniverse) or
   photogrammetry → export **.obj / .ply / .glb**. Stand in an A-pose. Either
   include a reference object of known size in frame **or** measure your height.
2. Build the true-scale collision avatar:
   ```bash
   cd sidecar
   # by height:
   python avatar.py myscan.obj --height 1.80 --out ../projects/me.avatar.json
   # or by a reference object captured in the scan (measured vs. true metres):
   python avatar.py myscan.obj --ref 0.182 0.300 --skin-offset 0.006
   ```
   `--skin-offset` (metres) pulls the surface inward past clothing/hair bulk.
3. In the app, **Avatar → Import scan avatar…** and pick `me.avatar.json`. The
   placeholder capsule is replaced by your body, and the sim collides against it.

### 4. Calibrate a fabric against a garment you already own — Phase 7 truth check

Until you do this, fabric numbers are reasonable *proxies*, not measured truth.

1. Pick pants you own and like the fit of. Measure key girths *as worn* (thigh,
   knee, hem…) and the heights they sit at on your avatar.
2. Recreate that garment's pattern in the editor (or load a close block).
3. Fit the fabric params to reality:
   ```python
   from calibrate import Reference, fit_fabric, save_preset
   from contract import Spec
   ref = Reference(
       girths_mm={"thigh": 580, "knee": 420},
       heights_m={"thigh": 0.62, "knee": 0.48},
   )
   best, score = fit_fabric(spec, ref)     # runs real bakes; needs bpy
   save_preset("my_chino_twill", best)     # writes to fabrics.json
   ```
4. The new preset appears in the **Fabric** dropdown. **Always sew a muslin
   toile** before cutting your final fabric — the sim is a relative guide.

### 5. Export and sew

1. With a fit you're happy with, export a true-scale pattern:
   ```bash
   python sidecar/export_pattern.py projects/your-design.fitlab.json pattern.svg
   ```
   You get cut lines, dashed sew lines (seam allowance applied), seam-match
   notches, and A4 tiling guides, all in millimetres.
2. Print at **100% / no scaling**, check the test square is true size, tape the
   tiles, cut, and sew.

### 6. (Optional) Bundle a desktop icon

`npm run tauri dev` works without it, but a packaged build wants an icon:
```bash
cd app && npm run tauri icon path/to/1024x1024.png
```

---

## Notes & limitations

- One bake runs at a time; submitting a new one cancels the in-flight bake (you
  iterate patterns, not frames).
- The parametric pant block in `editor2d/pantBlock.ts` is a simple drafting
  start — refine outlines in the editor. Curved seams may twist; use the seam
  `flip` toggle and alignment notches.
- A diverged sim (NaN / velocity-cap trip) is flagged in the UI and `Output.diverged`
  rather than silently returning garbage.
- This is a personal tool: it runs a local venv directly. Bundling `bpy` inside a
  shipped Tauri sidecar is deferred (PLAN §4).
