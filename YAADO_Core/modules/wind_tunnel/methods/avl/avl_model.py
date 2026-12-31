"""AVL input of a vehicle, built from its outer shape.

Each fin becomes an AVL surface of its own, so any fin count and roll angle works. A wing
becomes the surface of its starboard half, mirrored with ``YDUPLICATE`` if it has two. Every
body becomes an AVL body: a slender-body source line whose radius follows its profile.
Coordinates are body axes from the nose tip, as in AVL: x aft, y to starboard, z up.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from YAADO_Core.ComponentStore import AERO_COMPONENTS
from YAADO_Core.ComponentStore.aero_surfaces import ControlSurface
from YAADO_Core.Foundation.units import Degrees, Dimensionless, Meters, SquareMeters
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.airfoil_sections import Section
from YAADO_Core.modules.airframe.outer_shape import (
    BodyShape,
    BodyStation,
    OuterShape,
    Panel,
)
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_config_template import References

#: Compiled array limits of OptVL 2.5.
MAX_VORTICES = 5000
MAX_STRIPS = 500
MAX_SURFACES = 100
MAX_AIRFOIL_POINTS = 300
#: Longest control name AVL matches across sections (it stores 16 characters).
CONTROL_NAME_LENGTH = 15
#: Fewest spanwise vortices on a surface.
MIN_SPANWISE = 4
#: Stations of the body profile, clustered at the nose and the base.
BODY_STATIONS = 41
#: Source-line nodes of the AVL body.
BODY_NODES = 30
#: AVL spacing parameter for cosine spacing, dense at both ends.
_COSINE = 1.0
_ZERO_GAIN = 1e-6


@dataclass(frozen=True)
class AvlControl:
    """A control surface on an AVL section.

    Attributes:
        name: Control variable; every panel with this name deflects with it.
        gain: Deflection of this panel per unit of the control variable.
        hinge: Hinge position over chord.
        mirror_sign: Deflection sign on the mirrored half of a wing: -1 for an aileron.
    """

    name: str
    gain: Dimensionless
    hinge: Dimensionless
    mirror_sign: Dimensionless


@dataclass(frozen=True)
class AvlSection:
    """A section of an AVL surface.

    Attributes:
        leading_edge: Leading-edge point (x, y, z).
        chord: Chord, along x.
        airfoil_file: Coordinate file of the camber line, or None for a flat plate.
        controls: Control surfaces from this section to the next one that has them.
        n_span: Spanwise vortices from this section to the next; 0 on the last section.
        incidence: Angle of the chord to x, positive with the leading edge up. AVL turns the
            flow condition by it, not the lattice.
    """

    leading_edge: tuple[Meters, Meters, Meters]
    chord: Meters
    airfoil_file: str | None
    controls: tuple[AvlControl, ...]
    n_span: int
    incidence: Degrees = 0.0


@dataclass(frozen=True)
class AvlSurface:
    """A lifting surface of the AVL model.

    Attributes:
        name: AVL surface name.
        component: Name of the component in ``vehicle.aero_surfaces``.
        n_chord: Chordwise vortices.
        mirrored: Whether ``YDUPLICATE`` mirrors it about y = 0.
        sections: Sections from root to tip.
    """

    name: str
    component: str
    n_chord: int
    mirrored: bool
    sections: tuple[AvlSection, ...]

    @property
    def n_span(self) -> int:
        """Spanwise vortices of one half."""
        return sum(section.n_span for section in self.sections)

    @property
    def n_vortices(self) -> int:
        """Horseshoe vortices, with the mirrored half."""
        return self.n_chord * self.n_strips

    @property
    def n_strips(self) -> int:
        """Spanwise strips, with the mirrored half."""
        return self.n_span * (2 if self.mirrored else 1)


@dataclass(frozen=True)
class AvlBody:
    """A body of the AVL model.

    Attributes:
        name: AVL body name.
        file: Profile file name.
        profile: Stations from its own nose tip to the base.
        nose_tip: Position of its nose tip.
    """

    name: str
    file: str
    profile: tuple[BodyStation, ...]
    nose_tip: tuple[Meters, Meters, Meters]


@dataclass(frozen=True)
class AvlAirfoil:
    """A section written as an AVL coordinate file.

    Attributes:
        file: File name.
        section: The section.
    """

    file: str
    section: Section


@dataclass(frozen=True)
class AvlModel:
    """Everything AVL needs about a vehicle.

    Attributes:
        title: Vehicle name.
        mach: Mach number of the Prandtl-Glauert correction.
        ref_area: Force reference area.
        ref_length: Reference chord of the pitching moment.
        ref_span: Reference span of the rolling and yawing moments.
        moment_origin_x: Moment reference point from the nose tip.
        moment_origin_z: Height of the moment reference point.
        surfaces: Lifting surfaces.
        bodies: Bodies, the main one first; empty to leave them out.
        airfoils: Coordinate files of the cambered sections.
        control_names: (AVL name, component's name) of every control variable.
        assumptions: Choices made where the vehicle leaves the model open.
    """

    title: str
    mach: Dimensionless
    ref_area: SquareMeters
    ref_length: Meters
    ref_span: Meters
    moment_origin_x: Meters
    moment_origin_z: Meters
    surfaces: tuple[AvlSurface, ...]
    bodies: tuple[AvlBody, ...]
    airfoils: tuple[AvlAirfoil, ...]
    control_names: tuple[tuple[str, str], ...]
    assumptions: tuple[str, ...]

    @property
    def deck_file(self) -> str:
        """File name of the geometry deck."""
        return f"{_file_stem(self.title)}.avl"

    @property
    def n_vortices(self) -> int:
        """Horseshoe vortices of all surfaces."""
        return sum(surface.n_vortices for surface in self.surfaces)

    @property
    def n_strips(self) -> int:
        """Spanwise strips of all surfaces."""
        return sum(surface.n_strips for surface in self.surfaces)

    @property
    def surface_names(self) -> tuple[str, ...]:
        """Names AVL gives the surfaces, mirrored halves included."""
        names: list[str] = []
        for surface in self.surfaces:
            names += [surface.name, f"{surface.name} (YDUP)"] if surface.mirrored else [surface.name]
        return tuple(names)


def _file_stem(name: str) -> str:
    """A file name made of letters, digits, dashes and underscores."""
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "vehicle"


def _control_gain(function: str, panel: Panel) -> float:
    """Deflection of one panel per unit of its control variable.

    A positive deflection turns the trailing edge of a panel about the line from its root
    to its tip by the right-hand rule. A wing panel and an aileron or custom control
    deflect fully, but a rudder on a panel that points down turns the other way, so that it
    yaws like one that points up. On a fin set, an elevator or a flap pitches the vehicle:
    each fin deflects by the sine of its angle from up. A rudder yaws it: the cosine.
    """
    angle = math.radians(panel.angle)
    if panel.is_wing and function == "rudder" and math.cos(angle) < -_ZERO_GAIN:
        return -1.0
    if panel.is_wing or function in ("aileron", "custom"):
        return 1.0
    return math.cos(angle) if function == "rudder" else math.sin(angle)


def _acting_function(control: ControlSurface, controls: list[ControlSurface]) -> str:
    """Function of a control surface. A tab turns the same way as the surface that carries it."""
    carrier = control.carrier(controls) if control.function == "tab" else None
    return control.function if carrier is None else carrier.function


def _control_names(names: list[str], assumptions: list[str]) -> dict[str, str]:
    """AVL names of the control variables: unique, and short enough for AVL to keep."""
    avl_names: dict[str, str] = {}
    for name in dict.fromkeys(names):
        candidate = _file_stem(name)[:CONTROL_NAME_LENGTH]
        number = 1
        while candidate in avl_names.values():
            number += 1
            suffix = f"_{number}"
            candidate = _file_stem(name)[: CONTROL_NAME_LENGTH - len(suffix)] + suffix
        if candidate != name:
            assumptions.append(f"Control '{name}' is '{candidate}' in the AVL deck.")
        avl_names[name] = candidate
    return avl_names


def _airfoil_file(section: Section) -> str | None:
    """File name of a cambered section; None for a symmetric one, a flat plate in AVL."""
    if section.is_symmetric:
        return None
    return f"{_file_stem(section.name).lower()}.dat"


def _point(panel: Panel, fraction: float) -> tuple[float, float, float]:
    """Leading-edge point at a fraction of the way from the root to the tip."""
    _, sin_angle, cos_angle = panel.span_direction
    x = panel.root_le + fraction * (panel.tip_le - panel.root_le)
    offset = panel.root_offset + fraction * (panel.tip_offset - panel.root_offset)
    return (x, panel.origin_y + offset * sin_angle, panel.origin_z + offset * cos_angle)


def _sections(
    panels: tuple[Panel, ...],
    vehicle: BaseVehicleConfig,
    control_names: dict[str, str],
    carry_through: bool,
    n_span: int,
    assumptions: list[str],
) -> tuple[AvlSection, ...]:
    """Root, breaks, tip, and the ends of every control surface of a fin or wing half.

    With ``carry_through``, a fin continues inside the body to the axis with its root chord.
    The spanwise vortices are shared out over the intervals between sections by length,
    each with cosine spacing, so they gather at the root, the tip and the control edges.
    """
    first = panels[0]
    component = vehicle.get_component(first.surface, expected_type=AERO_COMPONENTS)
    controls = component.control_surfaces
    acting = [(control, _acting_function(control, controls)) for control in controls]
    joints = {0.0, *(panel.outer_fraction for panel in panels)}
    ends = {
        end for control in controls for end in (control.span_fraction_start, control.span_fraction_end)
    }
    if any(
        panel.root_section.name != panel.tip_section.name
        and any(panel.inner_fraction < end < panel.outer_fraction for end in ends)
        for panel in panels
    ):
        assumptions.append(
            f"'{first.surface}' changes airfoil along the span: sections at the control "
            "surface ends take the nearer one."
        )
    sections: list[AvlSection] = []
    if carry_through and not first.is_wing and first.root_offset > 0.0:
        sections.append(
            AvlSection(
                leading_edge=(first.root_le, 0.0, 0.0),
                chord=first.root_chord,
                airfoil_file=_airfoil_file(first.root_section),
                controls=(),
                n_span=0,
            )
        )
    for along in sorted(joints | ends):
        panel = next(panel for panel in panels if along <= panel.outer_fraction)
        fraction = (along - panel.inner_fraction) / (panel.outer_fraction - panel.inner_fraction)
        on_section = tuple(
            AvlControl(
                name=control_names[control.name],
                gain=round(_control_gain(function, panel), 9),
                hinge=1.0 - control.chord_fraction,
                # The mirrored half of an elevator moves up with the other, but that of an
                # aileron moves down and that of a rudder to the same side.
                mirror_sign=-1.0 if function in ("aileron", "rudder") else 1.0,
            )
            for control, function in acting
            if control.span_fraction_start <= along <= control.span_fraction_end
            and abs(_control_gain(function, panel)) > _ZERO_GAIN
        )
        section = panel.root_section if fraction < 0.5 else panel.tip_section
        sections.append(
            AvlSection(
                leading_edge=_point(panel, fraction),
                chord=panel.root_chord + fraction * (panel.tip_chord - panel.root_chord),
                airfoil_file=_airfoil_file(section),
                controls=on_section,
                n_span=0,
                incidence=panel.root_incidence
                + fraction * (panel.tip_incidence - panel.root_incidence),
            )
        )
    return _share_vortices(tuple(sections), n_span)


def _share_vortices(sections: tuple[AvlSection, ...], n_span: int) -> tuple[AvlSection, ...]:
    """Give every interval between sections spanwise vortices in proportion to its length."""
    points = np.array([section.leading_edge for section in sections])
    lengths = np.hypot(np.diff(points[:, 1]), np.diff(points[:, 2]))
    counts = [max(1, round(n_span * length / lengths.sum())) for length in lengths]
    return tuple(
        replace(section, n_span=counts[index] if index < len(counts) else 0)
        for index, section in enumerate(sections)
    )


def _body_profile(body: BodyShape) -> tuple[BodyStation, ...]:
    """Stations clustered at the nose and the base."""
    stations = (
        body.length * 0.5 * (1.0 - math.cos(math.pi * k / (BODY_STATIONS - 1)))
        for k in range(BODY_STATIONS)
    )
    return tuple(BodyStation(x, body.radius_at(x), body.height_at(x)) for x in stations)


def avl_model_from_shape(
    shape: OuterShape,
    vehicle: BaseVehicleConfig,
    references: References,
    *,
    mach: float,
    include_body: bool,
    carry_through: bool,
    chordwise_vortices: int,
    spanwise_vortices: int,
) -> AvlModel:
    """Build the AVL model of a vehicle.

    Args:
        shape: Body and panels of the vehicle.
        vehicle: The vehicle, for the control surfaces of its components.
        references: Reference area, chord, span and moment point.
        mach: Mach number of the Prandtl-Glauert correction.
        include_body: Whether AVL models the bodies.
        carry_through: Whether fins continue inside the body to the axis, so that the
            body carries lift between opposite fins as it does in flight.
        chordwise_vortices: Chordwise vortices of every surface.
        spanwise_vortices: Spanwise vortices of the longest panel; shorter ones get fewer,
            so the vortices have about the same width everywhere.

    Returns:
        The model.

    Raises:
        ValueError: If the model has no lifting surface, or exceeds AVL's array limits.
    """
    assumptions = [
        (
            "AVL is inviscid and linear: no skin friction, no stall, no thickness effects; the "
            "drag is induced drag only."
        ),
    ]
    wings = [panel for panel in shape.panels if panel.is_wing and not panel.is_port]
    fins = [panel for panel in shape.panels if not panel.is_wing]
    panels = fins + wings
    # The panels between the breaks of one wing are one AVL surface.
    halves = [(fin,) for fin in fins] + [
        tuple(panel for panel in wings if panel.surface == name)
        for name in dict.fromkeys(panel.surface for panel in wings)
    ]
    mirrored = {panel.surface for panel in shape.panels if panel.is_port}

    def span_of(half: tuple[Panel, ...]) -> float:
        """Length of the AVL surface of a fin or wing half along its span."""
        return sum(
            panel.tip_offset - (0.0 if carry_through else panel.root_offset) for panel in half
        )

    longest = max((span_of(half) for half in halves), default=0.0)

    modeled = {panel.surface for panel in panels}
    problem = next((p for p in vehicle.control_problems() if p.surface in modeled), None)
    if problem is not None:
        raise ValueError(f"{problem.message}.")
    control_names = _control_names(
        [
            control.name
            for component in dict.fromkeys(panel.surface for panel in panels)
            for control in vehicle.get_component(
                component, expected_type=AERO_COMPONENTS
            ).control_surfaces
        ],
        assumptions,
    )
    surfaces: list[AvlSurface] = []
    fin_numbers: dict[str, int] = {}
    for half in halves:
        panel = half[0]
        n_span = max(MIN_SPANWISE, round(spanwise_vortices * span_of(half) / longest))
        if panel.is_wing:
            name = panel.surface
        else:
            fin_numbers[panel.surface] = fin_numbers.get(panel.surface, 0) + 1
            name = f"{panel.surface}_{fin_numbers[panel.surface]}"
        surfaces.append(
            AvlSurface(
                name=name,
                component=panel.surface,
                n_chord=chordwise_vortices,
                mirrored=panel.surface in mirrored,
                sections=_sections(
                    half, vehicle, control_names, carry_through, n_span, assumptions
                ),
            )
        )
    if mirrored:
        assumptions.append("Wings are mirrored about y = 0 (YDUPLICATE) with AVL's flat wake.")
    if carry_through and fins:
        assumptions.append(
            "Fins continue inside the body to the axis with their root chord, for the lift "
            "the body carries between them."
        )

    bodies: tuple[AvlBody, ...] = ()
    if include_body:
        bodies = tuple(
            AvlBody(
                name=f"{body.name}_port" if body.nose_tip[1] < 0.0 else body.name,
                file=f"{_file_stem(body.name)}_body.dat",
                profile=_body_profile(body),
                nose_tip=body.nose_tip,
            )
            for body in shape.bodies
        )
        assumptions.append(
            "The body is a slender-body source line: it gives the nose lift, the body's "
            "pitching moment and its upwash on the fins, but no flow separation."
        )
        # Slender-body theory has the force d(S w)/dx for a cross-section S and a cross-flow w.
        # AVL has only w dS/dx, so it leaves out the force where the centerline bends.
        for name, rise in {body.name: body.tail_rise for body in shape.bodies}.items():
            if rise:
                force, bend, pitch, angle = (
                    ("downward", "up", "nose-down", "small")
                    if rise > 0.0
                    else ("upward", "down", "nose-up", "large")
                )
                assumptions.append(
                    f"AVL leaves out the {force} force where the tail of '{name}' bends {bend}, so "
                    f"the vehicle is too {pitch} and trims at too {angle} an angle."
                )
    if not surfaces:
        raise ValueError(
            "AVL needs at least one fin set or placed wing: it cannot solve a body alone."
        )

    airfoils = {
        file: section
        for panel in panels
        for section in (panel.root_section, panel.tip_section)
        if (file := _airfoil_file(section)) is not None
    }
    for file, section in airfoils.items():
        n_points = len(section.upper) + len(section.lower) - 1
        if n_points > MAX_AIRFOIL_POINTS:
            raise ValueError(
                f"Airfoil '{section.name}' has {n_points} points; AVL reads at most "
                f"{MAX_AIRFOIL_POINTS}."
            )
    if any(not panel.root_section.is_symmetric for panel in panels):
        assumptions.append("AVL takes only the camber line of each section; thickness is left out.")

    model = AvlModel(
        title=shape.vehicle,
        mach=mach,
        ref_area=references.area,
        ref_length=references.length,
        ref_span=references.span or references.length,
        moment_origin_x=references.moment_origin_x,
        moment_origin_z=references.moment_origin_z,
        surfaces=tuple(surfaces),
        bodies=bodies,
        airfoils=tuple(AvlAirfoil(file, section) for file, section in airfoils.items()),
        control_names=tuple((avl, name) for name, avl in control_names.items()),
        assumptions=tuple(assumptions),
    )
    if len(model.surface_names) > MAX_SURFACES:
        raise ValueError(f"{len(model.surface_names)} surfaces; AVL takes at most {MAX_SURFACES}.")
    if model.n_strips > MAX_STRIPS or model.n_vortices > MAX_VORTICES:
        raise ValueError(
            f"{model.n_vortices} vortices in {model.n_strips} strips; AVL takes at most "
            f"{MAX_VORTICES} in {MAX_STRIPS}. Lower the spanwise or chordwise vortices."
        )
    return model


def format_avl_deck(model: AvlModel) -> str:
    """Text of the AVL geometry deck."""
    lines = [
        model.title,
        "# Written by YAADO. Body axes from the nose tip: x aft, y starboard, z up; meters.",
        "#Mach",
        f"{model.mach:.4f}",
        "#IYsym IZsym Zsym",
        "0 0 0.0",
        "#Sref Cref Bref",
        f"{model.ref_area:.6g} {model.ref_length:.6g} {model.ref_span:.6g}",
        "#Xref Yref Zref",
        f"{model.moment_origin_x:.6g} 0.0 {model.moment_origin_z:g}",
    ]
    # Every surface keeps its own COMPONENT index, so AVL gives the vortices of one fin a
    # finite core at another: carried-through fins meet on the axis.
    for surface in model.surfaces:
        lines += [
            "#",
            "SURFACE",
            surface.name,
            "#Nchord Cspace",
            f"{surface.n_chord} {_COSINE}",
        ]
        if surface.mirrored:
            lines += ["YDUPLICATE", "0.0"]
        for section in surface.sections:
            x, y, z = section.leading_edge
            spacing = f" {section.n_span} {_COSINE}" if section.n_span else ""
            lines += [
                "SECTION",
                "#Xle Yle Zle Chord Ainc Nspan Sspace",
                f"{x:.6f} {y:.6f} {z:.6f} {section.chord:.6f} {section.incidence:g}{spacing}",
            ]
            if section.airfoil_file is not None:
                lines += ["AFILE", section.airfoil_file]
            for control in section.controls:
                lines += [
                    "CONTROL",
                    "#name gain Xhinge XYZhvec SgnDup",
                    (
                        f"{control.name} {control.gain:.6g} {control.hinge:.6g} 0 0 0 "
                        f"{control.mirror_sign:.0f}"
                    ),
                ]
    for body in model.bodies:
        lines += ["#", "BODY", body.name, "#Nbody Bspace", f"{BODY_NODES} {_COSINE}"]
        if any(body.nose_tip):
            lines += ["TRANSLATE", " ".join(f"{value:.6f}" for value in body.nose_tip)]
        lines += ["BFILE", body.file]
    return "\n".join(lines) + "\n"


def format_airfoil_file(section: Section) -> str:
    """Coordinates of a section from the trailing edge over the upper side and back."""
    upper = list(reversed(section.upper))
    lower = list(section.lower[1:])
    rows = [f"{x:.6f} {z:.6f}" for x, z in upper + lower]
    return "\n".join([section.name, *rows]) + "\n"


def format_body_file(body: AvlBody) -> str:
    """Side view of the body from the base over the top to the nose and back below.

    AVL puts the centerline halfway between the two, so it follows a rising tail.
    """
    top = [(s.x, s.height + s.radius) for s in reversed(body.profile)]
    bottom = [(s.x, s.height - s.radius) for s in body.profile[1:]]
    rows = [f"{x:.6f} {z:.6f}" for x, z in top + bottom]
    return "\n".join([body.name, *rows]) + "\n"


def write_avl_files(model: AvlModel, folder: Path) -> Path:
    """Write the deck, the airfoil files and the body profile into a folder.

    The deck names the other files without a folder, so AVL opens it from inside the folder.

    Args:
        model: The model.
        folder: Existing folder.

    Returns:
        The deck.
    """
    for airfoil in model.airfoils:
        (folder / airfoil.file).write_text(format_airfoil_file(airfoil.section), encoding="utf-8")
    for body in model.bodies:
        (folder / body.file).write_text(format_body_file(body), encoding="utf-8")
    deck = folder / model.deck_file
    deck.write_text(format_avl_deck(model), encoding="utf-8")
    return deck
