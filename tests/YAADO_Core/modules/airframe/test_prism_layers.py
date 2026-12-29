"""Tests for the boundary-layer prisms."""

from __future__ import annotations

import math

import numpy as np
import pytest

from YAADO_Core.modules.airframe.mesher_methods.prism_layers import (
    Indices,
    Points,
    PrismLayerError,
    grow_prisms,
    layer_heights,
    most_visible_direction,
    size_layers,
)

#: Corners and outward triangles of the unit cube.
CUBE = np.array([[x, y, z] for x in (0.0, 1.0) for y in (0.0, 1.0) for z in (0.0, 1.0)])
CUBE_TRIANGLES = np.array(
    [[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
     [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]]
)


def _prism_volumes(points: Points, prisms: Indices) -> Points:
    """Volumes of prisms in VTK's order: the first triangle looks away from the second."""
    a, c, b, d, f, e = (points[prisms[:, i]] for i in range(6))

    def tetrahedron(p: Points, q: Points, r: Points, s: Points) -> Points:
        return np.asarray((np.cross(q - p, r - p) * (s - p)).sum(axis=1) / 6.0)

    return tetrahedron(a, b, c, f) + tetrahedron(a, b, f, e) + tetrahedron(a, e, f, d)


def test_sizing_matches_flat_plate_estimates() -> None:
    """Mach 2 at sea level over 3.84 m: Re = 680.59 m/s * 3.84 m / 1.4607e-5 m^2/s."""
    sizing = size_layers(2.0, 0.0, 3.84, y_plus=1.0, growth=1.2)
    assert sizing.reynolds == pytest.approx(1.789e8, rel=1e-3)
    friction = 0.026 / 1.789e8 ** (1.0 / 7.0)
    assert sizing.first_height == pytest.approx(1.4607e-5 / (680.59 * math.sqrt(friction / 2.0)), rel=1e-3)
    assert sizing.thickness == pytest.approx(0.37 * 3.84 / 1.789e8**0.2, rel=1e-3)
    # Just enough layers cover the boundary layer
    heights = layer_heights(sizing.first_height, 1.2, sizing.n_layers)
    assert heights[-2] < sizing.thickness <= heights[-1] == sizing.total_height

    assert size_layers(2.0, 0.0, 3.84, y_plus=30.0, growth=1.2).first_height == pytest.approx(
        30.0 * sizing.first_height
    )
    assert size_layers(2.0, 0.0, 3.84, y_plus=1.0, growth=1.2, n_layers=7).n_layers == 7


def test_the_most_visible_direction_is_the_axis_of_the_narrowest_cone() -> None:
    direction, cosine = most_visible_direction(np.eye(3))
    assert direction == pytest.approx(np.full(3, 1.0 / math.sqrt(3.0)))
    assert cosine == pytest.approx(1.0 / math.sqrt(3.0))
    # Many triangles on one side do not pull the direction toward them, as a mean would
    crowded = np.vstack([np.tile([1.0, 0.0, 0.0], (9, 1)), [[0.0, 1.0, 0.0]]])
    direction, cosine = most_visible_direction(crowded)
    assert direction == pytest.approx([math.sqrt(0.5), math.sqrt(0.5), 0.0])
    assert cosine == pytest.approx(math.sqrt(0.5))


def test_layers_around_a_cube_are_valid_and_keep_their_height() -> None:
    first, growth, n = 1e-3, 1.5, 6
    layers = grow_prisms(CUBE, CUBE_TRIANGLES, first_height=first, growth=growth, n_layers=n)
    assert layers.points.shape == (n + 1, 8, 3)
    assert layers.n_prisms == n * 12 and layers.n_thinned == 0
    assert np.array_equal(layers.points[0], CUBE)
    # Corners move along the diagonal, by at most 1.5 heights
    height = layer_heights(first, growth, n)[-1]
    moved = layers.points[-1] - CUBE
    assert np.linalg.norm(moved, axis=1) == pytest.approx(np.full(8, 1.5 * height))
    assert np.abs(moved) == pytest.approx(np.full((8, 3), 1.5 * height / math.sqrt(3.0)))
    first_cell = np.linalg.norm(layers.points[1] - CUBE, axis=1)
    assert first_cell == pytest.approx(np.full(8, 1.5 * first))

    volumes = _prism_volumes(layers.points.reshape(-1, 3), layers.prisms())
    assert (volumes > 0.0).all()
    side = 1.0 + 2.0 * 1.5 * height / math.sqrt(3.0)
    assert volumes.sum() == pytest.approx(side**3 - 1.0, rel=1e-6)


def test_layers_get_thinner_in_a_concave_corner() -> None:
    """Two plates that meet at 90 deg: full layers would run into the other plate."""
    n = 11
    along = np.linspace(0.0, 1.0, n)
    floor = [[x, y, 0.0] for x in along for y in along]
    wall = [[0.0, y, z] for z in along[1:] for y in along]
    points = np.array(floor + wall)

    def number(i: int, j: int, k: int) -> int:
        return i * n + j if k == 0 else n * n + (k - 1) * n + j

    triangles = []
    for i in range(n - 1):
        for j in range(n - 1):
            a, b, c, d = (number(i, j, 0), number(i + 1, j, 0), number(i + 1, j + 1, 0), number(i, j + 1, 0))
            triangles += [[a, b, c], [a, c, d]]
            a, b, c, d = (number(0, j, i), number(0, j + 1, i), number(0, j + 1, i + 1), number(0, j, i + 1))
            triangles += [[a, b, c], [a, c, d]]
    layers = grow_prisms(points, np.array(triangles), first_height=0.02, growth=1.3, n_layers=8)
    asked = layer_heights(0.02, 1.3, 8)[-1]
    corner = np.flatnonzero((points[:, 0] == 0.0) & (points[:, 2] == 0.0))
    far = np.flatnonzero(points[:, 0] == 1.0)
    assert (layers.total_height[corner] <= 0.5 * 0.1 + 1e-12).all()
    assert layers.total_height[far] == pytest.approx(np.full(len(far), min(asked, 0.45)), rel=0.05)
    assert layers.n_thinned > 0
    assert (_prism_volumes(layers.points.reshape(-1, 3), layers.prisms()) > 0.0).all()
    assert (layers.points[..., [0, 2]] >= -1e-12).all()


def test_nodes_on_the_symmetry_plane_stay_on_it() -> None:
    """Half of the cube, cut at y = 0.5 and moved to y = 0."""
    half = CUBE * (1.0, 0.5, 1.0)
    walls = [t for t in CUBE_TRIANGLES.tolist() if {CUBE[node, 1] for node in t} != {0.0}]
    on_plane = half[:, 1] == 0.0
    layers = grow_prisms(
        half, np.array(walls), first_height=1e-3, growth=1.2, n_layers=4, on_symmetry=on_plane
    )
    assert (layers.points[:, on_plane, 1] == 0.0).all()
    assert (layers.points[1:, ~on_plane, 1] > 0.5).all()


def test_a_wall_that_folds_back_is_refused() -> None:
    """The edge of a sheet without thickness: its two sides face opposite ways."""
    points = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    with pytest.raises(PrismLayerError, match="folds back on itself"):
        grow_prisms(points, np.array([[0, 1, 2], [0, 2, 1]]), first_height=1e-3, growth=1.2, n_layers=3)
