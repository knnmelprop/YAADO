"""Tests for the vehicle container."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.YAADO_Core.modules.aircraft_layouts import WING, aircraft
from YAADO_Core.ComponentStore import EQUIPMENT_COMPONENTS
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig

EQUIPMENT = {
    "tank": {"type": "fuel_tank", "fuel_mass": 2.0, "cg_from_nose": 0.6},
    "camera": {"type": "equipment", "is_payload": True},
}


def test_equipment_is_part_of_the_vehicle_and_survives_a_toml_file(tmp_path: Path) -> None:
    vehicle = aircraft("conventional", equipment=EQUIPMENT)
    assert list(vehicle.get_components_by_type(EQUIPMENT_COMPONENTS)) == ["tank", "camera"]
    vehicle.to_toml(tmp_path / "vehicle.toml")
    assert BaseVehicleConfig.from_toml(tmp_path / "vehicle.toml") == vehicle


def test_names_are_unique_in_every_store() -> None:
    with pytest.raises(ValueError, match="Duplicate component names.*wing"):
        aircraft("conventional", equipment={"wing": EQUIPMENT["tank"]})


def test_only_one_wing_can_be_the_reference() -> None:
    with pytest.raises(ValueError, match="Only one wing"):
        aircraft("conventional", aero_surfaces={"wing": WING, "other": WING})
