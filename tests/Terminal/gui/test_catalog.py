"""Forms must cover every solver parameter and every component field."""

from __future__ import annotations

from fastapi.testclient import TestClient

from Terminal.gui.catalog import component_catalog, schema_fields, solver_catalog
from Terminal.solvers import REPAIRED_SOLVERS
from tests.Terminal.gui.conftest import ALVRJ, HARPOON
from YAADO_Core.ComponentStore import ALL_COMPONENTS, RamjetEngine
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig


def test_every_solver_has_a_complete_form() -> None:
    for info, descriptor in zip(solver_catalog(), REPAIRED_SOLVERS, strict=True):
        assert info.id == descriptor.solver_id
        assert [f.name for f in info.parameters] == [p.name for p in descriptor.parameters]
        for form_field, param in zip(info.parameters, descriptor.parameters, strict=True):
            assert (form_field.kind == "choice") == (param.choices is not None)
            assert form_field.required == (param.required or param.default is not None)


def test_every_component_has_a_form_and_a_valid_example() -> None:
    catalog = component_catalog()
    assert len(catalog) == len(ALL_COMPONENTS)
    for info in catalog:
        part: object = info.example if info.store == "mass_properties" else {"part": info.example}
        BaseVehicleConfig.model_validate({"name": "Test", info.store: part})
        assert all(f.name != "type" and f.label for f in info.fields)
        assert info.description.endswith(".")
        assert "Example values" not in info.description


def test_component_fields_carry_units_bounds_and_choices() -> None:
    fins = next(c for c in component_catalog() if c.type == "fins")
    fields = {f.name: f for f in fins.fields}
    assert (fields["count"].kind, fields["count"].minimum, fields["count"].maximum) == ("integer", 3, 8)
    assert (fields["span"].unit, fields["span"].exclusive_minimum) == ("m", True)
    assert fields["mass.total_mass"].label == "Mass: total mass"
    assert not fields["chord_root"].required
    surfaces = fields["control_surfaces"]
    assert surfaces.kind == "list"
    assert surfaces.items is not None
    function = next(f for f in surfaces.items if f.name == "function")
    assert [o.value for o in function.options or []][:2] == ["aileron", "flap"]


def test_readiness_explains_what_is_missing(client: TestClient) -> None:
    solvers = {s["solver_id"]: s for s in client.get("/api/vehicle", params={"id": HARPOON}).json()["solvers"]}
    assert solvers["point_mass_3dof_boost"]["ready"]
    assert not solvers["heiser_pratt_cycle"]["ready"]
    assert "ramjet" in solvers["heiser_pratt_cycle"]["message"].lower()
    solvers = {s["solver_id"]: s for s in client.get("/api/vehicle", params={"id": ALVRJ}).json()["solvers"]}
    assert solvers["heiser_pratt_cycle"]["ready"]
    assert solvers["xfoil_polar"]["options"]["surface"]


def test_ramjet_inlet_is_flattened_like_mass() -> None:
    """The nested inlet shows up as dotted form inputs, with its ramp list and units."""
    fields = {field.name: field for field in schema_fields(RamjetEngine)}
    assert fields["inlet.capture_area"].unit == "m^2"
    assert fields["inlet.ramp_angles"].kind == "numbers"
    assert fields["inlet.ramp_angles"].unit == "deg"
    assert "mass.total_mass" in fields
    assert "inlet.type" not in fields
