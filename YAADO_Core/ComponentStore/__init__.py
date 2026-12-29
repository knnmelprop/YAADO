"""Pydantic v2 configuration schemas for YAADO vehicles."""
from typing import Annotated

from pydantic import BaseModel, Field

from .aero_surfaces import AnyAeroComponent, Fins, Wings
from .body import AnyBodyComponent, AxisymmetricBody
from .mass import MassProperties
from .propulsion import (
    AnyBoosterComponent,
    AnyPropulsionComponent,
    AnyRamjetComponent,
    InletGeometry,
    RamjetEngine,
    SolidMotor,
    TurbojetEngine,
)

AnyComponent = Annotated[
    MassProperties | AnyBodyComponent | AnyPropulsionComponent | AnyAeroComponent,
    Field(discriminator="type")
]

# Standard tuples for runtime isinstance() checks and CLI menu generation
AERO_COMPONENTS: tuple[type[Fins | Wings], ...] = (Fins, Wings)
BODY_COMPONENTS = (AxisymmetricBody,)
FIN_COMPONENTS = (Fins,)
PROPULSION_COMPONENTS = (SolidMotor, RamjetEngine, TurbojetEngine)
BOOSTER_COMPONENTS = (SolidMotor,)
RAMJET_COMPONENTS = (RamjetEngine,)
TURBOJET_COMPONENTS = (TurbojetEngine,)
ALL_COMPONENTS: tuple[type[BaseModel], ...] = (
    (MassProperties,) + AERO_COMPONENTS + BODY_COMPONENTS + PROPULSION_COMPONENTS
)

__all__ = [
    "AERO_COMPONENTS",
    "ALL_COMPONENTS",
    "BODY_COMPONENTS",
    "BOOSTER_COMPONENTS",
    "FIN_COMPONENTS",
    "PROPULSION_COMPONENTS",
    "RAMJET_COMPONENTS",
    "TURBOJET_COMPONENTS",
    "AnyAeroComponent",
    "AnyBodyComponent",
    "AnyBoosterComponent",
    "AnyComponent",
    "AnyPropulsionComponent",
    "AnyRamjetComponent",
    "InletGeometry",
    "MassProperties",
]
