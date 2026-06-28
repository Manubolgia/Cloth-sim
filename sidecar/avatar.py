"""avatar.py — scan → clean, true-scale collision avatar (Phase 5).

Takes a raw body scan (obj / ply / glb from an iPhone or photogrammetry app)
and turns it into the clean, manifold, metre-scale mesh the cloth solver needs.

Steps (IMPLEMENTATION_PLAN.md §6, Phase 5):
  import → scale calibration → cleanup (decimate, fill holes, smooth, fix
  normals) → optional skin-surface offset → A-pose / ground alignment.

trimesh does the heavy lifting; open3d is used only if present (better hole
fill / smoothing). Everything degrades gracefully without it.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import numpy as np
import trimesh

log = logging.getLogger("avatar")

try:
    import open3d as o3d
    HAVE_OPEN3D = True
except Exception:
    HAVE_OPEN3D = False


@dataclass
class AvatarMesh:
    verts: np.ndarray  # (N,3) metres
    faces: np.ndarray  # (M,3)

    def to_dict(self):
        return {"verts": self.verts.tolist(), "faces": self.faces.tolist()}


# --------------------------------------------------------------------------- #
# Import
# --------------------------------------------------------------------------- #
def load_scan(path: str) -> trimesh.Trimesh:
    mesh = trimesh.load(path, force="mesh")
    if not isinstance(mesh, trimesh.Trimesh):
        raise ValueError(f"could not load a single mesh from {path}")
    log.info("loaded scan: %d verts, %d faces", len(mesh.vertices), len(mesh.faces))
    return mesh


# --------------------------------------------------------------------------- #
# Scale calibration — get the scan into true metres
# --------------------------------------------------------------------------- #
def calibrate_scale_by_height(mesh: trimesh.Trimesh, known_height_m: float) -> float:
    """Uniform scale so the mesh's vertical extent equals a known body height."""
    extent_z = mesh.bounds[1][2] - mesh.bounds[0][2]
    if extent_z < 1e-6:
        raise ValueError("degenerate height extent; is the scan upright (Z up)?")
    return known_height_m / extent_z


def calibrate_scale_by_reference(measured_m: float, true_m: float) -> float:
    """Scale from a reference object of known size captured in the same scan."""
    if measured_m < 1e-6:
        raise ValueError("measured reference length is ~0")
    return true_m / measured_m


def apply_scale(mesh: trimesh.Trimesh, scale: float) -> trimesh.Trimesh:
    out = mesh.copy()
    out.apply_scale(scale)
    return out


# --------------------------------------------------------------------------- #
# Cleanup
# --------------------------------------------------------------------------- #
def cleanup(
    mesh: trimesh.Trimesh,
    target_faces: int = 40000,
    smooth_iterations: int = 5,
) -> trimesh.Trimesh:
    """Decimate, fill holes, make manifold-ish, smooth, fix normals."""
    m = mesh.copy()
    m.remove_unreferenced_vertices()
    m.merge_vertices()
    m.remove_degenerate_faces()
    m.remove_duplicate_faces()

    if len(m.faces) > target_faces:
        try:
            m = m.simplify_quadric_decimation(face_count=target_faces)
            log.info("decimated to %d faces", len(m.faces))
        except Exception as exc:  # pragma: no cover - backend dependent
            log.warning("decimation unavailable (%s); keeping full res", exc)

    m.fill_holes()

    if smooth_iterations > 0:
        try:
            trimesh.smoothing.filter_taubin(m, iterations=smooth_iterations)
        except Exception as exc:  # pragma: no cover
            log.warning("smoothing failed: %s", exc)

    m.fix_normals()
    return m


# --------------------------------------------------------------------------- #
# Skin surface — offset inward past clothing / hair bulk (optional)
# --------------------------------------------------------------------------- #
def offset_inward(mesh: trimesh.Trimesh, offset_m: float = 0.0) -> trimesh.Trimesh:
    """Move every vertex inward along its normal to approximate the skin."""
    if offset_m <= 0:
        return mesh
    m = mesh.copy()
    m.fix_normals()
    m.vertices = m.vertices - m.vertex_normals * offset_m
    return m


# --------------------------------------------------------------------------- #
# Orientation — A-pose upright, feet on the ground (Z = 0)
# --------------------------------------------------------------------------- #
def align_to_ground(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Translate so the lowest point sits at Z=0 and the mesh is centred in XY."""
    m = mesh.copy()
    lo = m.bounds[0]
    cx = 0.5 * (m.bounds[0][0] + m.bounds[1][0])
    cy = 0.5 * (m.bounds[0][1] + m.bounds[1][1])
    m.apply_translation([-cx, -cy, -lo[2]])
    return m


# --------------------------------------------------------------------------- #
# One-shot pipeline
# --------------------------------------------------------------------------- #
def build_avatar(
    path: str,
    known_height_m: Optional[float] = None,
    reference: Optional[tuple[float, float]] = None,
    skin_offset_m: float = 0.0,
    target_faces: int = 40000,
) -> AvatarMesh:
    """Full Phase-5 pipeline. Provide either ``known_height_m`` or ``reference``
    (measured_m, true_m) for scale calibration."""
    mesh = load_scan(path)

    if reference is not None:
        scale = calibrate_scale_by_reference(*reference)
    elif known_height_m is not None:
        scale = calibrate_scale_by_height(mesh, known_height_m)
    else:
        raise ValueError("provide known_height_m or reference for scale calibration")
    mesh = apply_scale(mesh, scale)

    mesh = cleanup(mesh, target_faces=target_faces)
    mesh = offset_inward(mesh, skin_offset_m)
    mesh = align_to_ground(mesh)

    if not mesh.is_winding_consistent:
        log.warning("winding still inconsistent after cleanup; collision may leak")

    return AvatarMesh(verts=np.asarray(mesh.vertices, float),
                      faces=np.asarray(mesh.faces, np.int64))


if __name__ == "__main__":  # pragma: no cover - CLI helper
    import argparse, json

    ap = argparse.ArgumentParser(description="Build a true-scale avatar from a scan")
    ap.add_argument("scan")
    ap.add_argument("--height", type=float, help="known body height in metres")
    ap.add_argument("--ref", nargs=2, type=float, metavar=("MEASURED", "TRUE"))
    ap.add_argument("--skin-offset", type=float, default=0.0)
    ap.add_argument("--out", default="avatar.json")
    args = ap.parse_args()

    av = build_avatar(
        args.scan,
        known_height_m=args.height,
        reference=tuple(args.ref) if args.ref else None,
        skin_offset_m=args.skin_offset,
    )
    with open(args.out, "w") as fh:
        json.dump(av.to_dict(), fh)
    print(f"wrote {args.out}: {len(av.verts)} verts, {len(av.faces)} faces")
