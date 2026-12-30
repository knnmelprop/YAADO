"""Wings and tails to start an airplane from."""

from __future__ import annotations

from pathlib import Path

import pytest

from Terminal.Assembly import starting_airplane, starting_parts
from YAADO_Core.ComponentStore import WING_COMPONENTS
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.outer_shape import outer_shape_from_vehicle
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import AVLAnalysis

EXAMPLES = Path(__file__).resolve().parents[3] / "Hangar" / "examples"


def test_the_starting_airplane_is_valid_and_stable_about_every_axis() -> None:
    airplane = starting_airplane("Trainer")
    assert BaseVehicleConfig.model_validate(airplane.model_dump()) == airplane
    analysis = AVLAnalysis()
    analysis.setup(airplane, enable_logging=False)
    results = analysis.execute()
    assert results.reference_wing == "wing"
    assert 0.1 < results.static_margin < 0.3
    assert results.yaw_beta > 0.02
    assert results.roll_beta < -0.02
    assert results.alpha_trim is not None
    assert 0.0 < results.alpha_trim < 5.0
    assert {control.name for control in results.controls} == {"aileron", "elevator", "rudder"}


def test_the_tail_ends_with_the_body() -> None:
    airplane = starting_airplane("Trainer")
    length = airplane.bodies["fuselage"].length
    for name in ("tailplane", "fin"):
        surface = airplane.get_component(name, WING_COMPONENTS)
        assert surface.root_le_from_nose is not None
        assert surface.root_le_from_nose + surface.chord_root == pytest.approx(length, abs=0.01)


@pytest.mark.parametrize("example", ["ALVRJ", "AGM-84_HARPOON", "VELIS_ELECTRO"])
def test_the_parts_fit_any_vehicle_with_a_body(example: str) -> None:
    vehicle = BaseVehicleConfig.from_toml(EXAMPLES / example / f"{example}.toml")
    parts = starting_parts(vehicle)
    assert [part.name for part in parts] == ["wing", "tailplane", "fin"]
    added = {f"new_{part.name}": part.component for part in parts}
    data = vehicle.model_copy(update={"aero_surfaces": {**vehicle.aero_surfaces, **added}}).model_dump()
    larger = BaseVehicleConfig.model_validate(data)
    assert set(added) <= {panel.surface for panel in outer_shape_from_vehicle(larger).panels}


def test_the_main_wing_of_the_vehicle_sizes_the_tail() -> None:
    airplane = starting_airplane("Trainer")
    data = airplane.model_dump()
    data["aero_surfaces"]["wing"]["span"] *= 1.2
    larger = BaseVehicleConfig.model_validate(data)
    before, after = starting_parts(airplane), starting_parts(larger)
    assert after[1].component.area > 1.5 * before[1].component.area
    # There can be only one reference wing.
    assert not after[0].component.is_reference


def test_there_are_no_parts_without_a_body() -> None:
    assert starting_parts(BaseVehicleConfig(name="Blank")) == ()
