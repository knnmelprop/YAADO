"""Readers for the files that SU2 takes and writes: meshes, surface solutions and forces."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

import numpy as np

#: SU2 element types (VTK numbering) that make up boundary layers: hexahedra and prisms.
_LAYER_TYPES = frozenset({"12", "13"})
_TOTAL_DRAG = re.compile(r"^Total CD:.*?Pressure.*?:\s*(\S+)\s*\|\s*Friction.*?:\s*(\S+)", re.MULTILINE)


@dataclass(frozen=True)
class MeshSummary:
    """What an SU2 mesh file holds.

    Attributes:
        markers: Marker names, in file order.
        has_layers: Whether any volume cell is a prism or a hexahedron, as in boundary layers.
    """

    markers: tuple[str, ...]
    has_layers: bool


@dataclass(frozen=True)
class DragParts:
    """Drag coefficient of the whole vehicle by its cause.

    Attributes:
        pressure: Part of the pressure, base included.
        friction: Part of the skin friction.
    """

    pressure: float
    friction: float


def read_mesh_summary(path: Path) -> MeshSummary:
    """Read the marker names and the kinds of cells of an SU2 mesh file."""
    markers: list[str] = []
    has_layers = False
    with path.open(encoding="utf-8", errors="replace") as mesh:
        for line in mesh:
            if line.startswith("MARKER_TAG"):
                markers.append(line.split("=", 1)[1].strip())
            elif line.startswith("NELEM"):
                for _ in range(int(line.split("=", 1)[1])):
                    has_layers |= next(mesh).split(maxsplit=1)[0] in _LAYER_TYPES
    return MeshSummary(tuple(markers), has_layers)


def read_drag_parts(text: str) -> DragParts:
    """Read the pressure and friction drag from SU2's forces breakdown.

    Raises:
        ValueError: If the text has no line for the total drag.
    """
    match = _TOTAL_DRAG.search(text)
    if match is None:
        raise ValueError("the forces breakdown has no line 'Total CD'")
    return DragParts(pressure=float(match.group(1)), friction=float(match.group(2)))


def read_vtu(path: Path) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Points (n, 3) and the scalar point values of a VTU file as SU2 writes it.

    SU2 puts the numbers behind the XML part, each array after its size in bytes.

    Raises:
        ValueError: If the file was not written by SU2.
    """
    head, mark, data = path.read_bytes().partition(b'<AppendedData encoding="raw">\n_')
    if not mark or b'byte_order="LittleEndian" header_type="UInt64"' not in head:
        raise ValueError(f"{path.name} is not a surface file of SU2")
    root = ElementTree.fromstring(head + b"</VTKFile>")

    def numbers(array: ElementTree.Element) -> np.ndarray:
        offset = int(array.attrib["offset"])
        size = int.from_bytes(data[offset : offset + 8], "little")
        return np.frombuffer(data[offset + 8 : offset + 8 + size], "<f4").astype(float)

    points = [numbers(array).reshape(-1, 3) for array in root.iterfind(".//Points/DataArray")]
    values = {
        array.attrib["Name"]: numbers(array)
        for array in root.iterfind(".//PointData/DataArray")
        if array.attrib["NumberOfComponents"] == "1" and array.attrib["type"] == "Float32"
    }
    return points[0], values
