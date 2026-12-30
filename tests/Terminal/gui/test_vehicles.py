"""Vehicle files: create, copy, edit, rename and delete through the API."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.Terminal.gui.conftest import ALVRJ, HARPOON
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig


def _copy(client: TestClient, name: str = "Sounding Rocket") -> str:
    response = client.post("/api/vehicles", json={"name": name, "copy_of": ALVRJ})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_reference_examples_are_listed_and_protected(client: TestClient) -> None:
    listed = {v["id"]: v for v in client.get("/api/vehicles").json()}
    assert listed[ALVRJ]["read_only"]
    assert listed[HARPOON]["error"] is None
    config = client.get("/api/vehicle", params={"id": ALVRJ}).json()["config"]
    assert client.put("/api/vehicle", params={"id": ALVRJ}, json=config).status_code == 403
    assert client.patch("/api/vehicle", params={"id": ALVRJ}, json={"name": "X"}).status_code == 403
    assert client.delete("/api/vehicle", params={"id": ALVRJ}).status_code == 403


def test_copy_edit_rename_and_delete(client: TestClient, workspace: Path) -> None:
    vehicle_id = _copy(client)
    assert vehicle_id == "Sounding_Rocket/Sounding_Rocket.toml"

    detail = client.get("/api/vehicle", params={"id": vehicle_id}).json()
    assert detail["config"]["name"] == "Sounding_Rocket"
    detail["config"]["bodies"]["fuselage"]["length"] = 5.25
    saved = client.put("/api/vehicle", params={"id": vehicle_id}, json=detail["config"])
    assert saved.status_code == 200
    on_disk = BaseVehicleConfig.from_toml(workspace / "Hangar" / vehicle_id)
    assert on_disk.bodies["fuselage"].length == 5.25

    renamed = client.patch("/api/vehicle", params={"id": vehicle_id}, json={"name": "Ramjet"}).json()
    assert renamed["id"] == "Ramjet/Ramjet.toml"
    assert renamed["config"]["name"] == "Ramjet"
    assert not (workspace / "Hangar" / "Sounding_Rocket").exists()

    assert client.delete("/api/vehicle", params={"id": renamed["id"]}).status_code == 200
    assert not (workspace / "Hangar" / "Ramjet").exists()


def test_blank_vehicle(client: TestClient) -> None:
    detail = client.post("/api/vehicles", json={"name": "Glider"}).json()
    assert detail["config"]["bodies"] == {}
    assert not any(s["ready"] for s in detail["solvers"] if s["solver_id"] == "point_mass_3dof_boost")
    assert client.post("/api/vehicles", json={"name": "Glider"}).status_code == 409


@pytest.mark.parametrize("name", ["..", "  ", "...", "examples"])
def test_unusable_names_are_refused(client: TestClient, name: str) -> None:
    assert client.post("/api/vehicles", json={"name": name}).status_code in (400, 409)


@pytest.mark.parametrize("vehicle_id", ["../outside.toml", "/etc/passwd", "examples", "missing/missing.toml"])
def test_ids_cannot_leave_the_hangar(client: TestClient, workspace: Path, vehicle_id: str) -> None:
    (workspace / "outside.toml").write_text('name = "outside"\n', encoding="utf-8")
    assert client.get("/api/vehicle", params={"id": vehicle_id}).status_code == 404
    assert client.delete("/api/vehicle", params={"id": vehicle_id}).status_code == 404
    assert (workspace / "outside.toml").exists()


def test_invalid_values_name_the_field(client: TestClient) -> None:
    vehicle_id = _copy(client)
    config = client.get("/api/vehicle", params={"id": vehicle_id}).json()["config"]
    config["aero_surfaces"]["aft_control_fins"]["count"] = 99
    response = client.put("/api/vehicle", params={"id": vehicle_id}, json=config)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "count"


def test_inertia_of_a_part_is_saved_and_checked(client: TestClient, workspace: Path) -> None:
    vehicle_id = _copy(client)
    config = client.get("/api/vehicle", params={"id": vehicle_id}).json()["config"]
    mass = config["propulsion"]["sustainer"]["mass"]
    mass |= {"cg_z": -0.1, "inertia": {"ixx": 2.0, "iyy": 9.0, "izz": 9.0}}
    assert client.put("/api/vehicle", params={"id": vehicle_id}, json=config).status_code == 200
    on_disk = BaseVehicleConfig.from_toml(workspace / "Hangar" / vehicle_id).propulsion["sustainer"].mass
    assert on_disk is not None and on_disk.inertia is not None
    assert (on_disk.cg_z, on_disk.inertia.iyy, on_disk.inertia.ixy) == (-0.1, 9.0, 0.0)

    mass["inertia"]["izz"] = 90.0
    response = client.put("/api/vehicle", params={"id": vehicle_id}, json=config)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "inertia"


def test_a_broken_file_is_listed_with_its_problem(client: TestClient, workspace: Path) -> None:
    (workspace / "Hangar" / "Broken.toml").write_text("name = \n", encoding="utf-8")
    listed = {v["id"]: v for v in client.get("/api/vehicles").json()}
    assert "TOML" in listed["Broken.toml"]["error"]
    assert client.get("/api/vehicle", params={"id": "Broken.toml"}).status_code == 400


def test_an_airplane_to_start_from(client: TestClient) -> None:
    created = client.post("/api/vehicles", json={"name": "Trainer", "template": "airplane"})
    assert created.status_code == 201, created.text
    detail = created.json()
    assert set(detail["config"]["aero_surfaces"]) == {"wing", "tailplane", "fin"}
    assert {part["name"] for part in detail["shape"]["parts"]} == {"fuselage", "wing", "tailplane", "fin"}
    assert next(s for s in detail["solvers"] if s["solver_id"] == "avl_vortex_lattice")["ready"]


def test_wings_and_tails_come_sized_to_the_body(client: TestClient) -> None:
    blank = client.post("/api/vehicles", json={"name": "Glider"}).json()
    assert blank["presets"] == []
    config = blank["config"]
    config["bodies"]["fuselage"] = {
        "type": "axisymmetric_body", "length": 5.0, "diameter": 0.8, "nose_type": "ogive", "nose_length": 1.0,
    }
    saved = client.put("/api/vehicle", params={"id": blank["id"]}, json=config).json()
    presets = {item["name"]: item for item in saved["presets"]}
    assert set(presets) == {"wing", "tailplane", "fin"}
    for name, preset in presets.items():
        config["aero_surfaces"][name] = preset["component"]
    assert client.put("/api/vehicle", params={"id": blank["id"]}, json=config).status_code == 200
