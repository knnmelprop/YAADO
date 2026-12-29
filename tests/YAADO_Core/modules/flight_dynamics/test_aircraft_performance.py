"""Tests for the steady flight performance of aircraft."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from tests.YAADO_Core.modules.aircraft_layouts import LAYOUTS, aircraft
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.constants import G0
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.containers import AircraftPerformanceResults
from YAADO_Core.modules.flight_dynamics.methods.aircraft_performance.aircraft_performance import (
    AircraftPerformanceAnalysis,
    format_envelope_csv,
    format_speeds_csv,
)
from YAADO_Core.modules.wind_tunnel.methods.drag_buildup.drag_buildup import (
    drag_model_from_vehicle,
)

VELIS = Path(__file__).resolve().parents[4] / "Hangar/examples/VELIS_ELECTRO/VELIS_ELECTRO.toml"
JET = {
    "propulsion": {
        "jet": {
            "type": "turbojet_engine", "name": "small jet", "thrust": 60.0, "sfc": 4.0e-5,
            "mass_flow": 0.15, "mach_range": [0.0, 0.6],
        }
    },
    "equipment": {"tank": {"type": "fuel_tank", "fuel_mass": 2.0, "cg_from_nose": 0.6}},
}
ELECTRIC = {
    "propulsion": {
        "motor": {"type": "electric_propeller", "name": "motor", "max_power": 500.0, "diameter": 0.33}
    },
    "equipment": {"battery": {"type": "battery", "energy": 8.0e5}},
}


def _fly(vehicle: BaseVehicleConfig, **settings: Any) -> AircraftPerformanceResults:
    analysis = AircraftPerformanceAnalysis()
    analysis.setup(vehicle, enable_logging=False, **settings)
    return analysis.execute()


@pytest.mark.parametrize("parts", [JET, ELECTRIC], ids=["jet", "electric"])
@pytest.mark.parametrize("layout", LAYOUTS)
def test_every_layout_flies(layout: str, parts: dict[str, Any]) -> None:
    results = _fly(aircraft(layout, **parts), altitude_m=500.0)
    assert results.best_endurance_speed is not None and results.best_range_speed is not None
    assert results.stall_speed < results.best_endurance_speed < results.best_range_speed < results.max_speed
    assert results.climb_rate > 0.0
    assert 0.0 < results.cruise_throttle < 1.0
    assert results.best_range is not None and results.cruise_range is not None
    # Without a given cruise speed, the cruise is at the speed of the best range.
    assert 0.98 * results.best_range < results.cruise_range <= results.best_range * (1.0 + 1e-9)
    assert (results.cruise_fuel_flow is None) == (results.cruise_power is not None)


def test_stall_and_glide_match_their_closed_forms() -> None:
    vehicle = aircraft("conventional", **ELECTRIC)
    results = _fly(vehicle, cl_max=1.3, oswald_efficiency=0.8, altitude_m=1000.0)
    air = isa_atmosphere(1000.0)
    assert results.stall_speed == pytest.approx(math.sqrt(2.0 * 8.0 * G0 / (air.density * 0.72 * 1.3)))
    model, _ = drag_model_from_vehicle(vehicle, oswald_efficiency=0.8)
    cd0 = model.cd0(results.glide_speed, air)
    # The zero-lift drag coefficient changes little with the Reynolds number.
    assert results.max_lift_to_drag == pytest.approx(
        0.5 / math.sqrt(cd0 / (math.pi * 8.0 * 0.8)), rel=0.01
    )


def test_the_highest_speed_balances_thrust_and_drag() -> None:
    vehicle = aircraft("t_tail", **JET)
    results = _fly(vehicle)
    model, _ = drag_model_from_vehicle(vehicle)
    drag = model.drag(results.max_speed, isa_atmosphere(0.0), 8.0 * G0)
    assert drag == pytest.approx(60.0 - 0.15 * results.max_speed, rel=1e-3)


def test_fuel_range_agrees_with_breguet() -> None:
    # At a constant lift coefficient, V L/D falls with the square root of the mass.
    results = _fly(aircraft("tailless", **JET), energy_reserve=0.0, max_laminar_fraction=0.0)
    assert results.best_range is not None and results.best_range_speed is not None
    start = next(
        point for point in results.speeds if point.velocity >= results.best_range_speed - 1e-9
    )
    ratio = 8.0 * G0 / start.drag
    breguet = 2.0 * start.velocity * ratio / (G0 * 4.0e-5) * (1.0 - math.sqrt(6.0 / 8.0))
    assert results.best_range == pytest.approx(breguet, rel=0.02)
    assert results.usable_fuel == 2.0


def test_battery_endurance_is_energy_over_power() -> None:
    results = _fly(aircraft("v_tail", **ELECTRIC), cruise_speed=20.0, energy_reserve=0.25)
    assert results.usable_energy == pytest.approx(6.0e5)
    assert results.cruise_power is not None and results.cruise_endurance is not None
    assert results.cruise_endurance == pytest.approx(6.0e5 / results.cruise_power, rel=1e-3)
    assert results.cruise_range == pytest.approx(20.0 * results.cruise_endurance)


def test_the_climb_and_the_ceilings() -> None:
    results = _fly(aircraft("conventional", **JET))
    best = max(results.speeds, key=lambda point: point.climb_rate)
    # A climbing wing carries less than the weight, so the drag of level flight is an upper limit.
    level = best.velocity * (best.max_thrust - best.drag) / (8.0 * G0)
    assert level < results.climb_rate < 1.02 * level
    assert 0.0 < results.service_ceiling < results.absolute_ceiling
    top = results.envelope[-1]
    assert top.climb_rate == pytest.approx(0.0, abs=0.02)
    assert top.max_speed - top.min_speed < 0.5 * (results.max_speed - results.stall_speed)
    rates = [point.climb_rate for point in results.envelope]
    assert rates == sorted(rates, reverse=True)


def test_without_fuel_there_is_no_range() -> None:
    results = _fly(aircraft("conventional", propulsion=JET["propulsion"]))
    assert results.best_range is None and results.cruise_endurance is None
    assert results.max_speed > 0.0
    assert any("no fuel tank" in note for note in results.assumptions)


def test_impossible_flights_are_explained() -> None:
    weak = {**ELECTRIC["propulsion"]["motor"], "max_power": 20.0}
    with pytest.raises(ValueError, match="cannot hold level flight at 0 m"):
        _fly(aircraft("conventional", propulsion={"motor": weak}))
    with pytest.raises(ValueError, match="Level flight at 0 m is possible from"):
        _fly(aircraft("conventional", **ELECTRIC), cruise_speed=90.0)
    with pytest.raises(ValueError, match="set mass_properties.total_mass"):
        _fly(aircraft("conventional", **ELECTRIC, mass_properties=None))
    heavy = {"tank": {"type": "fuel_tank", "fuel_mass": 9.0, "cg_from_nose": 0.6}}
    with pytest.raises(ValueError, match="hold 9 kg of fuel and the whole vehicle weighs 8 kg"):
        _fly(aircraft("conventional", propulsion=JET["propulsion"], equipment=heavy))
    with pytest.raises(ValueError, match="energy_reserve"):
        _fly(aircraft("conventional", **ELECTRIC), energy_reserve=1.0)


def test_the_tables_have_a_row_for_every_point() -> None:
    results = _fly(aircraft("canard", **ELECTRIC))
    assert len(format_speeds_csv(results).splitlines()) == 1 + len(results.speeds)
    assert len(format_envelope_csv(results).splitlines()) == 1 + len(results.envelope)


@pytest.mark.parametrize(
    ("horsepower", "max_speed", "climb_rate"), [(80.0, 264.0, 6.1), (100.0, 283.0, 8.4)]
)
def test_the_published_performance_of_the_virus_sw(
    horsepower: float, max_speed: float, climb_rate: float
) -> None:
    """The airframe of the Velis with a combustion engine and a variable-pitch propeller."""
    data = BaseVehicleConfig.from_toml(VELIS).model_dump()
    data["mass_properties"]["total_mass"] = 472.5
    data["propulsion"]["motor"]["max_power"] = 745.7 * horsepower
    results = _fly(BaseVehicleConfig.model_validate(data))
    assert 3.6 * results.max_speed == pytest.approx(max_speed, rel=0.03)
    assert results.climb_rate == pytest.approx(climb_rate, rel=0.15)
    assert results.max_lift_to_drag == pytest.approx(17.0, rel=0.08)
    assert 3.6 * results.glide_speed == pytest.approx(118.0, rel=0.05)
