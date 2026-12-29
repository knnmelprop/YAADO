"""Schemas of what a vehicle carries: fuel tanks, batteries, payload and other equipment."""

from __future__ import annotations

from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from .mass import MassProperties


class FuelTank(BaseModel):
    """Fuel tank of an aircraft engine, described by its fuel when full.

    The fuel is not part of the tank's own ``mass``, so that solvers can empty it.

    Attributes:
        fuel_mass: Mass of the fuel in a full tank in kilograms. (> 0)
        cg_from_nose: Center of gravity of the fuel, measured from the nose tip of the
            vehicle in meters. (> 0)
        cg_y: Lateral center of gravity of the fuel in meters, positive to starboard.
            Defaults to 0.
        cg_z: Height of the center of gravity of the fuel in meters. Defaults to 0.
        length: Length of the tank along the vehicle in meters. Defaults to None. (> 0)
        diameter: Diameter of the tank in meters. Defaults to None. (> 0)
        mass: Mass properties of the empty tank.
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "fuel_mass": "kg",
        "cg_from_nose": "m",
        "cg_y": "m",
        "cg_z": "m",
        "length": "m",
        "diameter": "m",
    }
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("fuel_mass", "cg_from_nose")

    type: Literal["fuel_tank"] = Field(default="fuel_tank", frozen=True)

    fuel_mass: float = Field(
        gt=0.0, examples=[4.0], description="Mass of the fuel in a full tank in kilograms. (> 0)"
    )
    cg_from_nose: float = Field(
        gt=0.0,
        examples=[0.8],
        description="Center of gravity of the fuel, measured from the nose tip of the vehicle in meters. (> 0)",
    )
    cg_y: float = Field(
        default=0.0,
        examples=[0.0],
        description="Lateral center of gravity of the fuel in meters, positive to starboard. Defaults to 0.",
    )
    cg_z: float = Field(
        default=0.0,
        examples=[0.0],
        description="Height of the center of gravity of the fuel in meters. Defaults to 0.",
    )
    length: float | None = Field(
        default=None,
        gt=0.0,
        examples=[0.3],
        description="Length of the tank along the vehicle in meters. Defaults to None. (> 0)",
    )
    diameter: float | None = Field(
        default=None,
        gt=0.0,
        examples=[0.15],
        description="Diameter of the tank in meters. Defaults to None. (> 0)",
    )
    mass: MassProperties | None = Field(
        default=None,
        examples=[{"type": "mass", "cg_from_nose": 0.8, "cg_source": "estimate", "total_mass": 0.3}],
        description="Mass properties of the empty tank.",
    )


class Battery(BaseModel):
    """Battery that feeds an electric propeller.

    Attributes:
        energy: Energy of the full battery in joules: capacity in ampere-hours times the
            nominal voltage times 3600. (> 0)
        mass: Mass properties.
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {"energy": "J"}
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("energy",)

    type: Literal["battery"] = Field(default="battery", frozen=True)

    energy: float = Field(
        gt=0.0,
        examples=[266400.0],
        description="Energy of the full battery in joules: capacity in ampere-hours times the nominal voltage times 3600. (> 0)",
    )
    mass: MassProperties | None = Field(
        default=None,
        examples=[{"type": "mass", "cg_from_nose": 0.3, "cg_source": "estimate", "total_mass": 0.5}],
        description="Mass properties.",
    )


class Equipment(BaseModel):
    """Anything else on board, as a point mass: payload, avionics, landing gear.

    Attributes:
        is_payload: Whether the vehicle can fly without it. Defaults to False.
        drag_area: Drag coefficient times area in square meters, for parts in the airflow
            such as a landing gear or an antenna. Defaults to 0. (>= 0)
        mass: Mass properties.
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {"drag_area": "m^2"}
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("is_payload", "drag_area")

    type: Literal["equipment"] = Field(default="equipment", frozen=True)

    is_payload: bool = Field(
        default=False,
        examples=[True],
        description="Whether the vehicle can fly without it. Defaults to False.",
    )
    drag_area: float = Field(
        default=0.0,
        ge=0.0,
        examples=[0.0],
        description="Drag coefficient times area in square meters, for parts in the airflow such as a landing gear or an antenna. Defaults to 0. (>= 0)",
    )
    mass: MassProperties | None = Field(
        default=None,
        examples=[{"type": "mass", "cg_from_nose": 0.5, "cg_source": "estimate", "total_mass": 1.0}],
        description="Mass properties.",
    )


AnyEquipmentComponent = Annotated[
    FuelTank | Battery | Equipment, Field(discriminator="type")
]

AnyFuelTankComponent = FuelTank
