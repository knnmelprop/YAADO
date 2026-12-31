'''This module provides the standardized Pydantic components used to 
    represent aerodynamic lifting surfaces (wings, fins) and control surfaces.
'''

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .mass import MassProperties

#: Steepest dihedral of a wing whose area and span can be the vehicle's reference [deg].
MAX_REFERENCE_DIHEDRAL = 45.0
#: Largest mean aerodynamic chord over mean chord of a trapezoid: that of a pointed one.
_POINTED_CHORD_RATIO = 4.0 / 3.0
#: Overlap of control surfaces that is only rounding, over the span.
_SPAN_TOLERANCE = 1e-6


class ControlSurface(BaseModel):
    """A control surface attached to the trailing edge of a lifting surface (e.g. aileron, flap, rudder).

    Note:
        Example values are taken from the AGM-84 Harpoon.

    Attributes:
        name: Name of the control surface for identification.
        function: Aerodynamic control function. A "tab" is a small surface at the trailing edge
            of another control surface, such as a trim tab.
        span_fraction_start: The inboard starting position as a fraction of the span. (Range: 0.0 to 1.0)
        span_fraction_end: The outboard ending position as a fraction of the span. (Range: 0.0 to 1.0)
        chord_fraction: The fraction of the chord taken up by the control surface. (Range: 0.0 to 1.0)
        max_deflection: Maximum physical deflection angle in degrees. (> 0)
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "max_deflection": "deg",
    }

    name: str = Field(
        examples=["aft_fin_actuator_tab"],
        description='''Name of the control surface for identification.'''
    )
    function: Literal["aileron", "flap", "elevator", "rudder", "tab", "custom"] = Field(
        examples=["elevator"],
        description='''Aerodynamic control function. A tab is a small surface at the trailing edge of another control surface, such as a trim tab.'''
    )
    span_fraction_start: float = Field(
        ge=0.0,
        le=1.0,
        examples=[0.10],
        description='''The inboard starting position as a fraction of the span. (Range: 0.0 to 1.0)'''
    )
    span_fraction_end: float = Field(
        ge=0.0,
        le=1.0,
        examples=[0.90],
        description='''The outboard ending position as a fraction of the span. (Range: 0.0 to 1.0)'''
    )
    chord_fraction: float = Field(
        ge=0.0,
        le=1.0,
        examples=[0.28],
        description='''The fraction of the chord taken up by the control surface. (Range: 0.0 to 1.0)'''
    )
    max_deflection: float = Field(
        gt=0.0,
        examples=[30.0],
        description='''Maximum physical deflection angle in degrees. (> 0)'''
    )

    def carrier(self, controls: Sequence[ControlSurface]) -> ControlSurface | None:
        """The control surface of the same wing that this tab is a part of, if there is one."""
        return next(
            (
                other
                for other in controls
                if other.function != "tab"
                and other.span_fraction_start <= self.span_fraction_start + _SPAN_TOLERANCE
                and self.span_fraction_end <= other.span_fraction_end + _SPAN_TOLERANCE
                and self.chord_fraction < other.chord_fraction
            ),
            None,
        )


@dataclass(frozen=True)
class ControlProblem:
    """A control surface that cannot be built as it is described.

    Attributes:
        surface: Component name of the wing or fin set.
        index: Place of the control surface in its list.
        field: Name of the value to change.
        message: What is wrong with it.
    """

    surface: str
    index: int
    field: str
    message: str


def control_problems(surface: str, controls: Sequence[ControlSurface]) -> tuple[ControlProblem, ...]:
    """Control surfaces of a wing or fin set that end before they start or overlap.

    They may touch. A tab must lie on another control surface instead. This is not part of the
    schema, so that a vehicle with such a surface still opens and can be repaired.

    Args:
        surface: Component name of the wing or fin set.
        controls: Its control surfaces.
    """
    problems: list[ControlProblem] = []

    def report(index: int, field: str, message: str) -> None:
        problems.append(ControlProblem(surface, index, field, f"On '{surface}', {message}"))

    for index, control in enumerate(controls):
        start, end = control.span_fraction_start, control.span_fraction_end
        if end <= start:
            report(
                index,
                "span_fraction_end",
                f"'{control.name}' ends at {end:g} of the span, not beyond its start at {start:g}",
            )
            continue
        if control.function == "tab" and control.carrier(controls) is None:
            report(
                index,
                "function",
                f"the tab '{control.name}' must lie within the span of one other control surface "
                "and have a smaller chord_fraction",
            )
        for other in controls[:index]:
            low = max(start, other.span_fraction_start)
            high = min(end, other.span_fraction_end)
            if (control.function == "tab") != (other.function == "tab") or high - low <= _SPAN_TOLERANCE:
                continue
            report(
                index,
                "span_fraction_start" if start >= other.span_fraction_start else "span_fraction_end",
                f"'{control.name}' overlaps '{other.name}' from {low:g} to {high:g} of the span. They "
                "can touch, and a trim tab on another surface has the function \"tab\"",
            )
            break
    return tuple(problems)


class WingBreak(BaseModel):
    """Station between the root and the tip of a wing where its shape changes.

    Between stations the edges are straight, so a break makes a cranked wing, a swept tip
    or a winglet.

    Attributes:
        span_fraction: Position over the length from root to tip. (Range: 0 to 1)
        chord_ratio: Chord over the root chord. (> 0)
        sweep: Quarter-chord sweep outboard of the break in degrees. (Range: -45 to 70)
        dihedral: Dihedral outboard of the break in degrees. Defaults to the one inboard of
            it. (Range: -90 to 90)
        twist: Angle of the chord to the root chord in degrees; washout is negative.
            Defaults to 0. (Range: -15 to 15)
        airfoil: Airfoil designation. Defaults to the one of the station inboard of it.
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "sweep": "deg",
        "dihedral": "deg",
        "twist": "deg",
    }

    span_fraction: float = Field(
        gt=0.0,
        lt=1.0,
        examples=[0.4],
        description='''Position over the length from root to tip. (Range: 0 to 1)'''
    )
    chord_ratio: float = Field(
        gt=0.0,
        le=5.0,
        examples=[1.0],
        description='''Chord over the root chord. (> 0)'''
    )
    sweep: float = Field(
        ge=-45.0,
        le=70.0,
        examples=[5.0],
        description='''Quarter-chord sweep outboard of the break in degrees. (Range: -45 to 70)'''
    )
    dihedral: float | None = Field(
        default=None,
        ge=-90.0,
        le=90.0,
        examples=[5.0],
        description='''Dihedral outboard of the break in degrees. Defaults to the one inboard of it. (Range: -90 to 90)'''
    )
    twist: float = Field(
        default=0.0,
        ge=-15.0,
        le=15.0,
        examples=[0.0],
        description='''Angle of the chord to the root chord in degrees; washout is negative. Defaults to 0. (Range: -15 to 15)'''
    )
    airfoil: str | None = Field(
        default=None,
        examples=["NACA2412"],
        description='''Airfoil designation. Defaults to the one of the station inboard of it.'''
    )


@dataclass(frozen=True)
class WingStation:
    """Section of a wing at its root, a break or its tip.

    Attributes:
        span_fraction: Position over the length from root to tip.
        chord: Chord [m].
        le_offset: Distance of the leading edge behind that of the root [m].
        y_offset: Distance from the root across the vehicle [m].
        z_offset: Height above the root [m].
        dihedral: Dihedral outboard of the station, or inboard of the tip [deg].
        twist: Angle of the chord to the root chord [deg].
        airfoil: Airfoil designation.
    """

    span_fraction: float
    chord: float
    le_offset: float
    y_offset: float
    z_offset: float
    dihedral: float
    twist: float
    airfoil: str


class Wings(BaseModel):
    """Lifting surface of an aircraft: a wing, a tailplane, a V-tail or a vertical fin.

    A mirrored surface has two equal halves and an unmirrored one a single panel, such as
    a central vertical fin (dihedral 90). Give it a position on the vehicle: solvers leave
    out a wing without one.

    Note:
        Example values are taken from the AGM-84 Harpoon.

    Attributes:
        aspect_ratio: Aspect ratio b^2/S. (> 0)
        sweep: Quarter-chord sweep in degrees, up to the first break if there is one.
            (Range: -45 to 70)
        taper_ratio: Tip/root chord ratio. (Range: 0 to 1)
        span: Span in meters, measured along the surface from root to tip, of both halves
            together if it is mirrored: twice the height of one fin of a pair. (> 0)
        mirrored: Whether a second, equal half is on the other side of the symmetry plane.
            Defaults to True.
        dihedral: Dihedral angle in degrees, up to the first break if there is one. 90 points
            a surface straight up, -90 straight down. (Range: -90 to 90)
        airfoil_root: Root airfoil designation (e.g. "NACA2412").
        airfoil_tip: Tip airfoil designation. Defaults to root airfoil if omitted.
        root_le_from_nose: Axial position of the root leading edge, measured from the nose
            tip in meters. Defaults to None: not placed on the vehicle. (>= 0)
        root_y: Lateral position of the root in meters, positive to starboard. Defaults to
            0, the centerline.
        root_z: Height of the root above the body axis in meters. Defaults to 0.
        incidence: Angle of the root chord to the body axis in degrees, positive with the
            leading edge up. Defaults to 0. (Range: -15 to 15)
        twist: Angle of the tip chord to the root chord in degrees; washout is negative.
            Defaults to 0. (Range: -15 to 15)
        is_reference: Whether the area, mean chord and span of this wing are the reference
            of the vehicle's coefficients, as for an aircraft. Defaults to False: the
            body's frontal area and diameter, as for a rocket.
        breaks: Stations between root and tip where the chord, sweep, dihedral, twist or
            airfoil changes, from the root outward. Defaults to none: one trapezoid.
        control_surfaces: List of control surfaces attached to the wing.
        mass: Mass Properties
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "span": "m",
        "sweep": "deg",
        "dihedral": "deg",
        "root_le_from_nose": "m",
        "root_y": "m",
        "root_z": "m",
        "incidence": "deg",
        "twist": "deg",
    }
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("span", "aspect_ratio", "sweep")

    type: Literal["wing"] = Field(default="wing", frozen=True)

    aspect_ratio: float = Field(
        gt=0.0, 
        le=50.0,
        examples=[2.30],
        description='''Aspect ratio b^2/S. (> 0)'''
    )
    
    sweep: float = Field(
        ge=-45.0,
        le=70.0,
        examples=[45.0],
        description='''Quarter-chord sweep in degrees, up to the first break if there is one. (Range: -45 to 70)'''
    )
    
    taper_ratio: float = Field(
        gt=0.0, 
        le=1.0,
        examples=[0.20],
        description='''Tip/root chord ratio. (Range: 0 to 1)'''
    )
    
    span: float = Field(
        gt=0.0,
        examples=[0.914],
        description='''Span in meters, measured along the surface from root to tip, of both halves together if it is mirrored: twice the height of one fin of a pair. (> 0)'''
    )

    mirrored: bool = Field(
        default=True,
        examples=[True],
        description='''Whether a second, equal half is on the other side of the symmetry plane. Defaults to True.'''
    )
    
    dihedral: float = Field(
        default=0.0,
        ge=-90.0,
        le=90.0,
        examples=[0.0],
        description='''Dihedral angle in degrees, up to the first break if there is one. 90 points a surface straight up, -90 straight down. (Range: -90 to 90)'''
    )
    
    airfoil_root: str = Field(
        examples=['NACA0006'],
        description='''Root airfoil designation (e.g. "NACA2412").'''
    )
    
    airfoil_tip: str | None = Field(
        default=None,
        examples=['NACA0006'],
        description='''Tip airfoil designation. Defaults to root airfoil if omitted.'''
    )

    root_le_from_nose: float | None = Field(
        default=None,
        ge=0.0,
        examples=[1.55],
        description='''Axial position of the root leading edge, measured from the nose tip in meters. Defaults to None: not placed on the vehicle. (>= 0)'''
    )

    root_y: float = Field(
        default=0.0,
        examples=[0.0],
        description='''Lateral position of the root in meters, positive to starboard. Defaults to 0, the centerline.'''
    )

    root_z: float = Field(
        default=0.0,
        examples=[0.0],
        description='''Height of the root above the body axis in meters. Defaults to 0.'''
    )

    incidence: float = Field(
        default=0.0,
        ge=-15.0,
        le=15.0,
        examples=[0.0],
        description='''Angle of the root chord to the body axis in degrees, positive with the leading edge up. Defaults to 0. (Range: -15 to 15)'''
    )

    twist: float = Field(
        default=0.0,
        ge=-15.0,
        le=15.0,
        examples=[0.0],
        description='''Angle of the tip chord to the root chord in degrees; washout is negative. Defaults to 0. (Range: -15 to 15)'''
    )

    is_reference: bool = Field(
        default=False,
        examples=[False],
        description='''Whether the area, mean chord and span of this wing are the reference of the vehicle's coefficients, as for an aircraft. Defaults to False: the body's frontal area and diameter, as for a rocket.'''
    )
    
    breaks: list[WingBreak] = Field(
        default_factory=list,
        examples=[[]],
        description='''Stations between root and tip where the chord, sweep, dihedral, twist or airfoil changes, from the root outward. Defaults to none: one trapezoid.'''
    )

    control_surfaces: list[ControlSurface] = Field(
        default_factory=list,
        examples=[[]],
        description='''List of control surfaces attached to the wing.'''
    )

    mass: MassProperties | None = Field(
        default=None,
        examples=[
            {
                "type": "mass",
                "cg_from_nose": 1.95,
                "cg_source": "Planar equivalent projection estimate",
                "total_mass": 24.0,
            }
        ],
        description='''Mass Properties'''
    )

    @property
    def area(self) -> float:
        """Planform area of the whole surface [m^2]."""
        return self.span**2 / self.aspect_ratio

    @property
    def panel_span(self) -> float:
        """Length from root to tip along the surface [m]."""
        return self.span / 2.0 if self.mirrored else self.span

    @property
    def chord_root(self) -> float:
        """Root chord [m]."""
        fractions = [0.0, *(item.span_fraction for item in self.breaks), 1.0]
        ratios = [1.0, *(item.chord_ratio for item in self.breaks), self.taper_ratio]
        mean_ratio = sum(
            0.5 * (inner + outer) * (end - start)
            for (start, end), (inner, outer) in zip(
                itertools.pairwise(fractions), itertools.pairwise(ratios), strict=True
            )
        )
        return self.area / (self.span * mean_ratio)

    @property
    def stations(self) -> tuple[WingStation, ...]:
        """Sections at the root, at every break and at the tip."""
        root_chord = self.chord_root
        sweep, dihedral, airfoil = self.sweep, self.dihedral, self.airfoil_root
        stations = [WingStation(0.0, root_chord, 0.0, 0.0, 0.0, dihedral, 0.0, airfoil)]
        ends = [(item.span_fraction, item.chord_ratio, item.twist) for item in self.breaks]
        for index, (fraction, ratio, twist) in enumerate([*ends, (1.0, self.taper_ratio, self.twist)]):
            last = stations[-1]
            length = (fraction - last.span_fraction) * self.panel_span
            chord = ratio * root_chord
            le_offset = last.le_offset + 0.25 * (last.chord - chord)
            le_offset += length * math.tan(math.radians(sweep))
            y_offset = last.y_offset + length * math.cos(math.radians(dihedral))
            z_offset = last.z_offset + length * math.sin(math.radians(dihedral))
            if index < len(self.breaks):
                item = self.breaks[index]
                sweep, airfoil = item.sweep, item.airfoil or airfoil
                dihedral = dihedral if item.dihedral is None else item.dihedral
            else:
                airfoil = self.airfoil_tip or airfoil
            stations.append(
                WingStation(
                    fraction, chord, le_offset, y_offset, z_offset, dihedral, twist, airfoil
                )
            )
        return tuple(stations)

    @property
    def mean_aerodynamic_chord(self) -> float:
        """Mean aerodynamic chord [m]."""
        squares = sum(
            (end.span_fraction - start.span_fraction)
            * (start.chord**2 + start.chord * end.chord + end.chord**2)
            / 3.0
            for start, end in itertools.pairwise(self.stations)
        )
        return self.span * squares / self.area

    @property
    def tip_le_offset(self) -> float:
        """Distance of the tip leading edge behind that of the root [m]."""
        return self.stations[-1].le_offset

    @property
    def mean_chord_le_offset(self) -> float:
        """Distance of the leading edge of the mean aerodynamic chord behind that of the root [m]."""
        # Simpson's rule is exact for the product of two straight lines.
        moments = sum(
            (end.span_fraction - start.span_fraction)
            * (
                start.le_offset * start.chord
                + (start.le_offset + end.le_offset) * (start.chord + end.chord)
                + end.le_offset * end.chord
            )
            / 6.0
            for start, end in itertools.pairwise(self.stations)
        )
        return self.span * moments / self.area

    @property
    def mean_sweep(self) -> float:
        """Sweep of the line from the root's to the tip's quarter chord [deg]."""
        root, tip = self.stations[0], self.stations[-1]
        swept = tip.le_offset + 0.25 * (tip.chord - root.chord)
        return math.degrees(math.atan2(swept, self.panel_span))

    @property
    def equivalent_taper_ratio(self) -> float:
        """Taper ratio of the trapezoid with the same area, span and mean aerodynamic chord."""
        if not self.breaks:
            return self.taper_ratio
        ratio = self.mean_aerodynamic_chord * self.span / self.area
        spread = min(max(ratio, 1.0), _POINTED_CHORD_RATIO) / _POINTED_CHORD_RATIO
        # MAC over mean chord is 4/3 (1 - t / (1 + t)^2), so t / (1 + t)^2 = 1 - spread.
        product = 1.0 - spread
        if product <= 0.0:
            return 0.0
        half = 1.0 / (2.0 * product) - 1.0
        return half - math.sqrt(max(half**2 - 1.0, 0.0))

    @property
    def section_airfoil(self) -> str:
        """Airfoil of the representative section: the root airfoil."""
        return self.airfoil_root

    @model_validator(mode="after")
    def _default_tip_airfoil(self) -> Wings:
        """If no tip airfoil is provided, default to the root airfoil."""
        if self.airfoil_tip is None:
            self.airfoil_tip = self.airfoil_root
        return self

    @model_validator(mode="after")
    def _breaks_go_outward(self) -> Wings:
        """Require breaks in order from the root to the tip."""
        fractions = [item.span_fraction for item in self.breaks]
        if any(outer <= inner for inner, outer in itertools.pairwise(fractions)):
            raise ValueError("breaks go from the root outward: give each a larger span_fraction")
        return self

    @model_validator(mode="after")
    def _halves_do_not_overlap(self) -> Wings:
        """Require mirrored halves that lie on their own sides of the symmetry plane."""
        if self.mirrored and self.root_y < 0.0:
            raise ValueError("root_y of a mirrored surface is the starboard root: give it >= 0")
        if self.mirrored and self.root_y == 0.0 and abs(self.dihedral) == 90.0:
            raise ValueError(
                "both halves are the same panel in the symmetry plane: set mirrored = false for "
                "one central fin, or root_y for a pair"
            )
        return self

    @model_validator(mode="after")
    def _reference_is_a_wing(self) -> Wings:
        """Require a reference wing with two halves and a real horizontal span."""
        if self.is_reference and (not self.mirrored or abs(self.dihedral) > MAX_REFERENCE_DIHEDRAL):
            raise ValueError(
                "is_reference needs a mirrored wing with a dihedral within "
                f"+-{MAX_REFERENCE_DIHEDRAL:g} deg"
            )
        return self


class Fins(BaseModel):
    """Set of equal fins, evenly spaced around the body.

    The stability solvers need at least one set with a root and a tip chord.

    Note:
        Example values are taken from the AGM-84 Harpoon.

    Attributes:
        count: Number of fins in the radial set. (Range: 3 to 8)
        span: Exposed semi-span of one individual fin in meters. (> 0)
        sweep: Leading-edge sweep angle in degrees. (Range: 0.0 to 75.0)
        chord_root: Root chord length in meters. Defaults to None. (> 0)
        chord_tip: Tip chord length in meters. Defaults to None. (>= 0)
        root_le_from_nose: Axial position of the root leading edge, measured from the nose
            tip in meters. Defaults to None: fins flush with the aft end of the body. (>= 0)
        airfoil: Fin section: a NACA designation or a coordinate file. Defaults to None.
        thickness_ratio: Largest thickness over chord of a fin without an airfoil. Defaults to
            None if unmeasured. (Range: 0 to 0.5)
        control_surfaces: List of control surfaces attached to the trailing edge of these fins.
        mass: Mass Properties
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "span": "m",
        "sweep": "deg",
        "chord_root": "m",
        "chord_tip": "m",
        "root_le_from_nose": "m",
    }
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("span", "count", "sweep")

    type: Literal["fins"] = Field(default="fins", frozen=True)

    count: int = Field(
        ge=3, 
        le=8,
        examples=[4],
        description='''Number of fins in the radial set. (Range: 3 to 8)'''
    )
    
    span: float = Field(
        gt=0.0,
        examples=[0.285],
        description='''Exposed semi-span of one individual fin in meters. (> 0)'''
    )
    
    sweep: float = Field(
        ge=0.0, 
        le=75.0,
        examples=[60.0],
        description='''Leading-edge sweep angle in degrees. (Range: 0.0 to 75.0)'''
    )
    
    chord_root: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[0.75],
        description='''Root chord length in meters. Defaults to None. (> 0)'''
    )
    
    chord_tip: float | None = Field(
        default=None, 
        ge=0.0,
        examples=[0.15],
        description='''Tip chord length in meters. Defaults to None. (>= 0)'''
    )

    root_le_from_nose: float | None = Field(
        default=None,
        ge=0.0,
        examples=[3.31],
        description='''Axial position of the root leading edge, measured from the nose tip in meters. Defaults to None: fins flush with the aft end of the body. (>= 0)'''
    )

    airfoil: str | None = Field(
        default=None,
        examples=['NACA0010'],
        description='''Fin section: a NACA designation or a coordinate file. Defaults to None.'''
    )

    thickness_ratio: float | None = Field(
        default=None,
        gt=0.0,
        lt=0.5,
        examples=[0.04],
        description='''Largest thickness over chord of a fin without an airfoil. Defaults to None if unmeasured. (Range: 0 to 0.5)'''
    )

    control_surfaces: list[ControlSurface] = Field(
        default_factory=list,
        examples=[
            [
                {
                    "name": "aft_fin_actuator_tab",
                    "function": "elevator",
                    "span_fraction_start": 0.10,
                    "span_fraction_end": 0.90,
                    "chord_fraction": 0.28,
                    "max_deflection": 30.0,
                }
            ]
        ],
        description='''List of control surfaces attached to the trailing edge of these fins.'''
    )
    
    mass: MassProperties | None = Field(
        default=None,
        examples=[
            {
                "type": "mass",
                "cg_from_nose": 3.55,
                "cg_source": "Tail actuator package balance",
                "total_mass": 16.0,
            }
        ],
        description='''Mass Properties'''
    )

    @property
    def mean_aerodynamic_chord(self) -> float | None:
        """Mean aerodynamic chord of one trapezoidal fin [m], or None without both chords."""
        if self.chord_root is None or self.chord_tip is None:
            return None
        root, tip = self.chord_root, self.chord_tip
        return 2.0 / 3.0 * (root + tip - root * tip / (root + tip))

    @property
    def section_airfoil(self) -> str | None:
        """Airfoil of the fin section, if given."""
        return self.airfoil


AnyWingComponent = Wings

AnyAeroComponent = Annotated[
    Fins | Wings, 
    Field(discriminator="type")
]
