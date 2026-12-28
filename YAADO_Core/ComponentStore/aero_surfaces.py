'''This module provides the standardized Pydantic components used to 
    represent aerodynamic lifting surfaces (wings, fins) and control surfaces.
'''

from __future__ import annotations

from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .mass import MassProperties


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
    """Wing with two equal halves, defined by its span, aspect ratio, sweep and taper.

    Give it a position on the body: solvers leave out a wing without one.

    Note:
        Example values are taken from the AGM-84 Harpoon.

    Attributes:
        aspect_ratio: Wing aspect ratio b^2/S. (> 0)
        sweep: Quarter-chord sweep in degrees. (Range: -10 to 70)
        taper_ratio: Tip/root chord ratio. (Range: 0 to 1)
        span: Wing span in meters. (> 0)
        dihedral: Dihedral angle in degrees. (Range: -20 to 20)
        airfoil_root: Root airfoil designation (e.g. "NACA2412").
        airfoil_tip: Tip airfoil designation. Defaults to root airfoil if omitted.
        root_le_from_nose: Axial position of the root leading edge at the centerline, measured
            from the nose tip in meters. Defaults to None: not placed on the vehicle. (>= 0)
        control_surfaces: List of control surfaces attached to the wing.
        mass: Mass Properties
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "span": "m",
        "sweep": "deg",
        "dihedral": "deg",
        "root_le_from_nose": "m",
    }
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("span", "aspect_ratio", "sweep")

    type: Literal["wing"] = Field(default="wing", frozen=True)

    aspect_ratio: float = Field(
        gt=0.0, 
        le=50.0,
        examples=[2.30],
        description='''Wing aspect ratio b^2/S. (> 0)'''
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
        description='''Wing span in meters. (> 0)'''
    )
    
    dihedral: float = Field(
        default=0.0,
        ge=-20.0, 
        le=20.0,
        examples=[0.0],
        description='''Dihedral angle in degrees. (Range: -20 to 20)'''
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
        description='''Axial position of the root leading edge at the centerline, measured from the nose tip in meters. Defaults to None: not placed on the vehicle. (>= 0)'''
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
    def mean_aerodynamic_chord(self) -> float:
        """Mean aerodynamic chord of the trapezoidal planform [m]."""
        taper = self.taper_ratio
        area = self.span**2 / self.aspect_ratio
        chord_root = 2.0 * area / (self.span * (1.0 + taper))
        return 2.0 / 3.0 * chord_root * (1.0 + taper + taper**2) / (1.0 + taper)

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


AnyAeroComponent = Annotated[
    Fins | Wings, 
    Field(discriminator="type")
]
