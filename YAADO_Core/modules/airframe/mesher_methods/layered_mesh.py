"""Mesh for viscous flow: prisms on the walls, tetrahedra outside them, in SU2's format.

The outermost triangles of the prism layers, the far field and, for half a vehicle, the
symmetry plane between them close a volume that Gmsh fills with tetrahedra. The symmetry
plane is meshed here again, because the layers cover the part of it next to the vehicle.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import numpy as np
import numpy.typing as npt

from YAADO_Core.modules.airframe.gmsh_process import GmshError
from YAADO_Core.modules.airframe.mesher_methods.prism_layers import (
    Indices,
    Points,
    PrismLayers,
)

#: VTK cell types that SU2 uses in its mesh files.
TRIANGLE, QUADRILATERAL, TETRAHEDRON, PRISM = 5, 9, 10, 13


@dataclass(frozen=True)
class SurfaceMesh:
    """Triangles with their own nodes.

    Attributes:
        points: Nodes [m], (n_nodes, 3).
        triangles: Nodes of every triangle, (n, 3).
    """

    points: Points
    triangles: Indices

    @classmethod
    def from_numbered(cls, positions: Points, triangles: Indices) -> SurfaceMesh:
        """Keep only the nodes that the triangles use."""
        used, compact = np.unique(triangles, return_inverse=True)
        return cls(positions[used], compact.reshape(-1, 3).astype(np.int64))


@dataclass(frozen=True)
class LayeredMesh:
    """Mesh of prisms and tetrahedra.

    Attributes:
        points: Nodes [m], (n_nodes, 3).
        prisms: Nodes of every prism, (n, 6).
        tetrahedra: Nodes of every tetrahedron, (n, 4).
        triangles: Boundary triangles of every marker.
        symmetry_quads: Sides of the prisms on the symmetry plane, (n, 4).
        min_quality: Smallest signed inverse condition number of the tetrahedra.
        n_poor: Tetrahedra below the poor quality given to :func:`fill_outside`.
    """

    points: Points
    prisms: Indices
    tetrahedra: Indices
    triangles: dict[str, Indices]
    symmetry_quads: Indices
    min_quality: float
    n_poor: int


def open_edges(triangles: Indices) -> Indices:
    """Edges that belong to one triangle, in the direction of that triangle, (n, 2)."""
    edges = np.vstack([triangles[:, [i, (i + 1) % 3]] for i in range(3)])
    _, first, counts = np.unique(np.sort(edges, axis=1), axis=0, return_index=True, return_counts=True)
    return np.asarray(edges[first[counts == 1]])


def edge_loops(edges: Indices) -> list[list[int]]:
    """Chain edges into closed loops of nodes.

    Raises:
        GmshError: If the edges do not form simple closed loops.
    """
    following = {int(a): int(b) for a, b in edges}
    if len(following) != len(edges):
        raise GmshError("The vehicle meets the symmetry plane along a line that crosses itself")
    loops = []
    while following:
        start, node = following.popitem()
        loop = [start]
        while node != start:
            loop.append(node)
            if node not in following:
                raise GmshError("The vehicle meets the symmetry plane along an open line")
            node = following.pop(node)
        loops.append(loop)
    return loops


def _mesh_symmetry_plane(
    gmsh: ModuleType, inner: SurfaceMesh, outer: SurfaceMesh, reach: float, largest: float
) -> tuple[Points, Indices]:
    """Mesh the plane y = 0 between the prism layers and the far field.

    Returns:
        New nodes, and triangles that number the nodes of ``inner`` first, then those of
        ``outer``, then the new ones.
    """
    gmsh.model.add("symmetry")
    geo, n_inner = gmsh.model.geo, len(inner.points)
    numbers: dict[int, int] = {}
    curve_loops: list[int] = []
    curves: list[list[int]] = []
    for surface, offset in ((outer, 0 + n_inner), (inner, 0)):
        for loop in edge_loops(open_edges(surface.triangles)):
            tags = [int(geo.addPoint(*surface.points[node])) for node in loop]
            numbers.update({tag: node + offset for tag, node in zip(tags, loop, strict=True)})
            lines = [int(geo.addLine(a, b)) for a, b in zip(tags, [*tags[1:], tags[0]], strict=True)]
            curves.append(lines)
            curve_loops.append(geo.addCurveLoop(lines))
    plane = geo.addPlaneSurface(curve_loops)
    geo.synchronize()
    for line in (line for lines in curves for line in lines):
        gmsh.model.mesh.setTransfiniteCurve(line, 2)
    _grow_from(gmsh, "CurvesList", [line for lines in curves[1:] for line in lines], reach, largest)
    gmsh.option.setNumber("Mesh.Algorithm", 5)
    gmsh.model.mesh.generate(2)

    # Each corner point holds one mesh node, whose number may differ from its own.
    known = {}
    for tag, number in numbers.items():
        node_tags, _, _ = gmsh.model.mesh.getNodes(0, tag)
        known[int(node_tags[0])] = number
    node_tags, coordinates, _ = gmsh.model.mesh.getNodes(2, plane)
    n_known = n_inner + len(outer.points)
    known.update({int(tag): n_known + i for i, tag in enumerate(node_tags)})
    _, corners = gmsh.model.mesh.getElementsByType(2, plane)
    renumber = np.zeros(max(known) + 1, dtype=np.int64)
    renumber[list(known)] = list(known.values())
    triangles = renumber[np.asarray(corners, dtype=np.int64)].reshape(-1, 3)
    return np.asarray(coordinates).reshape(-1, 3), triangles


def _grow_from(gmsh: ModuleType, entities: str, tags: list[int], reach: float, largest: float) -> None:
    """Grow cells linearly from the mesh on some entities to the largest size at ``reach``."""
    field = gmsh.model.mesh.field
    tag = field.add("Extend")
    field.setNumbers(tag, entities, tags)
    field.setNumber(tag, "DistMax", reach)
    field.setNumber(tag, "SizeMax", largest)
    field.setNumber(tag, "Power", 1)
    field.setAsBackgroundMesh(tag)
    for option in ("ExtendFromBoundary", "FromPoints", "FromCurvature"):
        gmsh.option.setNumber(f"Mesh.MeshSize{option}", 0)


def fill_outside(
    gmsh: ModuleType,
    layers: PrismLayers,
    wall_markers: dict[str, npt.NDArray[np.bool_]],
    farfield: SurfaceMesh,
    *,
    farfield_marker: str,
    symmetry_marker: str | None,
    reach: float,
    largest: float,
    poor_quality: float,
) -> LayeredMesh:
    """Fill the volume between the prism layers and the far field with tetrahedra.

    Args:
        gmsh: The ``gmsh`` module of an open session; this adds two models to it.
        layers: Prism layers on the walls.
        wall_markers: Which wall triangles each wall marker holds.
        farfield: Triangles of the far field.
        farfield_marker: Marker of the far field.
        symmetry_marker: Marker of the plane y = 0, or None for a whole vehicle.
        reach: Distance over which the cells grow to the largest size [m].
        largest: Largest cell size [m].
        poor_quality: Quality below which a tetrahedron is counted as poor.

    Returns:
        The mesh. Its nodes are those of the layers, from the wall up, then all others.

    Raises:
        GmshError: If Gmsh cannot fill the volume.
    """
    n_wall = layers.points.shape[1]
    shell = SurfaceMesh(layers.points[-1], layers.triangles)
    surfaces = [shell.triangles, farfield.triangles + n_wall]
    boundary_points = [shell.points, farfield.points]
    if symmetry_marker is not None:
        plane_points, plane = _mesh_symmetry_plane(gmsh, shell, farfield, reach, largest)
        surfaces.append(plane)
        boundary_points.append(plane_points)

    gmsh.model.add("volume")
    points = np.vstack(boundary_points)
    tags = [gmsh.model.addDiscreteEntity(2) for _ in surfaces]
    gmsh.model.mesh.addNodes(2, tags[0], np.arange(1, len(points) + 1), points.ravel())
    for tag, triangles in zip(tags, surfaces, strict=True):
        gmsh.model.mesh.addElementsByType(tag, 2, [], (triangles + 1).ravel())
    volume = gmsh.model.geo.addVolume([gmsh.model.geo.addSurfaceLoop(tags)])
    gmsh.model.geo.synchronize()
    _grow_from(gmsh, "SurfacesList", tags[:1], reach, largest)
    gmsh.option.setNumber("Mesh.Algorithm3D", 1)
    gmsh.model.mesh.generate(3)
    gmsh.model.mesh.optimize("Netgen")

    node_tags, coordinates, _ = gmsh.model.mesh.getNodes(3, volume)
    cell_tags, corners = gmsh.model.mesh.getElementsByType(4)
    if not len(cell_tags):
        raise GmshError("Gmsh could not fill the volume outside the boundary-layer cells")
    # Below the shell lie the nodes of the other layers.
    n_below = n_wall * layers.n_layers
    renumber = np.zeros(max(int(np.max(node_tags, initial=0)), len(points)) + 1, dtype=np.int64)
    renumber[1 : len(points) + 1] = n_below + np.arange(len(points))
    renumber[np.asarray(node_tags, dtype=np.int64)] = n_below + len(points) + np.arange(len(node_tags))
    tetrahedra = renumber[np.asarray(corners, dtype=np.int64)].reshape(-1, 4)
    quality = np.asarray(gmsh.model.mesh.getElementQualities(cell_tags, "minSICN"))

    # Every boundary cell faces the flow, as SU2 wants it.
    markers = {name: layers.triangles[mask] for name, mask in wall_markers.items()}
    markers[farfield_marker] = surfaces[1][:, ::-1] + n_below
    quads = np.empty((0, 4), dtype=np.int64)
    if symmetry_marker is not None:
        markers[symmetry_marker] = surfaces[2] + n_below
        edges = open_edges(layers.triangles)
        steps = np.arange(layers.n_layers)[:, None, None] * n_wall
        lower = edges[None] + steps
        quads = np.concatenate([lower[:, :, ::-1], lower + n_wall], axis=2).reshape(-1, 4)
    return LayeredMesh(
        points=np.vstack(
            [layers.points[:-1].reshape(-1, 3), points, np.asarray(coordinates).reshape(-1, 3)]
        ),
        prisms=layers.prisms(),
        tetrahedra=tetrahedra,
        triangles=markers,
        symmetry_quads=quads,
        min_quality=float(quality.min()),
        n_poor=int((quality < poor_quality).sum()),
    )


def _rows(cell_type: int, nodes: Indices) -> list[str]:
    """Lines of an SU2 connectivity list."""
    return [f"{cell_type} {' '.join(map(str, row))}" for row in nodes.tolist()]


def write_su2_mesh(mesh: LayeredMesh, symmetry_marker: str | None, path: Path) -> None:
    """Write the mesh in SU2's format.

    The coordinates keep every digit: the first cells are less than a micrometer high.

    Args:
        mesh: The mesh.
        symmetry_marker: Marker that also holds the sides of the prisms.
        path: File to write.
    """
    cells = _rows(PRISM, mesh.prisms) + _rows(TETRAHEDRON, mesh.tetrahedra)
    lines = ["NDIME= 3", f"NELEM= {len(cells)}"]
    lines += [f"{row} {number}" for number, row in enumerate(cells)]
    lines.append(f"NPOIN= {len(mesh.points)}")
    lines += [f"{x!r} {y!r} {z!r} {i}" for i, (x, y, z) in enumerate(mesh.points.tolist())]
    lines.append(f"NMARK= {len(mesh.triangles)}")
    for name, triangles in mesh.triangles.items():
        faces = _rows(TRIANGLE, triangles)
        if name == symmetry_marker:
            faces += _rows(QUADRILATERAL, mesh.symmetry_quads)
        lines += [f"MARKER_TAG= {name}", f"MARKER_ELEMS= {len(faces)}", *faces]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
