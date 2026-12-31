"""Mass, center of gravity and inertia of the vehicle, built up from its parts.

A part without an ``inertia`` table gets a simple shape: bodies from :mod:`outer_shape`,
motors, turbojets and the fuel in tanks as cylinders, and fins and wings as thin plates. Axes: x aft from the
nose tip, y to starboard, z up.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from matplotlib.figure import Figure

from YAADO_Core.ComponentStore import (
    BODY_COMPONENTS,
    BOOSTER_COMPONENTS,
    CARGO_COMPONENTS,
    EQUIPMENT_COMPONENTS,
    FUEL_TANK_COMPONENTS,
    TURBOJET_COMPONENTS,
    AnyComponent,
    AnyFuelTankComponent,
    MassProperties,
)
from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.containers import (
    InertiaBuildupResults,
    LoadingCase,
    PartInertia,
)
from YAADO_Core.modules.airframe.outer_shape import (
    BodyShape,
    OuterShape,
    Panel,
    body_shape,
    outer_shape_from_vehicle,
    surface_stretch,
)

BodyFill = Literal["solid", "shell"]
BODY_FILLS: tuple[str, ...] = ("solid", "shell")

#: Tolerance of the mass balance between the parts, the body and the total, as a fraction.
BALANCE_TOLERANCE = 0.01

#: Difference between the given total center of gravity and the built one that is listed [m].
CG_AGREEMENT = 0.01

#: Positions [m] and products of inertia (per trace) below this are rounding noise.
ROUNDING = 1e-12

#: Cells per segment (nose, cylinder and tail cone) of the body integration.
BODY_CELLS = 2000
#: Points around each section of a shell.
BODY_SECTORS = 32

#: Fuel and propellant left in the loading cases, as fractions of what the vehicle starts with.
FUEL_FRACTIONS: tuple[tuple[str, float], ...] = (("full", 1.0), ("half fuel", 0.5), ("no fuel", 0.0))


@dataclass(frozen=True)
class Piece:
    """A rigid piece: its mass, center of gravity and inertia about that center.

    Attributes:
        mass: Mass [kg].
        cg: Center of gravity (x, y, z) [m].
        inertia: 3x3 inertia tensor about ``cg`` along the body axes [kg*m^2].
    """

    mass: float
    cg: np.ndarray
    inertia: np.ndarray


@dataclass(frozen=True)
class NamedPiece:
    """A piece of the vehicle, with the name and the shape its inertia came from.

    Attributes:
        name: Component name.
        shape: How its inertia was found.
        piece: Mass, center of gravity and inertia.
        consumable: Part of the mass that is propellant or fuel [kg].
        is_payload: Whether the vehicle can fly without it.
    """

    name: str
    shape: str
    piece: Piece
    consumable: float = 0.0
    is_payload: bool = False


@dataclass(frozen=True)
class MassBuild:
    """The vehicle at launch and at burnout, with the notes of the build.

    Attributes:
        body: Body shape, for the figure.
        parts: Named pieces at launch.
        burnout: Named pieces with the propellant and the fuel used up.
        launch: The whole vehicle at launch, about its total center of gravity.
        burnout_total: The whole vehicle at burnout.
        cases: The whole vehicle with less fuel, and without its payload.
        attached: Other bodies, for the figure.
        assumptions: Choices made where the vehicle leaves the inertia open.
    """

    body: BodyShape
    parts: tuple[NamedPiece, ...]
    burnout: tuple[NamedPiece, ...]
    launch: Piece
    burnout_total: Piece
    cases: tuple[LoadingCase, ...]
    attached: tuple[BodyShape, ...]
    assumptions: tuple[str, ...]


def point_piece(mass: float, cg: npt.ArrayLike) -> Piece:
    """A point mass, with no inertia about its own center."""
    return Piece(mass, np.asarray(cg, dtype=float), np.zeros((3, 3)))


def combine(pieces: Sequence[Piece]) -> Piece:
    """Sum of rigid pieces about their total center of gravity (parallel-axis rule).

    Raises:
        ValueError: If there are no pieces or their mass is not positive.
    """
    if not pieces:
        raise ValueError("No part has a mass: the inertia buildup needs at least one.")
    mass = sum(piece.mass for piece in pieces)
    if mass <= 0.0:
        raise ValueError(f"The total mass must be positive, got {mass:g} kg.")
    cg = np.sum([piece.mass * piece.cg for piece in pieces], axis=0) / mass
    inertia = np.zeros((3, 3))
    for piece in pieces:
        d = piece.cg - cg
        inertia += piece.inertia + piece.mass * (float(d @ d) * np.eye(3) - np.outer(d, d))
    return Piece(mass, cg, inertia)


def cylinder_inertia(mass: float, length: float, diameter: float) -> np.ndarray:
    """Inertia of a uniform solid cylinder along x, about its center [kg*m^2]."""
    radius_sq = (diameter / 2.0) ** 2
    transverse = mass * (3.0 * radius_sq + length**2) / 12.0
    return np.diag([mass * radius_sq / 2.0, transverse, transverse])


@dataclass(frozen=True)
class _Slices:
    """Thin slices of a body per unit density: their centers, masses and own inertia."""

    x: np.ndarray
    z: np.ndarray
    mass: np.ndarray
    ixx: np.ndarray
    iyy: np.ndarray
    izz: np.ndarray


def _disks(
    x: np.ndarray, z: np.ndarray, radius: np.ndarray, mass: np.ndarray, thickness: np.ndarray
) -> _Slices:
    """Uniform disks across the body."""
    transverse = mass * (radius**2 / 4.0 + thickness**2 / 12.0)
    return _Slices(x, z, mass, mass * radius**2 / 2.0, transverse, transverse)


def _bands(
    x: np.ndarray, z: np.ndarray, radius: np.ndarray, mass: np.ndarray, turn: np.ndarray
) -> _Slices:
    """Bands of the surface, with the mass of each around the section at the angles ``turn``."""
    total = mass.sum(axis=1)
    # A rising tail has more surface on one side of the section than on the other.
    shift = radius * (mass * np.cos(turn)).sum(axis=1) / total
    sideways = radius**2 * (mass * np.sin(turn) ** 2).sum(axis=1)
    upward = radius**2 * (mass * np.cos(turn) ** 2).sum(axis=1) - total * shift**2
    return _Slices(x, z + shift, total, sideways + upward, upward, sideways)


def _flat_ring(x: float, z: float, outer: float, inner: float = 0.0) -> _Slices:
    """Thin flat ring across the body, or a disk without an inner radius."""
    mass = np.array([math.pi * (outer**2 - inner**2)])
    transverse = mass * (outer**2 + inner**2) / 4.0
    return _Slices(np.array([x]), np.array([z]), mass, 2.0 * transverse, transverse, transverse)


def _body_slices(shape: BodyShape, fill: BodyFill) -> list[_Slices]:
    """Slices of the body, one group for the nose, each cone and the cylinder.

    Solid: disks of the cross-section. Shell: bands of the surface, the flat base and,
    where the nose ends in a step, the flat ring there. The midpoint rule runs inside each
    group separately, so the kinks at the joints are never straddled.
    """
    slices: list[_Slices] = []
    turn = 2.0 * math.pi * np.arange(BODY_SECTORS) / BODY_SECTORS
    stations = [0.0, *(x for x, _ in shape.front_corners), shape.length]
    for start, end in itertools.pairwise(stations):
        if start == end:
            continue
        edges = np.linspace(start, end, BODY_CELLS + 1)
        mids = 0.5 * (edges[:-1] + edges[1:])
        dx = np.diff(edges)
        radii = np.array([shape.radius_at(float(x)) for x in mids])
        heights = np.array([shape.height_at(float(x)) for x in mids])
        if fill == "solid":
            slices.append(_disks(mids, heights, radii, math.pi * radii**2 * dx, dx))
            continue
        step = dx * 1e-3
        radius_slope, height_slope = (
            np.array([(at(float(x + h)) - at(float(x - h))) / (2.0 * h) for x, h in zip(mids, step)])
            for at in (shape.radius_at, shape.height_at)
        )
        stretch = surface_stretch(radius_slope[:, None], height_slope[:, None], turn)
        band = 2.0 * math.pi * radii * dx / BODY_SECTORS
        slices.append(_bands(mids, heights, radii, band[:, None] * stretch, turn))
    if fill == "shell":
        slices.append(_flat_ring(shape.length, shape.height_at(shape.length), shape.base_radius))
        if shape.transition_area > 0.0 and not shape.transition_length:
            slices.append(_flat_ring(shape.nose_length, 0.0, shape.radius, shape.nose_radius))
    return slices


def body_per_unit_mass(shape: BodyShape, fill: BodyFill) -> Piece:
    """The body as a piece of 1 kg, with its center of gravity measured from its nose tip."""
    slices = _body_slices(shape, fill)
    total = sum(float(item.mass.sum()) for item in slices)
    x = sum(float((item.mass * item.x).sum()) for item in slices) / total
    z = sum(float((item.mass * item.z).sum()) for item in slices) / total
    inertia = np.zeros((3, 3))
    for item in slices:
        dx, dz = item.x - x, item.z - z
        product = -float((item.mass * dx * dz).sum())
        inertia += np.array(
            [
                [float((item.ixx + item.mass * dz**2).sum()), 0.0, product],
                [0.0, float((item.iyy + item.mass * (dx**2 + dz**2)).sum()), 0.0],
                [product, 0.0, float((item.izz + item.mass * dx**2).sum())],
            ]
        )
    return Piece(1.0, np.array([x, 0.0, z]), inertia / total)


def polygon_moments(points: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    """Area, centroid and central second moments of a simple polygon.

    Exact for a polygon, by Green's theorem. The vertices may run either way round.

    Args:
        points: Vertices (n, 2) in order.

    Returns:
        The area, the centroid, and the 2x2 matrix of second moments about the centroid,
        integrated over the area (not per unit area).
    """
    x, y = points[:, 0], points[:, 1]
    xn, yn = np.roll(x, -1), np.roll(y, -1)
    cross = x * yn - xn * y
    if float(cross.sum()) < 0.0:
        return polygon_moments(points[::-1])
    area = 0.5 * float(cross.sum())
    cx = float((cross * (x + xn)).sum()) / (6.0 * area)
    cy = float((cross * (y + yn)).sum()) / (6.0 * area)
    ixx = float((cross * (x * x + x * xn + xn * xn)).sum()) / 12.0
    iyy = float((cross * (y * y + y * yn + yn * yn)).sum()) / 12.0
    ixy = float((cross * (x * yn + 2.0 * x * y + 2.0 * xn * yn + xn * y)).sum()) / 24.0
    second = np.array(
        [[ixx - area * cx * cx, ixy - area * cx * cy], [ixy - area * cx * cy, iyy - area * cy * cy]]
    )
    return area, np.array([cx, cy]), second


def panel_plate(panel: Panel, mass_per_area: float) -> Piece:
    """A fin or wing panel as a thin flat plate of uniform areal density.

    The plate is a trapezoid in the plane of the panel. Its points are
    ``x e_x + (root_offset + beta) s``, with ``s`` the span direction, ``beta`` the
    distance along it from the root and ``x`` the axial position. Incidence and twist are
    left out: they turn a chord by a few degrees.

    Args:
        panel: The panel.
        mass_per_area: Areal density [kg/m^2].

    Returns:
        The piece, with its own center of gravity and inertia about it.
    """
    span = panel.tip_offset - panel.root_offset
    polygon = np.array(
        [
            [0.0, panel.root_le],
            [span, panel.tip_le],
            [span, panel.tip_le + panel.tip_chord],
            [0.0, panel.root_le + panel.root_chord],
        ]
    )
    area, centroid, second = polygon_moments(polygon)
    mass = mass_per_area * area
    along_x = np.array([1.0, 0.0, 0.0])
    unit = np.array(panel.span_direction)
    m_xx = mass_per_area * second[1, 1]
    m_ss = mass_per_area * second[0, 0]
    m_xs = mass_per_area * second[0, 1]
    inertia = (m_xx + m_ss) * np.eye(3) - (
        m_xx * np.outer(along_x, along_x)
        + m_ss * np.outer(unit, unit)
        + m_xs * (np.outer(along_x, unit) + np.outer(unit, along_x))
    )
    cg = np.array(centroid[1] * along_x + (panel.root_offset + centroid[0]) * unit, dtype=float)
    return Piece(mass, cg + np.array([0.0, panel.origin_y, panel.origin_z]), inertia)


def bodies_piece(shapes: Sequence[BodyShape], mass: float, fill: BodyFill) -> Piece:
    """A pod or boom, or both of a mirrored pair, where the outer shape puts them."""
    share = mass / len(shapes)
    pieces: list[Piece] = []
    for shape in shapes:
        unit = body_per_unit_mass(shape, fill)
        pieces.append(Piece(share, np.array(shape.nose_tip) + unit.cg, share * unit.inertia))
    return combine(pieces)


def surface_piece(panels: Sequence[Panel], mass: float) -> Piece:
    """A fin set or wing: its panels as plates, sharing the mass by area."""
    areas = [panel_plate(panel, 1.0).mass for panel in panels]
    density = mass / sum(areas)
    return combine([panel_plate(panel, density) for panel in panels])


def _placed(piece: Piece, data: MassProperties) -> Piece:
    """The same piece with its center of gravity where the component puts it.

    An unset lateral position keeps the piece's own.
    """
    cg_y = piece.cg[1] if data.cg_y is None else data.cg_y
    cg_z = piece.cg[2] if data.cg_z is None else data.cg_z
    return Piece(piece.mass, np.array([data.cg_from_nose, cg_y, cg_z]), piece.inertia)


def _moments(piece: Piece) -> tuple[float, ...]:
    """Center of gravity, moments of inertia, and products as integrals of x*y dm etc.

    Rounding noise of a symmetric vehicle becomes zero.
    """
    tensor = piece.inertia
    cg = np.where(np.abs(piece.cg) < ROUNDING, 0.0, piece.cg)
    products = -np.array([tensor[0, 1], tensor[0, 2], tensor[1, 2]])
    products[np.abs(products) < ROUNDING * np.trace(tensor)] = 0.0
    return tuple(float(value) for value in (*cg, *np.diag(tensor), *products))


def _with_fuel(part: NamedPiece, fraction: float) -> NamedPiece | None:
    """The same part with a fraction of its fuel or propellant left, or None if nothing is.

    Its center of gravity stays, and its inertia shrinks with its mass.
    """
    mass = part.piece.mass - (1.0 - fraction) * part.consumable
    if mass <= 0.0:
        return None
    scaled = Piece(mass, part.piece.cg, part.piece.inertia * mass / part.piece.mass)
    return replace(part, piece=scaled)


def _loaded(parts: Sequence[NamedPiece], fraction: float, payload: bool) -> list[NamedPiece]:
    """The parts on board with a fraction of the fuel left, with or without the payload."""
    aboard = [_with_fuel(part, fraction) for part in parts if payload or not part.is_payload]
    return [part for part in aboard if part is not None]


def loading_cases(
    parts: Sequence[NamedPiece], chord: tuple[float, float] | None
) -> tuple[LoadingCase, ...]:
    """The vehicle with all, half and none of its fuel, each also without its payload.

    Args:
        parts: Every part, with full fuel.
        chord: Leading edge from the nose tip and length of the mean chord [m], if known.
    """
    fractions = FUEL_FRACTIONS if any(part.consumable for part in parts) else FUEL_FRACTIONS[:1]
    loads = (True, False) if any(part.is_payload for part in parts) else (True,)
    cases: list[LoadingCase] = []
    for payload, (label, fraction) in itertools.product(loads, fractions):
        aboard = _loaded(parts, fraction, payload)
        if not aboard:
            continue
        total = combine([part.piece for part in aboard])
        cg_x, _, cg_z, ixx, iyy, izz, _, ixz, _ = _moments(total)
        cases.append(
            LoadingCase(
                name=label if payload else f"{label}, no payload",
                fuel=fraction * sum(part.consumable for part in parts),
                mass=total.mass,
                cg_from_nose=cg_x,
                cg_z=cg_z,
                cg_chord_fraction=None if chord is None else (cg_x - chord[0]) / chord[1],
                ixx=ixx,
                iyy=iyy,
                izz=izz,
                ixz=ixz,
            )
        )
    return tuple(cases)


def _mean_chord(vehicle: BaseVehicleConfig) -> tuple[float, float] | None:
    """Leading edge from the nose tip and length of the reference wing's mean chord [m]."""
    if vehicle.reference_wing is None:
        return None
    _, wing = vehicle.reference_wing
    if wing.root_le_from_nose is None:
        return None
    return wing.root_le_from_nose + wing.mean_chord_le_offset, wing.mean_aerodynamic_chord


def build_mass(
    vehicle: BaseVehicleConfig,
    *,
    body_name: str | None = None,
    body_fill: BodyFill = "solid",
    components: str | None = None,
) -> MassBuild:
    """Build the mass, center of gravity and inertia of a vehicle from its parts.

    The parts keep their masses. The body closes the balance with the total mass and center
    of gravity in ``mass_properties``, unless its own mass already does (see :func:`_body_piece`).

    Args:
        vehicle: Vehicle with an axisymmetric body at the origin.
        body_name: Main body, if several are at the origin.
        body_fill: ``solid`` for a uniform solid of revolution, ``shell`` for a thin shell.
        components: Comma-separated parts to include. Defaults to every part, except the
            wings that :func:`outer_shape_from_vehicle` leaves out.

    Returns:
        The build, with the assumptions made.

    Raises:
        ValueError: If the parts are heavier than the total mass, a motor is lighter than
            its propellant, or a name is unknown.
    """
    body_key, body = vehicle.main_body(body_name)
    shape, body_notes = body_shape(body_key, body)
    outer = outer_shape_from_vehicle(vehicle, body_name=body_key)
    everything = vehicle.all_components()

    assumptions: list[str] = []
    chosen = _chosen_parts(everything, outer, components, assumptions)
    parts: list[NamedPiece] = []
    for key in chosen:
        component = everything[key]
        if key == body_key or isinstance(component, MassProperties):
            continue
        if isinstance(component, FUEL_TANK_COMPONENTS):
            parts.append(_fuel(key, component))
        if component.mass is None or component.mass.total_mass is None:
            assumptions.append(_no_mass_note(key, component))
            continue
        shapes: Sequence[Panel] | Sequence[BodyShape]
        if isinstance(component, BODY_COMPONENTS):
            shapes = [item for item in outer.attached if item.name == key]
            shapes = shapes or [body_shape(key, component)[0]]
        else:
            shapes = [panel for panel in outer.panels if panel.surface == key]
        mass = component.mass.total_mass
        parts.append(_part(key, component, component.mass, mass, shapes, body_fill, assumptions))

    if body_key in chosen:
        body_piece = _body_piece(vehicle, shape, body.mass, body_fill, parts, assumptions)
        if body_piece is not None:
            parts.insert(0, body_piece)
            assumptions += body_notes
    elif vehicle.total_mass is not None:
        assumptions.append(
            f"The body is not in the list of parts: the total is their sum, not the "
            f"{vehicle.total_mass:g} kg of the vehicle."
        )

    burnout = _loaded(parts, 0.0, payload=True)
    if not burnout:
        raise ValueError("Only fuel has a mass: give the body or the vehicle one.")
    return MassBuild(
        body=shape,
        parts=tuple(parts),
        burnout=tuple(burnout),
        launch=combine([part.piece for part in parts]),
        burnout_total=combine([part.piece for part in burnout]),
        cases=loading_cases(parts, _mean_chord(vehicle)),
        attached=outer.attached,
        assumptions=tuple(assumptions),
    )


def _chosen_parts(
    everything: dict[str, AnyComponent],
    outer: OuterShape,
    components: str | None,
    assumptions: list[str],
) -> list[str]:
    """Names of the parts to include: the given ones, or all that the outer shape places."""
    given = list(dict.fromkeys(name.strip() for name in (components or "").split(",") if name.strip()))
    unknown = [name for name in given if name not in everything]
    if unknown:
        raise ValueError(f"Unknown parts: {', '.join(unknown)}. Available: {', '.join(everything)}.")
    if given:
        return given
    assumptions += [
        f"'{name}' is left out: it duplicates the fins, or has no root_le_from_nose."
        for name in outer.left_out
    ]
    return [name for name in everything if name not in outer.left_out]


def _no_mass_note(key: str, component: AnyComponent) -> str:
    """What it means for the buildup that a part has no mass."""
    if isinstance(component, FUEL_TANK_COMPONENTS):
        return f"The empty tank '{key}' has no mass of its own, so only its fuel counts."
    note = f"'{key}' has no mass of its own, so it is left out."
    if isinstance(component, BOOSTER_COMPONENTS):
        note += f" Its {component.propellant_mass:g} kg of propellant are still on board at burnout."
    return note


def _fuel(key: str, tank: AnyFuelTankComponent) -> NamedPiece:
    """The fuel of a full tank."""
    size = _cylinder_size(tank)
    inertia = np.zeros((3, 3)) if size is None else cylinder_inertia(tank.fuel_mass, *size)
    piece = Piece(tank.fuel_mass, np.array([tank.cg_from_nose, tank.cg_y, tank.cg_z]), inertia)
    shape = "point mass" if size is None else "uniform cylinder"
    return NamedPiece(f"{key} fuel", shape, piece, consumable=tank.fuel_mass)


def _part(
    key: str,
    component: AnyComponent,
    data: MassProperties,
    mass: float,
    shapes: Sequence[Panel] | Sequence[BodyShape],
    fill: BodyFill,
    assumptions: list[str],
) -> NamedPiece:
    """Piece of one part that is not the main body.

    Raises:
        ValueError: If a motor is not heavier than its propellant.
    """
    size = _cylinder_size(component)
    panels = [shape for shape in shapes if isinstance(shape, Panel)]
    bodies = [shape for shape in shapes if isinstance(shape, BodyShape)]
    if panels:
        shape, piece = "thin plates", surface_piece(panels, mass)
    elif bodies:
        shape, piece = f"{fill} of revolution", bodies_piece(bodies, mass, fill)
    elif size is not None:
        shape = "uniform cylinder"
        piece = Piece(mass, np.zeros(3), cylinder_inertia(mass, *size))
    else:
        shape, piece = "point mass", point_piece(mass, np.zeros(3))
        if data.inertia is None and not isinstance(component, EQUIPMENT_COMPONENTS):
            assumptions.append(f"'{key}' has no size or inertia in the vehicle: it is a point mass.")
    if data.inertia is not None:
        shape, piece = "given inertia", replace(piece, inertia=data.inertia.matrix)
    propellant = component.propellant_mass if isinstance(component, BOOSTER_COMPONENTS) else 0.0
    if propellant >= mass:
        raise ValueError(
            f"'{key}': propellant_mass {propellant:g} kg is not less than its mass {mass:g} kg."
        )
    is_payload = isinstance(component, CARGO_COMPONENTS) and component.is_payload
    return NamedPiece(key, shape, _placed(piece, data), propellant, is_payload)


def _cylinder_size(component: AnyComponent) -> tuple[float, float] | None:
    """Length and diameter of a motor, turbojet or tank that has them, else None."""
    length: float | None = None
    diameter: float | None = None
    if isinstance(component, BOOSTER_COMPONENTS):
        length, diameter = component.casing_length, component.casing_diameter
    elif isinstance(component, (*TURBOJET_COMPONENTS, *FUEL_TANK_COMPONENTS)):
        length, diameter = component.length, component.diameter
    return None if length is None or diameter is None else (length, diameter)


def _body_piece(
    vehicle: BaseVehicleConfig,
    shape: BodyShape,
    data: MassProperties | None,
    fill: BodyFill,
    parts: Sequence[NamedPiece],
    assumptions: list[str],
) -> NamedPiece | None:
    """Piece of the body, or None if neither it nor the vehicle has a mass.

    If the body's own mass and the parts add up to the total within
    :data:`BALANCE_TOLERANCE`, or there is no total, the body keeps its own data. Otherwise
    it takes the mass that is left, and its center of gravity moves to where the total one
    is the given one, if that point is inside the body.

    Raises:
        ValueError: If the parts leave no mass for the body.
    """
    target, total = vehicle.mass_properties, vehicle.total_mass
    own_mass = None if data is None else data.total_mass
    parts_mass = sum(part.piece.mass for part in parts)
    unit = body_per_unit_mass(shape, fill)
    centroid = float(unit.cg[0])
    name = "uniform solid of revolution" if fill == "solid" else "thin shell of revolution"

    if data is not None and own_mass is not None and (
        total is None or abs(parts_mass + own_mass - total) <= BALANCE_TOLERANCE * total
    ):
        if data.inertia is not None:
            piece, name = Piece(own_mass, unit.cg, data.inertia.matrix), "given inertia"
        else:
            piece = Piece(own_mass, unit.cg, own_mass * unit.inertia)
        body = NamedPiece(shape.name, name, _placed(piece, data))
        reached = float(combine([part.piece for part in (body, *parts)]).cg[0])
        if target is not None and abs(reached - target.cg_from_nose) > CG_AGREEMENT:
            assumptions.append(
                f"The parts give a total center of gravity of {reached:.3g} m, not the "
                f"{target.cg_from_nose:.3g} m of mass_properties."
            )
        return body
    if target is None or total is None:
        assumptions.append("Neither the body nor the vehicle has a mass: the body is left out.")
        return None

    mass = total - parts_mass
    if mass <= 0.0:
        raise ValueError(
            f"The parts add up to {parts_mass:g} kg, which leaves nothing of the vehicle's "
            f"{total:g} kg for the body: check their masses and mass_properties."
        )
    # The body holds the moment that the parts leave of the total one, along each given axis.
    offsets = [(part.piece.mass, part.piece.cg) for part in parts]
    cg = unit.cg.copy()
    for axis, wanted in enumerate((target.cg_from_nose, target.cg_y, target.cg_z)):
        if wanted is not None:
            cg[axis] = (total * wanted - sum(m * position[axis] for m, position in offsets)) / mass
    replaced = "" if own_mass is None else f", not its own {own_mass:g} kg"
    note = f"The body takes the {mass:g} kg that the parts leave of the {total:g} kg{replaced}."
    if 0.0 <= cg[0] <= shape.length:
        note += (
            f" Its center of gravity is set to {cg[0]:.3g} m to give the total one "
            f"(the center of its shape is at {centroid:.3g} m), but its inertia is still that "
            "of the uniform shape."
        )
    else:
        reached = target.cg_from_nose + mass * (centroid - cg[0]) / total
        cg[0] = centroid
        note += (
            f" No position inside the body gives the total center of gravity of "
            f"{target.cg_from_nose:.3g} m, "
            f"so the body keeps the center of its shape and the total is {reached:.3g} m."
        )
    if data is not None and data.inertia is not None:
        note += " Its given inertia belongs to another mass, so its shape is used."
    assumptions.append(note)
    return NamedPiece(shape.name, name, Piece(mass, cg, mass * unit.inertia))


def _part_row(item: NamedPiece) -> PartInertia:
    """Typed row of one piece for the results."""
    cg_x, cg_y, cg_z, ixx, iyy, izz, *_ = _moments(item.piece)
    return PartInertia(
        name=item.name,
        shape=item.shape,
        mass=float(item.piece.mass),
        cg_x=cg_x,
        cg_y=cg_y,
        cg_z=cg_z,
        ixx=ixx,
        iyy=iyy,
        izz=izz,
    )


def results_from_build(name: str, fidelity: FidelityLevel, build: MassBuild) -> InertiaBuildupResults:
    """Typed results of a build."""
    launch = _moments(build.launch)
    burnout = _moments(build.burnout_total)
    return InertiaBuildupResults(
        name=name,
        fidelity=fidelity,
        body=build.body,
        attached=build.attached,
        total_mass=build.launch.mass,
        cg_from_nose=launch[0],
        cg_y=launch[1],
        cg_z=launch[2],
        ixx=launch[3],
        iyy=launch[4],
        izz=launch[5],
        ixy=launch[6],
        ixz=launch[7],
        iyz=launch[8],
        radius_of_gyration_pitch=math.sqrt(launch[4] / build.launch.mass),
        burnout_total_mass=build.burnout_total.mass,
        burnout_cg_from_nose=burnout[0],
        burnout_cg_y=burnout[1],
        burnout_cg_z=burnout[2],
        burnout_ixx=burnout[3],
        burnout_iyy=burnout[4],
        burnout_izz=burnout[5],
        burnout_ixy=burnout[6],
        burnout_ixz=burnout[7],
        burnout_iyz=burnout[8],
        parts=tuple(_part_row(item) for item in build.parts),
        cases=build.cases,
        assumptions=build.assumptions,
    )


def format_parts_csv(results: InertiaBuildupResults) -> str:
    """CSV text of the parts at launch."""
    lines = ["name,shape,mass_kg,cg_x_m,cg_y_m,cg_z_m,ixx_kgm2,iyy_kgm2,izz_kgm2"]
    for part in results.parts:
        lines.append(
            f"{part.name},{part.shape},{part.mass:.9g},{part.cg_x:.9g},{part.cg_y:.9g},"
            f"{part.cg_z:.9g},{part.ixx:.9g},{part.iyy:.9g},{part.izz:.9g}"
        )
    return "\n".join(lines) + "\n"


def format_cases_csv(results: InertiaBuildupResults) -> str:
    """CSV text of the loading cases."""
    lines = ["case,fuel_kg,mass_kg,cg_x_m,cg_z_m,cg_mean_chord,ixx_kgm2,iyy_kgm2,izz_kgm2,ixz_kgm2"]
    for case in results.cases:
        chord = "" if case.cg_chord_fraction is None else f"{case.cg_chord_fraction:.9g}"
        lines.append(
            f'"{case.name}",{case.fuel:.9g},{case.mass:.9g},{case.cg_from_nose:.9g},{case.cg_z:.9g},'
            f"{chord},{case.ixx:.9g},{case.iyy:.9g},{case.izz:.9g},{case.ixz:.9g}"
        )
    return "\n".join(lines) + "\n"


def plot_cg_travel(results: InertiaBuildupResults) -> Figure:
    """Mass against the center of gravity as the fuel is used, with and without the payload.

    Args:
        results: Results of the buildup.

    Returns:
        The matplotlib Figure instance.
    """
    import matplotlib.pyplot as plt

    in_chords = all(case.cg_chord_fraction is not None for case in results.cases)
    fig, ax = plt.subplots(figsize=(6.4, 4.4))
    for label, marker, bare in (("with payload", "o", False), ("without payload", "s", True)):
        cases = [case for case in results.cases if case.name.endswith("no payload") == bare]
        if not cases:
            continue
        x = [
            100.0 * (case.cg_chord_fraction or 0.0) if in_chords else case.cg_from_nose
            for case in cases
        ]
        ax.plot(x, [case.mass for case in cases], marker=marker, lw=1.6, label=label)
        for position, case in zip(x, cases, strict=True):
            ax.annotate(
                case.name.removesuffix(", no payload"), (position, case.mass),
                xytext=(6, 5), textcoords="offset points", fontsize=8,
            )
    ax.set_xlabel(
        "Center of gravity [% of the mean chord]" if in_chords else "Center of gravity from nose tip [m]"
    )
    ax.set_ylabel("Mass [kg]")
    ax.set_title("Travel of the center of gravity")
    ax.margins(x=0.18, y=0.12)
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    return fig


def format_mass_properties_toml(results: InertiaBuildupResults) -> str:
    """A ``[mass_properties]`` table with the launch mass, CG and inertia, to paste into a vehicle."""
    return "\n".join(
        [
            "[mass_properties]",
            'type = "mass"',
            f"cg_from_nose = {results.cg_from_nose:.9g}",
            f"cg_y = {results.cg_y:.9g}",
            f"cg_z = {results.cg_z:.9g}",
            'cg_source = "Mass and inertia buildup (inertia_buildup)"',
            f"total_mass = {results.total_mass:.9g}",
            "",
            "[mass_properties.inertia]",
            'type = "inertia"',
            f"ixx = {results.ixx:.9g}",
            f"iyy = {results.iyy:.9g}",
            f"izz = {results.izz:.9g}",
            f"ixy = {results.ixy:.9g}",
            f"ixz = {results.ixz:.9g}",
            f"iyz = {results.iyz:.9g}",
            "",
        ]
    )


def plot_breakdown(results: InertiaBuildupResults) -> Figure:
    """Side view of the body with one marker per part at its center of gravity.

    Marker areas are proportional to mass. The total center of gravity is shown at launch
    and at burnout.

    Args:
        results: Results of the buildup.

    Returns:
        The matplotlib Figure instance.
    """
    import matplotlib.pyplot as plt
    from matplotlib.collections import PathCollection

    fig, ax = plt.subplots(figsize=(9.0, 3.6))
    for body in (results.body, *results.attached):
        x0, _, z0 = body.nose_tip
        x = np.linspace(0.0, body.length, 400)
        radius = np.array([body.radius_at(float(v)) for v in x])
        center = z0 + np.array([body.height_at(float(v)) for v in x])
        colors = ("0.88", "0.4") if body is results.body else ("0.93", "0.6")
        ax.fill_between(
            x0 + x, center - radius, center + radius, color=colors[0], edgecolor=colors[1], lw=1.0
        )
    largest = max(part.mass for part in results.parts)
    for part in results.parts:
        label = f"{part.name.replace('_', ' ')}, {part.mass:.4g} kg"
        size = 700.0 * part.mass / largest
        ax.scatter(part.cg_x, part.cg_z, s=size, alpha=0.65, lw=0, label=label)
    for state, x_cg, z_cg, marker in (
        ("launch", results.cg_from_nose, results.cg_z, "k+"),
        ("burnout", results.burnout_cg_from_nose, results.burnout_cg_z, "kx"),
    ):
        ax.plot(x_cg, z_cg, marker, ms=12, mew=1.8, label=f"total at {state}, {x_cg:.3f} m")
    ax.set_aspect("equal", adjustable="datalim")
    ax.set_xlabel("Distance from nose tip [m]")
    ax.set_ylabel("Height [m]")
    ax.set_title(f"Centers of gravity, marker area proportional to mass (total {results.total_mass:.4g} kg)")
    ax.grid(True, alpha=0.3)
    legend = fig.legend(fontsize=8, loc="lower center", ncols=4, frameon=False)
    for handle in legend.legend_handles[: len(results.parts)]:
        if isinstance(handle, PathCollection):
            handle.set_sizes([45.0])
    fig.tight_layout(rect=(0.0, 0.13, 1.0, 1.0))
    return fig


class InertiaBuildupAnalysis(BaseAnalysis[InertiaBuildupResults]):
    """Mass, center of gravity and inertia of the vehicle from its parts.

    Example:
        analysis = InertiaBuildupAnalysis()
        analysis.setup(vehicle, body_fill="solid")
        results = analysis.execute()
    """

    fidelity = FidelityLevel.LEVEL_0

    DEFAULT_BODY_FILL: ClassVar[str] = "solid"

    def __init__(self, name: str = "inertia_buildup") -> None:
        super().__init__(name)
        self._build: MassBuild | None = None

    @property
    def build(self) -> MassBuild:
        """Build bound by :meth:`setup`.

        Raises:
            RuntimeError: Before :meth:`setup`.
        """
        if self._build is None:
            raise RuntimeError(f"Analysis '{self.name}' has not been setup yet.")
        return self._build

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        body_name: str | None = None,
        body_fill: str = DEFAULT_BODY_FILL,
        components: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Build the mass, center of gravity and inertia from the parts.

        Args:
            vehicle: Vehicle with an axisymmetric body at the origin.
            body_name: Main body, if several are at the origin.
            body_fill: ``solid`` or ``shell``, for a body without an inertia table.
            components: Comma-separated parts to include. Blank takes every part.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            ValueError: If the body_fill is unknown or the parts cannot be balanced.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        if body_fill not in BODY_FILLS:
            raise ValueError(f"body_fill must be one of {BODY_FILLS}, got '{body_fill}'")
        build = build_mass(
            vehicle,
            body_name=body_name,
            body_fill=body_fill,  # type: ignore[arg-type]
            components=components,
        )
        self._build = build
        self.logger.info(
            "Built mass of vehicle '%s': %.3f kg, CG %.4f m, %d parts",
            vehicle.name,
            build.launch.mass,
            float(build.launch.cg[0]),
            len(build.parts),
        )
        for assumption in build.assumptions:
            self.logger.warning(assumption)

    def _compute(self, **kwargs: Any) -> InertiaBuildupResults:
        """Assemble the results from the build."""
        return results_from_build(self.name, self.fidelity, self.build)

    def validate_results(self, results: InertiaBuildupResults) -> bool:
        """Check finite values, positive masses and positive definite inertia.

        Args:
            results: Results produced by :meth:`execute`.

        Returns:
            True if all checks pass.
        """
        if not all(math.isfinite(value) for value in results.scalars().values()):
            return False
        if results.total_mass <= 0.0 or results.burnout_total_mass <= 0.0:
            return False
        for mass, tensor in (
            (results.total_mass, self.build.launch.inertia),
            (results.burnout_total_mass, self.build.burnout_total.inertia),
        ):
            if mass <= 0.0 or np.linalg.eigvalsh(tensor)[0] <= 0.0:
                return False
        return True
