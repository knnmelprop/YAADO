'''This module provides the standardized Pydantic components used to 
    represent mass properties, center of gravity (CG) and inertia.
'''

from typing import ClassVar, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

#: Relative tolerance on the largest principal moment. A flat part reaches the limit
#: exactly, so rounded values may pass it.
INERTIA_TOLERANCE = 0.01


class InertiaTensor(BaseModel):
    """Inertia of a part about its own center of gravity, along the vehicle axes.

    The tensor is ``[[ixx, -ixy, -ixz], [-ixy, iyy, -iyz], [-ixz, -iyz, izz]]``, with
    ``ixy`` the integral of ``x * y`` over the mass. Axes: x aft from the nose tip,
    y to starboard, z up.

    Attributes:
        ixx: Moment of inertia about x in kg*m^2. (> 0)
        iyy: Moment of inertia about y in kg*m^2. (> 0)
        izz: Moment of inertia about z in kg*m^2. (> 0)
        ixy: Product of inertia in kg*m^2. Defaults to 0.
        ixz: Product of inertia in kg*m^2. Defaults to 0.
        iyz: Product of inertia in kg*m^2. Defaults to 0.
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "ixx": "kg*m^2",
        "iyy": "kg*m^2",
        "izz": "kg*m^2",
        "ixy": "kg*m^2",
        "ixz": "kg*m^2",
        "iyz": "kg*m^2",
    }

    type: Literal["inertia"] = Field(default="inertia", frozen=True)

    ixx: float = Field(gt=0.0, examples=[10.2], description='''Moment of inertia about x in kg*m^2. (> 0)''')
    iyy: float = Field(gt=0.0, examples=[1570.0], description='''Moment of inertia about y in kg*m^2. (> 0)''')
    izz: float = Field(gt=0.0, examples=[1570.0], description='''Moment of inertia about z in kg*m^2. (> 0)''')
    ixy: float = Field(default=0.0, examples=[0.0], description='''Product of inertia, integral of x*y dm, in kg*m^2.''')
    ixz: float = Field(default=0.0, examples=[0.0], description='''Product of inertia, integral of x*z dm, in kg*m^2.''')
    iyz: float = Field(default=0.0, examples=[0.0], description='''Product of inertia, integral of y*z dm, in kg*m^2.''')

    @property
    def matrix(self) -> np.ndarray:
        """Inertia tensor as a 3x3 array [kg*m^2]."""
        return np.array(
            [
                [self.ixx, -self.ixy, -self.ixz],
                [-self.ixy, self.iyy, -self.iyz],
                [-self.ixz, -self.iyz, self.izz],
            ]
        )

    @model_validator(mode="after")
    def _physically_possible(self) -> "InertiaTensor":
        """Require a positive definite tensor whose principal moments obey the triangle rule."""
        principal = np.linalg.eigvalsh(self.matrix)
        if principal[0] <= 0.0:
            raise ValueError("inertia must be positive definite: a principal moment is not positive")
        if principal[2] > (principal[0] + principal[1]) * (1.0 + INERTIA_TOLERANCE):
            listed = ", ".join(f"{moment:.4g}" for moment in principal)
            raise ValueError(
                f"no body can have the principal moments {listed} kg*m^2: "
                "the largest must not exceed the sum of the other two"
            )
        return self


class MassProperties(BaseModel):
    """Mass and center of gravity, of the whole vehicle or of one component.

    The flight solvers need the total mass, and the stability solvers the center of
    gravity. The optional lateral position and inertia place a part in 3-D.

    Note:
        Example values are taken from the AGM-84 Harpoon.

    Attributes:
        cg_from_nose: Longitudinal centre of gravity measured from the nose tip of the entire vehicle in meters. Must be less than the total vehicle length. (> 0)
        cg_source: Provenance of the CG value. Examples include "estimate", "NX file_name.prt 01-01-2026", or a specific reference URL.
        total_mass: Total vehicle mass in kilograms. Defaults to None if unmeasured. (> 0)
        cg_y: Lateral center of gravity in meters, positive to starboard. Defaults to None: the center of the shape.
        cg_z: Vertical center of gravity in meters, positive up. Defaults to None: the center of the shape.
        inertia: Inertia about the center of gravity, along the vehicle axes. Defaults to None.
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "cg_from_nose": "m",
        "total_mass": "kg",
        "cg_y": "m",
        "cg_z": "m",
    }
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("total_mass", "cg_from_nose")

    type: Literal["mass"] = Field(default="mass", frozen=True)

    cg_from_nose: float = Field(
        gt=0.0,
        examples=[2.05],
        description='''Longitudinal centre of gravity measured from the nose tip of the entire vehicle in meters. Must be less than the total vehicle length. (> 0)''',
    )
    cg_source: str = Field(
        default="not provided",
        examples=["AGM-84A baseline mass properties document"],
        description='''Provenance of the CG value. Examples include "estimate", "NX file_name.prt 01-01-2026", or a specific reference URL.''',
    )
    total_mass: float | None = Field(
        default=None,
        gt=0.0,
        examples=[520.0],
        description='''Total vehicle mass in kilograms. Defaults to None if unmeasured. (> 0)''',
    )
    cg_y: float | None = Field(
        default=None,
        examples=[0.0],
        description='''Lateral center of gravity in meters, positive to starboard. Defaults to None: the center of the shape.''',
    )
    cg_z: float | None = Field(
        default=None,
        examples=[0.0],
        description='''Vertical center of gravity in meters, positive up. Defaults to None: the center of the shape.''',
    )
    inertia: InertiaTensor | None = Field(
        default=None,
        examples=[{"type": "inertia", "ixx": 10.2, "iyy": 1570.0, "izz": 1570.0}],
        description='''Inertia about the center of gravity, along the vehicle axes. Defaults to None.''',
    )
