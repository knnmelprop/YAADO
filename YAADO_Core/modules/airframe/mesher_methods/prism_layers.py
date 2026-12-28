"""Boundary-layer cells: layers of prisms grown from the triangles of a vehicle's walls.

Every wall node moves along one straight line into the flow, so each wall triangle becomes
a column of prisms and the outermost triangles close the volume that tetrahedra fill.
Gmsh can extrude such layers too, but it uses the mean normal of the triangles around a
node, which turns prisms inside out along the sharp edges of fins (issue #171). Here the
line of a node is the direction that all its triangles see best, and the layers get
thinner toward concave corners, where the cells of two walls would run into each other.

References:
    Aubry, R. and Loehner, R., "On the 'most normal' normal", Communications in Numerical
    Methods in Engineering 24(12), 2008.
    White, F. M., *Viscous Fluid Flow*, 3rd ed., Sec. 6-6 (skin friction of a flat plate).
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from scipy.spatial import cKDTree

from YAADO_Core.Foundation.atmosphere import isa_atmosphere

Points = npt.NDArray[np.float64]
Indices = npt.NDArray[np.int64]

#: Height of the layers over the edge length at a concave corner, and over the edge length
#: at any other corner, where the outermost triangles would otherwise get very long.
_CONCAVE_HEIGHT, _CONVEX_HEIGHT = 0.5, 2.0
#: Growth of the total height per distance along the wall, away from a corner.
_HEIGHT_SLOPE = 0.4
#: A node moves up to this factor further than the height of the layers, to keep the
#: height where its line leans away from the walls.
_MAX_STRETCH = 1.5
#: Smallest cosine between a node's line and the normals of its triangles.
_MIN_VISIBILITY = 0.02
#: Below this cosine a node lies on a corner; triangles closer than this in direction count as one.
_CORNER_COSINE, _SAME_NORMAL_COSINE = 0.94, 0.9995
#: The outermost layer keeps this fraction of its height from every other wall.
_CLEARANCE = 0.55
_SHRINK, _MAX_SHRINKS = 0.8, 60


class PrismLayerError(RuntimeError):
    """No valid layers fit around the walls."""


@dataclass(frozen=True)
class LayerSizing:
    """Heights of the boundary-layer cells at a design point.

    Attributes:
        first_height: Height of the cell on the wall [m].
        growth: Height of a cell over the one below it.
        n_layers: Number of layers.
        reynolds: Reynolds number of the design point on the vehicle length.
        thickness: Estimated thickness of the boundary layer at the end of the vehicle [m].
    """

    first_height: float
    growth: float
    n_layers: int
    reynolds: float
    thickness: float

    @property
    def total_height(self) -> float:
        """Height of all layers [m]."""
        return layer_heights(self.first_height, self.growth, self.n_layers)[-1]


def layer_heights(first_height: float, growth: float, n_layers: int) -> list[float]:
    """Distance of the top of every layer from the wall [m]."""
    return list(itertools.accumulate(first_height * growth**k for k in range(n_layers)))


def size_layers(
    mach: float,
    altitude_m: float,
    length: float,
    *,
    y_plus: float,
    growth: float,
    n_layers: int | None = None,
) -> LayerSizing:
    """Choose the layers from flat-plate estimates in the ISA freestream.

    The skin friction ``cf = 0.026 / Re^(1/7)`` gives the friction velocity, and
    ``y+ = 1`` its viscous length. Both use freestream air, which overestimates y+ at a
    warm supersonic wall. The boundary layer is ``0.37 L / Re^0.2`` thick at the end.

    Args:
        mach: Freestream Mach number.
        altitude_m: ISA altitude [m].
        length: Vehicle length [m].
        y_plus: Wanted y+ of the first node off the wall.
        growth: Height of a cell over the one below it.
        n_layers: Number of layers. Defaults to as many as cover the boundary layer.

    Returns:
        The layers.
    """
    air = isa_atmosphere(altitude_m)
    speed = mach * air.speed_of_sound
    viscosity = air.dynamic_viscosity / air.density
    reynolds = speed * length / viscosity
    friction = 0.026 / reynolds ** (1.0 / 7.0)
    first_height = y_plus * viscosity / (speed * math.sqrt(friction / 2.0))
    thickness = 0.37 * length / reynolds**0.2
    if n_layers is None:
        n_layers = max(
            2, math.ceil(math.log1p(thickness * (growth - 1.0) / first_height) / math.log(growth))
        )
    return LayerSizing(first_height, growth, n_layers, reynolds, thickness)


@dataclass(frozen=True)
class PrismLayers:
    """Prisms on a wall.

    Attributes:
        points: Node positions, (n_layers + 1, n_nodes, 3): the wall first, the top last.
        triangles: Wall triangles that see the flow counterclockwise, (n, 3).
        total_height: Height of all layers at every node [m], (n_nodes,).
        n_thinned: Nodes whose layers are thinner than asked for.
    """

    points: Points
    triangles: Indices
    total_height: Points
    n_thinned: int

    @property
    def n_layers(self) -> int:
        """Number of layers."""
        return len(self.points) - 1

    @property
    def n_prisms(self) -> int:
        """Number of prisms."""
        return self.n_layers * len(self.triangles)

    def prisms(self) -> Indices:
        """Nodes of every prism, (n_prisms, 6), numbered layer by layer from the wall.

        Each prism starts with its wall side, turned to face the wall as VTK and SU2 want it.
        """
        n_nodes = self.points.shape[1]
        layers = np.arange(self.n_layers)[:, None, None] * n_nodes
        lower = self.triangles[None][:, :, [0, 2, 1]] + layers
        return np.concatenate([lower, lower + n_nodes], axis=2).reshape(-1, 6)


def _unit(vectors: Points) -> Points:
    """Vectors of length one; a zero vector stays zero."""
    lengths = np.linalg.norm(vectors, axis=-1, keepdims=True)
    return np.asarray(vectors / np.where(lengths > 0.0, lengths, 1.0))


def _triangle_normals(points: Points, triangles: Indices) -> Points:
    """Unit normals of triangles, (n, 3)."""
    a, b, c = (points[triangles[:, i]] for i in range(3))
    return _unit(np.cross(b - a, c - a))


def most_visible_direction(normals: Points) -> tuple[Points, float]:
    """Unit vector with the largest smallest cosine to a set of unit normals.

    It is the axis of the narrowest cone around the normals, which two or three of them
    support.

    Args:
        normals: Unit normals, (n, 3).

    Returns:
        The direction and its smallest cosine to the normals.
    """
    distinct: list[Points] = []
    for normal in normals:
        if all(float(normal @ other) < _SAME_NORMAL_COSINE for other in distinct):
            distinct.append(normal)
    kept = np.array(distinct)
    candidates = [kept, _unit(kept.sum(axis=0))[None]]
    if len(kept) >= 2:
        i, j = np.triu_indices(len(kept), 1)
        candidates.append(_unit(kept[i] + kept[j]))
    if len(kept) >= 3:
        triples = np.array(list(itertools.combinations(range(len(kept)), 3)))
        a, b, c = (kept[triples[:, k]] for k in range(3))
        axis = _unit(np.cross(b - a, c - a))
        candidates += [axis, -axis]
    directions = np.vstack(candidates)
    cosines = (directions @ kept.T).min(axis=1)
    best = int(np.argmax(cosines))
    return directions[best], float((normals @ directions[best]).min())


def _edges(triangles: Indices) -> Indices:
    """Both directions of every edge of the triangles, (6 n, 2)."""
    one_way = np.vstack([triangles[:, [i, (i + 1) % 3]] for i in range(3)])
    return np.vstack([one_way, one_way[:, ::-1]])


def _node_directions(
    points: Points, triangles: Indices, normals: Points, on_symmetry: npt.NDArray[np.bool_]
) -> tuple[Points, Points]:
    """Direction each node moves in, and its smallest cosine to the triangles around it."""
    n_nodes = len(points)
    corner_normals = np.repeat(normals, 3, axis=0)
    nodes = triangles.ravel()
    directions = np.zeros((n_nodes, 3))
    for i in range(3):
        ahead = _unit(points[triangles[:, (i + 1) % 3]] - points[triangles[:, i]])
        behind = _unit(points[triangles[:, (i + 2) % 3]] - points[triangles[:, i]])
        angle = np.arccos(np.clip((ahead * behind).sum(axis=1), -1.0, 1.0))
        np.add.at(directions, triangles[:, i], angle[:, None] * normals)
    # Layers of a half vehicle stay on the symmetry plane.
    directions[on_symmetry, 1] = 0.0
    directions = _unit(directions)
    cosines = np.full(n_nodes, np.inf)
    np.minimum.at(cosines, nodes, (directions[nodes] * corner_normals).sum(axis=1))

    order = np.argsort(nodes, kind="stable")
    starts = np.searchsorted(nodes[order], np.arange(n_nodes + 1))
    for node in np.flatnonzero(cosines < _CORNER_COSINE):
        around = corner_normals[order[starts[node] : starts[node + 1]]]
        if on_symmetry[node]:
            around = np.vstack([around, around * (1.0, -1.0, 1.0)])
        directions[node], cosines[node] = most_visible_direction(around)
        if on_symmetry[node]:
            directions[node] = _unit(directions[node] * (1.0, 0.0, 1.0))
    return directions, cosines


def _corner_heights(
    points: Points, triangles: Indices, normals: Points, cosines: Points, height: float
) -> Points:
    """Total height allowed at every node by the corners of the wall."""
    edges = _edges(triangles)
    lengths = np.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1)
    shortest = np.full(len(points), np.inf)
    np.minimum.at(shortest, edges[:, 0], lengths)

    heights = np.full(len(points), height)
    corners = cosines < _CORNER_COSINE
    heights[corners] = np.minimum(height, _CONVEX_HEIGHT * shortest[corners])

    # An edge is concave if the far corner of one triangle lies on the flow side of the other.
    owners: dict[tuple[int, int], tuple[int, int]] = {}
    for triangle, corner_nodes in enumerate(triangles.tolist()):
        for i in range(3):
            a, b, opposite = corner_nodes[i], corner_nodes[(i + 1) % 3], corner_nodes[(i + 2) % 3]
            other = owners.pop((b, a), None)
            if other is None:
                owners[(a, b)] = (triangle, opposite)
                continue
            neighbor, _ = other
            rise = float(normals[neighbor] @ (points[opposite] - points[a]))
            turned = float(normals[neighbor] @ normals[triangle])
            if rise > 0.0 and turned < _CORNER_COSINE:
                for node in (a, b):
                    heights[node] = min(heights[node], _CONCAVE_HEIGHT * shortest[node])
    return _limit_slope(heights, edges, lengths)


def _limit_slope(heights: Points, edges: Indices, lengths: Points) -> Points:
    """Lower heights until they rise no faster than the allowed slope along any edge."""
    heights = heights.copy()
    while True:
        allowed = heights[edges[:, 0]] + _HEIGHT_SLOPE * lengths
        lowered = heights.copy()
        np.minimum.at(lowered, edges[:, 1], allowed)
        if np.allclose(lowered, heights, rtol=1e-9, atol=0.0):
            return lowered
        heights = lowered


def _growth_rates(first_height: float, total: Points, n_layers: int, growth: float) -> Points:
    """Growth ratio at every node that gives its total height with the same first cell."""
    low, high = np.full(len(total), 1e-3), np.full(len(total), growth)
    for _ in range(60):
        middle = 0.5 * (low + high)
        flat = np.abs(middle - 1.0) < 1e-9
        ratio = np.where(flat, 1.0 + 1e-9, middle)
        reached = first_height * (ratio**n_layers - 1.0) / (ratio - 1.0)
        low, high = np.where(reached < total, middle, low), np.where(reached < total, high, middle)
    return 0.5 * (low + high)


def _layer_points(
    points: Points, movement: Points, total: Points, first_height: float, growth: float, n_layers: int
) -> Points:
    """Positions of the nodes of every layer, the wall first."""
    # Where the layers are thinner, the first cell keeps its height and the growth falls.
    # With less height than equal cells would need, every cell shrinks.
    first = np.minimum(first_height, total / n_layers)
    ratios = np.where(
        first < first_height, 1.0, _growth_rates(first_height, total, n_layers, growth)
    )
    steps = first[None] * ratios[None] ** np.arange(n_layers)[:, None]
    heights = np.vstack([np.zeros(len(points)), np.cumsum(steps, axis=0)])
    heights *= (total / heights[-1])[None]
    return np.asarray(points[None] + heights[:, :, None] * movement[None])


def _inverted_triangles(layers: Points, triangles: Indices) -> npt.NDArray[np.bool_]:
    """Wall triangles with a prism that has a corner of zero or negative volume."""
    bad = np.zeros(len(triangles), dtype=bool)
    for lower, upper in itertools.pairwise(layers):
        bottom, top = lower[triangles], upper[triangles]
        for i in range(3):
            j, k = (i + 1) % 3, (i + 2) % 3
            rise = top[:, i] - bottom[:, i]
            for face in (bottom, top):
                normal = np.cross(face[:, j] - face[:, i], face[:, k] - face[:, i])
                volume = (normal * rise).sum(axis=1)
                size = np.linalg.norm(normal, axis=1) * np.linalg.norm(rise, axis=1)
                bad |= volume <= 0.2 * _MIN_VISIBILITY * size
    return bad


def _crowded_nodes(points: Points, triangles: Indices, top: Points, heights: Points) -> Indices:
    """Nodes whose outermost position is closer to a wall than their layers are high."""
    walls = np.vstack([points, points[triangles].mean(axis=1)])
    distance, _ = cKDTree(walls).query(top)
    return np.flatnonzero(distance < _CLEARANCE * heights)


def grow_prisms(
    points: Points,
    triangles: Indices,
    *,
    first_height: float,
    growth: float,
    n_layers: int,
    on_symmetry: npt.NDArray[np.bool_] | None = None,
) -> PrismLayers:
    """Grow layers of prisms from a wall into the flow.

    Args:
        points: Wall nodes [m], (n_nodes, 3). Every node belongs to a triangle.
        triangles: Wall triangles, counterclockwise as seen from the flow, (n, 3).
        first_height: Height of the cell on the wall [m].
        growth: Height of a cell over the one below it.
        n_layers: Number of layers.
        on_symmetry: Nodes that stay on the plane y = 0. Defaults to none.

    Returns:
        The layers. Every prism has a positive volume.

    Raises:
        PrismLayerError: If a node has no direction that all its triangles can see, or the
            layers cannot be made valid.
    """
    if on_symmetry is None:
        on_symmetry = np.zeros(len(points), dtype=bool)
    normals = _triangle_normals(points, triangles)
    directions, cosines = _node_directions(points, triangles, normals, on_symmetry)
    blocked = int(np.argmin(cosines))
    if cosines[blocked] < _MIN_VISIBILITY:
        x, y, z = points[blocked]
        raise PrismLayerError(
            f"The wall folds back on itself at ({x:.4g}, {y:.4g}, {z:.4g}) m: no direction into "
            "the flow is visible from all the surfaces that meet there"
        )
    movement = directions * np.minimum(1.0 / cosines, _MAX_STRETCH)[:, None]
    asked = layer_heights(first_height, growth, n_layers)[-1]
    edges = _edges(triangles)
    lengths = np.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1)
    total = _corner_heights(points, triangles, normals, cosines, asked)
    for _ in range(_MAX_SHRINKS):
        layers = _layer_points(points, movement, total, first_height, growth, n_layers)
        inverted = np.unique(triangles[_inverted_triangles(layers, triangles)])
        crowded = _crowded_nodes(points, triangles, layers[-1], total)
        failing = np.union1d(inverted, crowded)
        if not len(failing):
            return PrismLayers(layers, triangles, total, int((total < 0.999 * asked).sum()))
        total[failing] *= _SHRINK
        total = _limit_slope(total, edges, lengths)
    x, y, z = points[failing[0]]
    raise PrismLayerError(
        f"No valid boundary-layer cells fit near ({x:.4g}, {y:.4g}, {z:.4g}) m: "
        "use fewer layers or more cells per diameter"
    )
