'''This module provides the standardized Pydantic components used to 
    represent axisymmetric bodies and fuselages.
'''

from __future__ import annotations

from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .mass import MassProperties


class AxisymmetricBody(BaseModel):
    """Body of revolution with a nose, a cylinder, an optional tail cone and a flat base.

    The nose is as wide as the body unless ``nose_diameter`` says otherwise. A cone of
    ``transition_length`` then joins the two, as behind a payload bay or a wide fairing.

    Start a vehicle with the main body: its nose tip is the origin of every position. Its
    frontal area and diameter are the reference of most solvers. Pods, booms and nacelles
    are further bodies with a position of their own.

    Note:
        Example values are taken from the AGM-84 Harpoon.

    Attributes:
        length: Total body length in meters. (> 0)
        diameter: Body diameter in meters. (> 0)
        nose_type: Nose shape ("ogive", "conical" or "hemispherical"). Defaults to ogive.
        nose_length: Length of the nose section in meters. Defaults to None if unmeasured. (> 0)
        nose_diameter: Diameter at the base of the nose in meters. Defaults to None: the
            body diameter. (> 0)
        transition_length: Length of the cone between the base of the nose and the body in
            meters, part of ``length``. Defaults to None: a sudden step, which only a nose
            narrower than the body can have. (> 0)
        total_length: Total length of the vehicle including protrusions in meters. Defaults to None if unmeasured. (> 0)
        max_diameter: Maximum diameter including any transitions in meters. Defaults to None if unmeasured. (> 0)
        tail_length: Length of the tail cone in meters, part of ``length``. Defaults to None: no tail cone. (> 0)
        tail_diameter: Diameter of the base behind the tail cone in meters. (> 0)
        tail_type: Shape of the tail cone: "conical" starts with a corner; "smooth" curves over
            its first half and is straight behind it, as on most airplanes. Defaults to
            "conical".
        tail_rise: Height of the center of the base above the body axis in meters, for clearance
            from the ground at takeoff. The top of the body stays level if it is half the
            difference between diameter and tail_diameter. Defaults to 0. (At most tail_length)
        x_from_nose: Axial position of this body's own nose tip, measured from the vehicle's
            nose tip in meters. Defaults to 0, as for the main body. (>= 0)
        y: Lateral position of the body axis in meters, positive to starboard. Defaults to 0.
        z: Height of the body axis above the main one in meters. Defaults to 0.
        mirrored: Whether a second, equal body is on the port side, such as twin booms. Its
            mass covers both. Defaults to False.
        mass: Mass Properties
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "length": "m",
        "diameter": "m",
        "nose_length": "m",
        "nose_diameter": "m",
        "transition_length": "m",
        "total_length": "m",
        "max_diameter": "m",
        "tail_length": "m",
        "tail_diameter": "m",
        "tail_rise": "m",
        "x_from_nose": "m",
        "y": "m",
        "z": "m",
    }
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("length", "diameter")

    type: Literal["axisymmetric_body"] = Field(default="axisymmetric_body", frozen=True)

    length: float = Field(
        gt=0.0,
        examples=[3.84],
        description='''Total body length in meters. (> 0)'''
    )
    
    diameter: float = Field(
        gt=0.0,
        examples=[0.343],
        description='''Body diameter in meters. (> 0)'''
    )
    
    nose_type: Literal["ogive", "conical", "hemispherical"] = Field(
        default="ogive",
        examples=["ogive"],
        description='''Nose shape ("ogive", "conical" or "hemispherical"). Defaults to ogive.'''
    )
    
    nose_length: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[0.75],
        description='''Length of the nose section in meters. Defaults to None if unmeasured. (> 0)'''
    )
    
    nose_diameter: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[None],
        description='''Diameter at the base of the nose in meters. Defaults to None: the body diameter. (> 0)'''
    )

    transition_length: float | None = Field(
        default=None,
        gt=0.0,
        examples=[None],
        description='''Length of the cone between the base of the nose and the body in meters, part of the length. Defaults to None: a sudden step, which only a nose narrower than the body can have. (> 0)'''
    )
    
    total_length: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[None],
        description='''Total length of the vehicle including protrusions in meters. Defaults to None if unmeasured. (> 0)'''
    )
    
    max_diameter: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[None],
        description='''Maximum diameter including any transitions in meters. Defaults to None if unmeasured. (> 0)'''
    )

    tail_length: float | None = Field(
        default=None,
        gt=0.0,
        examples=[None],
        description='''Length of the tail cone in meters, part of the length. Defaults to None: no tail cone. (> 0)'''
    )

    tail_diameter: float | None = Field(
        default=None,
        gt=0.0,
        examples=[None],
        description='''Diameter of the base behind the tail cone in meters. (> 0)'''
    )

    tail_type: Literal["conical", "smooth"] = Field(
        default="conical",
        examples=["conical"],
        description='''Shape of the tail cone: conical starts with a corner; smooth curves over its first half and is straight behind it, as on most airplanes. Defaults to conical.'''
    )

    tail_rise: float = Field(
        default=0.0,
        examples=[0.0],
        description='''Height of the center of the base above the body axis in meters, for clearance from the ground at takeoff. The top of the body stays level if it is half the difference between diameter and tail diameter. Defaults to 0. (At most the tail length)'''
    )

    x_from_nose: float = Field(
        default=0.0,
        ge=0.0,
        examples=[0.0],
        description='''Axial position of this body's own nose tip, measured from the vehicle's nose tip in meters. Defaults to 0, as for the main body. (>= 0)'''
    )

    y: float = Field(
        default=0.0,
        examples=[0.0],
        description='''Lateral position of the body axis in meters, positive to starboard. Defaults to 0.'''
    )

    z: float = Field(
        default=0.0,
        examples=[0.0],
        description='''Height of the body axis above the main one in meters. Defaults to 0.'''
    )

    mirrored: bool = Field(
        default=False,
        examples=[False],
        description='''Whether a second, equal body is on the port side, such as twin booms. Its mass covers both. Defaults to False.'''
    )

    mass: MassProperties | None = Field(
        default=None,
        examples=[
            {
                "type": "mass",
                "cg_from_nose": 2.05,
                "cg_source": "AGM-84A baseline mass properties document",
                "total_mass": 520.0,
            }
        ],
        description='''Mass properties.'''
    )

    @property
    def is_at_origin(self) -> bool:
        """Whether its nose tip is the origin, as for the main body."""
        return self.x_from_nose == self.y == self.z == 0.0

    @model_validator(mode="after")
    def _tail_cone_fits(self) -> AxisymmetricBody:
        """Require a complete tail cone that narrows and leaves room for the nose."""
        if (self.tail_length is None) != (self.tail_diameter is None):
            raise ValueError("a tail cone needs both tail_length and tail_diameter")
        if self.tail_length is None and (self.tail_type != "conical" or self.tail_rise != 0.0):
            raise ValueError("tail_type and tail_rise need tail_length and tail_diameter")
        if self.tail_length is not None and abs(self.tail_rise) > self.tail_length:
            raise ValueError("tail_rise is larger than tail_length")
        if self.tail_length is not None and self.tail_diameter is not None:
            if self.tail_diameter >= self.diameter:
                raise ValueError("tail_diameter must be smaller than diameter")
            if self.tail_length + (self.nose_length or 0.0) > self.length:
                raise ValueError("the nose and the tail cone are longer than the body")
        return self

    @model_validator(mode="after")
    def _transition_fits(self) -> AxisymmetricBody:
        """Require a cone behind a nose wider than the body, and room for it."""
        if self.transition_length is None:
            if self.nose_diameter is not None and self.nose_diameter > self.diameter:
                raise ValueError(
                    "nose_diameter is wider than the body: set transition_length for the cone "
                    "between them, or leave nose_diameter empty"
                )
            return self
        if self.nose_diameter is None:
            raise ValueError("transition_length needs nose_diameter, the diameter in front of the cone")
        parts = (self.nose_length or 0.0) + self.transition_length + (self.tail_length or 0.0)
        if parts > self.length:
            raise ValueError("the nose, the transition and the tail cone are longer than the body")
        return self

    @model_validator(mode="after")
    def _pair_is_apart(self) -> AxisymmetricBody:
        """Require a mirrored pair of bodies to be beside the symmetry plane."""
        if self.mirrored and self.y <= 0.0:
            raise ValueError("a mirrored body needs y > 0, the position of the starboard one")
        return self


AnyBodyComponent = Annotated[
    AxisymmetricBody, 
    Field(discriminator="type")
]