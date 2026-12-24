"""Wing twist with the least induced drag over several lift coefficients at once.

The twist is shared by all design points; the angle of attack is free at each. A vortex
lattice is linear in both, so its induced drag is a quadratic in them: AVL is sampled a few
times, and the weighted optimum is the solution of one linear system. The optimum is then run
in AVL again, and those values are the ones reported.
"""

from __future__ import annotations

import math
import subprocess
import tempfile
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
from matplotlib.figure import Figure

from YAADO_Core.ComponentStore import Wings
from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    BaseAnalysisResults,
    FidelityLevel,
)
from YAADO_Core.Foundation.processes import run_in_child
from YAADO_Core.Foundation.units import Degrees, Dimensionless, Meters
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_model import (
    AvlModel,
    AvlSection,
    AvlSurface,
    write_avl_files,
)
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import AvlError, avl_problem

#: Semispan fractions where the twist is a design variable; the root stays at 0.
STATIONS = (1.0 / 3.0, 2.0 / 3.0, 1.0)

#: Twist and angle of attack of the samples the quadratic is fitted to [deg].
SAMPLE_DEG = 2.0

#: Twist beyond this to trim means the wing alone is a poor way to do it [deg].
LARGE_TWIST_DEG = 10.0

#: Savings below this are within the accuracy of the lattice and the fit [%].
MIN_SAVING_PERCENT = 0.1


@dataclass(frozen=True)
class TwistJob:
    """AVL runs of one child process.

    Attributes:
        runs: (deck file, targets) per geometry.
        trim_to_cl: Whether the targets are lift coefficients, for which AVL finds the
            angle of attack, or angles of attack [deg].
    """

    runs: tuple[tuple[str, tuple[float, ...]], ...]
    trim_to_cl: bool


def solve_twist_job(job: TwistJob) -> tuple[tuple[tuple[float, ...], ...], ...]:
    """(alpha, CL, Trefftz-plane CDi, Cm) of every target of every deck.

    Runs in the child process.
    """
    from optvl import OVLSolver

    out = []
    for deck, targets in job.runs:
        solver = OVLSolver(geo_file=deck)
        points = []
        for target in targets:
            if job.trim_to_cl:
                solver.set_constraint("alpha", "CL", target)
            else:
                solver.set_variable("alpha", target)
            solver.execute_run()
            totals = solver.get_total_forces()
            alpha = float(solver.get_parameter("alpha")) if job.trim_to_cl else target
            points.append(
                (alpha, float(totals["CL"]), float(totals["CDff"]), float(totals["Cm"]))
            )
        out.append(tuple(points))
    return tuple(out)


@dataclass(frozen=True)
class DesignPoint:
    """One lift coefficient of the mission.

    Attributes:
        cl: Target lift coefficient.
        weight: Share of this point in the objective.
        alpha: Angle of attack of the root with the optimum twist.
        cl_achieved: Lift coefficient AVL returns at that angle.
        cdi_untwisted: Induced drag coefficient of the untwisted wing.
        cdi: Induced drag coefficient with the shared optimum twist.
        cdi_own_optimum: With a twist optimised for this point alone.
        cdi_elliptic: CL^2 / (pi AR).
        cm: Pitching moment about the CG with the shared twist, nose up positive. None when
            no static margin is asked for.
    """

    cl: Dimensionless
    weight: Dimensionless
    alpha: Degrees
    cl_achieved: Dimensionless
    cdi_untwisted: Dimensionless
    cdi: Dimensionless
    cdi_own_optimum: Dimensionless
    cdi_elliptic: Dimensionless
    cm: Dimensionless | None


@dataclass(frozen=True)
class TwistResults(BaseAnalysisResults):
    """Optimum twist and what it saves.

    Attributes:
        verdict: One line with the saving against the untwisted wing.
        twist_third: Twist at 1/3 semispan, positive nose up.
        twist_two_thirds: Twist at 2/3 semispan.
        twist_tip: Twist at the tip.
        span_efficiency: Weighted e = sum(w cdi_elliptic) / sum(w cdi) with the twist.
        span_efficiency_untwisted: The same for the untwisted wing.
        drag_saving: Weighted induced drag saved against the untwisted wing [%].
        compromise_cost: Weighted induced drag above the single-point optima [%].
        static_margin: Static margin of the trim, over the mean chord; None without trim.
        cg_from_apex: CG that gives it, aft of the root leading edge; None without trim.
        trim_cl: Lift coefficient the wing is trimmed at; None without trim.
        trim_cost: Weighted induced drag added by trimming there [%]; None without trim.
        points: Every design point.
        assumptions: What the numbers leave out.
    """

    verdict: str
    twist_third: Degrees
    twist_two_thirds: Degrees
    twist_tip: Degrees
    span_efficiency: Dimensionless
    span_efficiency_untwisted: Dimensionless
    drag_saving: Dimensionless
    compromise_cost: Dimensionless
    static_margin: Dimensionless | None
    cg_from_apex: Meters | None
    trim_cl: Dimensionless | None
    trim_cost: Dimensionless | None
    points: tuple[DesignPoint, ...]
    assumptions: tuple[str, ...]
    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("verdict", "span_efficiency")


def wing_model(
    wing: Wings, twist: tuple[float, ...], *, mach: float, n_chord: int, n_span: int
) -> AvlModel:
    """AVL model of the wing alone, flat sections, with the given twist at :data:`STATIONS`."""
    area = wing.span**2 / wing.aspect_ratio
    root = 2.0 * area / (wing.span * (1.0 + wing.taper_ratio))
    semispan = 0.5 * wing.span
    etas = (0.0, *STATIONS)
    sections = []
    for index, (eta, incidence) in enumerate(zip(etas, (0.0, *twist), strict=True)):
        chord = root * (1.0 - eta * (1.0 - wing.taper_ratio))
        quarter = 0.25 * root + eta * semispan * math.tan(math.radians(wing.sweep))
        sections.append(
            AvlSection(
                leading_edge=(
                    quarter - 0.25 * chord,
                    eta * semispan,
                    eta * semispan * math.tan(math.radians(wing.dihedral)),
                ),
                # A pointed tip would give AVL a section of zero chord.
                chord=max(chord, 0.01 * root),
                airfoil_file=None,
                controls=(),
                n_span=n_span if index < len(STATIONS) else 0,
                incidence=round(float(incidence), 6),
            )
        )
    return AvlModel(
        title="wing",
        mach=mach,
        ref_area=area,
        ref_length=area / wing.span,
        moment_origin_x=0.25 * root,
        surfaces=(AvlSurface("wing", "wing", n_chord, True, tuple(sections)),),
        body=None,
        airfoils=(),
        control_names=(),
        assumptions=(),
    )


def fit_quadratic(
    x: np.ndarray, values: np.ndarray
) -> tuple[float, np.ndarray, np.ndarray]:
    """Fit c + g.x + x.H.x / 2 to samples; returns (c, g, H)."""
    n = x.shape[1]
    pairs = list(combinations(range(n), 2))
    columns = [np.ones(len(x)), *x.T, *(0.5 * x.T**2), *(x[:, i] * x[:, j] for i, j in pairs)]
    coefficients = np.linalg.lstsq(np.column_stack(columns), values, rcond=None)[0]
    hessian = np.diag(coefficients[1 + n : 1 + 2 * n])
    for (i, j), value in zip(pairs, coefficients[1 + 2 * n :], strict=True):
        hessian[i, j] = hessian[j, i] = value
    return float(coefficients[0]), coefficients[1 : 1 + n], hessian


def optimum_twist(
    gradient: np.ndarray,
    hessian: np.ndarray,
    cl_zero: float,
    cl_slopes: np.ndarray,
    cl: np.ndarray,
    weights: np.ndarray,
    trim: tuple[int, float, np.ndarray] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Shared twist and per-point angle of attack of least weighted induced drag.

    Args:
        gradient: Gradient of CDi in (alpha, twist...) at zero.
        hessian: Hessian of CDi in the same variables.
        cl_zero: CL at zero.
        cl_slopes: dCL / d(alpha, twist...).
        cl: Target lift coefficients.
        weights: Weight of each point.
        trim: (point, Cm at zero, dCm / d(alpha, twist...)) about the CG; the moment is
            then zero at that point.

    Returns:
        (twist, alphas).
    """
    n_twist, n_points = len(gradient) - 1, len(cl)
    size = n_twist + n_points
    big_h = np.zeros((size, size))
    big_g = np.zeros(size)
    n_rows = n_points + (trim is not None)
    constraints = np.zeros((n_rows, size))
    targets = np.zeros(n_rows)
    for i in range(n_points):
        # Picks (alpha_i, twist) out of (twist, alpha_1, ..., alpha_n).
        select = np.zeros((n_twist + 1, size))
        select[0, n_twist + i] = 1.0
        select[1:, :n_twist] = np.eye(n_twist)
        big_h += weights[i] * select.T @ hessian @ select
        big_g += weights[i] * select.T @ gradient
        constraints[i] = cl_slopes @ select
        targets[i] = cl[i] - cl_zero
        if trim is not None and i == trim[0]:
            constraints[n_points] = trim[2] @ select
            targets[n_points] = -trim[1]
    kkt = np.block([[big_h, constraints.T], [constraints, np.zeros((n_rows, n_rows))]])
    solution = np.linalg.solve(kkt, np.concatenate([-big_g, targets]))
    return solution[:n_twist], solution[n_twist:size]


class TwistOptimization(BaseAnalysis[TwistResults]):
    """Multi-point twist of one wing for least induced drag."""

    fidelity = FidelityLevel.LEVEL_1
    DEFAULT_CL: ClassVar[tuple[float, ...]] = (0.3, 0.5, 0.8)
    DEFAULT_WEIGHTS: ClassVar[tuple[float, ...]] = (0.25, 0.5, 0.25)
    DEFAULT_MACH: ClassVar[float] = 0.2
    CHORDWISE_VORTICES: ClassVar[int] = 6
    SPANWISE_VORTICES: ClassVar[int] = 10
    TIMEOUT_S: ClassVar[float] = 120.0

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        cl_points: tuple[float, ...] = DEFAULT_CL,
        weights: tuple[float, ...] = DEFAULT_WEIGHTS,
        mach: float = DEFAULT_MACH,
        static_margin: float | None = None,
        trim_cl: float | None = None,
        **kwargs: Any,
    ) -> None:
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        problem = avl_problem()
        if problem is not None:
            raise RuntimeError(problem)
        wings = vehicle.get_components_by_type((Wings,))
        if not wings:
            raise ValueError("The vehicle has no wing (Wings component).")
        if len(cl_points) != len(weights):
            raise ValueError(
                f"Give one weight per lift coefficient: {len(cl_points)} CL, {len(weights)} weights."
            )
        if any(cl <= 0.0 for cl in cl_points) or any(w <= 0.0 for w in weights):
            raise ValueError("Lift coefficients and weights must be positive.")
        if not 0.0 <= mach < 0.6:
            raise ValueError("Mach must be in [0, 0.6).")
        self._wing = next(iter(wings.values()))
        self._cl = np.array(cl_points, dtype=float)
        self._weights = np.array(weights, dtype=float) / sum(weights)
        self._mach = mach
        self._static_margin = static_margin
        self._trim_point: int | None = None
        if static_margin is not None:
            if trim_cl is None:
                self._trim_point = int(np.argmax(self._weights))
            else:
                matches = np.flatnonzero(np.isclose(self._cl, trim_cl))
                if not len(matches):
                    raise ValueError("trim_cl must be one of the lift coefficients.")
                self._trim_point = int(matches[0])
        elif trim_cl is not None:
            raise ValueError("Give the static margin to trim with.")

    def _run(
        self,
        folder: Path,
        cases: list[tuple[tuple[float, ...], tuple[float, ...]]],
        *,
        trim_to_cl: bool = False,
    ) -> list[np.ndarray]:
        """Write one deck per (twist, targets) case and return (alpha, CL, CDi, Cm) rows."""
        runs = []
        for number, (twist, targets) in enumerate(cases):
            model = wing_model(
                self._wing,
                twist,
                mach=self._mach,
                n_chord=self.CHORDWISE_VORTICES,
                n_span=self.SPANWISE_VORTICES,
            )
            case_folder = folder / f"case_{number:02d}"
            case_folder.mkdir(parents=True, exist_ok=True)
            write_avl_files(model, case_folder)
            runs.append((f"{case_folder.name}/{model.deck_file}", targets))
        try:
            outcome = run_in_child(
                solve_twist_job,
                TwistJob(tuple(runs), trim_to_cl),
                error=AvlError,
                tool="AVL",
                cwd=folder,
                cancel_token=self.cancel_token,
                timeout=self.TIMEOUT_S,
            )
        except subprocess.TimeoutExpired as exc:
            raise AvlError(f"AVL did not finish within {self.TIMEOUT_S:g} s") from exc
        return [np.array(rows) for rows in outcome.value]

    def _compute(self) -> TwistResults:
        with tempfile.TemporaryDirectory(prefix="yaado_twist_") as folder:
            return self._optimise(Path(folder))

    def _optimise(self, folder: Path) -> TwistResults:
        n = len(STATIONS)
        unit = np.eye(n) * SAMPLE_DEG
        twists = [np.zeros(n), *unit, *-unit, *(a + b for a, b in combinations(unit, 2))]
        alphas = (-SAMPLE_DEG, 0.0, SAMPLE_DEG, 2.0 * SAMPLE_DEG)
        sampled = self._run(folder / "samples", [(tuple(t), alphas) for t in twists])

        x = np.array([(alpha, *twist) for twist in twists for alpha in alphas])
        rows = np.concatenate(sampled)
        design = np.column_stack([np.ones(len(x)), x])
        linear = np.linalg.lstsq(design, rows[:, 1], rcond=None)[0]
        _, gradient, hessian = fit_quadratic(x, rows[:, 2])

        area = self._wing.span**2 / self._wing.aspect_ratio
        chord = area / self._wing.span
        x_ref = wing_model(
            self._wing, (0.0,) * n, mach=self._mach, n_chord=1, n_span=4
        ).moment_origin_x
        trim = None
        x_cg = None
        if self._static_margin is not None and self._trim_point is not None:
            moment = np.linalg.lstsq(design, rows[:, 3], rcond=None)[0]
            # Neutral point from the angle of attack, then the CG ahead of it by the margin.
            neutral = x_ref - chord * moment[1] / linear[1]
            x_cg = float(neutral - self._static_margin * chord)
            moment = moment + linear * (x_cg - x_ref) / chord
            trim = (self._trim_point, float(moment[0]), moment[1:])

        def solve(
            cl: np.ndarray, weights: np.ndarray, with_trim: tuple[int, float, np.ndarray] | None
        ) -> np.ndarray:
            return optimum_twist(
                gradient, hessian, linear[0], linear[1:], cl, weights, with_trim
            )[0]

        twist = solve(self._cl, self._weights, trim)
        free = solve(self._cl, self._weights, None)
        targets = tuple(float(cl) for cl in self._cl)
        cases = [
            (tuple(twist), targets),
            ((0.0,) * n, targets),
            (tuple(free), targets),
            *((tuple(solve(np.array([cl]), np.ones(1), None)), (float(cl),)) for cl in self._cl),
        ]
        checked = self._run(folder / "optimum", cases, trim_to_cl=True)
        if trim is not None and x_cg is not None:
            # The moment fit is slightly off at large angles: correct it once with AVL's value.
            point, moment_zero, slopes = trim
            residual = checked[0][point, 3] + checked[0][point, 1] * (x_cg - x_ref) / chord
            twist = solve(self._cl, self._weights, (point, moment_zero + residual, slopes))
            checked[0] = self._run(folder / "trimmed", [(tuple(twist), targets)], trim_to_cl=True)[0]

        aspect_ratio = self._wing.span**2 / area
        points = tuple(
            DesignPoint(
                cl=float(cl),
                weight=float(weight),
                alpha=float(checked[0][i, 0]),
                cl_achieved=float(checked[0][i, 1]),
                cdi_untwisted=float(checked[1][i, 2]),
                cdi=float(checked[0][i, 2]),
                cdi_own_optimum=float(checked[3 + i][0, 2]),
                cdi_elliptic=float(cl**2 / (math.pi * aspect_ratio)),
                cm=None
                if x_cg is None
                else float(checked[0][i, 3] + checked[0][i, 1] * (x_cg - x_ref) / chord),
            )
            for i, (cl, weight) in enumerate(zip(self._cl, self._weights, strict=True))
        )

        def weighted(field: str) -> float:
            return sum(p.weight * getattr(p, field) for p in points)

        shared, flat = weighted("cdi"), weighted("cdi_untwisted")
        saving = 100.0 * (1.0 - shared / flat)
        untrimmed = float(np.dot(self._weights, checked[2][:, 2]))
        trim_cl = None if self._trim_point is None else float(self._cl[self._trim_point])
        cost = None if x_cg is None else 100.0 * (shared / untrimmed - 1.0)
        if x_cg is not None:
            verdict = (
                f"Trimmed at CL {trim_cl:g} with tip twist {twist[-1]:+.1f} deg; "
                f"trim adds {cost:.1f} % induced drag"
            )
        elif saving >= MIN_SAVING_PERCENT:
            verdict = (
                f"Twist saves {saving:.1f} % of the weighted induced drag "
                f"(tip {twist[-1]:+.1f} deg)"
            )
        else:
            verdict = "Twist does not help this wing: leave it untwisted"
        return TwistResults(
            name=self.name,
            fidelity=self.fidelity,
            verdict=verdict,
            twist_third=float(twist[0]),
            twist_two_thirds=float(twist[1]),
            twist_tip=float(twist[2]),
            span_efficiency=weighted("cdi_elliptic") / shared,
            span_efficiency_untwisted=weighted("cdi_elliptic") / flat,
            drag_saving=saving,
            compromise_cost=100.0 * (untrimmed / weighted("cdi_own_optimum") - 1.0),
            static_margin=self._static_margin,
            cg_from_apex=x_cg,
            trim_cl=trim_cl,
            trim_cost=cost,
            points=points,
            assumptions=_notes(self._static_margin, trim_cl, twist),
        )


def _notes(
    static_margin: float | None, trim_cl: float | None, twist: np.ndarray
) -> tuple[str, ...]:
    """What the run leaves out, and whether the trim is a sensible one."""
    notes = [
        (
            "Wing alone, flat sections, inviscid: induced drag only, no camber, profile drag "
            "or stall."
        )
    ]
    if static_margin is None:
        notes.append("No pitch trim: give a static margin to add it.")
    else:
        notes.append(
            f"Trim holds at CL {trim_cl:g} only; the other points need an elevator or elevons "
            "(see Cm in points.csv). Static margin is over the mean chord S/b."
        )
        if np.max(np.abs(twist)) > LARGE_TWIST_DEG:
            notes.append(
                f"Trim needs more than {LARGE_TWIST_DEG:g} deg of twist: this wing needs a "
                "tail, sweep or a reflexed section instead."
            )
    return tuple(notes)


def plot_twist(results: TwistResults) -> Figure:
    """Twist along the semispan, and induced drag over elliptic at every design point."""
    figure = Figure(figsize=(9.0, 4.5), layout="constrained")
    left, right = figure.subplots(1, 2)
    twist = (0.0, results.twist_third, results.twist_two_thirds, results.twist_tip)
    left.plot((0.0, *STATIONS), twist, "o-", linewidth=2.0)
    left.axhline(0.0, color="black", linewidth=0.8)
    left.set_xlabel("Semispan fraction [-]")
    left.set_ylabel("Twist, nose up positive [deg]")
    left.set_title("Optimum twist")
    left.grid(alpha=0.3)

    positions = np.arange(len(results.points))
    for offset, field, label in (
        (-0.27, "cdi_untwisted", "untwisted"),
        (0.0, "cdi", "shared twist"),
        (0.27, "cdi_own_optimum", "own twist"),
    ):
        ratio = [getattr(p, field) / p.cdi_elliptic for p in results.points]
        right.bar(positions + offset, ratio, width=0.25, label=label)
    right.axhline(1.0, color="black", linewidth=0.8, linestyle="--")
    right.set_xticks(
        positions, [f"CL {p.cl:g}\nweight {p.weight:.2f}" for p in results.points]
    )
    ratios = [
        getattr(p, f) / p.cdi_elliptic
        for p in results.points
        for f in ("cdi_untwisted", "cdi", "cdi_own_optimum")
    ]
    right.set_ylim(min(0.95, 0.98 * min(ratios)), 1.02 * max(ratios))
    right.set_ylabel("Induced drag / elliptic wing [-]")
    right.set_title("Lower is better")
    figure.legend(loc="outside lower center", ncols=3)
    return figure


def format_points_csv(results: TwistResults) -> str:
    """CSV of the design points."""
    names = (
        "cl", "weight", "alpha", "cl_achieved", "cdi_untwisted", "cdi", "cdi_own_optimum",
        "cdi_elliptic", "cm",
    )  # fmt: skip
    rows = [
        ",".join("" if (v := getattr(p, name)) is None else f"{v:.6g}" for name in names)
        for p in results.points
    ]
    return "\n".join([",".join(names), *rows]) + "\n"
