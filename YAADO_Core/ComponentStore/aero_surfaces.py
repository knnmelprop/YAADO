'''This module provides the standardized Pydantic components used to 
    represent aerodynamic lifting surfaces (wings, fins) and control surfaces.
'''

from __future__ import annotations

import math
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .mass import MassProperties

#: Steepest dihedral of a wing whose area and span can be the vehicle's reference [deg].
MAX_REFERENCE_DIHEDRAL = 45.0


class ControlSurface(BaseModel):
    """A control surface attached to the trailing edge of a lifting surface (e.g. aileron, flap, rudder).

    Note:
        Example values are taken from the AGM-84 Harpoon.

    Attributes:
        name: Name of the control surface for identification.
        function: Aerodynamic control function.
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
    function: Literal["aileron", "flap", "elevator", "rudder", "custom"] = Field(
        examples=["elevator"],
        description='''Aerodynamic control function.'''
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

class Wings(BaseModel):
    """Lifting surface of an aircraft: a wing, a tailplane, a V-tail or a vertical fin.

    A mirrored surface has two equal halves and an unmirrored one a single panel, such as
    a central vertical fin (dihedral 90). Give it a position on the vehicle: solvers leave
    out a wing without one.

    Note:
        Example values are taken from the AGM-84 Harpoon.

    Attributes:
        aspect_ratio: Aspect ratio b^2/S. (> 0)
        sweep: Quarter-chord sweep in degrees. (Range: -10 to 70)
        taper_ratio: Tip/root chord ratio. (Range: 0 to 1)
        span: Span in meters, measured along the surface from root to tip, of both halves
            together if it is mirrored: twice the height of one fin of a pair. (> 0)
        mirrored: Whether a second, equal half is on the other side of the symmetry plane.
            Defaults to True.
        dihedral: Dihedral angle in degrees. 90 points a surface straight up, -90 straight
            down. (Range: -90 to 90)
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
        ge=-10.0, 
        le=70.0,
        examples=[45.0],
        description='''Quarter-chord sweep in degrees. (Range: -10 to 70)'''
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
        description='''Dihedral angle in degrees. 90 points a surface straight up, -90 straight down. (Range: -90 to 90)'''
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
    def chord_root(self) -> float:
        """Root chord of the trapezoidal planform [m]."""
        return 2.0 * self.area / (self.span * (1.0 + self.taper_ratio))

    @property
    def panel_span(self) -> float:
        """Length from root to tip along the surface [m]."""
        return self.span / 2.0 if self.mirrored else self.span

    @property
    def mean_aerodynamic_chord(self) -> float:
        """Mean aerodynamic chord of the trapezoidal planform [m]."""
        taper = self.taper_ratio
        return 2.0 / 3.0 * self.chord_root * (1.0 + taper + taper**2) / (1.0 + taper)

    @property
    def tip_le_offset(self) -> float:
        """Distance of the tip leading edge behind that of the root [m]."""
        chord_tip = self.chord_root * self.taper_ratio
        swept = self.panel_span * math.tan(math.radians(self.sweep))
        return swept + 0.25 * (self.chord_root - chord_tip)

    @property
    def mean_chord_le_offset(self) -> float:
        """Distance of the leading edge of the mean aerodynamic chord behind that of the root [m]."""
        fraction = (1.0 + 2.0 * self.taper_ratio) / (3.0 * (1.0 + self.taper_ratio))
        return fraction * self.tip_le_offset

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
