"""Thrust and consumption of turbojets and electric propellers over airspeed and altitude.

A solver asks a :class:`ThrustSource` for the largest thrust at a speed and for what a smaller
thrust consumes, and does not need to know the kind of engine.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import numpy as np
import numpy.typing as npt

from YAADO_Core.ComponentStore import (
    BATTERY_COMPONENTS,
    FUEL_TANK_COMPONENTS,
    PROPELLER_COMPONENTS,
    TURBOJET_COMPONENTS,
    AnyPropellerComponent,
    AnyTurbojetComponent,
)
from YAADO_Core.Foundation.atmosphere import AtmosphereState
from YAADO_Core.Foundation.constants import RHO0_ISA
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig

FloatArray = npt.NDArray[np.float64]

_BISECTIONS = 60


class ThrustSource(Protocol):
    """One engine. Speeds and thrusts are arrays of one shape."""

    def max_thrust(self, velocity: FloatArray, air: AtmosphereState) -> FloatArray:
        """Largest continuous thrust at each airspeed [N]."""
        ...

    def consumption(
        self, thrust: FloatArray, velocity: FloatArray, air: AtmosphereState
    ) -> FloatArray:
        """Fuel flow [kg/s] or battery power [W] for a thrust the engine can give."""
        ...


def _largest(allowed: Callable[[FloatArray], npt.NDArray[np.bool_]], upper: FloatArray) -> FloatArray:
    """Largest value between 0 and ``upper`` that is allowed, where all smaller ones are too."""
    low, high = np.zeros_like(upper), upper.copy()
    low = np.where(allowed(high), high, low)
    for _ in range(_BISECTIONS):
        middle = 0.5 * (low + high)
        good = allowed(middle)
        low, high = np.where(good, middle, low), np.where(good, high, middle)
    return low


@dataclass(frozen=True)
class TurbojetThrust:
    """Turbojet whose thrust falls with the air density and, with an air mass flow, with speed.

    The exhaust speed stays that of the static engine. The fuel flow rises in a straight line
    from idle to full thrust, or with a constant specific consumption if the idle is unknown.

    Attributes:
        engine: Turbojet component.
    """

    engine: AnyTurbojetComponent

    def max_thrust(self, velocity: FloatArray, air: AtmosphereState) -> FloatArray:
        """Largest thrust at each airspeed, 0 outside the engine's Mach range [N]."""
        density_ratio = air.density / RHO0_ISA
        ram_drag = (self.engine.mass_flow or 0.0) * velocity
        thrust = density_ratio * np.maximum(self.engine.thrust - ram_drag, 0.0)
        mach = velocity / air.speed_of_sound
        low, high = self.engine.mach_range
        return np.where((mach >= low) & (mach <= high), thrust, 0.0)

    def consumption(
        self, thrust: FloatArray, velocity: FloatArray, air: AtmosphereState
    ) -> FloatArray:
        """Fuel flow [kg/s]."""
        idle = self.engine.idle_fuel_flow
        if idle is None:
            return self.engine.sfc * thrust
        limit = self.max_thrust(velocity, air)
        throttle = np.divide(thrust, limit, out=np.zeros_like(thrust), where=limit > 0.0)
        full = self.engine.sfc * self.engine.thrust
        return air.density / RHO0_ISA * (idle + (full - idle) * throttle)


@dataclass(frozen=True)
class PropellerThrust:
    """Electric propeller, as an actuator disk or from its measured tables.

    Attributes:
        engine: Electric propeller component.
    """

    engine: AnyPropellerComponent

    def _coefficients(self, advance: FloatArray) -> tuple[FloatArray, FloatArray]:
        """Thrust and power coefficients of the tables; no thrust past their last advance ratio."""
        table = self.engine.advance_ratio or ()
        thrust = np.interp(advance, table, self.engine.thrust_coefficient or (), right=0.0)
        return np.maximum(thrust, 0.0), np.interp(advance, table, self.engine.power_coefficient or ())

    def _forces(
        self, speed: FloatArray, velocity: FloatArray, air: AtmosphereState
    ) -> tuple[FloatArray, FloatArray]:
        """Thrust [N] and shaft power [W] of the tables at a propeller speed [1/s]."""
        diameter = self.engine.diameter
        turning = np.maximum(speed, 1.0e-9)
        thrust, power = self._coefficients(velocity / (turning * diameter))
        thrust *= air.density * turning**2 * diameter**4
        return thrust, power * air.density * turning**3 * diameter**5

    def _shaft_power(
        self, thrust: FloatArray, velocity: FloatArray, air: AtmosphereState
    ) -> FloatArray:
        """Shaft power of the actuator disk for a thrust [W]."""
        area = math.pi * self.engine.diameter**2 / 4.0
        half = 0.5 * velocity
        induced = np.sqrt(half**2 + thrust / (2.0 * air.density * area)) - half
        return thrust * (velocity + induced) / self.engine.efficiency

    def _max_speed(self, velocity: FloatArray, air: AtmosphereState) -> FloatArray:
        """Fastest that the motor can turn the propeller of the tables [1/s]."""
        upper = np.full_like(velocity, (self.engine.max_rpm or 0.0) / 60.0)
        limit = self.engine.max_power
        return _largest(lambda speed: self._forces(speed, velocity, air)[1] <= limit, upper)

    def max_thrust(self, velocity: FloatArray, air: AtmosphereState) -> FloatArray:
        """Largest thrust at each airspeed [N]."""
        if self.engine.advance_ratio is not None:
            return self._forces(self._max_speed(velocity, air), velocity, air)[0]
        limit = self.engine.max_power
        # The static thrust of an ideal propeller is the largest at any speed.
        area = math.pi * self.engine.diameter**2 / 4.0
        static = (2.0 * air.density * area * (limit * self.engine.efficiency) ** 2) ** (1.0 / 3.0)
        upper = np.full_like(velocity, 1.001 * static)
        return _largest(lambda thrust: self._shaft_power(thrust, velocity, air) <= limit, upper)

    def consumption(
        self, thrust: FloatArray, velocity: FloatArray, air: AtmosphereState
    ) -> FloatArray:
        """Battery power [W]."""
        if self.engine.advance_ratio is None:
            return self._shaft_power(thrust, velocity, air) / self.engine.motor_efficiency
        speed = _largest(
            lambda turning: self._forces(turning, velocity, air)[0] <= thrust,
            self._max_speed(velocity, air),
        )
        return self._forces(speed, velocity, air)[1] / self.engine.motor_efficiency


@dataclass(frozen=True)
class Propulsion:
    """The engines that fly an aircraft together, and what they consume.

    Attributes:
        names: Component names of the engines.
        engines: The engines, all of one kind.
        is_electric: Whether they use a battery instead of fuel.
        stored: Fuel in the full tanks [kg], or energy of the full batteries [J].
        assumptions: Choices made where the vehicle leaves the thrust open.
    """

    names: tuple[str, ...]
    engines: tuple[ThrustSource, ...]
    is_electric: bool
    stored: float
    assumptions: tuple[str, ...]

    def max_thrust(self, velocity: FloatArray, air: AtmosphereState) -> FloatArray:
        """Largest thrust of all engines at each airspeed [N]."""
        return np.sum([engine.max_thrust(velocity, air) for engine in self.engines], axis=0)

    def consumption(
        self, thrust: FloatArray, velocity: FloatArray, air: AtmosphereState
    ) -> FloatArray:
        """Fuel flow [kg/s] or battery power [W], with all engines at the same share of thrust."""
        largest = [engine.max_thrust(velocity, air) for engine in self.engines]
        total = np.maximum(np.sum(largest, axis=0), 1.0e-12)
        return np.sum(
            [
                engine.consumption(thrust * limit / total, velocity, air)
                for engine, limit in zip(self.engines, largest, strict=True)
            ],
            axis=0,
        )


def _turbojet_notes(engines: dict[str, AnyTurbojetComponent]) -> list[str]:
    """What the turbojet model leaves out."""
    notes = [
        f"'{name}' has no idle_fuel_flow, so it burns fuel in proportion to its thrust. Small "
        "turbojets burn about a fifth of the full flow at idle: at low throttle the range and "
        "endurance are far too long."
        for name, engine in engines.items()
        if engine.idle_fuel_flow is None
    ]
    notes += [
        f"'{name}' has no mass_flow, so its thrust does not fall with speed."
        for name, engine in engines.items()
        if engine.mass_flow is None
    ]
    return notes


def _propeller_notes(engines: dict[str, AnyPropellerComponent]) -> list[str]:
    """What the propeller model leaves out."""
    return [
        f"'{name}' has no propeller tables: it is an ideal propeller times its efficiency of "
        f"{engine.efficiency:g}, with full motor power at any speed and altitude. A fixed-pitch "
        "propeller cannot use it everywhere, so the highest speed and the ceiling are optimistic."
        for name, engine in engines.items()
        if engine.advance_ratio is None
    ]


def propulsion_from_vehicle(vehicle: BaseVehicleConfig, engines: str | None = None) -> Propulsion:
    """Resolve the engines that fly the aircraft and their fuel or batteries.

    Args:
        vehicle: Vehicle with turbojets or electric propellers.
        engines: Comma-separated names of the engines to use. Defaults to all of them.

    Raises:
        ValueError: If there is no such engine, a name is unknown, or the engines are of two
            kinds.
    """
    jets = vehicle.get_components_by_type(TURBOJET_COMPONENTS)
    propellers = vehicle.get_components_by_type(PROPELLER_COMPONENTS)
    available = [*jets, *propellers]
    if not available:
        raise ValueError("Needs a turbojet (TurbojetEngine) or an electric propeller (ElectricPropeller)")
    chosen = [name.strip() for name in (engines or "").split(",") if name.strip()] or available
    unknown = [name for name in chosen if name not in available]
    if unknown:
        raise ValueError(f"Unknown engines: {', '.join(unknown)}. Available: {', '.join(available)}")
    jets = {name: jet for name, jet in jets.items() if name in chosen}
    propellers = {name: item for name, item in propellers.items() if name in chosen}
    if jets and propellers:
        raise ValueError(
            f"Turbojets and propellers together are not modeled: choose the engines among {', '.join(available)}"
        )
    if jets:
        tanks = vehicle.get_components_by_type(FUEL_TANK_COMPONENTS).values()
        return Propulsion(
            names=tuple(jets),
            engines=tuple(TurbojetThrust(jet) for jet in jets.values()),
            is_electric=False,
            stored=sum(tank.fuel_mass for tank in tanks),
            assumptions=tuple(_turbojet_notes(jets)),
        )
    batteries = vehicle.get_components_by_type(BATTERY_COMPONENTS).values()
    return Propulsion(
        names=tuple(propellers),
        engines=tuple(PropellerThrust(item) for item in propellers.values()),
        is_electric=True,
        stored=sum(battery.energy for battery in batteries),
        assumptions=tuple(_propeller_notes(propellers)),
    )
