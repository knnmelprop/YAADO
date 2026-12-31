"""Surface of every body, wing and fin set that the airflow touches.

Parts of the outer shape run through each other: a wing starts inside the fuselage, and a
boom through a wing. A grid on every part finds what lies outside the others.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from YAADO_Core.Foundation.units import Degrees, Dimensionless, Meters, SquareMeters
from YAADO_Core.modules.airframe.airfoil_sections import Section
from YAADO_Core.modules.airframe.outer_shape import (
    BodyShape,
    OuterShape,
    Panel,
    surface_stretch,
)

_STRIPS = 240
_CHORD_CELLS = 40
_BODY_STATIONS = 600
_BODY_SECTORS = 48

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class ExposedPart:
    """A body, or a wing or fin set with all its panels.

    Attributes:
        name: Component name.
        is_body: Whether it is a body of revolution.
        wetted_area: Surface in the airflow, without flat bases.
        length: Body length, or mean aerodynamic chord of what is exposed of a panel.
        thickness_ratio: Diameter over length of a body, or mean thickness over chord.
        frontal_area: Largest cross-section of the bodies, 0 for panels.
        base_area: Flat base of the bodies, 0 for panels.
        transition_area: Growth of the cross-section behind the nose of the bodies, negative
            where they narrow.
        transition_angle: Angle of that transition to the axis, 90 for a flat ring.
        upsweep: Angle at which the centerline of the tail rises, negative where it drops.
    """

    name: str
    is_body: bool
    wetted_area: SquareMeters
    length: Meters
    thickness_ratio: Dimensionless
    frontal_area: SquareMeters = 0.0
    base_area: SquareMeters = 0.0
    transition_area: SquareMeters = 0.0
    transition_angle: Degrees = 0.0
    upsweep: Degrees = 0.0


@dataclass(frozen=True)
class _Strips:
    """Spanwise strips of one panel, from its root (or inside the body below) to its tip."""

    chords: FloatArray
    width: float
    perimeter: FloatArray
    points: FloatArray
    inner_points: FloatArray


def section_perimeter(section: Section) -> float:
    """Length of the outline over the chord."""
    sides = (np.array(section.upper), np.array(section.lower))
    return float(sum(np.hypot(*np.diff(side, axis=0).T).sum() for side in sides))


def section_area(section: Section) -> float:
    """Enclosed area over the chord squared."""
    upper, lower = np.array(section.upper), np.array(section.lower)
    return float(np.trapezoid(upper[:, 1], upper[:, 0]) - np.trapezoid(lower[:, 1], lower[:, 0]))


def _inside(points: FloatArray, body: BodyShape) -> npt.NDArray[np.bool_]:
    """Which points (..., 3) lie inside a body."""
    stations = np.linspace(0.0, body.length, _BODY_STATIONS)
    radii = np.array([body.radius_at(float(x)) for x in stations])
    heights = np.array([body.height_at(float(x)) for x in stations])
    x0, y0, z0 = body.nose_tip
    along = points[..., 0] - x0
    radius = np.interp(along, stations, radii, left=-1.0, right=-1.0)
    height = np.interp(along, stations, heights)
    return np.asarray(np.hypot(points[..., 1] - y0, points[..., 2] - z0 - height) < radius)


def _strips(panel: Panel) -> _Strips:
    """Points on the chord plane of a panel."""
    span = panel.tip_offset - panel.root_offset
    edges = np.linspace(-panel.root_extension, span, _STRIPS + 1)
    middles = 0.5 * (edges[1:] + edges[:-1])
    cells = (np.arange(_CHORD_CELLS) + 0.5) / _CHORD_CELLS
    line = np.column_stack([cells, np.zeros(_CHORD_CELLS)])
    root, tip = panel.root_points(line), panel.tip_points(line)
    # Below the root the panel goes on straight, with the chord of the root.
    fraction = np.clip(middles / span, 0.0, 1.0)[:, None, None]
    along = np.array(panel.span_direction)
    points = (1.0 - fraction) * root + fraction * tip
    points += np.minimum(middles, 0.0)[:, None, None] * along
    share = fraction[:, 0, 0]
    ends = [section_perimeter(section) for section in (panel.root_section, panel.tip_section)]
    return _Strips(
        chords=(1.0 - share) * panel.root_chord + share * panel.tip_chord,
        width=float(edges[1] - edges[0]),
        perimeter=(1.0 - share) * ends[0] + share * ends[1],
        points=points,
        inner_points=points[0] - 0.02 * span * along,
    )


def _panels_part(name: str, panels: list[Panel], bodies: tuple[BodyShape, ...]) -> ExposedPart:
    """Exposed surface of a wing or fin set, tips included."""
    wetted = area = chord_moment = thickness = 0.0
    for panel in panels:
        strips = _strips(panel)
        covered = np.zeros(strips.points.shape[:2], dtype=bool)
        for body in bodies:
            covered |= _inside(strips.points, body)
        planform = strips.chords * strips.width * (1.0 - covered.mean(axis=1))
        wetted += float((planform * strips.perimeter).sum())
        if panel.is_outermost:
            wetted += section_area(panel.tip_section) * panel.tip_chord**2
        area += float(planform.sum())
        chord_moment += float((planform * strips.chords).sum())
        mean = 0.5 * (panel.root_section.thickness_to_chord + panel.tip_section.thickness_to_chord)
        thickness += mean * float(planform.sum())
    if area <= 0.0:
        return ExposedPart(name, False, 0.0, panels[0].mean_chord, 0.0)
    return ExposedPart(name, False, wetted, chord_moment / area, thickness / area)


def _covered_by_panels(body: BodyShape, panels: tuple[Panel, ...]) -> float:
    """Surface of a body under the wing and fin roots that cross it [m^2]."""
    total = 0.0
    for panel in panels:
        strips = _strips(panel)
        middle = _CHORD_CELLS // 2
        inside = _inside(np.vstack([strips.inner_points[middle], strips.points[:, middle]]), body)
        crossings = np.flatnonzero(inside[1:] != inside[:-1])
        profile = 0.5 * (section_area(panel.root_section) + section_area(panel.tip_section))
        total += float((profile * strips.chords[crossings] ** 2).sum())
    return total


def _body_part(name: str, shapes: list[BodyShape], shape: OuterShape) -> ExposedPart:
    """Exposed surface of a body, or of both bodies of a pair."""
    wetted = 0.0
    for body in shapes:
        edges = np.linspace(0.0, 1.0, _BODY_STATIONS + 1)
        # Finer at the nose, where the radius changes fastest.
        edges = body.length * edges**2
        radii = np.array([body.radius_at(float(x)) for x in edges])
        heights = np.array([body.height_at(float(x)) for x in edges])
        step = np.diff(edges)
        radius = 0.5 * (radii[1:] + radii[:-1])
        height = 0.5 * (heights[1:] + heights[:-1])
        middles = 0.5 * (edges[1:] + edges[:-1])
        angles = 2.0 * math.pi * np.arange(_BODY_SECTORS) / _BODY_SECTORS
        points = np.stack(
            [
                np.repeat(middles[:, None], _BODY_SECTORS, axis=1),
                radius[:, None] * np.sin(angles),
                height[:, None] + radius[:, None] * np.cos(angles),
            ],
            axis=-1,
        ) + np.array(body.nose_tip)
        covered = np.zeros(points.shape[:2], dtype=bool)
        for other in shape.bodies:
            if other is not body:
                covered |= _inside(points, other)
        stretch = surface_stretch(
            (np.diff(radii) / step)[:, None], (np.diff(heights) / step)[:, None], angles
        )
        rings = 2.0 * math.pi * radius * step * np.where(covered, 0.0, stretch).mean(axis=1)
        wetted += max(float(rings.sum()) - _covered_by_panels(body, shape.panels), 0.0)
    first = shapes[0]
    return ExposedPart(
        name=name,
        is_body=True,
        wetted_area=wetted,
        length=first.length,
        thickness_ratio=2.0 * first.max_radius / first.length,
        frontal_area=len(shapes) * math.pi * first.max_radius**2,
        base_area=len(shapes) * math.pi * first.base_radius**2,
        transition_area=len(shapes) * first.transition_area,
        transition_angle=first.transition_angle,
        upsweep=first.upsweep,
    )


def exposed_parts(shape: OuterShape) -> tuple[ExposedPart, ...]:
    """Exposed surface of every body, wing and fin set of an outer shape."""
    bodies: dict[str, list[BodyShape]] = {}
    for body in shape.bodies:
        bodies.setdefault(body.name, []).append(body)
    surfaces: dict[str, list[Panel]] = {}
    for panel in shape.panels:
        surfaces.setdefault(panel.surface, []).append(panel)
    return (
        *(_body_part(name, group, shape) for name, group in bodies.items()),
        *(_panels_part(name, group, shape.bodies) for name, group in surfaces.items()),
    )
