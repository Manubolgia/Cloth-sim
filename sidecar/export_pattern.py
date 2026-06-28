"""export_pattern.py — settled/flat panels → printable SVG with seam allowance.

Phase 6. Takes the (optionally fit-adjusted) flat panel outlines, adds a seam
allowance offset, lays them out across printer pages, and writes an SVG/PDF in
true millimetres with notches and alignment markers — the "Seams to Sewing
Pattern" step, integrated.

Pure geometry + a tiny SVG writer, so it runs anywhere (no bpy).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np

MM_PER_M = 1000.0
# A4 printable area (mm) leaving a margin for tiling overlap
PAGE_W, PAGE_H = 210.0, 297.0
PAGE_MARGIN = 10.0


@dataclass
class ExportPanel:
    id: str
    outline_mm: np.ndarray            # (N,2)
    notches: Optional[list] = None    # list of (x,y) seam-match marks


# --------------------------------------------------------------------------- #
# Seam allowance — outward polygon offset
# --------------------------------------------------------------------------- #
def _signed_area(poly: np.ndarray) -> float:
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def offset_polygon(poly: np.ndarray, allowance_mm: float) -> np.ndarray:
    """Offset a simple polygon outward by ``allowance_mm`` (miter join).

    Robust for the convex-ish pant panels we deal with; for deeply concave
    shapes a full polygon-clipping offset would be needed, but seam allowances
    are small relative to panel size so miter is fine here.
    """
    poly = np.asarray(poly, float)
    n = len(poly)
    ccw = _signed_area(poly) > 0
    out = np.empty_like(poly)
    for i in range(n):
        prev = poly[i - 1]
        cur = poly[i]
        nxt = poly[(i + 1) % n]
        e0 = cur - prev
        e1 = nxt - cur
        n0 = _outward_normal(e0, ccw)
        n1 = _outward_normal(e1, ccw)
        bis = n0 + n1
        ln = np.linalg.norm(bis)
        if ln < 1e-9:
            out[i] = cur + n0 * allowance_mm
            continue
        bis /= ln
        cosang = np.clip(np.dot(bis, n0), 0.1, 1.0)  # limit miter spikes
        out[i] = cur + bis * (allowance_mm / cosang)
    return out


def _outward_normal(edge: np.ndarray, ccw: bool) -> np.ndarray:
    e = edge / (np.linalg.norm(edge) + 1e-12)
    # left normal for CCW interior -> right normal points outward
    nrm = np.array([e[1], -e[0]]) if ccw else np.array([-e[1], e[0]])
    return nrm


# --------------------------------------------------------------------------- #
# SVG writer with page tiling
# --------------------------------------------------------------------------- #
def _path_d(poly: np.ndarray) -> str:
    cmds = [f"M {poly[0,0]:.2f} {poly[0,1]:.2f}"]
    cmds += [f"L {p[0]:.2f} {p[1]:.2f}" for p in poly[1:]]
    cmds.append("Z")
    return " ".join(cmds)


def export_svg(
    panels: list[ExportPanel],
    out_path: str,
    seam_allowance_mm: float = 10.0,
    tile_pages: bool = True,
) -> str:
    """Write all panels (cut line + sew line + notches) to a tiled SVG in mm."""
    placed = _layout(panels, seam_allowance_mm, gap_mm=20.0)

    # overall extent
    all_pts = np.vstack([p["cut"] for p in placed])
    w = float(all_pts[:, 0].max()) + PAGE_MARGIN
    h = float(all_pts[:, 1].max()) + PAGE_MARGIN

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{w}mm" height="{h}mm" viewBox="0 0 {w:.2f} {h:.2f}">',
        '<style>'
        '.cut{fill:none;stroke:#000;stroke-width:0.5}'
        '.sew{fill:none;stroke:#c00;stroke-width:0.3;stroke-dasharray:3 2}'
        '.notch{stroke:#00c;stroke-width:0.4}'
        '.page{fill:none;stroke:#ccc;stroke-width:0.2;stroke-dasharray:1 1}'
        '.lbl{font:6px sans-serif;fill:#333}'
        '</style>',
    ]

    if tile_pages:
        parts.append(_page_grid(w, h))

    for p in placed:
        parts.append(f'<path class="cut" d="{_path_d(p["cut"])}"/>')
        parts.append(f'<path class="sew" d="{_path_d(p["sew"])}"/>')
        cx, cy = p["sew"].mean(axis=0)
        parts.append(f'<text class="lbl" x="{cx:.1f}" y="{cy:.1f}">{p["id"]}</text>')
        for nx, ny in p["notches"]:
            parts.append(
                f'<line class="notch" x1="{nx-2:.1f}" y1="{ny:.1f}" '
                f'x2="{nx+2:.1f}" y2="{ny:.1f}"/>'
            )

    parts.append("</svg>")
    svg = "\n".join(parts)
    with open(out_path, "w") as fh:
        fh.write(svg)
    return out_path


def _page_grid(w: float, h: float) -> str:
    inner_w = PAGE_W - 2 * PAGE_MARGIN
    inner_h = PAGE_H - 2 * PAGE_MARGIN
    lines = []
    y = 0.0
    while y < h:
        x = 0.0
        while x < w:
            lines.append(
                f'<rect class="page" x="{x:.1f}" y="{y:.1f}" '
                f'width="{inner_w:.1f}" height="{inner_h:.1f}"/>'
            )
            x += inner_w
        y += inner_h
    return "\n".join(lines)


def _layout(panels: list[ExportPanel], seam_allowance_mm: float, gap_mm: float):
    """Greedy left-to-right shelf packing of panels.

    For each panel the sew line is the original outline and the cut line is the
    outline offset outward by the seam allowance. Cut bounds drive packing so
    pieces never overlap once allowance is added.
    """
    placed = []
    cursor_x = PAGE_MARGIN
    cursor_y = PAGE_MARGIN
    shelf_h = 0.0
    max_w = PAGE_W * 3  # allow a few pages wide before wrapping

    for panel in panels:
        sew = np.asarray(panel.outline_mm, float)
        cut = offset_polygon(sew, seam_allowance_mm)
        bb = cut
        w = bb[:, 0].max() - bb[:, 0].min()
        h = bb[:, 1].max() - bb[:, 1].min()
        if cursor_x + w > max_w:
            cursor_x = PAGE_MARGIN
            cursor_y += shelf_h + gap_mm
            shelf_h = 0.0
        shift = np.array([cursor_x - bb[:, 0].min(), cursor_y - bb[:, 1].min()])
        placed.append({
            "id": panel.id,
            "sew": sew + shift,
            "cut": cut + shift,
            "notches": [(nx + shift[0], ny + shift[1]) for nx, ny in (panel.notches or [])],
        })
        cursor_x += w + gap_mm
        shelf_h = max(shelf_h, h)
    return placed


if __name__ == "__main__":  # pragma: no cover - demo
    import json, sys

    with open(sys.argv[1]) as fh:
        spec = json.load(fh)
    panels = [ExportPanel(id=p["id"], outline_mm=np.asarray(p["outline_mm"], float))
              for p in spec["panels"]]
    out = export_svg(panels, sys.argv[2] if len(sys.argv) > 2 else "pattern.svg")
    print("wrote", out)
