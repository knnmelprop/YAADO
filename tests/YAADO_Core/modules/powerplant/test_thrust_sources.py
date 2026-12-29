"""Tests for the thrust and consumption of turbojets and electric propellers."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from tests.YAADO_Core.modules.aircraft_layouts import aircraft
from YAADO_Core.ComponentStore import ElectricPropeller
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.modules.powerplant.thrust_methods.thrust_sources import (
    Propulsion,
    propulsion_from_vehicle,
)

SEA = isa_atmosphere(0.0)
JET = {
    "type": "turbojet_engine", "name": "jet", "thrust": 100.0, "sfc": 4.0e-5, "mass_flow": 0.25,
    "mach_range": [0.0, 0.5],
}
PROPELLER = {"type": "electric_propeller", "name": "motor", "max_power": 400.0, "diameter": 0.3}
TABLES = {
    "max_rpm": 10000.0, "advance_ratio": [0.0, 0.4, 0.8], "thrust_coefficient": [0.1, 0.07, 0.0],
    "power_coefficient": [0.045, 0.04, 0.015],
}
TANK = {"type": "fuel_tank", "fuel_mass": 2.0, "cg_from_nose": 0.6}
BATTERY = {"type": "battery", "energy": 5.0e5}


def _propulsion(engines: dict[str, Any], names: str | None = None, **equipment: Any) -> Propulsion:
    return propulsion_from_vehicle(
        aircraft("conventional", propulsion=engines, equipment=equipment), names
    )


def test_turbojet_thrust_falls_with_speed_density_and_mach_range() -> None:
    jet = _propulsion({"jet": JET}, tank=TANK)
    speeds = np.array([0.0, 100.0, 200.0])
    assert jet.max_thrust(speeds, SEA) == pytest.approx([100.0, 75.0, 0.0])  # Mach 0.59 at 200 m/s
    high = isa_atmosphere(5000.0)
    assert jet.max_thrust(speeds, high)[0] == pytest.approx(100.0 * high.density / SEA.density)
    assert jet.consumption(np.array([50.0]), speeds[:1], SEA) == pytest.approx([2.0e-3])
    assert (jet.is_electric, jet.stored) == (False, 2.0)


def test_the_fuel_flow_rises_in_a_line_from_idle_to_full_thrust() -> None:
    jet = _propulsion({"jet": {**JET, "idle_fuel_flow": 8.0e-4}})
    speed = np.full(3, 100.0)
    # Full thrust is 75 N at 100 m/s, and burns as much as the static 100 N.
    assert jet.consumption(np.array([0.0, 37.5, 75.0]), speed, SEA) == pytest.approx(
        [8.0e-4, 2.4e-3, 4.0e-3]
    )
    assert not any("idle_fuel_flow" in note for note in jet.assumptions)
    with pytest.raises(ValidationError, match="must be less than sfc times thrust"):
        _propulsion({"jet": {**JET, "idle_fuel_flow": 5.0e-3}})


def test_an_ideal_propeller_follows_the_actuator_disk() -> None:
    propeller = _propulsion({"motor": {**PROPELLER, "efficiency": 1.0}}, battery=BATTERY)
    area = math.pi * 0.09 / 4.0
    static = (2.0 * SEA.density * area * 400.0**2) ** (1.0 / 3.0)
    speeds = np.array([0.0, 15.0, 30.0])
    thrust = propeller.max_thrust(speeds, SEA)
    assert thrust[0] == pytest.approx(static)
    # Momentum theory: power is thrust times the speed through the disk.
    induced = -speeds / 2.0 + np.sqrt(speeds**2 / 4.0 + thrust / (2.0 * SEA.density * area))
    assert thrust * (speeds + induced) == pytest.approx(np.full(3, 400.0))
    assert np.all(thrust[1:] * speeds[1:] < 400.0)
    assert propeller.consumption(thrust, speeds, SEA) == pytest.approx(np.full(3, 400.0 / 0.85))
    assert (propeller.is_electric, propeller.stored) == (True, 5.0e5)


def test_a_propeller_with_tables_keeps_its_speed_and_power_limits() -> None:
    propeller = _propulsion({"motor": {**PROPELLER, **TABLES}})
    fastest = 10000.0 / 60.0
    fast = np.array([fastest * 0.3 * 0.75])
    # Near its last advance ratio the propeller turns at full speed with power to spare.
    expected = 0.07 * 0.05 / 0.4  # between the last two values of the table
    assert propeller.max_thrust(fast, SEA) == pytest.approx(
        [expected * SEA.density * fastest**2 * 0.3**4], rel=1e-6
    )
    # At rest the motor power limits it.
    turning = (400.0 / (0.045 * SEA.density * 0.3**5)) ** (1.0 / 3.0)
    assert turning < fastest
    static = propeller.max_thrust(np.zeros(1), SEA)
    assert static == pytest.approx([0.1 * SEA.density * turning**2 * 0.3**4], rel=1e-6)
    assert propeller.consumption(static, np.zeros(1), SEA) == pytest.approx([400.0 / 0.85], rel=1e-5)
    # Past the last advance ratio it gives no thrust.
    assert propeller.max_thrust(np.array([60.0]), SEA)[0] == 0.0


def test_several_engines_share_the_thrust() -> None:
    twin = _propulsion({"left": JET, "right": {**JET, "thrust": 50.0, "mass_flow": 0.125}})
    speed = np.array([40.0])
    assert twin.max_thrust(speed, SEA) == pytest.approx([90.0 + 45.0])
    assert twin.consumption(np.array([60.0]), speed, SEA) == pytest.approx([60.0 * 4.0e-5])
    single = _propulsion({"left": JET, "right": JET}, "left")
    assert single.max_thrust(speed, SEA) == pytest.approx([90.0])


def test_unusable_engines_are_refused() -> None:
    with pytest.raises(ValueError, match="Needs a turbojet"):
        _propulsion({})
    with pytest.raises(ValueError, match="Unknown engines: nope"):
        _propulsion({"jet": JET}, "nope")
    with pytest.raises(ValueError, match="choose the engines among jet, motor"):
        _propulsion({"jet": JET, "motor": PROPELLER})
    assert _propulsion({"jet": JET, "motor": PROPELLER}, "motor").is_electric


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"max_rpm": None}, "need max_rpm"),
        ({"power_coefficient": None}, "together, or none"),
        ({"advance_ratio": [0.0, 0.4]}, "same number of values"),
        ({"advance_ratio": [0.0, 0.8, 0.4]}, "increase"),
        ({"power_coefficient": [0.04, 0.03, 0.0]}, "windmilling"),
    ],
)
def test_incomplete_propeller_tables_are_refused(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ElectricPropeller.model_validate({**PROPELLER, **TABLES, **change})
