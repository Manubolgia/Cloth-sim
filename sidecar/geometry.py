"""Pure-geometry core: meshing, arrangement, seam pairing, fit analysis.

None of this depends on Blender, so it is unit-testable on any machine
(``sidecar/tests/test_geometry.py``). ``garment_core.py`` consumes these
functions and feeds the results to the bpy cloth solver.

This module closes several of the corners listed in IMPLEMENTATION_PLAN.md §8:
  * constrained triangulation (replaces grid + unconstrained Delaunay)
  * cylindrical pre-bend / arrangement of tube panels
  * arc-length seam pairing with explicit ``flip``
  * signed clearance (penetration vs. merely close)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np

try:  # constrained Delaunay; required for good panel meshes
    import triangle as _triangle
    HAVE_TRIANGLE = True
except Exception:  # pragma: no cover - exercised only on broken installs
    HAVE_TRIANGLE = False

try:
    import trimesh
    HAVE_TRIMESH = True
except Exception:  # pragma: no cover
    HAVE_TRIMESH = False

MM_PER_M = 1000.0


# --------------------------------------------------------------------------- #
# Meshing
# --------------------------------------------------------------------------- #
@dataclass
class PanelMesh:
    """Triangulated panel in flat (2D) space, plus the boundary index map.

    verts2d       : (V,2) mm, flat rest shape (used to derive rest lengths).
    faces         : (F,3) int triangles.
    boundary_loop : ordered vertex indices tracing the *full* boundary CCW,
                    including the extra points the triangulator inserts along
                    long outline edges. Length >= number of outline corners.
    corner_pos    : (n,) position of each original outline corner within
                    ``boundary_loop``. Lets seams and pin groups, which are
                    expressed in outline-corner indices, resolve to the dense
                    boundary so a whole edge sews/pins — not just its corners.
    """

    verts2d: np.ndarray
    faces: np.ndarray
    boundary_loop: np.ndarray
    corner_pos: np.ndarray


def _polygon_area(poly: np.ndarray) -> float:
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def ensure_ccw(outline_mm: np.ndarray) -> np.ndarray:
    """Return the outline with counter-clockwise winding."""
    if _polygon_area(outline_mm) < 0:
        return outline_mm[::-1].copy()
    return outline_mm.copy()


def mesh_panel(outline_mm, target_edge_mm: float = 18.0) -> PanelMesh:
    """Constrained triangulation of a panel outline at a target edge length.

    The outline edges are honoured exactly (planar straight-line graph), so the
    boundary is never crossed. Triangle area is derived from the target edge so
    the interior resolution roughly matches the requested edge length.
    """
    outline = ensure_ccw(np.asarray(outline_mm, dtype=float))
    n = len(outline)
    if n < 3:
        raise ValueError(f"panel outline needs >= 3 points, got {n}")

    segments = np.array([[i, (i + 1) % n] for i in range(n)], dtype=np.int32)
    max_area = (math.sqrt(3) / 4.0) * (target_edge_mm ** 2)  # equilateral tri area

    if HAVE_TRIANGLE:
        out = _triangle.triangulate(
            {"vertices": outline, "segments": segments},
            f"pq30a{max_area:.6f}",  # p=PSLG, q30=quality, a=area cap
        )
        verts2d = np.asarray(out["vertices"], dtype=float)
        faces = np.asarray(out["triangles"], dtype=np.int32)
        # triangle keeps the n input vertices first and in order; any boundary
        # points it inserts come after. Rebuild the dense ordered boundary loop.
        boundary_loop, corner_pos = _boundary_loop(verts2d, faces, n)
    else:  # pragma: no cover - fallback only; quality is worse
        verts2d, faces, boundary_loop, corner_pos = _fan_triangulate(outline)

    return PanelMesh(verts2d=verts2d, faces=faces,
                     boundary_loop=boundary_loop, corner_pos=corner_pos)


def _boundary_loop(verts2d: np.ndarray, faces: np.ndarray, n_corners: int):
    """Recover the ordered CCW boundary loop and the positions of the n corners.

    Boundary edges belong to exactly one triangle; we order them into a cycle,
    orient it CCW, then locate each original corner (vertex indices 0..n-1).
    """
    edge_count: dict[tuple[int, int], int] = {}
    for tri in faces:
        for a, b in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            key = (int(a), int(b)) if a < b else (int(b), int(a))
            edge_count[key] = edge_count.get(key, 0) + 1
    boundary_edges = [e for e, c in edge_count.items() if c == 1]

    adj: dict[int, list[int]] = {}
    for a, b in boundary_edges:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)

    # walk the cycle starting from corner 0
    start = 0
    loop = [start]
    prev = -1
    cur = start
    while True:
        nbrs = [v for v in adj[cur] if v != prev]
        if not nbrs:
            break
        nxt = nbrs[0]
        if nxt == start:
            break
        loop.append(nxt)
        prev, cur = cur, nxt
        if len(loop) > len(verts2d):  # safety
            break

    loop_arr = np.asarray(loop, dtype=np.int32)

    # orient CCW
    poly = verts2d[loop_arr]
    if _polygon_area(poly) < 0:
        loop_arr = loop_arr[::-1].copy()

    pos_of = {int(v): i for i, v in enumerate(loop_arr)}
    corner_pos = np.array([pos_of[c] for c in range(n_corners)], dtype=np.int32)
    return loop_arr, corner_pos


def _fan_triangulate(outline: np.ndarray):
    """Convex-ish fallback when the ``triangle`` lib is unavailable."""
    n = len(outline)
    centroid = outline.mean(axis=0, keepdims=True)
    verts = np.vstack([outline, centroid])
    c = n
    faces = np.array([[i, (i + 1) % n, c] for i in range(n)], dtype=np.int32)
    return verts, faces, np.arange(n, dtype=np.int32), np.arange(n, dtype=np.int32)


# --------------------------------------------------------------------------- #
# Arrangement (2D rest shape -> initial 3D placement)
# --------------------------------------------------------------------------- #
def place_panel_3d(
    mesh: PanelMesh,
    location=(0.0, 0.0, 0.0),
    rotation_euler=(0.0, 0.0, 0.0),
    pre_bend: Optional[float] = None,
) -> np.ndarray:
    """Lift a flat panel (mm) into 3D world space (metres).

    If ``pre_bend`` (a radius in metres) is given, the panel is wrapped around a
    vertical cylinder of that radius so tube panels start curved around the limb
    instead of flat — this stops them self-intersecting before they sew.
    """
    v2d_m = mesh.verts2d / MM_PER_M  # mm -> m, centre so bend is symmetric
    cx = 0.5 * (v2d_m[:, 0].min() + v2d_m[:, 0].max())
    cy = 0.5 * (v2d_m[:, 1].min() + v2d_m[:, 1].max())
    u = v2d_m[:, 0] - cx          # around the cylinder
    h = v2d_m[:, 1] - cy          # up the cylinder

    if pre_bend and pre_bend > 1e-6:
        ang = u / pre_bend
        x = pre_bend * np.sin(ang)
        y = pre_bend * (np.cos(ang) - 1.0)
        z = h
        pts = np.column_stack([x, y, z])
    else:
        pts = np.column_stack([u, np.zeros_like(u), h])

    pts = _apply_euler(pts, rotation_euler)
    pts += np.asarray(location, dtype=float)
    return pts


def _apply_euler(pts: np.ndarray, euler) -> np.ndarray:
    rx, ry, rz = euler
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return pts @ (Rz @ Ry @ Rx).T


# --------------------------------------------------------------------------- #
# Seam pairing (arc-length, honouring `flip`)
# --------------------------------------------------------------------------- #
def boundary_segment_indices(
    boundary_loop: np.ndarray, corner_pos: np.ndarray, i: int, j: int
) -> np.ndarray:
    """Dense boundary vertex indices for the outline edge from corner i to j.

    Walks the full (densified) boundary loop forward from corner ``i`` to
    corner ``j``, returning every boundary vertex on the way — so a seam stitches
    along the entire edge, not just its endpoints.
    """
    n = len(boundary_loop)
    start = int(corner_pos[i % len(corner_pos)])
    end = int(corner_pos[j % len(corner_pos)])
    out = []
    k = start
    while True:
        out.append(int(boundary_loop[k % n]))
        if k % n == end:
            break
        k += 1
        if k - start > n:  # safety: never loop forever
            break
    return np.asarray(out, dtype=np.int32)


def pair_seam_vertices(
    verts_a: np.ndarray,
    seg_a: np.ndarray,
    verts_b: np.ndarray,
    seg_b: np.ndarray,
    flip: bool,
):
    """Return matched vertex-index pairs along two seam edges by arc length.

    Resamples the (potentially differently tessellated) edges onto a common
    normalised arc-length parameter, then nearest-matches. ``flip`` reverses B.
    """
    if flip:
        seg_b = seg_b[::-1]

    ta = _arc_param(verts_a[seg_a])
    tb = _arc_param(verts_b[seg_b])

    pairs = []
    for k, t in enumerate(ta):
        m = int(np.argmin(np.abs(tb - t)))
        pairs.append((int(seg_a[k]), int(seg_b[m])))
    return pairs


def _arc_param(pts: np.ndarray) -> np.ndarray:
    d = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(d)])
    total = s[-1] if s[-1] > 1e-9 else 1.0
    return s / total


# --------------------------------------------------------------------------- #
# Fit analysis
# --------------------------------------------------------------------------- #
def edge_list(faces: np.ndarray) -> np.ndarray:
    """Unique undirected edges of a triangle mesh, shape (E,2)."""
    f = np.asarray(faces)
    e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    e = np.sort(e, axis=1)
    return np.unique(e, axis=0)


def compute_strain(
    settled_verts: np.ndarray,
    rest_verts: np.ndarray,
    faces: np.ndarray,
) -> np.ndarray:
    """Per-vertex fractional edge strain ( (L - L0) / L0 ), signed.

    Positive = stretched (pulls tight), negative = compressed (sags/folds).
    Averaged over incident edges.
    """
    edges = edge_list(faces)
    rest = np.linalg.norm(rest_verts[edges[:, 0]] - rest_verts[edges[:, 1]], axis=1)
    cur = np.linalg.norm(settled_verts[edges[:, 0]] - settled_verts[edges[:, 1]], axis=1)
    rest = np.where(rest < 1e-9, 1e-9, rest)
    strain = (cur - rest) / rest

    n = len(settled_verts)
    acc = np.zeros(n)
    cnt = np.zeros(n)
    for (a, b), s in zip(edges, strain):
        acc[a] += s
        acc[b] += s
        cnt[a] += 1
        cnt[b] += 1
    cnt = np.where(cnt == 0, 1, cnt)
    return acc / cnt


def compute_clearance(
    cloth_verts: np.ndarray,
    avatar_verts: np.ndarray,
    avatar_faces: np.ndarray,
):
    """Signed clearance + penetration depth per cloth vertex (metres).

    clearance   : signed distance to the body surface, + when outside.
    penetration : max(0, -clearance) — how far cloth has tunnelled inside.

    Uses trimesh for an accurate inside/outside test when available; otherwise
    falls back to a nearest-surface distance with a normal-based sign.
    """
    cloth_verts = np.asarray(cloth_verts, dtype=float)

    clearance = None
    if HAVE_TRIMESH:
        try:
            body = trimesh.Trimesh(
                vertices=np.asarray(avatar_verts, dtype=float),
                faces=np.asarray(avatar_faces, dtype=np.int64),
                process=False,
            )
            # trimesh signed_distance: positive = inside. Flip so + = outside.
            clearance = -trimesh.proximity.signed_distance(body, cloth_verts)
        except Exception:  # e.g. rtree missing — fall back to the pure path
            clearance = None
    if clearance is None:  # pragma: no cover - fallback path
        clearance = _nearest_surface_signed(cloth_verts, avatar_verts, avatar_faces)

    penetration = np.maximum(0.0, -clearance)
    return clearance, penetration


def _nearest_surface_signed(cloth_verts, avatar_verts, avatar_faces):
    av = np.asarray(avatar_verts, dtype=float)
    fc = np.asarray(avatar_faces, dtype=np.int64)
    tri_centroids = av[fc].mean(axis=1)
    # face normals
    v0, v1, v2 = av[fc[:, 0]], av[fc[:, 1]], av[fc[:, 2]]
    nrm = np.cross(v1 - v0, v2 - v0)
    nrm /= (np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12)

    out = np.empty(len(cloth_verts))
    for i, p in enumerate(cloth_verts):
        d = np.linalg.norm(tri_centroids - p, axis=1)
        j = int(np.argmin(d))
        to_p = p - tri_centroids[j]
        sign = np.sign(np.dot(to_p, nrm[j])) or 1.0
        out[i] = sign * d[j]
    return out


def finite_and_sane(verts: np.ndarray, max_extent_m: float = 50.0) -> bool:
    """Cheap divergence check: everything finite and within a sane bounding box."""
    v = np.asarray(verts)
    if not np.all(np.isfinite(v)):
        return False
    if np.max(np.abs(v)) > max_extent_m:
        return False
    return True
