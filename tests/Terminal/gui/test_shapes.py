"""Vehicle geometry for the 3D view."""

from __future__ import annotations

import numpy as np
import pytest

from Terminal.gui.models import ShapePart
from Terminal.gui.shapes import vehicle_shape
from tests.Terminal.gui.conftest import ALVRJ, HARPOON, REPO
from tests.YAADO_Core.modules.aircraft_layouts import aircraft
from YAADO_Core.ComponentStore import Fins
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.outer_shape import outer_shape_from_vehicle


def _volume(part: ShapePart) -> float:
    """Enclosed volume; positive only if every triangle faces outward."""
    corners = np.array(part.vertices).reshape(-1, 3)[np.array(part.triangles).reshape(-1, 3)]
    return float(np.einsum("ij,ij->", corners[:, 0], np.cross(corners[:, 1], corners[:, 2])) / 6.0)


@pytest.mark.parametrize("vehicle_id", [ALVRJ, HARPOON])
def test_the_body_matches_the_core_geometry(vehicle_id: str) -> None:
    vehicle = BaseVehicleConfig.from_toml(REPO / "Hangar" / vehicle_id)
    shape, core = vehicle_shape(vehicle), outer_shape_from_vehicle(vehicle)
    assert shape.problem is None
    assert shape.assumptions == list(core.assumptions)
    body = shape.parts[0]
    assert body.name == core.body.name
    assert _volume(body) == pytest.approx(core.body.volume, rel=0.01)
    assert {part.name for part in shape.parts[1:]} == {panel.surface for panel in core.panels}
    reach = max(np.hypot(*np.array(p.vertices).reshape(-1, 3)[:, 1:].T).max() for p in shape.parts)
    assert reach == pytest.approx(shape.radius, rel=0.01)


@pytest.mark.parametrize(
    "change",
    [
        {"nose_diameter": 0.3},
        {"nose_diameter": 0.3, "transition_length": 0.5},
        {"nose_diameter": 0.8, "transition_length": 0.5},
    ],
    ids=["step", "narrower nose", "wider nose"],
)
def test_the_drawing_follows_the_transition(change: dict[str, float]) -> None:
    body = {"type": "axisymmetric_body", "length": 3.0, "diameter": 0.5, "nose_type": "ogive",
            "nose_length": 0.8, **change}
    vehicle = BaseVehicleConfig.model_validate({"name": "Test", "bodies": {"tube": body}})
    core = outer_shape_from_vehicle(vehicle).body
    part = vehicle_shape(vehicle).parts[0]
    assert _volume(part) == pytest.approx(core.volume, rel=0.01)
    widest = np.hypot(*np.array(part.vertices).reshape(-1, 3)[:, 1:].T).max()
    assert widest == pytest.approx(core.max_radius, abs=1e-5)


def test_the_drawing_follows_a_raised_tail() -> None:
    drawing = vehicle_shape(aircraft("raised_tail"))
    fuselage = next(part for part in drawing.parts if part.name == "fuselage")
    points = np.array(fuselage.vertices).reshape(-1, 3)
    end = points[points[:, 0] > 1.6 - 1e-6][:, 2]
    assert (end.min(), end.max()) == (pytest.approx(0.05, abs=1e-5), pytest.approx(0.1, abs=1e-5))
    assert points[:, 2].max() == pytest.approx(0.1, abs=1e-5)


def test_every_fin_triangle_belongs_to_a_fin() -> None:
    vehicle = BaseVehicleConfig.from_toml(REPO / "Hangar" / ALVRJ)
    fins = vehicle_shape(vehicle).parts[1]
    assert max(fins.triangles) == len(fins.vertices) // 3 - 1


def test_a_fin_set_knows_its_position() -> None:
    vehicle = BaseVehicleConfig.from_toml(REPO / "Hangar" / HARPOON)
    parts = {part.name: part for part in vehicle_shape(vehicle).parts}
    assert parts["mid_body_wings"].position == vehicle.aero_surfaces["mid_body_wings"].root_le_from_nose
    # Without a position in the file, the fins end at the base.
    tail = vehicle.aero_surfaces["aft_control_fins"]
    assert isinstance(tail, Fins)
    assert tail.chord_root is not None
    flush = vehicle.bodies["fuselage"].length - tail.chord_root
    assert parts["aft_control_fins"].position == pytest.approx(flush)
    assert parts["fuselage"].position is None


def test_an_unfinished_vehicle_says_what_is_missing() -> None:
    shape = vehicle_shape(BaseVehicleConfig(name="Blank"))
    assert shape.parts == []
    assert shape.problem == "Add a body to see the vehicle here."
