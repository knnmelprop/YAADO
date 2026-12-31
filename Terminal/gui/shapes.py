"""Vehicle geometry for the 3D view, drawn from the vehicle's own components.

It uses the outer shape that the mesher and OpenVSP model start from, so the view shows
what those solvers will see, with the same assumptions.
"""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from Terminal.gui.models import ShapePart, VehicleShape
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.outer_shape import (
    BodyShape,
    BodyStation,
    Panel,
    outer_shape_from_vehicle,
)

_SECTORS = 48
_NOSE_STATIONS = 24


def vehicle_shape(vehicle: BaseVehicleConfig) -> VehicleShape:
    """Triangulate a vehicle for display.

    Args:
        vehicle: Vehicle to draw.

    Returns:
        One part per component. If the vehicle does not define a shape yet, there are no
        parts and ``problem`` says what is missing.
    """
    mass = vehicle.mass_properties
    cg = mass.cg_from_nose if mass is not None else None
    if not vehicle.bodies:
        return VehicleShape(parts=[], cg=cg, problem="Add a body to see the vehicle here.")
    try:
        shape = outer_shape_from_vehicle(vehicle)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        return VehicleShape(parts=[], cg=cg, problem=str(exc.args[0]) if exc.args else str(exc))
    parts = [
        _body_part(name, [body for body in shape.bodies if body.name == name])
        for name in dict.fromkeys(body.name for body in shape.bodies)
    ]
    for name in dict.fromkeys(panel.surface for panel in shape.panels):
        parts.append(_panel_part(name, [p for p in shape.panels if p.surface == name]))
    return VehicleShape(
        parts=parts,
        length=shape.length,
        radius=shape.max_radius,
        cg=cg,
        assumptions=list(shape.assumptions),
    )


def _body_part(name: str, bodies: list[BodyShape]) -> ShapePart:
    """A body with round sections, closed at the base, or both of a mirrored pair."""
    vertices: list[np.ndarray] = []
    triangles: list[np.ndarray] = []
    angles = np.linspace(0.0, 2.0 * math.pi, _SECTORS, endpoint=False)
    for number, body in enumerate(bodies):
        # Cosine spacing resolves the blunt tip of an ogive or hemisphere.
        along = body.nose_length * (1.0 - np.cos(np.linspace(0.0, math.pi / 2.0, _NOSE_STATIONS)))
        nose = [BodyStation(x, body.radius_at(x), 0.0) for x in along[:-1].tolist()]
        behind = body.stations_behind_nose()
        stations = [*nose, *behind, replace(behind[-1], radius=0.0)]
        rings = [
            (s.x, s.radius * math.sin(a), s.height + s.radius * math.cos(a))
            for s in stations
            for a in angles
        ]
        vertices.append(np.array(rings) + np.array(body.nose_tip))
        triangles.append(_strip_triangles(len(stations), _SECTORS) + number * len(rings))
    position = bodies[0].nose_tip[0] if any(bodies[0].nose_tip) else None
    return _part(name, np.concatenate(vertices), np.concatenate(triangles), position)


def _panel_part(name: str, panels: list[Panel]) -> ShapePart:
    """All fins of a set, or a wing with its two halves or its only one."""
    vertices: list[np.ndarray] = []
    triangles: list[np.ndarray] = []
    offset = 0
    for panel in panels:
        root_outline = _outline(panel.root_section.upper, panel.root_section.lower)
        tip_outline = _outline(panel.tip_section.upper, panel.tip_section.lower)
        root = panel.root_points(root_outline)
        rings = [
            root - panel.root_extension * np.array(panel.span_direction),
            root,
            panel.tip_points(tip_outline),
        ]
        count = min(len(ring) for ring in rings)
        if any(len(ring) != count for ring in rings):
            rings = [ring[np.linspace(0, len(ring) - 1, count).round().astype(int)] for ring in rings]
        # The sections are convex enough to be closed with fans.
        fan = np.array([(0, k, k + 1) for k in range(1, count - 1)])
        last = (len(rings) - 1) * count
        faces = [_strip_triangles(len(rings), count), fan[:, ::-1], fan + last]
        vertices += rings
        triangles.append(np.concatenate(faces) + offset)
        offset += len(rings) * count
    return _part(name, np.concatenate(vertices), np.concatenate(triangles), panels[0].root_le)


def _outline(upper: tuple[tuple[float, float], ...], lower: tuple[tuple[float, float], ...]) -> np.ndarray:
    """Closed section outline: leading to trailing edge above, and back below."""
    points = [*upper, *reversed(lower)]
    kept = [p for i, p in enumerate(points) if p != points[i - 1]]
    return np.array(kept)


def _strip_triangles(rings: int, size: int) -> np.ndarray:
    """Triangles between consecutive closed rings of ``size`` points."""
    faces = []
    for ring in range(rings - 1):
        for k in range(size):
            a, b = ring * size + k, ring * size + (k + 1) % size
            faces += [(a, a + size, b), (b, a + size, b + size)]
    return np.array(faces)


def _part(
    name: str, vertices: np.ndarray, triangles: np.ndarray, position: float | None = None
) -> ShapePart:
    return ShapePart(
        name=name,
        position=position,
        vertices=vertices.round(6).ravel().tolist(),
        triangles=triangles.ravel().tolist(),
    )
