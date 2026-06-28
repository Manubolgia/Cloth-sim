"""Canonical data contract — Python dataclasses that mirror ``app/src/contract.ts``.

These types are the single source of truth exchanged between the Python sidecar
and the front-end (see IMPLEMENTATION_PLAN.md §5). Every field here has a 1:1
counterpart in ``contract.ts``; keep the two in sync.

All spatial units:
  * Panel outlines are in **millimetres** (true-scale flat pattern space).
  * Avatar / simulated geometry is in **metres** (Blender world space).
The solver converts mm → m on build and m → mm on export.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any, Optional


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _as_tuple_list(seq) -> list[tuple[float, float]]:
    return [(float(a), float(b)) for a, b in seq]


# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #
@dataclass
class Panel:
    """A flat pattern piece.

    outline_mm : closed polygon (CCW) of the panel boundary, millimetres.
    location / rotation_euler : where the panel is placed in 3D before sewing,
        metres / radians. The arrangement step fills sensible defaults.
    pin_group  : indices into the *boundary* polygon that should be pinned
        (e.g. the waistband edge). Resolved to mesh vertices after meshing.
    pre_bend   : optional cylindrical pre-wrap radius (metres). None = flat.
    """

    id: str
    outline_mm: list[tuple[float, float]]
    location: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation_euler: tuple[float, float, float] = (0.0, 0.0, 0.0)
    pin_group: Optional[list[int]] = None
    pre_bend: Optional[float] = None

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Panel":
        return Panel(
            id=str(d["id"]),
            outline_mm=_as_tuple_list(d["outline_mm"]),
            location=tuple(d.get("location", (0.0, 0.0, 0.0))),  # type: ignore[arg-type]
            rotation_euler=tuple(d.get("rotation_euler", (0.0, 0.0, 0.0))),  # type: ignore[arg-type]
            pin_group=list(d["pin_group"]) if d.get("pin_group") is not None else None,
            pre_bend=float(d["pre_bend"]) if d.get("pre_bend") is not None else None,
        )

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class Seam:
    """A correspondence between an edge of panel A and an edge of panel B.

    edge_a / edge_b : (i, j) indices into the respective panel outlines marking
        the start/end of the boundary segment to stitch.
    flip : reverse the arc-length pairing of B relative to A (fixes seam twist).
    """

    panel_a: str
    edge_a: tuple[int, int]
    panel_b: str
    edge_b: tuple[int, int]
    flip: bool = False

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Seam":
        return Seam(
            panel_a=str(d["panel_a"]),
            edge_a=tuple(d["edge_a"]),  # type: ignore[arg-type]
            panel_b=str(d["panel_b"]),
            edge_b=tuple(d["edge_b"]),  # type: ignore[arg-type]
            flip=bool(d.get("flip", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class Fabric:
    """Cloth material parameters.

    Presets in ``fabrics.json`` are calibrated instances (Phase 7). Until
    calibrated these are unitless proxies that map onto Blender's cloth solver.
    """

    mass: float = 0.3                 # kg / m^2 (areal density)
    tension_stiffness: float = 15.0   # resistance to stretch
    bending_stiffness: float = 0.5    # resistance to fold
    shear_stiffness: float = 5.0
    air_damping: float = 1.0

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Fabric":
        return Fabric(
            mass=float(d.get("mass", 0.3)),
            tension_stiffness=float(d.get("tension_stiffness", 15.0)),
            bending_stiffness=float(d.get("bending_stiffness", 0.5)),
            shear_stiffness=float(d.get("shear_stiffness", 5.0)),
            air_damping=float(d.get("air_damping", 1.0)),
        )

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class Sim:
    """Solver settings for one bake."""

    frames: int = 60
    gravity_ramp_end: int = 20        # frame at which full gravity is reached
    quality: int = 10                 # cloth solver substeps
    collision_quality: int = 4
    sewing_force: float = 1.5
    target_edge_mm: float = 18.0      # meshing resolution
    self_collision: bool = True
    velocity_cap: float = 5.0         # m/frame; NaN/explosion guard

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Sim":
        return Sim(
            frames=int(d.get("frames", 60)),
            gravity_ramp_end=int(d.get("gravity_ramp_end", 20)),
            quality=int(d.get("quality", 10)),
            collision_quality=int(d.get("collision_quality", 4)),
            sewing_force=float(d.get("sewing_force", 1.5)),
            target_edge_mm=float(d.get("target_edge_mm", 18.0)),
            self_collision=bool(d.get("self_collision", True)),
            velocity_cap=float(d.get("velocity_cap", 5.0)),
        )

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class Avatar:
    """True-scale body collision mesh, metres."""

    verts: Any  # (N,3) float array-like
    faces: Any  # (M,3) int array-like

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Avatar":
        return Avatar(verts=d["verts"], faces=d["faces"])


@dataclass
class Spec:
    """A complete simulation request."""

    panels: list[Panel]
    seams: list[Seam]
    fabric: Fabric
    sim: Sim
    avatar: Optional[Avatar] = None

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Spec":
        return Spec(
            panels=[Panel.from_dict(p) for p in d["panels"]],
            seams=[Seam.from_dict(s) for s in d.get("seams", [])],
            fabric=Fabric.from_dict(d.get("fabric", {})),
            sim=Sim.from_dict(d.get("sim", {})),
            avatar=Avatar.from_dict(d["avatar"]) if d.get("avatar") else None,
        )


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #
@dataclass
class Output:
    """Result of a settled simulation.

    Per-vertex arrays are aligned with ``vertices``. ``diverged`` flags a sim
    that hit the NaN/velocity guard so the UI can warn instead of lying.
    """

    vertices: Any                     # (N,3) metres
    faces: Any                        # (M,3)
    strain: Any                       # (N,) fractional edge strain
    clearance: Any                    # (N,) signed distance to body, metres (+ outside)
    penetration: Any                  # (N,) depth inside body, metres (>=0)
    diverged: bool = False
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        import numpy as np

        def _l(a):
            return np.asarray(a).tolist()

        return {
            "vertices": _l(self.vertices),
            "faces": _l(self.faces),
            "strain": _l(self.strain),
            "clearance": _l(self.clearance),
            "penetration": _l(self.penetration),
            "diverged": bool(self.diverged),
            "message": self.message,
        }
