"""Unit tests for the pure geometry core (no bpy required).

Run:  python -m pytest sidecar/tests/test_geometry.py
  or: python sidecar/tests/test_geometry.py
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import geometry as geo  # noqa: E402
import export_pattern as ep  # noqa: E402
import calibrate as cal  # noqa: E402


SQUARE = [(0, 0), (100, 0), (100, 200), (0, 200)]


def test_meshing_honours_outline():
    mesh = geo.mesh_panel(SQUARE, target_edge_mm=20.0)
    assert len(mesh.verts2d) >= 4
    assert mesh.faces.shape[1] == 3
    assert mesh.faces.max() < len(mesh.verts2d)
    # the dense boundary loop includes inserted edge points, so it is at least
    # as long as the 4 corners; corner_pos still tracks all 4 corners.
    assert len(mesh.boundary_loop) >= 4
    assert len(mesh.corner_pos) == 4
    # corners map to valid positions within the loop
    assert mesh.boundary_loop[mesh.corner_pos[0]] == 0
    # a long edge (200mm) should be subdivided -> dense loop strictly longer
    assert len(mesh.boundary_loop) > 4
    # all faces have positive area (no degenerate triangles)
    v = mesh.verts2d
    for f in mesh.faces:
        a, b, c = v[f]
        area = abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))
        assert area > 1e-6


def test_ccw_normalisation():
    cw = SQUARE[::-1]
    out = geo.ensure_ccw(np.asarray(cw, float))
    assert geo._polygon_area(out) > 0


def test_pre_bend_wraps():
    mesh = geo.mesh_panel(SQUARE, 25.0)
    flat = geo.place_panel_3d(mesh, pre_bend=None)
    bent = geo.place_panel_3d(mesh, pre_bend=0.05)
    # flat panel is planar in Y; bent one curves (Y varies)
    assert np.ptp(flat[:, 1]) < 1e-6
    assert np.ptp(bent[:, 1]) > 1e-3
    assert geo.finite_and_sane(bent)


def test_seam_pairing_and_flip():
    a = np.array([[0, 0, 0], [0, 0, 1], [0, 0, 2]], float)
    b = np.array([[1, 0, 0], [1, 0, 1], [1, 0, 2]], float)
    seg = np.array([0, 1, 2])
    pairs = geo.pair_seam_vertices(a, seg, b, seg, flip=False)
    assert pairs[0] == (0, 0) and pairs[-1] == (2, 2)
    pairs_f = geo.pair_seam_vertices(a, seg, b, seg, flip=True)
    assert pairs_f[0] == (0, 2) and pairs_f[-1] == (2, 0)


def test_strain_signs():
    rest = np.array([[0, 0, 0], [1, 0, 0], [0, 0, 1]], float)
    faces = np.array([[0, 1, 2]])
    stretched = rest * 1.2
    s = geo.compute_strain(stretched, rest, faces)
    assert np.all(s > 0.1), "uniform stretch should give positive strain"
    squashed = rest * 0.8
    s2 = geo.compute_strain(squashed, rest, faces)
    assert np.all(s2 < -0.1), "compression should give negative strain"


def test_clearance_sign_inside_outside():
    # unit cube body centred at origin
    import trimesh
    body = trimesh.creation.box(extents=(1, 1, 1))
    pts_outside = np.array([[2.0, 0, 0]])
    pts_inside = np.array([[0.0, 0, 0]])
    co, _ = geo.compute_clearance(pts_outside, body.vertices, body.faces)
    ci, pen = geo.compute_clearance(pts_inside, body.vertices, body.faces)
    assert co[0] > 0, "point outside body should have positive clearance"
    assert ci[0] < 0, "point inside body should have negative clearance"
    assert pen[0] > 0, "inside point should report penetration depth"


def test_seam_allowance_grows_panel():
    poly = np.asarray(SQUARE, float)
    grown = ep.offset_polygon(poly, 10.0)
    area0 = abs(ep._signed_area(poly))
    area1 = abs(ep._signed_area(grown))
    assert area1 > area0, "seam allowance must enlarge the panel"


def test_svg_export(tmp_path_factory=None):
    import tempfile
    panels = [ep.ExportPanel(id="front", outline_mm=np.asarray(SQUARE, float))]
    out = os.path.join(tempfile.mkdtemp(), "p.svg")
    ep.export_svg(panels, out, seam_allowance_mm=12.0)
    txt = open(out).read()
    assert "<svg" in txt and "front" in txt and "class=\"cut\"" in txt


def test_girth_measurement():
    # a ring of radius 0.1 m at z=0.5 -> circumference ~ 628 mm
    ang = np.linspace(0, 2 * np.pi, 64, endpoint=False)
    ring = np.column_stack([0.1 * np.cos(ang), 0.1 * np.sin(ang), np.full_like(ang, 0.5)])
    g = cal.measure_girth(ring, 0.5, band_m=0.02)
    assert abs(g - 628.0) < 30.0, f"girth {g:.0f}mm off expected ~628mm"


def _run_all():
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print(f"  ok  {fn.__name__}")
    print(f"{len(fns)} geometry tests passed")


if __name__ == "__main__":
    _run_all()
