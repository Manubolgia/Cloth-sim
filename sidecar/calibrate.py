"""calibrate.py — Stage 0 fabric calibration harness (Phase 7).

Simulate a garment you *already own*, compare the settled sim to real-world
reference measurements, and fit the fabric parameters so the sim matches. Save
the winning parameters as a named preset in ``fabrics.json``.

The optimiser is a small, dependency-light coordinate / random search over the
fabric space — robust to the noisy, slow objective (each evaluation is a full
bake) and good enough for a personal tool. It calls ``garment_core.run_simulation``,
so a working bpy install is required to actually fit; the scoring maths is pure
and unit-testable on its own.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, asdict
from typing import Callable, Optional

import numpy as np

from contract import Fabric, Spec

log = logging.getLogger("calibrate")

FABRICS_PATH = os.path.join(os.path.dirname(__file__), "fabrics.json")


@dataclass
class Reference:
    """Real-world measurements of the garment you're calibrating against.

    girths_mm : map of named circumferences measured on the real garment as
        worn (e.g. {"thigh": 580, "knee": 420}). The sim is queried at the same
        heights and compared.
    drape_drop_mm : how far a reference point (e.g. crotch, hem) sits vs. a
        datum — captures sag. Optional.
    """

    girths_mm: dict[str, float]
    heights_m: dict[str, float]            # height (Z) at which to measure each girth
    drape_drop_mm: Optional[float] = None


def measure_girth(verts: np.ndarray, height_m: float, band_m: float = 0.01) -> float:
    """Circumference of the garment at a given height, in mm.

    Approximated as the convex-hull perimeter of the vertices within a thin
    horizontal band around ``height_m`` — a stable proxy for a tape measure.
    """
    z = verts[:, 2]
    band = verts[np.abs(z - height_m) <= band_m]
    if len(band) < 3:
        return float("nan")
    pts = band[:, :2]
    hull = _convex_hull(pts)
    per = np.sum(np.linalg.norm(np.diff(np.vstack([hull, hull[:1]]), axis=0), axis=1))
    return per * 1000.0


def _convex_hull(pts: np.ndarray) -> np.ndarray:
    pts = np.unique(pts, axis=0)
    if len(pts) < 3:
        return pts
    pts = pts[np.lexsort((pts[:, 1], pts[:, 0]))]

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in pts[::-1]:
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return np.array(lower[:-1] + upper[:-1])


def score(output_verts: np.ndarray, ref: Reference) -> float:
    """Sum of squared girth errors (mm) between sim and reference. Lower better."""
    err = 0.0
    for name, target in ref.girths_mm.items():
        h = ref.heights_m[name]
        sim = measure_girth(output_verts, h)
        if np.isnan(sim):
            err += target ** 2  # missing measurement is heavily penalised
        else:
            err += (sim - target) ** 2
    return float(err)


# --------------------------------------------------------------------------- #
# Fitting
# --------------------------------------------------------------------------- #
_BOUNDS = {
    "mass": (0.1, 0.6),
    "tension_stiffness": (2.0, 60.0),
    "bending_stiffness": (0.05, 5.0),
    "shear_stiffness": (1.0, 30.0),
}


def fit_fabric(
    spec: Spec,
    ref: Reference,
    runner: Optional[Callable[[Spec], np.ndarray]] = None,
    iterations: int = 24,
    seed: int = 0,
) -> tuple[Fabric, float]:
    """Random/coordinate search for fabric params minimising girth error.

    ``runner(spec) -> settled_verts`` lets tests inject a cheap surrogate; the
    default calls the real bpy solver.
    """
    if runner is None:
        from garment_core import run_simulation

        def runner(s: Spec) -> np.ndarray:  # noqa: E306
            return np.asarray(run_simulation(s).vertices)

    rng = np.random.default_rng(seed)
    best = spec.fabric
    spec.fabric = best
    best_score = score(runner(spec), ref)
    log.info("initial score=%.1f", best_score)

    for it in range(iterations):
        trial = _perturb(best, rng, scale=max(0.1, 1.0 - it / iterations))
        spec.fabric = trial
        s = score(runner(spec), ref)
        if s < best_score:
            best, best_score = trial, s
            log.info("iter %d: improved score=%.1f params=%s", it, s, asdict(trial))

    return best, best_score


def _perturb(fabric: Fabric, rng, scale: float) -> Fabric:
    d = asdict(fabric)
    for k, (lo, hi) in _BOUNDS.items():
        span = (hi - lo) * 0.3 * scale
        d[k] = float(np.clip(d[k] + rng.normal(0, span), lo, hi))
    return Fabric(**d)


# --------------------------------------------------------------------------- #
# Preset library
# --------------------------------------------------------------------------- #
def save_preset(name: str, fabric: Fabric, path: str = FABRICS_PATH) -> None:
    presets = load_presets(path)
    presets[name] = fabric.to_dict()
    with open(path, "w") as fh:
        json.dump(presets, fh, indent=2)
    log.info("saved fabric preset %r", name)


def load_presets(path: str = FABRICS_PATH) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path) as fh:
        return json.load(fh)
