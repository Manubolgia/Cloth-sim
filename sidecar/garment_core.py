"""garment_core.py — the cloth solver core (Phase 1).

Pipeline:  io → build → solve (cloth + collision + sewing, frame-step bake)
           → analyze (strain + signed clearance).

This file deliberately splits into two halves:

  * ``assemble_garment`` and the geometry plumbing are **pure** (numpy only) so
    they import and unit-test without Blender.
  * ``GarmentSolver`` holds the **bpy** code path. ``import bpy`` is attempted
    lazily; on a machine without the Blender module the rest of the module
    still imports, and ``run_simulation`` raises a clear, actionable error.

Closes the Phase-1 corners from IMPLEMENTATION_PLAN.md §8:
  waistband pinning · constrained meshing · arrangement / pre-bend ·
  signed clearance / penetration · NaN/explosion robustness · glTF colour output.

⚠ RNA attribute names marked ``VERIFY`` drift between Blender versions. They are
   set defensively (try/except) and logged; confirm them once for your build via
   right-click → "Copy Full Data Path" (see README "User tasks").
"""
from __future__ import annotations

import dataclasses
import logging
import math
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np

from contract import Avatar, Fabric, Output, Panel, Seam, Sim, Spec
import geometry as geo

log = logging.getLogger("garment_core")

try:  # Blender as a Python module; ~1GB wheel, a documented user task.
    import bpy  # type: ignore
    HAVE_BPY = True
except Exception:  # pragma: no cover - normal on dev machines without bpy
    bpy = None  # type: ignore
    HAVE_BPY = False

MM_PER_M = geo.MM_PER_M
FrameCallback = Callable[[int, int, np.ndarray], None]


# --------------------------------------------------------------------------- #
# Pure assembly: panels + seams -> one weldable garment mesh
# --------------------------------------------------------------------------- #
@dataclass
class AssembledGarment:
    """Everything the solver needs, with no Blender objects yet."""

    rest_verts: np.ndarray            # (V,2) flat mm — rest shape for strain
    init_verts: np.ndarray            # (V,3) m — arranged initial 3D placement
    faces: np.ndarray                 # (F,3)
    pin_indices: np.ndarray           # (P,) vertex indices to pin (waistband)
    seam_pairs: np.ndarray            # (S,2) vertex-index pairs to stitch
    panel_slices: dict                # panel id -> (start, end) vertex range


def assemble_garment(spec: Spec) -> AssembledGarment:
    """Mesh every panel, arrange it in 3D, then resolve pins and seam springs.

    Vertex indices are global (offset per panel) and never change afterwards —
    the build/read coupling guard from §7 ("assert vertex count on read").
    """
    target = spec.sim.target_edge_mm
    rest_chunks: list[np.ndarray] = []
    init_chunks: list[np.ndarray] = []
    face_chunks: list[np.ndarray] = []
    pin_idx: list[int] = []
    panel_meshes: dict[str, geo.PanelMesh] = {}
    panel_offset: dict[str, int] = {}
    panel_slices: dict[str, tuple[int, int]] = {}

    offset = 0
    for panel in spec.panels:
        mesh = geo.mesh_panel(panel.outline_mm, target)
        pts3d = geo.place_panel_3d(
            mesh, panel.location, panel.rotation_euler, panel.pre_bend
        )
        nv = len(mesh.verts2d)

        rest_chunks.append(
            np.column_stack([mesh.verts2d, np.zeros(nv)])[:, :2]  # keep 2D
        )
        init_chunks.append(pts3d)
        face_chunks.append(mesh.faces + offset)

        if panel.pin_group:
            pg = panel.pin_group
            if len(pg) >= 2:
                # pin the whole dense boundary edge from the first to last corner
                seg = geo.boundary_segment_indices(mesh.boundary_loop, mesh.corner_pos, pg[0], pg[-1])
                pin_idx.extend(offset + int(v) for v in seg)
            else:
                pin_idx.append(offset + int(pg[0]))  # single corner

        panel_meshes[panel.id] = mesh
        panel_offset[panel.id] = offset
        panel_slices[panel.id] = (offset, offset + nv)
        offset += nv

    rest_verts = np.vstack(rest_chunks)
    init_verts = np.vstack(init_chunks)
    faces = np.vstack(face_chunks) if face_chunks else np.zeros((0, 3), int)

    # Seam springs by arc-length pairing
    seam_pairs: list[tuple[int, int]] = []
    for seam in spec.seams:
        ma, mb = panel_meshes[seam.panel_a], panel_meshes[seam.panel_b]
        oa, ob = panel_offset[seam.panel_a], panel_offset[seam.panel_b]
        seg_a = geo.boundary_segment_indices(ma.boundary_loop, ma.corner_pos, *seam.edge_a)
        seg_b = geo.boundary_segment_indices(mb.boundary_loop, mb.corner_pos, *seam.edge_b)
        pairs = geo.pair_seam_vertices(
            geo.place_panel_3d(ma), seg_a,
            geo.place_panel_3d(mb), seg_b,
            seam.flip,
        )
        for a, b in pairs:
            seam_pairs.append((oa + a, ob + b))

    return AssembledGarment(
        rest_verts=rest_verts,
        init_verts=init_verts,
        faces=faces,
        pin_indices=np.asarray(sorted(set(pin_idx)), dtype=np.int64),
        seam_pairs=np.asarray(seam_pairs, dtype=np.int64) if seam_pairs else np.zeros((0, 2), int),
        panel_slices=panel_slices,
    )


# --------------------------------------------------------------------------- #
# bpy solver
# --------------------------------------------------------------------------- #
class GarmentSolver:
    """Warm Blender cloth solver. Reuse one instance to keep bpy loaded."""

    def __init__(self) -> None:
        if not HAVE_BPY:
            raise RuntimeError(
                "The Blender Python module (bpy) is not installed. Install the "
                "wheel that matches your Python (see sidecar/requirements.txt and "
                "the README 'User tasks'), then retry."
            )
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    # -- scene helpers ----------------------------------------------------- #
    def _reset_scene(self) -> None:
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def _make_mesh_object(self, name, verts, faces):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([tuple(map(float, v)) for v in verts],
                         [], [tuple(map(int, f)) for f in faces])
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.collection.objects.link(obj)
        return obj

    def _add_avatar(self, avatar: Avatar):
        obj = self._make_mesh_object(
            "avatar", np.asarray(avatar.verts, float), np.asarray(avatar.faces, int)
        )
        mod = obj.modifiers.new("Collision", type="COLLISION")
        coll = obj.collision
        coll.thickness_outer = 0.005
        coll.thickness_inner = 0.005
        coll.damping = 0.5
        return obj

    def _add_pin_group(self, obj, pin_indices):
        vg = obj.vertex_groups.new(name="pinned")
        if len(pin_indices):
            vg.add([int(i) for i in pin_indices], 1.0, "REPLACE")
        return vg

    def _add_seams(self, obj, seam_pairs):
        """Sewing springs are stored as loose edges flagged ``use_sewing``."""
        if not len(seam_pairs):
            return
        mesh = obj.data
        mesh.edges.add(len(seam_pairs))
        base = len(mesh.edges) - len(seam_pairs)
        for k, (a, b) in enumerate(seam_pairs):
            e = mesh.edges[base + k]
            e.vertices = (int(a), int(b))
            try:
                e.use_sewing = True  # VERIFY: edge sewing flag name
            except Exception as exc:  # pragma: no cover
                log.warning("edge.use_sewing unavailable: %s", exc)
        mesh.update()

    def _configure_cloth(self, obj, fabric: Fabric, sim: Sim, pin_group_name: str):
        mod = obj.modifiers.new("Cloth", type="CLOTH")
        cs = mod.settings
        cs.mass = fabric.mass
        cs.tension_stiffness = fabric.tension_stiffness
        cs.compression_stiffness = fabric.tension_stiffness
        cs.shear_stiffness = fabric.shear_stiffness
        cs.bending_stiffness = fabric.bending_stiffness
        cs.air_damping = fabric.air_damping
        cs.quality = sim.quality

        # Pinning — the single most important fix (§8). Without it pants fall off.
        cs.vertex_group_mass = pin_group_name
        cs.pin_stiffness = 1.0

        # Sewing
        try:
            cs.use_sewing_springs = True            # VERIFY (flagged §8)
            cs.sewing_force_max = sim.sewing_force   # VERIFY (flagged §8)
        except Exception as exc:  # pragma: no cover
            log.warning("sewing RNA names differ on this Blender: %s", exc)

        # Collision
        col = mod.collision_settings
        col.use_collision = True
        col.collision_quality = sim.collision_quality
        col.distance_min = 0.005
        col.use_self_collision = sim.self_collision
        col.self_distance_min = 0.005

        return mod

    def _ramp_gravity(self, frame, sim: Sim):
        scene = bpy.context.scene
        g = min(1.0, frame / max(1, sim.gravity_ramp_end))
        scene.gravity = (0.0, 0.0, -9.81 * g)

    # -- main bake --------------------------------------------------------- #
    def run(self, spec: Spec, on_frame: Optional[FrameCallback] = None) -> Output:
        self._cancel = False
        garment = assemble_garment(spec)
        n_expected = len(garment.init_verts)

        self._reset_scene()
        scene = bpy.context.scene
        scene.frame_start = 1
        scene.frame_end = spec.sim.frames

        if spec.avatar is not None:
            self._add_avatar(spec.avatar)

        obj = self._make_mesh_object("garment", garment.init_verts, garment.faces)
        vg = self._add_pin_group(obj, garment.pin_indices)
        self._add_seams(obj, garment.seam_pairs)
        self._configure_cloth(obj, spec.fabric, spec.sim, vg.name)

        prev = garment.init_verts.copy()
        diverged = False
        message = ""

        for frame in range(1, spec.sim.frames + 1):
            if self._cancel:
                message = "cancelled"
                break
            self._ramp_gravity(frame, spec.sim)
            scene.frame_set(frame)

            cur = self._read_deformed(obj, n_expected)

            # Robustness: velocity cap + NaN / explosion guard (§8)
            step = cur - prev
            speed = np.linalg.norm(step, axis=1)
            cap = spec.sim.velocity_cap
            if np.any(speed > cap):
                scale = np.minimum(1.0, cap / np.maximum(speed, 1e-9))
                cur = prev + step * scale[:, None]
            if not geo.finite_and_sane(cur):
                diverged = True
                message = f"diverged at frame {frame} (NaN/explosion guard)"
                log.error(message)
                cur = prev
                if on_frame:
                    on_frame(frame, spec.sim.frames, cur)
                break

            prev = cur
            if on_frame:
                on_frame(frame, spec.sim.frames, cur)

        settled = prev
        strain = geo.compute_strain(settled, _rest_to_3d(garment.rest_verts), garment.faces)
        if spec.avatar is not None:
            clearance, penetration = geo.compute_clearance(
                settled, np.asarray(spec.avatar.verts, float),
                np.asarray(spec.avatar.faces, int),
            )
        else:
            clearance = np.zeros(len(settled))
            penetration = np.zeros(len(settled))

        return Output(
            vertices=settled, faces=garment.faces, strain=strain,
            clearance=clearance, penetration=penetration,
            diverged=diverged, message=message,
        )

    def _read_deformed(self, obj, n_expected) -> np.ndarray:
        """Evaluate the cloth-deformed mesh for the current frame."""
        deps = bpy.context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(deps)
        mesh = eval_obj.to_mesh()
        n = len(mesh.vertices)
        if n != n_expected:  # §7 build/read coupling guard
            eval_obj.to_mesh_clear()
            raise RuntimeError(
                f"vertex count drift: read {n}, expected {n_expected}. "
                "A topology-changing modifier crept in."
            )
        out = np.empty((n, 3))
        mesh.vertices.foreach_get("co", out.ravel())
        eval_obj.to_mesh_clear()
        return out


def _rest_to_3d(rest2d: np.ndarray) -> np.ndarray:
    """Flat rest verts (mm, 2D) -> 3D metres for strain comparison."""
    r = np.asarray(rest2d, float) / MM_PER_M
    return np.column_stack([r[:, 0], np.zeros(len(r)), r[:, 1]])


# --------------------------------------------------------------------------- #
# glTF colour-baked output for the viewport (§8: npz-only -> coloured mesh)
# --------------------------------------------------------------------------- #
def strain_to_rgba(strain: np.ndarray, lo=-0.15, hi=0.15) -> np.ndarray:
    """Blue (slack) → grey (neutral) → red (tight) colour ramp, (N,4)."""
    t = np.clip((np.asarray(strain) - lo) / (hi - lo), 0, 1)
    r = t
    b = 1.0 - t
    g = 1.0 - np.abs(2 * t - 1) * 0.6
    return np.column_stack([r, g, b, np.ones_like(t)])


def export_gltf(output: Output, path: str) -> str:
    """Write a glTF with per-vertex strain colour baked in (uses trimesh)."""
    import trimesh

    mesh = trimesh.Trimesh(
        vertices=np.asarray(output.vertices, float),
        faces=np.asarray(output.faces, int),
        process=False,
    )
    colors = (strain_to_rgba(output.strain) * 255).astype(np.uint8)
    mesh.visual.vertex_colors = colors
    mesh.export(path)
    return path


# --------------------------------------------------------------------------- #
# Convenience entry point
# --------------------------------------------------------------------------- #
_solver: Optional[GarmentSolver] = None


def run_simulation(spec: Spec, on_frame: Optional[FrameCallback] = None) -> Output:
    """Run one bake on a process-wide warm solver (keeps bpy loaded)."""
    global _solver
    if _solver is None:
        _solver = GarmentSolver()
    return _solver.run(spec, on_frame)
