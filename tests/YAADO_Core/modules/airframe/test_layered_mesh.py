"""Tests for the mesh of prisms and tetrahedra and its SU2 file."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from YAADO_Core.modules.airframe.gmsh_process import GmshError
from YAADO_Core.modules.airframe.mesher_methods.layered_mesh import (
    LayeredMesh,
    SurfaceMesh,
    edge_loops,
    open_edges,
    write_su2_mesh,
)

#: Two triangles that share the edge (0, 2).
SQUARE = np.array([[0, 1, 2], [0, 2, 3]])


def test_open_edges_keep_the_direction_of_their_triangle() -> None:
    edges = {(int(a), int(b)) for a, b in open_edges(SQUARE)}
    assert edges == {(0, 1), (1, 2), (2, 3), (3, 0)}


def test_edges_chain_into_loops() -> None:
    edges = np.array([[0, 1], [7, 5], [1, 2], [5, 6], [2, 0], [6, 7]])
    loops = edge_loops(edges)
    assert sorted(sorted(loop) for loop in loops) == [[0, 1, 2], [5, 6, 7]]
    for loop in loops:
        steps = set(zip(loop, [*loop[1:], loop[0]], strict=True))
        assert steps <= {(int(a), int(b)) for a, b in edges}
    with pytest.raises(GmshError, match="open line"):
        edge_loops(np.array([[0, 1], [1, 2]]))
    with pytest.raises(GmshError, match="crosses itself"):
        edge_loops(np.array([[0, 1], [0, 2], [1, 0], [2, 0]]))


def test_a_surface_keeps_only_its_own_nodes() -> None:
    positions = np.arange(30.0).reshape(10, 3)
    surface = SurfaceMesh.from_numbered(positions, np.array([[2, 9, 4]]))
    assert np.array_equal(surface.points[surface.triangles[0]], positions[[2, 9, 4]])
    assert len(surface.points) == 3


def test_the_su2_file_lists_every_cell_and_marker(tmp_path: Path) -> None:
    mesh = LayeredMesh(
        points=np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 1e-7], [0.1, 1.0 / 3.0, 0.0]]),
        prisms=np.array([[0, 2, 1, 3, 5, 4]]),
        tetrahedra=np.array([[3, 4, 5, 6]]),
        triangles={"airframe": np.array([[0, 1, 2]]), "symmetry": np.array([[3, 4, 6]])},
        symmetry_quads=np.array([[1, 0, 3, 4]]),
        min_quality=1.0,
        n_poor=0,
    )
    path = tmp_path / "mesh.su2"
    write_su2_mesh(mesh, "symmetry", path)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[:4] == ["NDIME= 3", "NELEM= 2", "13 0 2 1 3 5 4 0", "10 3 4 5 6 1"]
    # Every digit of the coordinates is kept
    assert lines[4:8] == ["NPOIN= 3", "0.0 0.0 0.0 0", "1.0 0.0 1e-07 1", "0.1 0.3333333333333333 0.0 2"]
    assert lines[8:] == [
        "NMARK= 2", "MARKER_TAG= airframe", "MARKER_ELEMS= 1", "5 0 1 2",
        "MARKER_TAG= symmetry", "MARKER_ELEMS= 2", "5 3 4 6", "9 1 0 3 4",
    ]
