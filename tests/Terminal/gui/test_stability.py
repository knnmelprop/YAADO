"""The quick AVL run beside the drawing of a vehicle."""

from __future__ import annotations

import io
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from Terminal.Assembly import starting_airplane
from Terminal.gui.errors import ConflictError
from Terminal.gui.models import Stability
from Terminal.gui.stability import StabilityDesk
from tests.Terminal.gui.conftest import ALVRJ
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import AVLAnalysis

VELIS = "examples/VELIS_ELECTRO/VELIS_ELECTRO.toml"


def _stability(client: TestClient, vehicle_id: str) -> Stability:
    response = client.get("/api/vehicle/stability", params={"id": vehicle_id})
    assert response.status_code == 200, response.text
    return Stability.model_validate(response.json())


def test_it_says_the_same_as_the_solver_and_leaves_no_files(client: TestClient, workspace: Path) -> None:
    quick = _stability(client, VELIS)
    analysis = AVLAnalysis()
    analysis.setup(BaseVehicleConfig.from_toml(workspace / "Hangar" / VELIS), enable_logging=False)
    results = analysis.execute()
    assert quick.neutral_point == pytest.approx(results.neutral_point)
    assert quick.static_margin == pytest.approx(results.static_margin)
    # The published center of gravity is at 28 % of the mean chord.
    assert quick.cg_on_chord == pytest.approx(0.28, abs=0.01)
    assert quick.neutral_point_on_chord == pytest.approx(0.28 + results.static_margin, abs=0.01)
    assert {control.name for control in quick.controls} == {"aileron", "elevator", "rudder"}
    assert not (workspace / "FlightLogs").exists()


def test_a_rocket_has_no_mean_chord(client: TestClient) -> None:
    quick = _stability(client, ALVRJ)
    assert quick.reference_wing is None
    assert quick.neutral_point_on_chord is None


def test_without_a_center_of_gravity_only_the_neutral_point_is_known(client: TestClient) -> None:
    detail = client.post("/api/vehicles", json={"name": "Trainer", "template": "airplane"}).json()
    with_cg = _stability(client, detail["id"])
    detail["config"]["mass_properties"] = None
    client.put("/api/vehicle", params={"id": detail["id"]}, json=detail["config"])
    without = _stability(client, detail["id"])
    # AVL measures it from the moment reference point, which moves it by a few millimeters.
    assert without.neutral_point == pytest.approx(with_cg.neutral_point, rel=0.005)
    assert without.cg is without.static_margin is without.alpha_trim is without.yaw_beta is None


def test_a_vehicle_avl_cannot_model_says_why(client: TestClient) -> None:
    detail = client.post("/api/vehicles", json={"name": "Blank"}).json()
    response = client.get("/api/vehicle/stability", params={"id": detail["id"]})
    assert response.status_code == 400
    assert response.json()["detail"]


def test_the_exported_files_load_in_avl(client: TestClient, tmp_path: Path) -> None:
    response = client.get("/api/vehicle/avl", params={"id": VELIS})
    assert response.status_code == 200, response.text
    assert response.headers["content-disposition"] == 'attachment; filename="VELIS_ELECTRO_avl.zip"'
    with zipfile.ZipFile(io.BytesIO(response.content)) as pack:
        pack.extractall(tmp_path)
    folder = tmp_path / "VELIS_ELECTRO_avl"
    deck = folder / "VELIS_ELECTRO.avl"
    # AVL looks for the airfoils and bodies next to the deck.
    lines = deck.read_text(encoding="utf-8").splitlines()
    named = {lines[i + 1] for i, line in enumerate(lines) if line in ("AFILE", "BFILE")}
    assert named == {file.name for file in folder.iterdir()} - {deck.name}

    code = "import sys; from optvl import OVLSolver; print(OVLSolver(geo_file=sys.argv[1]).get_surface_names())"
    done = subprocess.run(
        [sys.executable, "-c", code, deck.name], cwd=folder, capture_output=True, text=True, check=True, timeout=60
    )
    assert "wing" in done.stdout


def test_a_vehicle_avl_cannot_model_is_not_exported(client: TestClient) -> None:
    detail = client.post("/api/vehicles", json={"name": "Blank"}).json()
    response = client.get("/api/vehicle/avl", params={"id": detail["id"]})
    assert response.status_code == 400
    assert response.json()["detail"]


def test_only_the_newest_request_runs_to_the_end() -> None:
    """Quick edits must not wait for a queue of answers that nobody needs anymore."""
    desk = StabilityDesk()
    airplane = starting_airplane("Trainer")
    with ThreadPoolExecutor(12) as pool:
        alone = desk.look_at("trainer", airplane)
        requests = [pool.submit(desk.look_at, "trainer", airplane) for _ in range(12)]
        problems = [request.exception() for request in requests]
    answers = [request.result() for request, problem in zip(requests, problems, strict=True) if problem is None]
    assert answers == [alone]
    assert all(isinstance(problem, ConflictError) for problem in problems if problem is not None)
