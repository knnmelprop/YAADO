"""Tests for reading SU2's files."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from tests.YAADO_Core.modules.wind_tunnel.su2_samples import FORCES, write_vtu
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_files import (
    DragParts,
    read_drag_parts,
    read_mesh_summary,
    read_vtu,
)

MESH = """NDIME= 3
NELEM= 2
10 0 1 2 3 0
{cell}
NPOIN= 1
13 0 0 0
NMARK= 2
MARKER_TAG= airframe
MARKER_ELEMS= 1
5 0 1 2
MARKER_TAG= farfield
MARKER_ELEMS= 0
"""


def test_a_mesh_has_layers_if_it_holds_prisms_or_hexahedra(tmp_path: Path) -> None:
    """The node at x = 13 must not count: only the volume cells do."""
    mesh = tmp_path / "m.su2"
    for cell, has_layers in (
        ("10 1 2 3 4 1", False), ("13 0 1 2 3 4 5 1", True), ("12 0 1 2 3 4 5 6 7 1", True),
    ):
        mesh.write_text(MESH.format(cell=cell), encoding="utf-8")
        summary = read_mesh_summary(mesh)
        assert summary.markers == ("airframe", "farfield")
        assert summary.has_layers is has_layers


def test_drag_parts_are_those_of_the_whole_vehicle() -> None:
    assert read_drag_parts(FORCES) == DragParts(pressure=0.368207, friction=0.032699)
    with pytest.raises(ValueError, match="no line 'Total CD'"):
        read_drag_parts("Forces breakdown:\n")


def test_scalar_point_values_are_read_from_a_vtu(tmp_path: Path) -> None:
    path = tmp_path / "surface.vtu"
    write_vtu(path, [[0.0, 1.0, 2.0], [3.0, 4.0, 5.0]], {"Y_Plus": [0.5, 1.5]})
    points, values = read_vtu(path)
    assert points.tolist() == [[0.0, 1.0, 2.0], [3.0, 4.0, 5.0]]
    assert np.array_equal(values["Y_Plus"], [0.5, 1.5])
    path.write_text("<VTKFile/>", encoding="utf-8")
    with pytest.raises(ValueError, match="not a surface file of SU2"):
        read_vtu(path)
