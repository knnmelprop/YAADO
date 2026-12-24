"""Surfaces for the 3D view."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from Terminal.gui.errors import GuiError
from Terminal.gui.surfaces import read_surface
from tests.Terminal.gui.conftest import wait_for_run
from YAADO_Core.modules.airframe.gmsh_process import gmsh_problem
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_euler import su2_problem

#: Two wall triangles in the plane y = 0.5, a symmetry plane at y = 0, and a farfield.
MESH = """NDIME= 3
NELEM= 1
10 0 1 2 3 0
NPOIN= 8
0 0.5 0 0
1 0.5 0 1
1 0.5 1 2
0 0.5 1 3
0 0 0 4
5 0 0 5
0 0 5 6
9 9 9 7
NMARK= 3
MARKER_TAG= airframe
MARKER_ELEMS= 2
5 0 1 2
5 0 2 3
MARKER_TAG= farfield
MARKER_ELEMS= 1
5 5 6 7
MARKER_TAG= symmetry
MARKER_ELEMS= 1
5 4 5 6
"""


@pytest.fixture
def mesh(tmp_path: Path) -> Path:
    path = tmp_path / "airframe.su2"
    path.write_text(MESH, encoding="utf-8")
    return path


def test_su2_mesh_keeps_the_walls_only(mesh: Path) -> None:
    surface = read_surface(mesh)
    assert surface.triangles == [0, 1, 2, 0, 2, 3]
    assert len(surface.vertices) == 12
    assert surface.mirror_axis == "y"


def write_vtu(path: Path, points: list[list[float]], fields: dict[str, list[float]]) -> None:
    """Write a surface file in the layout of SU2."""
    data = b""

    def array(name: str, width: int, values: list[float] | list[list[float]]) -> str:
        nonlocal data
        offset, raw = len(data), np.array(values, "<f4").tobytes()
        data += len(raw).to_bytes(8, "little") + raw
        return (
            f'<DataArray type="Float32" Name="{name}" NumberOfComponents= "{width}" '
            f'offset="{offset}" format="appended"/>\n'
        )

    head = (
        '<VTKFile type="UnstructuredGrid" version="1.0" byte_order="LittleEndian" '
        'header_type="UInt64">\n<UnstructuredGrid>\n<Piece>\n'
        f"<Points>\n{array('', 3, points)}</Points>\n"
        f"<PointData>\n{''.join(array(name, 1, values) for name, values in fields.items())}</PointData>\n"
        '</Piece>\n</UnstructuredGrid>\n<AppendedData encoding="raw">\n_'
    )
    path.write_bytes(head.encode() + data + b"</AppendedData>\n</VTKFile>\n")


def test_su2_solution_colors_the_nodes(mesh: Path) -> None:
    solution = mesh.with_name("surface.vtu")
    points = [[0, 0.5, 1], [0, 0.5, 0], [1, 0.5, 0], [1, 0.5, 1]]
    values = {"Pressure_Coefficient": [-0.3, 0.0, -0.1, -0.2], "Mach": [2.3, 2.0, 2.1, 2.2]}
    write_vtu(solution, points, {**values, "Density": [1.0] * 4})
    fields = {f.name: f.values for f in read_surface(mesh, solution).fields}
    assert list(fields) == ["Pressure_Coefficient", "Mach"]
    assert fields["Pressure_Coefficient"] == pytest.approx([0.0, -0.1, -0.2, -0.3])
    assert fields["Mach"] == pytest.approx([2.0, 2.1, 2.2, 2.3])


def test_an_unfit_su2_solution_is_refused(mesh: Path) -> None:
    solution = mesh.with_name("surface.vtu")
    points = [[0, 0.5, 1], [0, 0.5, 0], [1, 0.5, 0], [1, 0.5, 1]]
    write_vtu(solution, points[:3], {"Mach": [2.0] * 3})
    with pytest.raises(GuiError, match="another mesh"):
        read_surface(mesh, solution)
    write_vtu(solution, points, {"Density": [1.0] * 4})
    with pytest.raises(GuiError, match="holds no pressure"):
        read_surface(mesh, solution)
    solution.write_text("<VTKFile/>", encoding="utf-8")
    with pytest.raises(GuiError, match="not a surface file of SU2"):
        read_surface(mesh, solution)


def test_stl_corners_are_joined(tmp_path: Path) -> None:
    corners = np.array([[[0, 0, 0], [1, 0, 0], [1, 1, 0]], [[0, 0, 0], [1, 1, 0], [0, 1, 0]]], dtype="<f4")
    ascii_file = tmp_path / "ascii.stl"
    facets = "".join(
        "facet normal 0 0 1\nouter loop\n"
        + "".join(f"vertex {x:.6e} {y:.6e} {z:.6e}\n" for x, y, z in triangle)
        + "endloop\nendfacet\n"
        for triangle in corners
    )
    ascii_file.write_text(f"solid test\n{facets}endsolid test\n", encoding="utf-8")
    binary_file = tmp_path / "binary.stl"
    body = b"".join(np.zeros(3, "<f4").tobytes() + t.tobytes() + b"\0\0" for t in corners)
    binary_file.write_bytes(b"solid".ljust(80, b"\0") + (2).to_bytes(4, "little") + body)
    for path in (ascii_file, binary_file):
        surface = read_surface(path)
        assert len(surface.vertices) == 4 * 3
        assert len(surface.triangles) == 2 * 3
        assert surface.mirror_axis is None


def test_a_file_without_a_surface_is_refused(tmp_path: Path) -> None:
    empty = tmp_path / "empty.stl"
    empty.write_text("solid nothing\nendsolid\n", encoding="utf-8")
    with pytest.raises(GuiError, match="no triangles"):
        read_surface(empty)


@pytest.mark.skipif(
    su2_problem() is not None or gmsh_problem() is not None, reason="needs SU2_CFD and Gmsh"
)
def test_a_real_su2_solution_colors_the_surface(client: TestClient) -> None:
    """A coarse 10 deg cone at Mach 2: theory gives Cp = 0.1045 on its surface."""
    nose = 0.1 / math.tan(math.radians(10.0))
    body = {
        "type": "axisymmetric_body", "length": nose + 0.05, "diameter": 0.2,
        "nose_type": "conical", "nose_length": nose,
    }
    vehicle_id = client.post("/api/vehicles", json={"name": "Cone"}).json()["id"]
    config = client.get("/api/vehicle", params={"id": vehicle_id}).json()["config"]
    config["bodies"] = {"cone": body}
    assert client.put("/api/vehicle", params={"id": vehicle_id}, json=config).status_code == 200
    params = {
        "mach_list": "2", "alpha_list_deg": "0", "cells_per_diameter": "8",
        "iterations": "600", "cg_from_nose": "0",
    }
    stage = {"solver_id": "su2_euler", "params": params}
    client.post("/api/run", json={"vehicle_id": vehicle_id, "stages": [stage]})
    status = wait_for_run(client, timeout=600.0)
    assert status.state == "finished", status.stages

    log_id = status.stages[0].log_id
    files = client.get("/api/flightlog", params={"id": log_id}).json()["summary"]["files"]
    mesh, solution = (next(f["path"] for f in files if f["path"].endswith(e)) for e in (".su2", ".vtu"))
    query = {"id": log_id, "path": mesh, "solution": solution}
    surface = client.get("/api/flightlog/surface", params=query).json()
    x = np.array(surface["vertices"])[::3]
    fields = {field["name"]: np.array(field["values"]) for field in surface["fields"]}
    assert set(fields) == {"Pressure_Coefficient", "Mach", "Pressure", "Temperature"}
    cp = fields["Pressure_Coefficient"]
    on_cone = (x > 0.3 * nose) & (x < 0.8 * nose)
    assert cp[on_cone].mean() == pytest.approx(0.1045, rel=0.1)
