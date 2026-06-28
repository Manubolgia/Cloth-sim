"""tests/synthetic.py — Phase 0 de-risk harness.

A cylinder "avatar" + two rectangular panels seamed into a tube, pinned at the
top ring. The acceptance test (PLAN Phase 0):

  the tube sews shut around the cylinder, hangs from the pinned ring without
  falling, doesn't tunnel through or explode, and strain/clearance come back
  finite and sane.

Two modes:
  * Without bpy (any dev machine): builds the spec, exercises the *pure*
    pipeline — meshing, arrangement, seam pairing, strain/clearance maths — and
    asserts everything is finite and well-formed. This is what runs in CI here.
  * With bpy installed: additionally runs the real bake and asserts the tube
    hangs (top stays near the pin height, bottom drops, no penetration).

Run:  python sidecar/tests/synthetic.py
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from contract import Avatar, Fabric, Panel, Seam, Sim, Spec  # noqa: E402
import garment_core as gc  # noqa: E402
import geometry as geo  # noqa: E402


# --------------------------------------------------------------------------- #
# Synthetic scene
# --------------------------------------------------------------------------- #
def make_cylinder(radius=0.12, height=0.8, rings=16, segs=24):
    """A simple closed-ish cylinder avatar (metres)."""
    verts, faces = [], []
    for i in range(rings + 1):
        z = height * i / rings
        for j in range(segs):
            a = 2 * math.pi * j / segs
            verts.append([radius * math.cos(a), radius * math.sin(a), z])
    for i in range(rings):
        for j in range(segs):
            a = i * segs + j
            b = i * segs + (j + 1) % segs
            c = (i + 1) * segs + j
            d = (i + 1) * segs + (j + 1) % segs
            faces.append([a, b, d])
            faces.append([a, d, c])
    return np.asarray(verts, float), np.asarray(faces, int)


def make_spec() -> Spec:
    """Two panels that wrap a cylinder into a tube, pinned along the top edge."""
    # Each panel: half the circumference wide, full height tall (mm).
    circ_mm = 2 * math.pi * 120 / 2  # half circumference at r=0.12 m
    h_mm = 800.0
    front = [(0, 0), (circ_mm, 0), (circ_mm, h_mm), (0, h_mm)]
    back = [(0, 0), (circ_mm, 0), (circ_mm, h_mm), (0, h_mm)]

    # Pin the top edge (outline indices 2->3 span the top in this winding).
    pin = [2, 3]

    panels = [
        Panel(id="front", outline_mm=front, location=(0, 0.13, 0),
              rotation_euler=(0, 0, 0), pin_group=pin, pre_bend=0.12),
        Panel(id="back", outline_mm=back, location=(0, -0.13, 0),
              rotation_euler=(0, 0, math.pi), pin_group=pin, pre_bend=0.12),
    ]
    # Stitch the two vertical side edges: front left↔back right, front right↔back left.
    seams = [
        Seam("front", (3, 0), "back", (1, 2), flip=False),
        Seam("front", (1, 2), "back", (3, 0), flip=False),
    ]
    av_v, av_f = make_cylinder()
    return Spec(
        panels=panels,
        seams=seams,
        fabric=Fabric(),
        sim=Sim(frames=40, target_edge_mm=30.0),
        avatar=Avatar(verts=av_v, faces=av_f),
    )


# --------------------------------------------------------------------------- #
# Pure-pipeline checks (no bpy)
# --------------------------------------------------------------------------- #
def test_pure_pipeline() -> None:
    spec = make_spec()
    g = gc.assemble_garment(spec)

    assert len(g.init_verts) == len(g.rest_verts), "vertex count mismatch"
    assert g.faces.max() < len(g.init_verts), "face index out of range"
    assert len(g.pin_indices) > 0, "no pins resolved — tube would fall"
    assert len(g.seam_pairs) > 0, "no seam springs — tube would not close"
    assert geo.finite_and_sane(g.init_verts), "arrangement produced bad coords"

    # Strain on the (undeformed) rest shape should be ~0.
    rest3d = gc._rest_to_3d(g.rest_verts)
    strain = geo.compute_strain(rest3d, rest3d, g.faces)
    assert np.all(np.isfinite(strain)), "strain not finite"
    assert np.allclose(strain, 0, atol=1e-6), "rest-shape strain should be ~0"

    # Clearance against the cylinder must be finite and signed.
    clearance, penetration = geo.compute_clearance(
        g.init_verts, np.asarray(spec.avatar.verts), np.asarray(spec.avatar.faces)
    )
    assert np.all(np.isfinite(clearance)), "clearance not finite"
    assert np.all(penetration >= 0), "penetration must be non-negative"
    print(f"[pure] verts={len(g.init_verts)} pins={len(g.pin_indices)} "
          f"seams={len(g.seam_pairs)} "
          f"clearance[min,max]=[{clearance.min():.3f},{clearance.max():.3f}] OK")


# --------------------------------------------------------------------------- #
# Full bake (only if bpy is present)
# --------------------------------------------------------------------------- #
def test_full_bake() -> None:
    if not gc.HAVE_BPY:
        print("[bake] bpy not installed — skipping the real cloth bake. "
              "Install bpy (see requirements.txt) to run the full Phase-0 check.")
        return

    spec = make_spec()
    out = gc.run_simulation(spec)
    assert not out.diverged, f"sim diverged: {out.message}"
    assert geo.finite_and_sane(out.vertices), "settled verts not finite/sane"

    top_z = out.vertices[:, 2].max()
    bot_z = out.vertices[:, 2].min()
    assert top_z > 0.6, f"tube fell off the pin (top z={top_z:.2f})"
    assert bot_z < top_z, "tube did not hang"
    assert out.penetration.max() < 0.03, \
        f"tube tunnelled into the cylinder (pen={out.penetration.max():.3f})"
    print(f"[bake] top_z={top_z:.2f} bot_z={bot_z:.2f} "
          f"max_pen={out.penetration.max():.3f} max_strain={out.strain.max():.2f} OK")


if __name__ == "__main__":
    test_pure_pipeline()
    test_full_bake()
    print("synthetic harness: all checks passed")
