"""Tests of the OpenRocket module; the flight itself needs Java and OPENROCKET_JAR."""

import tomllib
from pathlib import Path

import pytest

from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.methods.openrocket.openrocket_flight import (
    FlightSettings,
    OpenRocketAnalysis,
    model_input,
    openrocket_problem,
    parse_output,
)
from YAADO_Core.modules.stability_control.methods.barrowman.barrowman_stability import (
    BarrowmanStabilityAnalysis,
)

ROOT = Path(__file__).resolve().parents[6]
EXAMPLE = ROOT / "Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml"


@pytest.fixture
def vehicle() -> BaseVehicleConfig:
    return BaseVehicleConfig.model_validate(tomllib.loads(EXAMPLE.read_text(encoding="utf-8")))


def read_input(text: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in text.splitlines() if not line.startswith("fin="))


def test_model_input_keeps_mass_cg_and_impulse(vehicle):
    text, _ = model_input(vehicle, FlightSettings())
    values = read_input(text)
    motor = vehicle.propulsion["launch_booster"]

    structure = float(values["structure_mass"])
    motor_cg = float(values["length"]) - motor.casing_length / 2
    assert structure + motor.propellant_mass == pytest.approx(520.0)
    cg = (structure * float(values["structure_cg"]) + motor.propellant_mass * motor_cg) / 520.0
    assert cg == pytest.approx(2.05)

    times = [float(v) for v in values["time"].split(",")]
    thrusts = [float(v) for v in values["thrust"].split(",")]
    impulse = sum(
        (times[i + 1] - times[i]) * (thrusts[i] + thrusts[i + 1]) / 2 for i in range(len(times) - 1)
    )
    assert impulse == pytest.approx(motor.total_impulse)
    assert sum(line.startswith("fin=") for line in text.splitlines()) == 2


def test_model_input_needs_total_mass(vehicle):
    mass = vehicle.mass_properties.model_copy(update={"total_mass": None})
    with pytest.raises(ValueError, match="total_mass"):
        model_input(vehicle.model_copy(update={"mass_properties": mass}), FlightSettings())


def test_parse_output_skips_program_log():
    values, samples, warnings = parse_output(
        "INFO log\n@@cp=2.2\n@@sample=0.0,1.0,2.0,0.1\n@@warning=No recovery\n"
    )
    assert values == {"cp": 2.2}
    assert samples[0].altitude == 1.0
    assert warnings == ["No recovery"]


@pytest.mark.skipif(openrocket_problem() is not None, reason="OpenRocket is not installed")
def test_flight_matches_yaado_barrowman(vehicle):
    analysis = OpenRocketAnalysis()
    analysis.setup(vehicle, enable_logging=False)
    results = analysis.execute()
    barrowman = BarrowmanStabilityAnalysis()
    barrowman.setup(vehicle, enable_logging=False)
    reference = barrowman.execute()

    assert results.liftoff_mass == pytest.approx(520.0)
    assert results.cn_alpha == pytest.approx(reference.cn_alpha, rel=1e-3)
    assert results.cp == pytest.approx(reference.cp, abs=0.01)
    assert results.apogee_altitude > 1000.0
