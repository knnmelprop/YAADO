"""Vehicle geometry for the 3D view, drawn from the vehicle's own components.

It uses the outer shape that the mesher and OpenVSP model start from, so the view shows
what those solvers will see, with the same assumptions.
"""

from __future__ import annotations

import math

import numpy as np

from Terminal.gui.models import ShapePart, VehicleShape
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.outer_shape import (
    BodyShape,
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
    parts = [_body_part(shape.body)]
    for name in dict.fromkeys(panel.surface for panel in shape.panels):
        parts.append(_panel_part(name, [p for p in shape.panels if p.surface == name]))
    return VehicleShape(
        parts=parts,
        length=shape.body.length,
        radius=shape.max_radius,
        cg=cg,
        assumptions=list(shape.assumptions),
    )


def _body_part(body: BodyShape) -> ShapePart:
    """Body of revolution, closed at the base."""
    # Cosine spacing resolves the blunt tip of an ogive or hemisphere.
    along = body.nose_length * (1.0 - np.cos(np.linspace(0.0, math.pi / 2.0, _NOSE_STATIONS)))
    stations = [*along.tolist(), body.nose_length, body.length, body.length]
    radii = [body.radius_at(x) for x in along.tolist()] + [body.radius, body.radius, 0.0]
    angles = np.linspace(0.0, 2.0 * math.pi, _SECTORS, endpoint=False)
    vertices = np.array(
        [
            (x, r * math.sin(a), r * math.cos(a))
            for x, r in zip(stations, radii, strict=True)
            for a in angles
        ]
    )
    return _part(body.name, vertices, _strip_triangles(len(stations), _SECTORS))


def _panel_part(name: str, panels: list[Panel]) -> ShapePart:
    """All fins of a set, or both halves of a wing."""
    vertices: list[np.ndarray] = []
    triangles: list[np.ndarray] = []
    offset = 0
    for panel in panels:
        span, normal = np.array(panel.span_direction), np.array(panel.normal)
        rings = []
        for section, leading_edge, distance, chord in (
            (panel.root_section, panel.root_le, panel.root_offset, panel.root_chord),
            (panel.tip_section, panel.tip_le, panel.tip_offset, panel.tip_chord),
        ):
            outline = _outline(section.upper, section.lower)
            rings.append(
                np.array([1.0, 0.0, 0.0]) * (leading_edge + chord * outline[:, :1])
                + span * distance
                + normal * chord * outline[:, 1:]
            )
        count = min(len(ring) for ring in rings)
        if any(len(ring) != count for ring in rings):
            rings = [ring[np.linspace(0, len(ring) - 1, count).round().astype(int)] for ring in rings]
        faces = [_strip_triangles(2, count)]
        # The tip section is convex enough to be closed with a fan.
        fan = np.array([(count, count + k, count + k + 1) for k in range(1, count - 1)])
        faces.append(fan)
        vertices += rings
        triangles.append(np.concatenate(faces) + offset)
        offset += 2 * count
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
