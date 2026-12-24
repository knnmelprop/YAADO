"""Minimum induced drag of planar and non-planar lifting systems in the Trefftz plane.

Each lifting line is a polyline; its trace in the y-z plane is the wake sheet. The sheet is
split into panels of constant circulation, with a point vortex of strength equal to the
circulation jump at every panel edge. The induced drag is

    D = rho / 2 * sum_i(circulation_i * w_i * dl_i)

with ``w_i`` the wake velocity normal to panel i (positive downwards). It is quadratic in the
circulation, so the minimum under linear constraints (lift, and optionally pitching moment
and root bending moment) is the solution of one linear system with Lagrange multipliers.

Axes: x aft, y to the right, z up. Incompressible, inviscid, flat wake along x.

References:
    M. M. Munk, "The minimum induced drag of aerofoils", NACA Report 121, 1921.
    I. Kroo, "Drag due to lift: concepts for prediction and reduction",
    Annu. Rev. Fluid Mech. 33, 2001.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

import numpy as np
from numpy.typing import NDArray

from YAADO_Core.Foundation.units import (
    KilogramsPerCubicMeter,
    Meters,
    MetersPerSecond,
    NewtonMeters,
    Newtons,
)

FloatArray = NDArray[np.float64]


@dataclass(frozen=True)
class LiftingLine:
    """One continuous lifting line with independent circulation, zero at both ends.

    Attributes:
        nodes: Corner points (x, y, z) in metres, ordered so that y never decreases.
            x is the quarter-chord position; it only affects the pitching moment.
    """

    nodes: tuple[tuple[Meters, Meters, Meters], ...]

    def __post_init__(self) -> None:
        if len(self.nodes) < 2:
            raise ValueError("A lifting line needs at least two nodes.")
        for (_, y0, z0), (_, y1, z1) in pairwise(self.nodes):
            if y1 < y0:
                raise ValueError("Lifting-line nodes must be ordered with non-decreasing y.")
            if math.hypot(y1 - y0, z1 - z0) == 0.0:
                raise ValueError("A lifting-line segment has zero length in the y-z plane.")


@dataclass(frozen=True)
class TrefftzSolution:
    """Optimum load distribution of a lifting system.

    Panel tuples are ordered line by line, from the first node of each line to the last.

    Attributes:
        induced_drag: Minimum induced drag.
        span_efficiency_factor: K = D * pi * q * b^2 / L^2 = 1 / e; 1 for an elliptic
            planar wing, below 1 for a better non-planar system.
        lift: Lift of the solution.
        pitching_moment: Moment about ``x_cg``, nose-up positive, including ``moment_offset``.
        root_bending_moment_right: Moment of the y > 0 panels about the x axis.
        root_bending_moment_left: Moment of the y < 0 panels, same sign as the right one.
        circulation: Circulation of each panel [m^2/s].
        normal_wash: Wake velocity normal to each panel, positive downwards [m/s].
        y: Panel midpoint y [m].
        z: Panel midpoint z [m].
    """

    induced_drag: Newtons
    span_efficiency_factor: float
    lift: Newtons
    pitching_moment: NewtonMeters
    root_bending_moment_right: NewtonMeters
    root_bending_moment_left: NewtonMeters
    circulation: tuple[float, ...]
    normal_wash: tuple[MetersPerSecond, ...]
    y: tuple[Meters, ...]
    z: tuple[Meters, ...]


def wing_line(
    span: Meters,
    sweep_deg: float = 0.0,
    winglet_height: Meters = 0.0,
    x_apex: Meters = 0.0,
    dihedral_deg: float = 0.0,
) -> LiftingLine:
    """Build a symmetric wing, optionally swept and with vertical upward winglets.

    Args:
        span: Tip-to-tip span of the wing.
        sweep_deg: Quarter-chord sweep angle, positive aft.
        winglet_height: Height of the winglet at each tip; 0 gives no winglets.
        x_apex: Quarter-chord x position at the plane of symmetry.
        dihedral_deg: Dihedral angle, positive tips up.

    Returns:
        The lifting line.

    Raises:
        ValueError: If the span is not positive or the winglet height is negative.
    """
    if span <= 0.0 or winglet_height < 0.0:
        raise ValueError("span must be positive and winglet_height non-negative.")
    half = span / 2.0
    x_tip = x_apex + half * math.tan(math.radians(sweep_deg))
    z_tip = half * math.tan(math.radians(dihedral_deg))
    nodes = [(x_tip, -half, z_tip), (x_apex, 0.0, 0.0), (x_tip, half, z_tip)]
    if winglet_height > 0.0:
        top = z_tip + winglet_height
        nodes = [(x_tip, -half, top), *nodes, (x_tip, half, top)]
    return LiftingLine(tuple(nodes))


@dataclass(frozen=True)
class _Panels:
    x: FloatArray
    y: FloatArray
    z: FloatArray
    dy: FloatArray
    dz: FloatArray
    length: FloatArray
    wash: FloatArray  # normal wash at panel i per unit circulation of panel j


def _discretise_line(corners: FloatArray, panels: int) -> tuple[FloatArray, FloatArray]:
    # Cosine spacing over the whole developed length of the y-z trace: with s the arc
    # fraction, s = (1 - cos(angle)) / 2. Panel edges are equally spaced in angle and the
    # collocation points sit at the mid-angles, which gives the exact elliptic optimum.
    # Bends of the trace fall on panel edges; only the free ends of the line are clustered.
    # Nodes on a straight stretch are not bends: forcing an edge there could leave one tiny
    # panel between long ones.
    steps = np.diff(corners[:, 1:], axis=0)
    arc = np.concatenate([[0.0], np.cumsum(np.hypot(*steps.T))])
    directions = steps / np.diff(arc)[:, None]
    bends = np.flatnonzero(np.linalg.norm(np.diff(directions, axis=0), axis=1) > 1e-9) + 1
    ends = [0, *bends.tolist(), len(arc) - 1]
    corner_angles = np.arccos(1.0 - 2.0 * arc[ends] / arc[-1])
    edge_angles = [corner_angles[:1]]
    mid_angles = []
    for start, end in pairwise(corner_angles):
        count = round(panels * (end - start) / np.pi)
        if count < 2:
            raise ValueError(
                "A segment between two bends is too short for the panel size around it: "
                "raise panels_per_line, or lengthen or remove the segment."
            )
        angles = np.linspace(start, end, count + 1)
        edge_angles.append(angles[1:])
        mid_angles.append(0.5 * (angles[1:] + angles[:-1]))
    edges, mids = (
        np.column_stack(
            [np.interp(0.5 * (1.0 - np.cos(a)) * arc[-1], arc, corners[:, i]) for i in range(3)]
        )
        for a in (np.concatenate(edge_angles), np.concatenate(mid_angles))
    )
    return edges, mids


def _check_separation(edges: Sequence[FloatArray], mids: Sequence[FloatArray]) -> None:
    # The point-vortex wash is only accurate farther than about one panel length from
    # another sheet; closer than that the drag can come out wrong, even negative.
    for i, edge in enumerate(edges):
        length = np.linalg.norm(np.diff(edge[:, 1:], axis=0), axis=1)
        at_edge = np.maximum(np.append(length, 0.0), np.insert(length, 0, 0.0))
        for j, mid in enumerate(mids):
            if i == j:
                continue
            own = np.linalg.norm(np.diff(edges[j][:, 1:], axis=0), axis=1)
            distance = np.linalg.norm(mid[:, None, 1:] - edge[None, :, 1:], axis=2)
            if np.any(distance < np.maximum(own[:, None], at_edge[None, :])):
                raise ValueError(
                    "Two lifting lines are closer in the y-z plane than one panel length: "
                    "raise panels_per_line, move them apart or join them into one line."
                )


def _discretise(lines: Sequence[LiftingLine], panels_per_line: int) -> _Panels:
    edges: list[FloatArray] = []
    collocation: list[FloatArray] = []
    steps: list[FloatArray] = []
    for line in lines:
        line_edges, line_mids = _discretise_line(
            np.asarray(line.nodes, dtype=float), panels_per_line
        )
        edges.append(line_edges)
        collocation.append(line_mids)
        steps.append(np.diff(line_edges, axis=0))
    _check_separation(edges, collocation)

    mids = np.vstack(collocation)
    deltas = np.vstack(steps)
    dy, dz = deltas[:, 1], deltas[:, 2]
    length = np.hypot(dy, dz)
    normal_y, normal_z = -dz / length, dy / length

    wash = np.zeros((len(mids), len(mids)))
    first = 0
    for edge in edges:
        ry = mids[:, 1, None] - edge[None, :, 1]
        rz = mids[:, 2, None] - edge[None, :, 2]
        r2 = ry**2 + rz**2
        if np.any(r2 < 1e-18):
            raise ValueError("A panel midpoint coincides with a panel edge; lines overlap.")
        # Downward normal wash of a unit point vortex at every edge.
        unit = (normal_y[:, None] * rz - normal_z[:, None] * ry) / (2.0 * np.pi * r2)
        # A panel sheds -circulation at its first edge and +circulation at its second.
        columns = unit.shape[1] - 1
        wash[:, first : first + columns] = unit[:, 1:] - unit[:, :-1]
        first += columns

    return _Panels(mids[:, 0], mids[:, 1], mids[:, 2], dy, dz, length, wash)


def minimum_induced_drag(
    lines: Sequence[LiftingLine],
    lift: Newtons,
    airspeed: MetersPerSecond,
    air_density: KilogramsPerCubicMeter,
    *,
    pitching_moment: NewtonMeters | None = None,
    x_cg: Meters = 0.0,
    moment_offset: NewtonMeters = 0.0,
    root_bending_moment: NewtonMeters | None = None,
    reference_span: Meters | None = None,
    panels_per_line: int = 160,
) -> TrefftzSolution:
    """Find the load distribution with the least induced drag.

    Args:
        lines: Lifting lines (wing, tail, second wing...). Winglets and dihedral are corners
            of one line.
        lift: Required total lift.
        airspeed: Free-stream speed.
        air_density: Air density.
        pitching_moment: Required moment about ``x_cg``, nose-up positive (0 for trim).
            ``None`` leaves it free.
        x_cg: x position of the moment reference.
        moment_offset: Moment not produced by the lifting-line loads (profile Cm0, thrust).
        root_bending_moment: Required bending moment of each half (y > 0 and y < 0) about
            the x axis. ``None`` leaves it free.
        reference_span: Span b in K. Defaults to the largest y extent of all lines.
        panels_per_line: Approximate number of panels on every lifting line.

    Returns:
        The optimum solution.

    Raises:
        ValueError: If an input is out of range or the constraints cannot be met
            independently (e.g. a trim moment on an unswept single wing), a segment is
            too short for the panels, or two lines are closer than one panel length.
    """
    if not lines:
        raise ValueError("At least one lifting line is needed.")
    if lift == 0.0 or airspeed <= 0.0 or air_density <= 0.0 or panels_per_line < 2:
        raise ValueError("Need lift != 0, airspeed > 0, air_density > 0 and panels_per_line >= 2.")

    panels = _discretise(lines, panels_per_line)
    span = reference_span or float(
        max(n[1] for line in lines for n in line.nodes)
        - min(n[1] for line in lines for n in line.nodes)
    )
    if span <= 0.0:
        raise ValueError("The reference span must be positive.")

    momentum = air_density * airspeed
    lift_row = momentum * panels.dy
    moment_row = -lift_row * (panels.x - x_cg)
    # Root moment about x of the force rho*U*circulation*(0, -dz, dy) on each panel.
    bending = momentum * (panels.y * panels.dy + panels.z * panels.dz)
    right_row = np.where(panels.y > 0.0, bending, 0.0)
    left_row = np.where(panels.y < 0.0, -bending, 0.0)

    rows = [lift_row]
    targets = [lift]
    if pitching_moment is not None:
        rows.append(moment_row)
        targets.append(pitching_moment - moment_offset)
    if root_bending_moment is not None:
        rows += [right_row, left_row]
        targets += [root_bending_moment, root_bending_moment]
    constraints = np.vstack(rows)

    norms = np.linalg.norm(constraints, axis=1)
    if np.any(norms == 0.0) or np.linalg.matrix_rank(constraints / norms[:, None], tol=1e-8) < len(
        rows
    ):
        raise ValueError(
            "The constraints are not independent for this geometry "
            "(e.g. trim of an unswept single wing: its moment follows from the lift)."
        )

    weighted = air_density * panels.length[:, None] * panels.wash
    hessian = 0.5 * (weighted + weighted.T)
    count, size = len(rows), len(panels.y)
    system = np.zeros((size + count, size + count))
    system[:size, :size] = hessian
    system[:size, size:] = -(constraints / norms[:, None]).T
    system[size:, :size] = constraints / norms[:, None]
    rhs = np.concatenate([np.zeros(size), np.asarray(targets) / norms])
    circulation = np.linalg.solve(system, rhs)[:size]

    drag = 0.5 * float(circulation @ hessian @ circulation)
    dynamic_pressure = 0.5 * air_density * airspeed**2
    return TrefftzSolution(
        induced_drag=drag,
        span_efficiency_factor=drag * math.pi * dynamic_pressure * span**2 / lift**2,
        lift=float(lift_row @ circulation),
        pitching_moment=float(moment_row @ circulation) + moment_offset,
        root_bending_moment_right=float(right_row @ circulation),
        root_bending_moment_left=float(left_row @ circulation),
        circulation=tuple(circulation.tolist()),
        normal_wash=tuple((panels.wash @ circulation).tolist()),
        y=tuple(panels.y.tolist()),
        z=tuple(panels.z.tolist()),
    )
