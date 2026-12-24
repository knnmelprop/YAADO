"""Wing twist with the least induced drag over several lift coefficients at once.

The twist is shared by all design points; the angle of attack is free at each. A vortex
lattice is linear in both, so its induced drag is a quadratic in them: AVL is sampled a few
times, and the weighted optimum is the solution of one linear system. The optimum is then run
in AVL again, and those values are the ones reported.

Profile drag can be added: the section polar is fitted as a quadratic in lift and camber and
summed over the strips of the lattice, so the objective stays quadratic.
"""

from __future__ import annotations

import math
import os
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
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.processes import run_in_child
from YAADO_Core.Foundation.units import Degrees, Dimensionless, Meters
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.airfoil_sections import (
    Section,
    naca_section,
    section_from_airfoil,
)
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_model import (
    AvlAirfoil,
    AvlModel,
    AvlSection,
    AvlSurface,
    write_avl_files,
)
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import AvlError, avl_problem
from YAADO_Core.modules.wind_tunnel.methods.twist_optimization.section_drag import (
    NEAR_STALL_FRACTION,
    SectionDrag,
    fit_section_drag,
    terms,
)
from YAADO_Core.modules.wind_tunnel.methods.xfoil.neuralfoil_comparison import (
    LOW_CONFIDENCE,
)

#: Semispan fractions where the twist is a design variable; the root stays at 0.
STATIONS = (1.0 / 3.0, 2.0 / 3.0, 1.0)

#: Twist and angle of attack of the samples the quadratic is fitted to [deg].
SAMPLE_DEG = 2.0

#: Camber beyond this is outside what a thin section at low Reynolds number does well [%].
LARGE_CAMBER_PERCENT = 6.0

#: A trimmed wing with a span efficiency below this is no design: twist cannot trim it.
MIN_TRIM_EFFICIENCY = 0.5

#: RMS of the fitted section drag above this is called a poor fit.
POOR_FIT_RMS = 0.001

#: Thickness of the sections written for AVL, which reads only their camber line.
DECK_THICKNESS = 0.04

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
        cambers: Camber of each run above that of ``drag`` [% chord].
        drag: Section profile drag fitted around each design point, empty for induced drag
            alone.
        n_points: Number of design points.
    """

    runs: tuple[tuple[str, tuple[float, ...]], ...]
    trim_to_cl: bool
    cambers: tuple[float, ...]
    drag: tuple[SectionDrag, ...]
    n_points: int


def solve_twist_job(job: TwistJob) -> tuple[tuple[tuple[float, ...], ...], ...]:
    """(alpha, CL, Trefftz-plane CDi, Cm, profile CD by each fit) of every target of every deck.

    Runs in the child process.
    """
    from optvl import OVLSolver

    out = []
    home = Path.cwd()
    for (deck, targets), camber in zip(job.runs, job.cambers, strict=True):
        # AVL looks for the section files of a deck in the working folder.
        os.chdir(home / Path(deck).parent)
        solver = OVLSolver(geo_file=Path(deck).name)
        points = []
        for target in targets:
            if job.trim_to_cl:
                solver.set_constraint("alpha", "CL", target)
            else:
                solver.set_variable("alpha", target)
            solver.execute_run()
            totals = solver.get_total_forces()
            alpha = float(solver.get_parameter("alpha")) if job.trim_to_cl else target
            profile = [0.0] * job.n_points
            if job.drag:
                area = float(solver.get_reference_data()["Sref"])
                for strips in solver.get_strip_forces().values():
                    columns = terms(np.asarray(strips["CL"]), camber)
                    strip_area = strips["chord"] * strips["width"]
                    for i, fit in enumerate(job.drag):
                        cd = columns @ np.array(fit.coefficients)
                        profile[i] += float(np.sum(cd * strip_area)) / area
            points.append(
                (alpha, float(totals["CL"]), float(totals["CDff"]), float(totals["Cm"]), *profile)
            )
        out.append(tuple(points))
    os.chdir(home)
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
        cdp: Profile drag coefficient with the shared twist; None without profile drag.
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
    cdp: Dimensionless | None


@dataclass(frozen=True)
class TwistResults(BaseAnalysisResults):
    """Optimum twist and what it saves.

    Attributes:
        verdict: One line with the saving against the untwisted wing.
        twist_third: Twist at 1/3 semispan, positive nose up.
        twist_two_thirds: Twist at 2/3 semispan.
        twist_tip: Twist at the tip.
        camber: Maximum camber of the sections [% chord], input or optimised.
        span_efficiency: Weighted e = sum(w cdi_elliptic) / sum(w cdi) with the twist.
        span_efficiency_untwisted: The same for the untwisted wing.
        drag_saving: Weighted drag (induced, plus profile when asked) saved against the untwisted wing [%].
        compromise_cost: Weighted drag above the single-point optima [%].
        static_margin: Static margin of the trim, over the mean chord; None without trim.
        cg_from_apex: CG that gives it, aft of the root leading edge; None without trim.
        trim_cl: Lift coefficient the wing is trimmed at; None without trim.
        trim_cost: Weighted drag added by trimming there [%]; None without trim.
        profile_cd: Weighted profile drag coefficient; None without profile drag.
        reynolds: Reynolds number of the section polar; None without profile drag.
        points: Every design point.
        assumptions: What the numbers leave out.
    """

    verdict: str
    twist_third: Degrees
    twist_two_thirds: Degrees
    twist_tip: Degrees
    camber: Dimensionless
    span_efficiency: Dimensionless
    span_efficiency_untwisted: Dimensionless
    drag_saving: Dimensionless
    compromise_cost: Dimensionless
    static_margin: Dimensionless | None
    cg_from_apex: Meters | None
    trim_cl: Dimensionless | None
    trim_cost: Dimensionless | None
    profile_cd: Dimensionless | None
    reynolds: Dimensionless | None
    points: tuple[DesignPoint, ...]
    assumptions: tuple[str, ...]
    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("verdict", "span_efficiency")


@dataclass(frozen=True)
class MeanLine:
    """Camber line of the sections, scaled to 1 % maximum camber.

    Attributes:
        x: Chord fractions.
        z: Height over chord at 1 % maximum camber.
    """

    x: tuple[float, ...]
    z: tuple[float, ...]

    def section(self, camber_percent: float) -> Section:
        """Thin section with this camber line at the given maximum camber."""
        base = naca_section(f"00{round(100 * DECK_THICKNESS):02d}")
        sides = [
            tuple(
                (x, z + camber_percent * float(np.interp(x, self.x, self.z))) for x, z in side
            )
            for side in (base.upper, base.lower)
        ]
        return Section("mean line", sides[0], sides[1], False, base.leading_edge_radius)


def mean_line_of(airfoil: str) -> tuple[MeanLine, float]:
    """Mean line of an airfoil and its maximum camber [%].

    A symmetric airfoil gets the NACA 4-digit mean line with maximum camber at 0.4 chord,
    so that camber can still be varied, and a camber of 0.
    """
    x = np.linspace(0.0, 1.0, 41)

    def camber_of(section: Section) -> np.ndarray:
        upper, lower = np.array(section.upper), np.array(section.lower)
        return 0.5 * (np.interp(x, *upper.T) + np.interp(x, *lower.T))

    z = camber_of(section_from_airfoil(airfoil))
    peak = float(z[np.argmax(np.abs(z))])
    camber = 100.0 * peak
    if abs(camber) < 0.05:
        z, peak, camber = camber_of(naca_section("2412")), 0.02, 0.0
    shape = z / (100.0 * peak)
    return MeanLine(tuple(x.tolist()), tuple(shape.tolist())), camber


def wing_model(
    wing: Wings,
    twist: tuple[float, ...],
    camber_percent: float,
    mean_line: MeanLine,
    *,
    mach: float,
    n_chord: int,
    n_span: int,
) -> AvlModel:
    """AVL model of the wing alone, with the given twist at :data:`STATIONS` and camber."""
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
                airfoil_file="section.dat",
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
        airfoils=(AvlAirfoil("section.dat", mean_line.section(camber_percent)),),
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
        gradient: Gradient of the drag in (alpha, twist...) at zero, or one row per point.
        hessian: Hessian of the drag in the same variables, or one matrix per point.
        cl_zero: CL at zero.
        cl_slopes: dCL / d(alpha, twist...).
        cl: Target lift coefficients.
        weights: Weight of each point.
        trim: (point, Cm at zero, dCm / d(alpha, twist...)) about the CG; the moment is
            then zero at that point.

    Returns:
        (twist, alphas).
    """
    n_twist, n_points = gradient.shape[-1] - 1, len(cl)
    gradients = np.broadcast_to(gradient, (n_points, n_twist + 1))
    hessians = np.broadcast_to(hessian, (n_points, n_twist + 1, n_twist + 1))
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
        big_h += weights[i] * select.T @ hessians[i] @ select
        big_g += weights[i] * select.T @ gradients[i]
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
        camber: float | None = None,
        optimize_camber: bool = False,
        profile_drag: bool = False,
        altitude: float = 0.0,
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
        self._mean_line, airfoil_camber = mean_line_of(self._wing.airfoil_root)
        self._camber = airfoil_camber if camber is None else camber
        self._optimize_camber = optimize_camber
        if optimize_camber and static_margin is None:
            # Uniform camber loads the span like the angle of attack: only trim tells them apart.
            raise ValueError("Camber can only be optimised with trim: give a static margin.")
        self._drag: tuple[SectionDrag, ...] = ()
        self._reynolds: float | None = None
        if profile_drag:
            air = isa_atmosphere(altitude)
            chord = self._wing.span / self._wing.aspect_ratio
            velocity = mach * air.speed_of_sound
            if velocity <= 0.0:
                raise ValueError("Profile drag needs a Mach number above 0.")
            self._reynolds = float(air.density * velocity * chord / air.dynamic_viscosity)
            self._drag = fit_section_drag(
                self._wing.airfoil_root,
                self._mean_line.x,
                self._mean_line.z,
                self._camber,
                self._reynolds,
                mach,
                tuple(cl_points),
            )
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
        """Write one deck per (geometry, targets) case and return (alpha, CL, CDi, Cm, CDp per point) rows.

        A geometry is the twist at :data:`STATIONS` followed by the camber [%].
        """
        runs = []
        for number, (geometry, targets) in enumerate(cases):
            model = wing_model(
                self._wing,
                geometry[:-1],
                geometry[-1],
                self._mean_line,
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
                TwistJob(
                    tuple(runs),
                    trim_to_cl,
                    tuple(float(g[-1]) - self._camber for g, _ in cases),
                    self._drag,
                    len(self._cl),
                ),
                error=AvlError,
                tool="AVL",
                cwd=folder,
                cancel_token=self.cancel_token,
                timeout=self.TIMEOUT_S,
            )
        except subprocess.TimeoutExpired as exc:
            raise AvlError(f"AVL did not finish within {self.TIMEOUT_S:g} s") from exc
        # AVL reports a section file it cannot read only on the console, and uses a flat plate.
        if "not found" in outcome.log.lower() or "error" in outcome.log.lower():
            raise AvlError(f"AVL could not read the model:\n{outcome.log.strip()[-2000:]}")
        return [np.array(rows) for rows in outcome.value]

    def _compute(self) -> TwistResults:
        with tempfile.TemporaryDirectory(prefix="yaado_twist_") as folder:
            return self._optimise(Path(folder))

    def _optimise(self, folder: Path) -> TwistResults:
        n = len(STATIONS)
        unit = np.eye(n + 1) * SAMPLE_DEG
        offsets = [np.zeros(n + 1), *unit, *-unit, *(a + b for a, b in combinations(unit, 2))]
        base = np.zeros(n + 1)
        base[-1] = self._camber
        geometries = [base + offset for offset in offsets]
        alphas = (-SAMPLE_DEG, 0.0, SAMPLE_DEG, 2.0 * SAMPLE_DEG)
        sampled = self._run(folder / "samples", [(tuple(g), alphas) for g in geometries])

        # Variables: alpha [deg], twist at the stations [deg], camber off the input [%].
        x = np.array([(alpha, *offset) for offset in offsets for alpha in alphas])
        rows = np.concatenate(sampled)
        design = np.column_stack([np.ones(len(x)), x])
        linear = np.linalg.lstsq(design, rows[:, 1], rcond=None)[0]
        fitted = [fit_quadratic(x, rows[:, 2] + rows[:, 4 + i]) for i in range(len(self._cl))]
        gradients = np.stack([f[1] for f in fitted])
        hessians = np.stack([f[2] for f in fitted])

        area = self._wing.span**2 / self._wing.aspect_ratio
        chord = area / self._wing.span
        x_ref = wing_model(
            self._wing, (0.0,) * n, 0.0, self._mean_line, mach=self._mach, n_chord=1, n_span=4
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
            index: list[int],
            cl: np.ndarray,
            weights: np.ndarray,
            with_trim: tuple[int, float, np.ndarray] | None,
        ) -> np.ndarray:
            """Optimum geometry: twist at the stations and camber."""
            # Without trim, camber loads the span like the angle of attack: it is held.
            size = 1 + n + int(self._optimize_camber and with_trim is not None)
            held = np.zeros(n + 2)  # in the variables of the fit
            held[-1] = camber_held - self._camber
            slopes = with_trim
            if with_trim is not None:
                slopes = (
                    with_trim[0],
                    with_trim[1] + float(with_trim[2] @ held),
                    with_trim[2][:size],
                )
            offset = optimum_twist(
                (gradients[index] + hessians[index] @ held)[:, :size],
                hessians[index, :size, :size],
                linear[0] + float(linear[1:] @ held),
                linear[1 : 1 + size],
                cl,
                weights,
                slopes,
            )[0]
            geometry = base + held[1:]
            geometry[: size - 1] += offset
            return geometry

        every = list(range(len(self._cl)))
        camber_held = self._camber
        geometry = solve(every, self._cl, self._weights, trim)
        # The untwisted and untrimmed references use the camber of the design.
        camber_held = float(geometry[n])
        reference = base.copy()
        reference[n] = camber_held
        free = solve(every, self._cl, self._weights, None)
        targets = tuple(float(cl) for cl in self._cl)
        cases = [
            (tuple(geometry), targets),
            (tuple(reference), targets),
            (tuple(free), targets),
            *(
                (tuple(solve([i], np.array([cl]), np.ones(1), None)), (float(cl),))
                for i, cl in enumerate(self._cl)
            ),
        ]
        checked = self._run(folder / "optimum", cases, trim_to_cl=True)
        if trim is not None and x_cg is not None:
            # The moment fit is slightly off at large angles: correct it once with AVL's value.
            point, moment_zero, slopes = trim
            residual = checked[0][point, 3] + checked[0][point, 1] * (x_cg - x_ref) / chord
            camber_held = self._camber
            geometry = solve(every, self._cl, self._weights, (point, moment_zero + residual, slopes))
            checked[0] = self._run(
                folder / "trimmed", [(tuple(geometry), targets)], trim_to_cl=True
            )[0]
        twist, camber = geometry[:n], float(geometry[n])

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
                cdp=float(checked[0][i, 4 + i]) if self._drag else None,
                cm=None
                if x_cg is None
                else float(checked[0][i, 3] + checked[0][i, 1] * (x_cg - x_ref) / chord),
            )
            for i, (cl, weight) in enumerate(zip(self._cl, self._weights, strict=True))
        )

        def weighted(field: str) -> float:
            return sum(p.weight * getattr(p, field) for p in points)

        if trim is not None:
            elliptic = self._cl**2 / (math.pi * aspect_ratio)
            efficiency = float(self._weights @ elliptic / (self._weights @ checked[0][:, 2]))
            if efficiency < MIN_TRIM_EFFICIENCY:
                raise ValueError(
                    f"Twist alone cannot trim this wing (span efficiency {efficiency:.2f} with "
                    f"{twist[-1]:+.0f} deg at the tip): add sweep, use a reflexed section, or "
                    "leave the static margin blank and trim with a tail."
                )

        def total(rows: np.ndarray) -> float:
            # Row i is design point i, read with its own section fit.
            return float(np.dot(self._weights, rows[:, 2] + rows[:, 4:].diagonal()))

        shared, flat = total(checked[0]), total(checked[1])
        saving = 100.0 * (1.0 - shared / flat)
        untrimmed = total(checked[2])
        own = float(
            sum(
                w * (checked[3 + i][0, 2] + checked[3 + i][0, 4 + i])
                for i, w in enumerate(self._weights)
            )
        )
        drag = "induced and profile drag" if self._drag else "induced drag"
        trim_cl = None if self._trim_point is None else float(self._cl[self._trim_point])
        cost = None if x_cg is None else 100.0 * (shared / untrimmed - 1.0)
        if x_cg is not None:
            verdict = (
                f"Trimmed at CL {trim_cl:g} with tip twist {twist[-1]:+.1f} deg; "
                f"trim adds {cost:.1f} % {drag}"
            )
        elif saving >= MIN_SAVING_PERCENT:
            verdict = (
                f"Twist saves {saving:.1f} % of the weighted {drag} "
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
            camber=camber,
            span_efficiency=weighted("cdi_elliptic") / weighted("cdi"),
            span_efficiency_untwisted=weighted("cdi_elliptic") / weighted("cdi_untwisted"),
            drag_saving=saving,
            compromise_cost=100.0 * (untrimmed / own - 1.0),
            static_margin=self._static_margin,
            cg_from_apex=x_cg,
            trim_cl=trim_cl,
            trim_cost=cost,
            profile_cd=weighted("cdp") if self._drag else None,
            reynolds=self._reynolds,
            points=points,
            assumptions=_notes(
                self._static_margin, trim_cl, twist, camber, self._drag, self._cl
            ),
        )


def _notes(
    static_margin: float | None,
    trim_cl: float | None,
    twist: np.ndarray,
    camber: float,
    drag: tuple[SectionDrag, ...],
    cl: np.ndarray,
) -> tuple[str, ...]:
    """What the run leaves out, and whether the trim is a sensible one."""
    notes = ["Wing alone, thin sections with one camber along the span, no stall."]
    if not drag:
        notes.append("Induced drag only: tick profile drag to add the section polar.")
    else:
        rms = max(fit.rms for fit in drag)
        notes.append(
            f"Profile drag: NeuralFoil polar of the root airfoil at Re {drag[0].reynolds:.2g} "
            f"(mean chord), fitted in cl and camber around each lift point to {rms:.5f} RMS "
            "or better; strips are read unswept."
        )
        near = [f"{v:g}" for v in cl if v > NEAR_STALL_FRACTION * drag[0].cl_max]
        if near:
            notes.append(
                f"CL {', '.join(near)} is near the section's stall (largest cl "
                f"{drag[0].cl_max:.2f}): profile drag there is only a trend."
            )
        elif rms > POOR_FIT_RMS:
            notes.append("The quadratic fits this polar poorly: read profile drag as a trend.")
        if min(fit.min_confidence for fit in drag) < LOW_CONFIDENCE:
            notes.append("NeuralFoil has low confidence in part of this polar.")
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
    if abs(camber) > LARGE_CAMBER_PERCENT:
        notes.append(f"Camber of {camber:.1f} % is large; check it against section polars.")
    elif camber < 0.0:
        notes.append("Negative camber stands for a reflexed section, which will have less lift.")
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
        "cdi_elliptic", "cm", "cdp",
    )  # fmt: skip
    rows = [
        ",".join("" if (v := getattr(p, name)) is None else f"{v:.6g}" for name in names)
        for p in results.points
    ]
    return "\n".join([",".join(names), *rows]) + "\n"
