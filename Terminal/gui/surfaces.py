"""Triangle surfaces for the 3D view, read from the meshes that solvers save."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Literal
from xml.etree import ElementTree

import numpy as np
from scipy.spatial import cKDTree

from Terminal.gui.errors import GuiError
from Terminal.gui.models import SurfaceField, SurfaceMesh
from YAADO_Core.modules.airframe.mesher_methods.gmsh_euler import FARFIELD, SYMMETRY
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_files import read_vtu

Axis = Literal["x", "y", "z"]

#: SU2 element types (VTK numbering). Only a symmetry plane next to boundary layers has quads.
_TRIANGLE, _QUADRILATERAL = 5, 9
#: Largest distance between a mesh node and its point in an SU2 surface file [m].
_POSITION_TOLERANCE = 1e-4
_AXES: tuple[Axis, ...] = ("x", "y", "z")
#: Values of an SU2 surface file worth coloring by, and their names in the view.
_SU2_FIELDS = {
    "Pressure_Coefficient": "Pressure coefficient",
    "Mach": "Mach",
    "Pressure": "Pressure, Pa",
    "Temperature": "Temperature, K",
    "Y_Plus": "y+ of the first cell",
}


def read_surface(path: Path, solution: Path | None = None) -> SurfaceMesh:
    """Read the vehicle surface from a mesh file.

    Args:
        path: ``.su2`` volume mesh or ``.stl`` surface.
        solution: SU2 surface solution (``.vtu``) computed on the ``.su2`` mesh, to color it.
            The CSV beside it holds no pressure: SU2 8.2 and later shorten it.

    Returns:
        The surface without the farfield and the symmetry plane.

    Raises:
        GuiError: If the file holds no triangles or the solution belongs to another mesh.
    """
    try:
        if path.suffix.lower() == ".stl":
            return _read_stl(path)
        mesh = _read_su2(path, path.stat().st_mtime_ns)
        return mesh if solution is None else _with_solution(mesh, solution)
    except (OSError, ValueError, IndexError, KeyError, ElementTree.ParseError) as exc:
        raise GuiError(f"{path.name} is not a readable surface: {exc}") from exc


# --------------------------------------------------------------------------------- SU2


@lru_cache(maxsize=4)
def _read_su2(path: Path, _modified: int) -> SurfaceMesh:
    """Read the wall markers of an SU2 mesh. ``_modified`` renews the cache."""
    nodes, markers = _parse_su2(path)
    walls = [tris for name, tris in markers.items() if name not in (FARFIELD, SYMMETRY)]
    if not walls:
        raise ValueError("it has no wall marker")
    used, triangles = np.unique(np.concatenate(walls), return_inverse=True)
    mirror: Axis | None = None
    if SYMMETRY in markers:
        extent = np.abs(nodes[np.unique(markers[SYMMETRY])]).max(axis=0)
        mirror = _AXES[int(np.argmin(extent))]
    return _mesh(nodes[used], triangles.reshape(-1, 3), mirror)


def _parse_su2(path: Path) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Nodes (n, 3) and the boundary triangles of each marker, in file numbering.

    The quadrilaterals of a symmetry plane are left out: it is not drawn.
    """
    nodes = np.empty((0, 3))
    markers: dict[str, np.ndarray] = {}
    with open(path, encoding="utf-8") as lines:
        for line in lines:
            key, _, value = line.partition("=")
            key = key.strip()
            if key == "NELEM":
                _skip(lines, int(value))
            elif key == "NPOIN":
                nodes = _rows(lines, int(value.split()[0]))[:, :3]
            elif key == "MARKER_TAG":
                count = int(next(lines).partition("=")[2])
                name = value.strip()
                cells = [[int(number) for number in next(lines).split()] for _ in range(count)]
                allowed = {_TRIANGLE, _QUADRILATERAL} if name == SYMMETRY else {_TRIANGLE}
                if not {cell[0] for cell in cells} <= allowed:
                    raise ValueError(f"marker {name} is not made of triangles")
                triangles = [cell[1:4] for cell in cells if cell[0] == _TRIANGLE]
                markers[name] = np.array(triangles, dtype=np.int64).reshape(-1, 3)
    return nodes, markers


def _skip(lines: Iterator[str], count: int) -> None:
    for _ in range(count):
        next(lines)


def _rows(lines: Iterator[str], count: int) -> np.ndarray:
    """Read ``count`` lines of equally many numbers."""
    first = next(lines).split()
    text = " ".join([*first, *(next(lines) for _ in range(count - 1))])
    return np.array(text.split(), dtype=float).reshape(count, len(first))


def _with_solution(mesh: SurfaceMesh, solution: Path) -> SurfaceMesh:
    """Attach SU2's surface values, matched by position."""
    points, values = read_vtu(solution)
    nodes = np.array(mesh.vertices).reshape(-1, 3)
    distance, nearest = cKDTree(points).query(nodes)
    if distance.max() > _POSITION_TOLERANCE:
        raise ValueError(f"{solution.name} was computed on another mesh")
    fields = [
        SurfaceField(name=name, label=label, values=values[name][nearest].tolist())
        for name, label in _SU2_FIELDS.items()
        if name in values
    ]
    if not fields:
        raise ValueError(f"{solution.name} holds no pressure, Mach number or temperature")
    return mesh.model_copy(update={"fields": fields})


# --------------------------------------------------------------------------------- STL


def _read_stl(path: Path) -> SurfaceMesh:
    """Read an ASCII or binary STL file and join the corners its triangles share."""
    data = path.read_bytes()
    count = int.from_bytes(data[80:84], "little")
    if len(data) == 84 + 50 * count:
        record = np.dtype([("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("attribute", "<u2")])
        corners = np.frombuffer(data, record, count, 84)["corners"].reshape(-1, 3)
    else:
        vertices = [line.split()[1:4] for line in data.splitlines() if line.lstrip().startswith(b"vertex")]
        corners = np.array(vertices, dtype=float).reshape(-1, 3)
    if not len(corners):
        raise ValueError("it holds no triangles")
    points, triangles = np.unique(corners.round(6), axis=0, return_inverse=True)
    return _mesh(points, triangles.reshape(-1, 3), None)


def _mesh(points: np.ndarray, triangles: np.ndarray, mirror: Axis | None) -> SurfaceMesh:
    return SurfaceMesh(
        vertices=points.round(6).ravel().tolist(),
        triangles=triangles.ravel().tolist(),
        mirror_axis=mirror,
    )
