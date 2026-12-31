"""Pydantic v2 configuration schemas for YAADO vehicles."""
from typing import Annotated

from pydantic import BaseModel, Field

from .aero_surfaces import AnyAeroComponent, AnyWingComponent, Fins, Wings, WingStation
from .body import AnyBodyComponent, AxisymmetricBody
from .equipment import (
    AnyEquipmentComponent,
    AnyFuelTankComponent,
    Battery,
    Equipment,
    FuelTank,
)
from .mass import MassProperties
from .propulsion import (
    AnyBoosterComponent,
    AnyPropellerComponent,
    AnyPropulsionComponent,
    AnyRamjetComponent,
    AnyTurbojetComponent,
    ElectricPropeller,
    InletGeometry,
    RamjetEngine,
    SolidMotor,
    TurbojetEngine,
)

AnyComponent = Annotated[
    MassProperties
    | AnyBodyComponent
    | AnyPropulsionComponent
    | AnyAeroComponent
    | AnyEquipmentComponent,
    Field(discriminator="type")
]

# Standard tuples for runtime isinstance() checks and CLI menu generation
AERO_COMPONENTS: tuple[type[Fins | Wings], ...] = (Fins, Wings)
BODY_COMPONENTS = (AxisymmetricBody,)
WING_COMPONENTS = (Wings,)
FIN_COMPONENTS = (Fins,)
PROPULSION_COMPONENTS: tuple[
    type[SolidMotor | RamjetEngine | TurbojetEngine | ElectricPropeller], ...
] = (SolidMotor, RamjetEngine, TurbojetEngine, ElectricPropeller)
BOOSTER_COMPONENTS = (SolidMotor,)
RAMJET_COMPONENTS = (RamjetEngine,)
TURBOJET_COMPONENTS = (TurbojetEngine,)
PROPELLER_COMPONENTS = (ElectricPropeller,)
EQUIPMENT_COMPONENTS: tuple[type[FuelTank | Battery | Equipment], ...] = (
    FuelTank,
    Battery,
    Equipment,
)
FUEL_TANK_COMPONENTS = (FuelTank,)
BATTERY_COMPONENTS = (Battery,)
CARGO_COMPONENTS = (Equipment,)
ALL_COMPONENTS: tuple[type[BaseModel], ...] = (
    MassProperties,
    *AERO_COMPONENTS,
    *BODY_COMPONENTS,
    *PROPULSION_COMPONENTS,
    *EQUIPMENT_COMPONENTS,
)

__all__ = [
    "AERO_COMPONENTS",
    "ALL_COMPONENTS",
    "BATTERY_COMPONENTS",
    "BODY_COMPONENTS",
    "BOOSTER_COMPONENTS",
    "CARGO_COMPONENTS",
    "EQUIPMENT_COMPONENTS",
    "FIN_COMPONENTS",
    "FUEL_TANK_COMPONENTS",
    "PROPELLER_COMPONENTS",
    "PROPULSION_COMPONENTS",
    "RAMJET_COMPONENTS",
    "TURBOJET_COMPONENTS",
    "WING_COMPONENTS",
    "AnyAeroComponent",
    "AnyBodyComponent",
    "AnyBoosterComponent",
    "AnyComponent",
    "AnyEquipmentComponent",
    "AnyFuelTankComponent",
    "AnyPropellerComponent",
    "AnyPropulsionComponent",
    "AnyRamjetComponent",
    "AnyTurbojetComponent",
    "AnyWingComponent",
    "ElectricPropeller",
    "InletGeometry",
    "MassProperties",
    "WingStation",
    "Wings",
]
