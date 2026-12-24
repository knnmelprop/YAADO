"""Triangle surfaces for the 3D view, read from the meshes that solvers save."""

from __future__ import annotations

import csv
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Literal

import numpy as np

from Terminal.gui.errors import GuiError
from Terminal.gui.models import SurfaceField, SurfaceMesh
from YAADO_Core.modules.airframe.mesher_methods.gmsh_euler import FARFIELD, SYMMETRY

Axis = Literal["x", "y", "z"]

#: SU2 element type of a triangle (VTK numbering).
_TRIANGLE = 5
#: Largest distance between a mesh node and its row in an SU2 surface file [m].
_POSITION_TOLERANCE = 1e-4
_AXES: tuple[Axis, ...] = ("x", "y", "z")
#: Columns of an SU2 surface file worth coloring by, and their names in the view.
_SU2_FIELDS = {
    "Pressure_Coefficient": "Pressure coefficient",
    "Mach": "Mach",
    "Pressure": "Pressure",
    "Temperature": "Temperature",
}


def read_surface(path: Path, solution: Path | None = None) -> SurfaceMesh:
    """Read the vehicle surface from a mesh file.

    Args:
        path: ``.su2`` volume mesh or ``.stl`` surface.
        solution: SU2 surface solution (CSV) computed on the ``.su2`` mesh, to color it.

    Returns:
        The surface without the farfield and the symmetry plane.

    Raises:
        GuiError: If the file holds no triangles or the solution belongs to another mesh.
    """
    try:
        if path.suffix.lower() == ".stl":
            return _read_stl(path)
        mesh = _read_su2(path, path.stat().st_mtime_ns)
        return mesh if solution is None else _with_solution(mesh, path, solution)
    except (OSError, ValueError, IndexError, KeyError) as exc:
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
    """Nodes (n, 3) and the boundary triangles of each marker, in file numbering."""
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
                rows = _rows(lines, count).astype(np.int64)
                if (rows[:, 0] != _TRIANGLE).any():
                    raise ValueError(f"marker {value.strip()} is not made of triangles")
                markers[value.strip()] = rows[:, 1:4]
    return nodes, markers


def _skip(lines: Iterator[str], count: int) -> None:
    for _ in range(count):
        next(lines)


def _rows(lines: Iterator[str], count: int) -> np.ndarray:
    """Read ``count`` lines of equally many numbers."""
    first = next(lines).split()
    text = " ".join([*first, *(next(lines) for _ in range(count - 1))])
    return np.array(text.split(), dtype=float).reshape(count, len(first))


def _with_solution(mesh: SurfaceMesh, path: Path, solution: Path) -> SurfaceMesh:
    """Attach SU2's surface values, matched by node number and checked by position."""
    nodes, markers = _parse_su2(path)
    walls = [tris for name, tris in markers.items() if name not in (FARFIELD, SYMMETRY)]
    used = np.unique(np.concatenate(walls))
    with open(solution, newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle, skipinitialspace=True)
        header = [cell.strip().strip('"') for cell in next(reader)]
        table = np.array([[float(cell) for cell in row] for row in reader if row])
    column = {name: index for index, name in enumerate(header)}
    rows = np.full(len(nodes), -1)
    rows[table[:, column["PointID"]].astype(np.int64)] = np.arange(len(table))
    picked = rows[used]
    if (picked < 0).any():
        raise ValueError("the solution does not cover the vehicle surface")
    positions = table[picked][:, [column["x"], column["y"], column["z"]]]
    if np.abs(positions - nodes[used]).max() > _POSITION_TOLERANCE:
        raise ValueError("the solution was computed on another mesh")
    fields = [
        SurfaceField(name=name, label=label, values=table[picked, column[name]].tolist())
        for name, label in _SU2_FIELDS.items()
        if name in column
    ]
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
