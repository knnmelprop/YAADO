"""Outer shape of a vehicle in body axes, resolved from its components.

x runs aft from the nose tip of the main body, z up and y to starboard. Fins and wing halves
become panels: a root and a tip section joined by straight lines, at an angle around x
measured from up (0 deg) toward starboard (90 deg). A wing with breaks is a chain of panels
that share their sections.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, replace
from typing import Literal

import numpy as np
import numpy.typing as npt

from YAADO_Core.ComponentStore import (
    AERO_COMPONENTS,
    FIN_COMPONENTS,
    AnyAeroComponent,
    AnyBodyComponent,
)
from YAADO_Core.Foundation.units import Degrees, Dimensionless, Meters
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.airfoil_sections import (
    Section,
    double_wedge,
    section_from_airfoil,
)

NoseType = Literal["ogive", "conical", "hemispherical"]
TailType = Literal["conical", "smooth"]

#: Smallest tip chord over root chord; a pointed tip is cut off there.
MIN_TIP_CHORD_RATIO = 0.02
_ANGLE_TOLERANCE = 1e-6
_LENGTH_TOLERANCE = 1e-9
#: Share of a smooth tail that is curved; the rest is straight, as on most airplanes.
TAIL_CURVE = 0.5
#: Lines along the curved part of a smooth tail, where a solver needs straight ones.
_TAIL_CELLS = 16
#: A wing or fin root that starts on a body goes in to this fraction of its radius.
_ROOT_CORE = 0.5
#: Largest gap between a root and the body below it that is closed, over the body radius.
_ROOT_GAP = 0.5


@dataclass(frozen=True)
class BodyStation:
    """Circular section of a body.

    Attributes:
        x: Distance from the nose tip of the body.
        radius: Radius.
        height: Height of its center above the axis of the body.
    """

    x: Meters
    radius: Meters
    height: Meters


@dataclass(frozen=True)
class BodyShape:
    """Body with circular sections and a flat base, along x.

    Its stations are measured from its own nose tip. The centers of the sections are on one
    axis, except where the tail rises.

    Attributes:
        name: Component name.
        length: Length from the nose tip to the base.
        radius: Radius behind the nose.
        nose_type: Nose shape.
        nose_length: Length of the nose.
        nose_radius: Radius at the base of the nose.
        tail_length: Length of the tail cone, 0 without one.
        tail_radius: Radius of the base behind the tail cone.
        tail_type: Straight or smooth taper of the tail cone.
        tail_rise: Height of the center of the base above the axis.
        transition_length: Length of the cone from the base of the nose to the body radius.
            At 0, a nose narrower than the body ends in a flat ring.
        nose_tip: Position of the nose tip on the vehicle; the origin for the main body.
    """

    name: str
    length: Meters
    radius: Meters
    nose_type: NoseType
    nose_length: Meters
    nose_radius: Meters
    tail_length: Meters = 0.0
    tail_radius: Meters = 0.0
    tail_type: TailType = "conical"
    tail_rise: Meters = 0.0
    transition_length: Meters = 0.0
    nose_tip: tuple[Meters, Meters, Meters] = (0.0, 0.0, 0.0)

    @property
    def base_radius(self) -> float:
        """Radius of the flat base [m]."""
        return self.tail_radius if self.tail_length else self.radius

    @property
    def tail_start(self) -> float:
        """Station where the tail cone starts, or the base without one [m]."""
        return self.length - self.tail_length

    @property
    def cylinder_start(self) -> float:
        """Station from which the body has its full radius [m]."""
        return self.nose_length + self.transition_length

    @property
    def max_radius(self) -> float:
        """Largest radius: of the body, or of a nose wider than it [m]."""
        return max(self.radius, self.nose_radius)

    @property
    def reach(self) -> float:
        """Largest distance of the surface from the axis [m]."""
        # The rise and the taper grow together, so the farthest point is at an end of the tail.
        return max(self.max_radius, abs(self.tail_rise) + self.base_radius)

    @property
    def upsweep(self) -> float:
        """Angle of the line through the centers of both ends of the tail to the axis [deg]."""
        return math.degrees(math.atan2(self.tail_rise, self.tail_length)) if self.tail_length else 0.0

    @property
    def has_even_radius(self) -> bool:
        """Whether the base of the nose is as wide as the body."""
        return math.isclose(self.nose_radius, self.radius, rel_tol=_LENGTH_TOLERANCE)

    @property
    def transition_area(self) -> float:
        """Growth of the cross-section behind the nose, negative where the body narrows [m^2]."""
        return 0.0 if self.has_even_radius else math.pi * (self.radius**2 - self.nose_radius**2)

    @property
    def transition_angle(self) -> float:
        """Angle of the transition to the axis: 90 for a flat ring, 0 without a transition [deg]."""
        if self.has_even_radius:
            return 0.0
        return math.degrees(math.atan2(abs(self.radius - self.nose_radius), self.transition_length))

    @property
    def front_corners(self) -> tuple[tuple[float, float], ...]:
        """(x, radius) from the base of the nose to the tail or the base, joined by straight lines."""
        points = [(self.nose_length, self.nose_radius)]
        if not self.has_even_radius:
            points.append((self.cylinder_start, self.radius))
        return (*points, (self.tail_start, self.radius))

    def stations_behind_nose(self) -> tuple[BodyStation, ...]:
        """Sections from the base of the nose to the flat base, joined by straight lines.

        They are exact, except along the curved part of a smooth tail.
        """
        stations = [BodyStation(x, radius, 0.0) for x, radius in self.front_corners]
        if self.tail_length:
            shares = [1.0]
            if self.tail_type == "smooth":
                shares = [TAIL_CURVE * k / _TAIL_CELLS for k in range(1, _TAIL_CELLS + 1)] + [1.0]
            stations += [self.tail_station(share) for share in shares]
        return tuple(stations)

    def tail_station(self, share: float) -> BodyStation:
        """Section at a share of the length of the tail, 0 at its start and 1 at the base."""
        done = self._tail_progress(share)
        return BodyStation(
            x=self.tail_start + share * self.tail_length,
            radius=self.radius + done * (self.tail_radius - self.radius),
            height=done * self.tail_rise,
        )

    def _tail_progress(self, share: float) -> float:
        """Share of the taper and of the rise that is done at a share of the tail length."""
        if self.tail_type == "conical":
            return share
        slope = 1.0 / (1.0 - TAIL_CURVE / 2.0)
        if share < TAIL_CURVE:
            return slope * share**2 / (2.0 * TAIL_CURVE)
        return slope * (share - TAIL_CURVE / 2.0)

    def height_at(self, x: float) -> float:
        """Height of the center of the section at a station above the axis [m]."""
        if x <= self.tail_start or not self.tail_length:
            return 0.0
        return self.tail_station(min((x - self.tail_start) / self.tail_length, 1.0)).height

    def distance_from_center(self, point: npt.NDArray[np.float64]) -> float:
        """Distance of a point of the vehicle from the center of the body's section there [m]."""
        x, y, z = self.nose_tip
        return math.hypot(point[1] - y, point[2] - z - self.height_at(float(point[0]) - x))

    @property
    def ogive_radius(self) -> float:
        """Radius of the arc of a tangent ogive nose [m]."""
        return (self.nose_radius**2 + self.nose_length**2) / (2.0 * self.nose_radius)

    def radius_at(self, x: float) -> float:
        """Body radius at a station [m]; zero ahead of the nose and behind the base."""
        if not 0.0 <= x <= self.length:
            return 0.0
        if x > self.tail_start:
            return self.tail_station((x - self.tail_start) / self.tail_length).radius
        if x >= self.cylinder_start:
            return self.radius
        if x >= self.nose_length:
            fraction = (x - self.nose_length) / self.transition_length
            return self.nose_radius + fraction * (self.radius - self.nose_radius)
        if self.nose_type == "conical":
            return self.nose_radius * x / self.nose_length
        if self.nose_type == "ogive":
            rho = self.ogive_radius
            return math.sqrt(rho**2 - (self.nose_length - x) ** 2) + self.nose_radius - rho
        aft = 1.0 - x / self.nose_length
        return self.nose_radius * math.sqrt(1.0 - aft**2)

    @property
    def volume(self) -> float:
        """Enclosed volume [m^3]."""
        n, r, length = self.nose_radius, self.radius, self.nose_length
        cylinder = math.pi * r**2 * (self.tail_start - self.cylinder_start)
        cylinder += math.pi * self.transition_length * (n**2 + n * r + r**2) / 3.0
        cylinder += self._tail_volume
        if self.nose_type == "conical":
            return cylinder + math.pi * n**2 * length / 3.0
        if self.nose_type == "hemispherical":
            return cylinder + 2.0 * math.pi * n**2 * length / 3.0
        rho = self.ogive_radius
        offset = rho - n
        # Integral of pi (sqrt(rho^2 - u^2) - offset)^2 for u from 0 to the nose length
        integral = (
            (rho**2 + offset**2) * length
            - length**3 / 3.0
            - offset * (length * math.sqrt(rho**2 - length**2) + rho**2 * math.asin(length / rho))
        )
        return cylinder + math.pi * integral

    @property
    def _tail_volume(self) -> float:
        """Volume of the tail cone, which its rise does not change [m^3]."""
        # Means of the taper and of its square over the length of the tail.
        first, second = 1.0 / 2.0, 1.0 / 3.0
        if self.tail_type == "smooth":
            c = TAIL_CURVE
            slope = 1.0 / (1.0 - c / 2.0)
            first = slope * (c**2 / 6.0 + (1.0 - c) / 2.0)
            second = slope**2 * (c**3 / 20.0 + ((1.0 - c / 2.0) ** 3 - (c / 2.0) ** 3) / 3.0)
        taper = self.radius - self.tail_radius
        mean_square = self.radius**2 - 2.0 * self.radius * taper * first + taper**2 * second
        return math.pi * self.tail_length * mean_square


def surface_stretch(
    radius_slope: npt.ArrayLike, height_slope: npt.ArrayLike, angle: npt.ArrayLike
) -> npt.NDArray[np.float64]:
    """Surface of a body per unit of its length and of its circumference.

    Args:
        radius_slope: Growth of the radius per length.
        height_slope: Rise of the center per length.
        angle: Position around the section, from its top [rad].
    """
    slope = np.asarray(radius_slope) + np.asarray(height_slope) * np.cos(np.asarray(angle))
    return np.sqrt(1.0 + slope**2)


@dataclass(frozen=True)
class Panel:
    """One fin, or a wing half between two of its stations.

    Attributes:
        surface: Component name.
        is_wing: Whether it belongs to a wing, placed by its own root, instead of to a fin
            set on the body surface.
        angle: Direction from root to tip around x, from up toward starboard.
        root_le: Axial position of the root leading edge.
        root_offset: Distance of the root section from the origin.
        root_chord: Root chord.
        tip_le: Axial position of the tip leading edge.
        tip_offset: Distance of the tip section from the origin.
        tip_chord: Tip chord.
        root_section: Section at the root.
        tip_section: Section at the tip.
        is_port: Whether it is the port half of a mirrored wing.
        origin_y: Lateral position that the offsets start from; 0 is the main body's axis.
        origin_z: Height that the offsets start from.
        root_incidence: Angle of the root chord to x, positive with the leading edge toward
            the upper side.
        tip_incidence: Angle of the tip chord to x.
        root_extension: Length by which the root goes on straight into the body it stands on.
        inner_fraction: Position of the root over the length of the whole wing half.
        outer_fraction: Position of the tip over the length of the whole wing half.
        root_miter: Angle by which the root section leans toward the tip on the upper side,
            so that it meets the panel inboard of it at another dihedral.
        tip_miter: The same angle at the tip, for the panel outboard of it.
    """

    surface: str
    is_wing: bool
    angle: Degrees
    root_le: Meters
    root_offset: Meters
    root_chord: Meters
    tip_le: Meters
    tip_offset: Meters
    tip_chord: Meters
    root_section: Section
    tip_section: Section
    is_port: bool = False
    origin_y: Meters = 0.0
    origin_z: Meters = 0.0
    root_incidence: Degrees = 0.0
    tip_incidence: Degrees = 0.0
    root_extension: Meters = 0.0
    inner_fraction: Dimensionless = 0.0
    outer_fraction: Dimensionless = 1.0
    root_miter: Degrees = 0.0
    tip_miter: Degrees = 0.0

    @property
    def is_innermost(self) -> bool:
        """Whether its root is that of the wing or fin."""
        return self.inner_fraction == 0.0

    @property
    def is_outermost(self) -> bool:
        """Whether its tip is that of the wing or fin."""
        return self.outer_fraction == 1.0

    @property
    def starts_on_centerline(self) -> bool:
        """Whether its root meets that of the other half in the symmetry plane."""
        return (
            self.is_wing
            and self.is_innermost
            and self.origin_y == 0.0
            and abs(self.span_direction[1]) > _ANGLE_TOLERANCE
        )

    def place(
        self,
        outline: npt.ArrayLike,
        *,
        leading_edge: float,
        offset: float,
        chord: float,
        incidence: float,
        miter: float = 0.0,
    ) -> npt.NDArray[np.float64]:
        """Points of a section of the panel on the vehicle.

        Args:
            outline: Points (n, 2) of the section at unit chord: aft, and to the upper side.
            leading_edge: Axial position of the leading edge [m].
            offset: Distance of the section along the span from the panel's origin [m].
            chord: Chord [m].
            incidence: Angle of the chord to x, about the leading edge [deg].
            miter: Angle by which the section leans toward the tip on the upper side [deg].

        Returns:
            The points (n, 3) [m].
        """
        aft, up = np.asarray(outline, dtype=float).T[:, :, None] * chord
        angle = math.radians(incidence)
        height = up * math.cos(angle) - aft * math.sin(angle)
        offset = offset + height * math.tan(math.radians(miter))
        axis, normal = np.array([1.0, 0.0, 0.0]), np.array(self.normal)
        start = np.array([leading_edge, self.origin_y, self.origin_z])
        return np.asarray(
            start
            + offset * np.array(self.span_direction)
            + aft * (math.cos(angle) * axis - math.sin(angle) * normal)
            + up * (math.sin(angle) * axis + math.cos(angle) * normal)
        )

    def root_points(self, outline: npt.ArrayLike) -> npt.NDArray[np.float64]:
        """Points (n, 3) of the root section, for its outline (n, 2) at unit chord [m]."""
        return self.place(
            outline,
            leading_edge=self.root_le,
            offset=self.root_offset,
            chord=self.root_chord,
            incidence=self.root_incidence,
            miter=self.root_miter,
        )

    def tip_points(self, outline: npt.ArrayLike) -> npt.NDArray[np.float64]:
        """Points (n, 3) of the tip section, for its outline (n, 2) at unit chord [m]."""
        return self.place(
            outline,
            leading_edge=self.tip_le,
            offset=self.tip_offset,
            chord=self.tip_chord,
            incidence=self.tip_incidence,
            miter=self.tip_miter,
        )

    @property
    def root_thickness(self) -> float:
        """Largest thickness of the root section [m]."""
        return self.root_section.thickness_to_chord * self.root_chord

    @property
    def mean_chord(self) -> float:
        """Mean of the root and tip chords [m]."""
        return (self.root_chord + self.tip_chord) / 2.0

    @property
    def span_direction(self) -> tuple[float, float, float]:
        """Unit vector from root to tip."""
        angle = math.radians(self.angle)
        return (0.0, math.sin(angle), math.cos(angle))

    @property
    def normal(self) -> tuple[float, float, float]:
        """Unit vector through the upper side of the section: up for a wing.

        It points to port for a vertical fin, and the port half of a wing mirrors the other.
        """
        angle = math.radians(self.angle)
        sign = -1.0 if self.is_port else 1.0
        return (0.0, -sign * math.cos(angle), sign * math.sin(angle))


def _mirrors(panel: Panel, other: Panel) -> bool:
    """Whether the plane y = 0 mirrors one panel onto the other."""
    turned = math.remainder(other.angle + panel.angle, 360.0)
    return (
        other.surface == panel.surface
        and math.isclose(turned, 0.0, abs_tol=_ANGLE_TOLERANCE)
        and math.isclose(other.origin_y, -panel.origin_y, abs_tol=_LENGTH_TOLERANCE)
        # The upper sides mirror each other only on the two halves of a wing.
        and (
            other.is_port != panel.is_port
            or (panel.root_section.is_symmetric and panel.root_incidence == panel.tip_incidence == 0.0)
        )
    )


@dataclass(frozen=True)
class OuterShape:
    """Bodies and panels of a vehicle.

    Attributes:
        vehicle: Vehicle name.
        body: Main body; its nose tip is the origin.
        panels: Fins and wing halves.
        left_out: Lifting surfaces that are not part of the shape.
        assumptions: Choices made where the vehicle leaves the shape open.
        attached: Pods, booms and nacelles beside the main body, one per body of a pair.
    """

    vehicle: str
    body: BodyShape
    panels: tuple[Panel, ...]
    left_out: tuple[str, ...]
    assumptions: tuple[str, ...]
    attached: tuple[BodyShape, ...] = ()

    @property
    def bodies(self) -> tuple[BodyShape, ...]:
        """The main body and the attached ones."""
        return (self.body, *self.attached)

    @property
    def length(self) -> float:
        """Distance from the nose tip to the aftmost base of a body [m]."""
        return max(body.nose_tip[0] + body.length for body in self.bodies)

    @property
    def has_symmetry_plane(self) -> bool:
        """Whether the plane y = 0 mirrors the shape onto itself."""
        positions = [(body.name, *body.nose_tip) for body in self.bodies]
        return all((name, x, -y, z) in positions for name, x, y, z in positions) and all(
            any(_mirrors(panel, other) for other in self.panels) for panel in self.panels
        )

    @property
    def max_radius(self) -> float:
        """Largest distance of the shape from the axis, to mid-thickness of the tips [m]."""
        ends = [
            math.hypot(
                panel.origin_y + offset * panel.span_direction[1],
                panel.origin_z + offset * panel.span_direction[2],
            )
            for panel in self.panels
            for offset in (panel.root_offset, panel.tip_offset)
        ]
        return max([math.hypot(*body.nose_tip[1:]) + body.reach for body in self.bodies] + ends)


def default_fin_roll(count: int) -> float:
    """Angle of the first fin from up [deg] that is symmetric about y = 0.

    An even set has no fin in the symmetry plane (a cross for four fins); an odd set has
    its first fin up.
    """
    return 180.0 / count if count % 2 == 0 else 0.0


def body_shape(name: str, body: AnyBodyComponent) -> tuple[BodyShape, list[str]]:
    """Resolve the shape of a body.

    Args:
        name: Component name.
        body: Axisymmetric body.

    Returns:
        The shape and the assumptions made.

    Raises:
        ValueError: If the nose is missing a length or does not fit the body.
    """
    assumptions: list[str] = []
    radius = body.diameter / 2.0
    nose_radius = radius if body.nose_diameter is None else body.nose_diameter / 2.0
    nose_length = body.nose_length
    if nose_length is None:
        if body.nose_type != "hemispherical":
            raise ValueError(f"Set nose_length on body '{name}': an {body.nose_type} nose needs it.")
        nose_length = nose_radius
    tail_length, transition_length = body.tail_length or 0.0, body.transition_length or 0.0
    if nose_length >= body.length:
        raise ValueError(f"Body '{name}': the nose ({nose_length:g} m) is as long as the body.")
    if nose_length + transition_length + tail_length >= body.length:
        raise ValueError(f"Body '{name}': the nose and the cones leave no room for the body.")
    if body.nose_type == "ogive" and nose_length < nose_radius:
        raise ValueError(
            f"Body '{name}': an ogive nose cannot be shorter than its base radius; use hemispherical."
        )
    if nose_radius < radius * (1.0 - _LENGTH_TOLERANCE) and not transition_length:
        assumptions.append(
            f"The nose of '{name}' is {2.0 * nose_radius:g} m wide at its base and the body "
            f"{body.diameter:g} m: the step between them is a flat ring. Set transition_length for "
            "a cone, or leave nose_diameter empty for a smooth body."
        )
    if body.nose_type == "hemispherical" and not math.isclose(nose_length, nose_radius, rel_tol=0.01):
        assumptions.append(f"The hemispherical nose is a half ellipsoid {nose_length:g} m long.")
    if body.max_diameter is not None and body.max_diameter > body.diameter * 1.01:
        assumptions.append(
            f"max_diameter {body.max_diameter:g} m has no position: the body keeps {body.diameter:g} m."
        )
    if body.total_length is not None and body.total_length > body.length * 1.01:
        assumptions.append(
            f"Protrusions up to total_length {body.total_length:g} m are left out: "
            f"the body ends at {body.length:g} m."
        )
    shape = BodyShape(
        name,
        body.length,
        radius,
        body.nose_type,
        nose_length,
        nose_radius,
        tail_length=tail_length,
        tail_radius=(body.tail_diameter or 0.0) / 2.0,
        tail_type=body.tail_type,
        tail_rise=body.tail_rise,
        transition_length=transition_length,
        nose_tip=(body.x_from_nose, body.y, body.z),
    )
    return shape, assumptions


def _attached_bodies(
    vehicle: BaseVehicleConfig, main_name: str, assumptions: list[str]
) -> tuple[BodyShape, ...]:
    """Shapes of the bodies beside the main one, two for a mirrored pair."""
    shapes: list[BodyShape] = []
    for name, body in vehicle.bodies.items():
        if name == main_name:
            continue
        if body.is_at_origin:
            assumptions.append(
                f"Body '{name}' is in the same place as '{main_name}': it is left out."
            )
            continue
        shape, notes = body_shape(name, body)
        assumptions += notes
        shapes.append(shape)
        if body.mirrored:
            shapes.append(replace(shape, nose_tip=(body.x_from_nose, -body.y, body.z)))
    return tuple(shapes)


def _tip_chord(name: str, root_chord: float, tip_chord: float, assumptions: list[str]) -> float:
    """Tip chord, cut off to a meshable length where it is pointed."""
    smallest = MIN_TIP_CHORD_RATIO * root_chord
    if tip_chord >= smallest:
        return tip_chord
    assumptions.append(f"The pointed tip of '{name}' is cut off to a {smallest:.3g} m chord.")
    return smallest


def _fin_panels(
    name: str,
    fins: AnyAeroComponent,
    body: BodyShape,
    fin_roll: float | None,
    thickness_ratio: float,
    assumptions: list[str],
) -> list[Panel]:
    """Panels of one fin set."""
    assert isinstance(fins, FIN_COMPONENTS)
    if fins.chord_root is None or fins.chord_tip is None:
        raise ValueError(f"Set chord_root and chord_tip on fin set '{name}'.")
    root_le = fins.root_le_from_nose
    if root_le is None:
        root_le = body.length - fins.chord_root
        assumptions.append(
            f"Fin set '{name}' has no root_le_from_nose: placed flush with the aft end."
        )
    if not 0.0 <= root_le < body.length:
        raise ValueError(
            f"Fin set '{name}': root leading edge at {root_le:g} m is outside the body "
            f"(0 to {body.length:g} m)."
        )
    if root_le < body.nose_length:
        assumptions.append(
            f"Fin set '{name}' starts on the nose: its root is extended straight to the nose surface."
        )
    elif root_le < body.cylinder_start and not body.has_even_radius:
        assumptions.append(
            f"Fin set '{name}' starts on the transition behind the nose: its span is measured from "
            "the full body radius, and its root is extended straight to the surface."
        )
    if root_le + fins.chord_root > body.tail_start + 1e-6 and body.tail_length:
        assumptions.append(
            f"Fin set '{name}' reaches over the tail cone: its span is measured from the full "
            "body radius, and its root is extended straight to the surface."
        )
        if body.tail_rise:
            assumptions.append(
                f"The fins of '{name}' stand around the body axis, not around the raised tail."
            )
    overhang = root_le + fins.chord_root - body.length
    if overhang > 1e-6:
        assumptions.append(f"The roots of '{name}' reach {overhang:.3g} m behind the base.")
    if fins.airfoil is not None:
        section = section_from_airfoil(fins.airfoil)
    else:
        ratio = fins.thickness_ratio
        if ratio is None:
            ratio = thickness_ratio
            assumptions.append(
                f"Fin set '{name}' has no airfoil or thickness_ratio: a {ratio:.1%} thick double "
                "wedge is assumed."
            )
        section = double_wedge(ratio)
    roll = default_fin_roll(fins.count) if fin_roll is None else fin_roll
    tip_chord = _tip_chord(name, fins.chord_root, fins.chord_tip, assumptions)
    return [
        Panel(
            surface=name,
            is_wing=False,
            angle=(roll + k * 360.0 / fins.count) % 360.0,
            root_le=root_le,
            root_offset=body.radius,
            root_chord=fins.chord_root,
            tip_le=root_le + fins.span * math.tan(math.radians(fins.sweep)),
            tip_offset=body.radius + fins.span,
            tip_chord=tip_chord,
            root_section=section,
            tip_section=section,
        )
        for k in range(fins.count)
    ]


def _wing_panels(
    name: str, wing: AnyAeroComponent, assumptions: list[str]
) -> list[Panel]:
    """Panels of the two halves of a wing, or of the only half of an unmirrored one."""
    assert not isinstance(wing, FIN_COMPONENTS)
    assert wing.root_le_from_nose is not None
    *inner, tip = wing.stations
    tip_chord = _tip_chord(name, inner[0].chord, tip.chord, assumptions)
    # A cut-off tip keeps the quarter-chord line.
    tip = replace(tip, chord=tip_chord, le_offset=tip.le_offset - 0.25 * (tip_chord - tip.chord))
    stations = (*inner, tip)
    if wing.mirrored and wing.root_z == wing.incidence == 0.0 and not any(s.twist for s in stations):
        assumptions.append(f"Wing '{name}' is mounted at mid-height without twist or incidence.")
    sections = [section_from_airfoil(station.airfoil) for station in stations]
    # Half of the change of dihedral at every station, so that both panels end in one plane.
    miters = [0.0, *((b.dihedral - a.dihedral) / 2.0 for a, b in itertools.pairwise(inner)), 0.0]
    return [
        Panel(
            surface=name,
            is_wing=True,
            angle=-(90.0 - start.dihedral) if is_port else 90.0 - start.dihedral,
            root_le=wing.root_le_from_nose + start.le_offset,
            root_offset=0.0,
            root_chord=start.chord,
            tip_le=wing.root_le_from_nose + end.le_offset,
            tip_offset=(end.span_fraction - start.span_fraction) * wing.panel_span,
            tip_chord=end.chord,
            root_section=sections[index],
            tip_section=sections[index + 1],
            is_port=is_port,
            origin_y=(-1.0 if is_port else 1.0) * (wing.root_y + start.y_offset),
            origin_z=wing.root_z + start.z_offset,
            root_incidence=wing.incidence + start.twist,
            tip_incidence=wing.incidence + end.twist,
            inner_fraction=start.span_fraction,
            outer_fraction=end.span_fraction,
            root_miter=miters[index],
            tip_miter=-miters[index + 1],
        )
        for is_port in ((False, True) if wing.mirrored else (False,))
        for index, (start, end) in enumerate(itertools.pairwise(stations))
    ]


def _root_extension(panel: Panel, bodies: tuple[BodyShape, ...]) -> tuple[float, BodyShape | None]:
    """How far a wing root must go on inward to start inside the body it stands on.

    A flat root on a round body would touch it along a line only.

    Returns:
        The length [m], and the body if there is a gap between it and the root.
    """
    if panel.starts_on_centerline or not panel.is_innermost:
        return 0.0, None
    middle = panel.root_points([[0.5, 0.0]])[0]
    inward = -np.array(panel.span_direction)
    for body in bodies:
        x0, y0, z0 = body.nose_tip
        radius = body.radius_at(float(middle[0]) - x0)
        center = np.array([middle[0], y0, z0 + body.height_at(float(middle[0]) - x0)])
        distance = float(np.linalg.norm(middle - center))
        if not _ROOT_CORE * radius < distance <= (1.0 + _ROOT_GAP) * radius:
            continue
        nearest = float((center - middle) @ inward)
        missed = math.sqrt(max(distance**2 - nearest**2, 0.0))
        if nearest <= 0.0 or missed >= _ROOT_CORE * radius:
            continue
        length = nearest - math.sqrt((_ROOT_CORE * radius) ** 2 - missed**2)
        return length, body if distance > radius * (1.0 + 1e-6) else None
    return 0.0, None


def outer_shape_from_vehicle(
    vehicle: BaseVehicleConfig,
    *,
    body_name: str | None = None,
    surfaces: tuple[str, ...] | None = None,
    fin_roll: float | None = None,
    fin_thickness_ratio: float = 0.04,
) -> OuterShape:
    """Resolve the outer shape of a vehicle.

    Every fin set takes part; at most one may lack ``root_le_from_nose``, which places it
    flush with the aft end. A wing without ``root_le_from_nose`` is left out. Fin sets are on
    the main body; every body with a position of its own is attached to it.

    Args:
        vehicle: Vehicle with an axisymmetric body at the origin.
        body_name: Main body, if several are at the origin.
        surfaces: Lifting surfaces to include. Defaults to every one that is placed.
        fin_roll: Angle of the first fin of every set from up [deg]. Defaults to
            :func:`default_fin_roll`.
        fin_thickness_ratio: Thickness over chord of fins with neither an airfoil nor a
            ``thickness_ratio``.

    Returns:
        The shape.

    Raises:
        KeyError: If ``surfaces`` names an unknown component.
        TypeError: If ``surfaces`` names a component that is not a lifting surface.
        ValueError: If a component lacks data the shape needs.
    """
    name, body = vehicle.main_body(body_name)
    shape, assumptions = body_shape(name, body)
    attached = _attached_bodies(vehicle, name, assumptions)

    available = vehicle.get_components_by_type(AERO_COMPONENTS)
    chosen = {
        key: vehicle.get_component(key, expected_type=AERO_COMPONENTS)
        for key in (available if surfaces is None else surfaces)
    }
    unplaced_fins = sorted(
        key
        for key, component in chosen.items()
        if isinstance(component, FIN_COMPONENTS) and component.root_le_from_nose is None
    )
    if len(unplaced_fins) > 1:
        raise ValueError(
            f"Set root_le_from_nose on fin sets {', '.join(unplaced_fins)}: only one fin set can "
            "default to the aft end of the body."
        )

    panels: list[Panel] = []
    left_out = [key for key in available if key not in chosen]
    for key, component in chosen.items():
        if isinstance(component, FIN_COMPONENTS):
            panels += _fin_panels(key, component, shape, fin_roll, fin_thickness_ratio, assumptions)
        elif component.root_le_from_nose is None:
            if surfaces is not None:
                raise ValueError(f"Set root_le_from_nose on wing '{key}' to place it on the body.")
            left_out.append(key)
            assumptions.append(f"Wing '{key}' has no root_le_from_nose: it is left out.")
        else:
            for panel in _wing_panels(key, component, assumptions):
                extension, below = _root_extension(panel, (shape, *attached))
                panels.append(replace(panel, root_extension=extension))
                if below is not None and not panel.is_port:
                    assumptions.append(
                        f"The root of '{key}' is off the surface of '{below.name}': it is extended "
                        "straight into it."
                    )
    return OuterShape(
        vehicle.name,
        shape,
        tuple(panels),
        tuple(sorted(left_out)),
        tuple(assumptions),
        attached,
    )
