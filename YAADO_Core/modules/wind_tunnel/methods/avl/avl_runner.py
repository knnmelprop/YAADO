"""AVL vortex-lattice aerodynamics of a vehicle, run through OptVL.

OptVL is a Python module built from AVL (Drela and Youngren). It runs in a child process
inside the run folder: AVL opens the airfoil and body files the deck names from there,
its console output stays off the cockpit, and a cancelled run kills it.

Applicability: inviscid, linear potential flow with a Prandtl-Glauert correction, so
Mach below about 0.6 and angles of attack below about 15 deg.
"""

from __future__ import annotations

import csv
import functools
import io
import itertools
import math
import subprocess
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.docs import readme_url
from YAADO_Core.Foundation.processes import run_in_child
from YAADO_Core.Foundation.solver_registry import DEFAULT_REGISTRY, SolverInfo
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.outer_shape import outer_shape_from_vehicle
from YAADO_Core.modules.wind_tunnel.containers import (
    AvlControlDerivatives,
    AvlLatticeSurface,
    AvlResults,
    AvlSweepPoint,
    AvlTrim,
)
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_model import (
    MIN_SPANWISE,
    AvlModel,
    avl_model_from_shape,
    write_avl_files,
)
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_config_template import (
    resolve_references,
)

#: Installation notes on GitHub, given in every message about a missing OptVL.
INSTALL_URL = readme_url(Path(__file__).parent, "Installing AVL")

DEFAULT_REGISTRY.register(
    SolverInfo(name="avl", description="AVL vortex lattice through the OptVL Python package")
)

_PER_DEGREE = 180.0 / math.pi
#: AVL console text that means it could not read part of the model.
_PROBLEM_WORDS = ("error", "not defined", "not found")
_LOG_LINES = 8
#: Smallest pitching moment per radian that counts as pitch control.
_MIN_PITCH_AUTHORITY = 1e-6
#: Largest error of CL and Cm of an accepted trim.
_TRIM_TOLERANCE = 1e-4
CONSOLE_LOG = "avl_console.log"
#: Colors of the components in this order: a categorical palette checked for color vision
#: deficiencies.
COMPONENT_COLORS = (
    "#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948",
)
_BODY_COLOR = "#8a8a85"


class AvlError(RuntimeError):
    """AVL could not read the model or failed to solve it."""


@functools.lru_cache(maxsize=1)
def avl_problem() -> str | None:
    """Why AVL cannot be used here, or None if it works."""
    try:
        import optvl  # noqa: F401
    except ImportError:
        return f"The optvl Python package is not installed: run 'uv sync'. Installing AVL: {INSTALL_URL}"
    except OSError as exc:
        return f"OptVL does not load: {exc}. Installing AVL: {INSTALL_URL}"
    return None


@dataclass(frozen=True)
class AvlJob:
    """What the child process runs.

    Attributes:
        deck_file: Geometry deck in the working folder.
        mach: Mach number.
        alphas: Angles of attack of the sweep [deg].
        alpha_design: Angle of attack of the derivatives and the loading [deg].
        surface_names: Surfaces AVL must read, mirrored halves included.
        components: Component of each surface.
        body_names: Bodies AVL must read.
        trim_cl: Lift coefficient to trim at, or None for no trim.
    """

    deck_file: str
    mach: float
    alphas: tuple[float, ...]
    alpha_design: float
    surface_names: tuple[str, ...]
    components: tuple[str, ...]
    body_names: tuple[str, ...]
    trim_cl: float | None = None


@dataclass(frozen=True)
class AvlStability:
    """Stability derivatives at the design angle; see :class:`AvlResults`."""

    cl_alpha: float
    cm_alpha: float
    neutral_point: float
    cy_beta: float
    roll_beta: float
    yaw_beta: float
    pitch_damping: float
    roll_damping: float
    yaw_damping: float


@dataclass(frozen=True)
class AvlSolution:
    """What the child process returns.

    Attributes:
        sweep: Coefficients at every angle of attack.
        design: Coefficients at the design angle.
        stability: Stability derivatives at the design angle.
        controls: Control derivatives at the design angle.
        lattice: Lattice of every surface, loaded at the design angle.
        n_vortices: Horseshoe vortices AVL built.
        trim: Level trim at the asked lift coefficient, or None if not asked for.
    """

    sweep: tuple[AvlSweepPoint, ...]
    design: AvlSweepPoint
    stability: AvlStability
    controls: tuple[AvlControlDerivatives, ...]
    lattice: tuple[AvlLatticeSurface, ...]
    n_vortices: int
    trim: AvlTrim | None = None


def _run_point(solver: Any, alpha: float) -> AvlSweepPoint:
    """Solve at one angle of attack."""
    solver.set_variable("alpha", alpha)
    solver.execute_run()
    totals = solver.get_total_forces()
    return AvlSweepPoint(
        alpha=alpha,
        cl=float(totals["CL"]),
        cd_induced=float(totals["CDff"]),
        cm=float(totals["Cm"]),
    )


def _solve_trim(solver: Any, target_cl: float, per_degree: Any) -> AvlTrim:
    """Angle of attack and deflection that give ``target_cl`` with no pitching moment.

    AVL deflects the control with the most pitch authority and solves both at once.
    """
    controls = solver.get_control_names()
    control = max(controls, key=lambda name: abs(float(per_degree[f"dCm/d{name}"])))
    if abs(float(per_degree[f"dCm/d{control}"])) * _PER_DEGREE < _MIN_PITCH_AUTHORITY:
        raise AvlError(f"No control surface pitches the vehicle, so it cannot trim: {controls}")
    solver.set_constraint("alpha", "CL", target_cl)
    solver.set_constraint(control, "Cm", 0.0)
    solver.execute_run()
    totals = solver.get_total_forces()
    lift, moment = float(totals["CL"]), float(totals["Cm"])
    if not (abs(lift - target_cl) < _TRIM_TOLERANCE and abs(moment) < _TRIM_TOLERANCE):
        raise AvlError(f"AVL did not trim at CL {target_cl:g}: CL {lift:.4g}, Cm {moment:.4g}")
    return AvlTrim(
        control=control,
        cl=lift,
        alpha=float(solver.get_variable("alpha")),
        deflection=float(solver.get_control_deflections()[control]),
        cd_induced=float(totals["CDff"]),
    )


def _distance(point: np.ndarray, others: list[np.ndarray]) -> float:
    """Distance from a point to the nearest of others; infinite without any."""
    return min((float(np.linalg.norm(point - other)) for other in others), default=math.inf)


def _lattice(solver: Any, job: AvlJob) -> tuple[AvlLatticeSurface, ...]:
    """Panel corners and loading of every surface, read from AVL's arrays."""
    read = solver.get_avl_fort_arr
    n_vortices, n_strips = solver.get_mesh_size(), solver.get_num_strips()
    n_surfaces = solver.get_num_surfaces()
    panel_chord = np.asarray(read("VRTX_R", "DXV"))[:n_vortices]
    delta_cp = np.asarray(read("VRTX_R", "DCP"))[:n_vortices]
    le_left = np.asarray(read("STRP_R", "RLE1"))[:n_strips]
    le_right = np.asarray(read("STRP_R", "RLE2"))[:n_strips]
    chord_left = np.asarray(read("STRP_R", "CHORD1"))[:n_strips]
    chord_right = np.asarray(read("STRP_R", "CHORD2"))[:n_strips]
    first_strip = np.asarray(read("SURF_I", "JFRST"))[:n_surfaces] - 1
    strip_count = np.asarray(read("SURF_I", "NJ"))[:n_surfaces]
    first_vortex = np.asarray(read("STRP_I", "IJFRST"))[:n_strips] - 1
    vortex_count = np.asarray(read("STRP_I", "NVSTRP"))[:n_strips]
    strip_forces = solver.get_strip_forces()

    surfaces: list[AvlLatticeSurface] = []
    for index, (name, component) in enumerate(zip(job.surface_names, job.components, strict=True)):
        rows: list[np.ndarray] = []
        loads: list[tuple[float, ...]] = []
        start = int(first_strip[index])
        strips = range(start, start + int(strip_count[index]))
        for strip in strips:
            vortices = slice(int(first_vortex[strip]), int(first_vortex[strip] + vortex_count[strip]))
            lengths = panel_chord[vortices]
            edges = np.concatenate(([0.0], np.cumsum(lengths) / lengths.sum()))
            left = le_left[strip] + np.outer(edges * chord_left[strip], (1.0, 0.0, 0.0))
            right = le_right[strip] + np.outer(edges * chord_right[strip], (1.0, 0.0, 0.0))
            # AVL lists the strips from root to tip, but a mirrored half has each strip's
            # edges in the other order: start with the edge the next strip does not share.
            if strip == start:
                following = [le_left[strip + 1], le_right[strip + 1]] if strip + 1 in strips else []
                left_is_shared = _distance(le_left[strip], following) < _distance(
                    le_right[strip], following
                )
                rows += [right, left] if left_is_shared else [left, right]
            else:
                rows.append(right if np.allclose(left[0], rows[-1][0]) else left)
            # AVL's dCp is along x cross (right edge - left edge); flip it to push up, or
            # toward starboard on a vertical panel.
            _, dy, dz = le_right[strip] - le_left[strip]
            sign = math.copysign(1.0, dy) if abs(dy) > 1e-9 else math.copysign(1.0, -dz)
            loads.append(tuple(sign * float(value) for value in delta_cp[vortices]))
        corners = np.array(rows)
        forces = strip_forces[name]
        surfaces.append(
            AvlLatticeSurface(
                name=name,
                component=component,
                x=tuple(tuple(float(v) for v in row) for row in corners[:, :, 0]),
                y=tuple(tuple(float(v) for v in row) for row in corners[:, :, 1]),
                z=tuple(tuple(float(v) for v in row) for row in corners[:, :, 2]),
                delta_cp=tuple(loads),
                strip_offset=tuple(float(v) for v in np.hypot(forces["Y LE"], forces["Z LE"])),
                strip_chord=tuple(float(v) for v in forces["chord"]),
                strip_cl=tuple(float(v) for v in forces["CL"]),
            )
        )
    return tuple(surfaces)


def solve_avl(job: AvlJob) -> AvlSolution:
    """Load the deck from the working folder, sweep the angle of attack and read the lattice.

    Runs in the child process started by :class:`AVLAnalysis`.

    Args:
        job: Deck and flight condition.

    Returns:
        Coefficients, derivatives and lattice.

    Raises:
        AvlError: If AVL read other surfaces or bodies than the deck has.
    """
    from optvl import OVLSolver

    solver = OVLSolver(geo_file=job.deck_file)
    surfaces = tuple(solver.get_surface_names())
    bodies = tuple(solver.get_body_names())
    if surfaces != job.surface_names or bodies != job.body_names:
        raise AvlError(
            f"AVL read surfaces {list(surfaces)} and bodies {list(bodies)} from "
            f"{job.deck_file}; the deck has {list(job.surface_names)} and {list(job.body_names)}."
        )
    solver.set_parameter("Mach", job.mach)
    sweep = tuple(_run_point(solver, alpha) for alpha in job.alphas)
    design = _run_point(solver, job.alpha_design)
    for name, body in solver.get_body_forces().items():
        if not body["length"] > 0.0:
            raise AvlError(f"AVL read no profile for body '{name}': check its BFILE.")

    derivatives = solver.get_stab_derivs()
    stability = AvlStability(
        cl_alpha=float(derivatives["dCL/dalpha"]),
        cm_alpha=float(derivatives["dCm/dalpha"]),
        neutral_point=float(derivatives["neutral point"]),
        cy_beta=float(derivatives["dCY/dbeta"]),
        roll_beta=float(derivatives["dCl'/dbeta"]),
        yaw_beta=float(derivatives["dCn'/dbeta"]),
        pitch_damping=float(derivatives["dCm/dq'"]),
        roll_damping=float(derivatives["dCl'/dp'"]),
        yaw_damping=float(derivatives["dCn'/dr'"]),
    )
    per_degree = solver.get_control_stab_derivs()
    controls = tuple(
        AvlControlDerivatives(
            name=name,
            lift=float(per_degree[f"dCL/d{name}"]) * _PER_DEGREE,
            side_force=float(per_degree[f"dCY/d{name}"]) * _PER_DEGREE,
            roll_moment=float(per_degree[f"dCl'/d{name}"]) * _PER_DEGREE,
            pitch_moment=float(per_degree[f"dCm/d{name}"]) * _PER_DEGREE,
            yaw_moment=float(per_degree[f"dCn'/d{name}"]) * _PER_DEGREE,
        )
        for name in solver.get_control_names()
    )
    # Last: the constraints change what every later run of this solver solves.
    trim = None if job.trim_cl is None else _solve_trim(solver, job.trim_cl, per_degree)
    return AvlSolution(
        trim=trim,
        sweep=sweep,
        design=design,
        stability=stability,
        controls=controls,
        lattice=_lattice(solver, job),
        n_vortices=int(solver.get_mesh_size()),
    )


def trim_angle(sweep: tuple[AvlSweepPoint, ...]) -> float | None:
    """Angle of attack where the pitching moment changes sign, or None if it does not.

    A moment within rounding of zero counts as zero, so a symmetric vehicle trims at 0 deg.
    """
    tolerance = 1e-9 * max((abs(point.cm) for point in sweep), default=0.0)
    moments = [0.0 if abs(point.cm) <= tolerance else point.cm for point in sweep]
    for (before, after), (cm_before, cm_after) in zip(
        itertools.pairwise(sweep), itertools.pairwise(moments), strict=True
    ):
        if cm_before == 0.0:
            return before.alpha
        if cm_before * cm_after < 0.0:
            return before.alpha + (after.alpha - before.alpha) * cm_before / (cm_before - cm_after)
    if sweep and moments[-1] == 0.0:
        return sweep[-1].alpha
    return None


class AVLAnalysis(BaseAnalysis[AvlResults]):
    """AVL vortex-lattice aerodynamics of a vehicle's body and lifting surfaces.

    Example:
        analysis = AVLAnalysis()
        analysis.setup(vehicle, mach=0.3, alpha_list_deg=(0.0, 4.0))
        results = analysis.execute()
        margin = results.static_margin
    """

    fidelity = FidelityLevel.LEVEL_1

    DEFAULT_MACH: ClassVar[float] = 0.3
    #: The Prandtl-Glauert correction stays credible below about this Mach number.
    MAX_MACH: ClassVar[float] = 0.6
    DEFAULT_ALPHA_LIST_DEG: ClassVar[tuple[float, ...]] = (-4.0, -2.0, 0.0, 2.0, 4.0, 6.0, 8.0, 10.0)
    DEFAULT_ALPHA_DESIGN_DEG: ClassVar[float] = 4.0
    #: Attached, linear flow stays credible below about this angle of attack.
    MAX_ALPHA_DEG: ClassVar[float] = 15.0
    MAX_ALPHA_POINTS: ClassVar[int] = 61
    DEFAULT_CHORDWISE_VORTICES: ClassVar[int] = 8
    DEFAULT_SPANWISE_VORTICES: ClassVar[int] = 12
    MAX_CHORDWISE_VORTICES: ClassVar[int] = 30
    MAX_SPANWISE_VORTICES: ClassVar[int] = 60
    #: Thickness the outer shape gives fins without a section; AVL sees a flat plate anyway.
    FIN_THICKNESS_RATIO: ClassVar[float] = 0.04
    TIMEOUT_S: ClassVar[float] = 120.0

    def __init__(self, name: str = "avl_vortex_lattice") -> None:
        super().__init__(name)
        self._model: AvlModel | None = None
        self._alphas: tuple[float, ...] = ()
        self._alpha_design = self.DEFAULT_ALPHA_DESIGN_DEG
        self._assumptions: tuple[str, ...] = ()
        self._trim_cl: float | None = None
        self._deflection_limits: dict[str, float] = {}

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        mach: float = DEFAULT_MACH,
        alpha_list_deg: tuple[float, ...] = DEFAULT_ALPHA_LIST_DEG,
        alpha_design_deg: float = DEFAULT_ALPHA_DESIGN_DEG,
        include_body: bool = True,
        carry_through: bool = True,
        body_name: str | None = None,
        fin_roll_deg: float | None = None,
        ref_area: float | None = None,
        ref_length: float | None = None,
        cg_from_nose: float | None = None,
        chordwise_vortices: int = DEFAULT_CHORDWISE_VORTICES,
        spanwise_vortices: int = DEFAULT_SPANWISE_VORTICES,
        trim_cl: float | None = None,
        **kwargs: Any,
    ) -> None:
        """Build the AVL model of the vehicle and check the flight condition.

        Args:
            vehicle: Vehicle with one axisymmetric body; fins and placed wings join it.
            mach: Freestream Mach number, below :attr:`MAX_MACH`.
            alpha_list_deg: Angles of attack of the sweep [deg].
            alpha_design_deg: Angle of attack of the derivatives and the loading [deg].
            include_body: Whether AVL models the body as a slender source line.
            carry_through: Whether fins continue inside the body to the axis.
            body_name: Body to use if the vehicle has more than one.
            fin_roll_deg: Angle of the first fin of every set from up [deg]. Defaults to a
                cross for an even set, as in the Gmsh mesher.
            ref_area: Force reference area [m^2]. Defaults to the body's frontal area.
            ref_length: Reference chord and span [m]. Defaults to the body diameter.
            cg_from_nose: Moment reference point [m]. Defaults to the vehicle CG.
            chordwise_vortices: Chordwise vortices of every surface.
            spanwise_vortices: Spanwise vortices of the longest panel.
            trim_cl: Lift coefficient to trim at with a control surface. None skips it.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            RuntimeError: If OptVL cannot be loaded.
            ValueError: If the vehicle cannot be modeled or a setting is out of range.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        problem = avl_problem()
        if problem is not None:
            raise RuntimeError(problem)
        if not 0.0 <= mach < self.MAX_MACH:
            raise ValueError(
                f"AVL needs a Mach number in [0, {self.MAX_MACH}), got {mach}: use SU2 or the "
                "supersonic methods above it"
            )
        if not alpha_list_deg:
            raise ValueError("Give at least one angle of attack")
        if len(alpha_list_deg) > self.MAX_ALPHA_POINTS:
            raise ValueError(f"Give at most {self.MAX_ALPHA_POINTS} angles of attack")
        if any(abs(alpha) > self.MAX_ALPHA_DEG for alpha in (*alpha_list_deg, alpha_design_deg)):
            raise ValueError(f"Angles of attack must lie within +-{self.MAX_ALPHA_DEG:g} deg")
        if not 1 <= chordwise_vortices <= self.MAX_CHORDWISE_VORTICES:
            raise ValueError(f"chordwise_vortices must be 1 to {self.MAX_CHORDWISE_VORTICES}")
        if not MIN_SPANWISE <= spanwise_vortices <= self.MAX_SPANWISE_VORTICES:
            raise ValueError(
                f"spanwise_vortices must be {MIN_SPANWISE} to {self.MAX_SPANWISE_VORTICES}"
            )

        shape = outer_shape_from_vehicle(
            vehicle,
            body_name=body_name,
            fin_roll=fin_roll_deg,
            fin_thickness_ratio=self.FIN_THICKNESS_RATIO,
        )
        references = resolve_references(
            vehicle,
            ref_area=ref_area,
            ref_length=ref_length,
            cg_from_nose=cg_from_nose,
            body_name=shape.body.name,
        )
        self._model = avl_model_from_shape(
            shape,
            vehicle,
            references,
            mach=mach,
            include_body=include_body,
            carry_through=carry_through,
            chordwise_vortices=chordwise_vortices,
            spanwise_vortices=spanwise_vortices,
        )
        if trim_cl is not None and not self._model.control_names:
            raise ValueError("Trim needs a control surface: add an elevator to a wing or fin set")
        self._trim_cl = trim_cl
        self._deflection_limits = {
            control.name: control.max_deflection
            for surface in vehicle.aero_surfaces.values()
            for control in getattr(surface, "control_surfaces", None) or ()
        }
        self._alphas = tuple(sorted(set(alpha_list_deg)))
        self._alpha_design = alpha_design_deg
        # The double wedge only gives the mesher a thickness; AVL takes fins as flat plates.
        shape_notes = tuple(note for note in shape.assumptions if "double wedge" not in note)
        self._assumptions = (*shape_notes, *references.assumptions, *self._model.assumptions)
        self.logger.info(
            "AVL model of %s: %d surfaces, %d vortices, Mach %g",
            vehicle.name,
            len(self._model.surface_names),
            self._model.n_vortices,
            mach,
        )

    def _compute(self) -> AvlResults:
        """Write the deck and run AVL on it in the run folder, or a temporary one."""
        if self.logger.enabled:
            return self._run_in(self.logger.artifacts_dir)
        with tempfile.TemporaryDirectory(prefix="yaado_avl_") as folder:
            return self._run_in(Path(folder))

    def _run_in(self, folder: Path) -> AvlResults:
        """Write the deck into a folder, solve it there and collect the results."""
        assert self._model is not None
        model = self._model
        write_avl_files(model, folder)
        job = AvlJob(
            deck_file=model.deck_file,
            mach=model.mach,
            alphas=self._alphas,
            alpha_design=self._alpha_design,
            surface_names=model.surface_names,
            components=tuple(
                surface.component
                for surface in model.surfaces
                for _ in range(2 if surface.mirrored else 1)
            ),
            body_names=() if model.body is None else (model.body.name,),
            trim_cl=self._trim_cl,
        )
        try:
            outcome = run_in_child(
                solve_avl,
                job,
                error=AvlError,
                tool="AVL",
                cwd=folder,
                cancel_token=self.cancel_token,
                timeout=self.TIMEOUT_S,
            )
        except subprocess.TimeoutExpired as exc:
            raise AvlError(f"AVL did not finish within {self.TIMEOUT_S:g} s") from exc
        if outcome.log.strip():
            (folder / CONSOLE_LOG).write_text(outcome.log, encoding="utf-8")
        problems = [
            line.strip()
            for line in outcome.log.splitlines()
            if any(word in line.lower() for word in _PROBLEM_WORDS)
        ]
        if problems:
            raise AvlError("AVL could not read the model:\n" + "\n".join(problems[:_LOG_LINES]))

        solution = outcome.value
        stability = solution.stability
        names = dict(model.control_names)
        controls = tuple(
            replace(control, name=names.get(control.name, control.name))
            for control in solution.controls
        )
        trim = solution.trim
        assumptions = self._assumptions
        if trim is not None:
            trim = replace(trim, control=names.get(trim.control, trim.control))
            limit = self._deflection_limits.get(trim.control)
            if limit is not None and abs(trim.deflection) > limit:
                assumptions += (
                    (f"Trim at CL {trim.cl:g} needs {trim.deflection:.1f} deg of {trim.control}, "
                    f"past its limit of {limit:g} deg."),
                )
            if abs(trim.alpha) > self.MAX_ALPHA_DEG:
                assumptions += (
                    (f"Trim at CL {trim.cl:g} needs {trim.alpha:.1f} deg of angle of attack, "
                    f"past the {self.MAX_ALPHA_DEG:g} deg where the linear method holds."),
                )
        self.logger.info(
            "AVL solved %d angles: neutral point %.3f m", len(solution.sweep), stability.neutral_point
        )
        return AvlResults(
            name=self.name,
            fidelity=self.fidelity,
            mach=model.mach,
            alpha_design=self._alpha_design,
            ref_area=model.ref_area,
            ref_length=model.ref_length,
            moment_origin_x=model.moment_origin_x,
            cl_alpha=stability.cl_alpha,
            cm_alpha=stability.cm_alpha,
            neutral_point=stability.neutral_point,
            static_margin=(stability.neutral_point - model.moment_origin_x) / model.ref_length,
            cy_beta=stability.cy_beta,
            roll_beta=stability.roll_beta,
            yaw_beta=stability.yaw_beta,
            pitch_damping=stability.pitch_damping,
            roll_damping=stability.roll_damping,
            yaw_damping=stability.yaw_damping,
            cl_design=solution.design.cl,
            cd_induced_design=solution.design.cd_induced,
            cm_design=solution.design.cm,
            alpha_trim=trim_angle(solution.sweep),
            trim_control=None if trim is None else trim.control,
            trim_cl=None if trim is None else trim.cl,
            trim_alpha=None if trim is None else trim.alpha,
            trim_deflection=None if trim is None else trim.deflection,
            trim_cd_induced=None if trim is None else trim.cd_induced,
            n_vortices=solution.n_vortices,
            n_surfaces=len(model.surface_names),
            body=None if model.body is None else model.body.name,
            sweep=solution.sweep,
            controls=controls,
            lattice=solution.lattice,
            body_profile=() if model.body is None else model.body.profile,
            deck_file=model.deck_file,
            assumptions=assumptions,
        )

    def validate_results(self, results: AvlResults) -> bool:
        """Check that every number is finite and that lift grows with the angle of attack."""
        return all(math.isfinite(value) for value in results.scalars().values()) and (
            results.cl_alpha > 0.0
        )


def format_sweep_csv(results: AvlResults) -> str:
    """CSV of the coefficients at every angle of attack."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["alpha_deg", "cl", "cd_induced", "cm"])
    for point in results.sweep:
        writer.writerow([f"{point.alpha:g}", f"{point.cl:.6f}", f"{point.cd_induced:.6f}", f"{point.cm:.6f}"])
    return out.getvalue()


def format_controls_csv(results: AvlResults) -> str:
    """CSV of the control derivatives per radian, in stability axes."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["control", "cl_per_rad", "cy_per_rad", "roll_per_rad", "cm_per_rad", "yaw_per_rad"])
    for control in results.controls:
        values = (control.lift, control.side_force, control.roll_moment, control.pitch_moment, control.yaw_moment)
        writer.writerow([control.name, *(f"{value:.6f}" for value in values)])
    return out.getvalue()


def _component_colors(results: AvlResults) -> dict[str, str]:
    """One color per component, in the order the lattice lists them."""
    components = list(dict.fromkeys(surface.component for surface in results.lattice))
    return {
        name: COMPONENT_COLORS[index % len(COMPONENT_COLORS)] for index, name in enumerate(components)
    }


def _corners(surface: AvlLatticeSurface) -> np.ndarray:
    """Panel corners as an array of shape (strip edges, chordwise edges, 3)."""
    return np.stack([np.array(surface.x), np.array(surface.y), np.array(surface.z)], axis=-1)


def _body_rings(results: AvlResults, n_rings: int = 9, n_points: int = 48) -> list[np.ndarray]:
    """Circles of the body at stations along it, and four lines along it, in 3-D."""
    if not results.body_profile:
        return []
    x, radius = np.array(results.body_profile).T
    turn = np.linspace(0.0, 2.0 * np.pi, n_points)
    stations = np.linspace(0, len(x) - 1, n_rings).astype(int)
    rings = [
        np.column_stack([np.full(n_points, x[i]), radius[i] * np.sin(turn), radius[i] * np.cos(turn)])
        for i in stations
        if radius[i] > 0.0
    ]
    lines = [
        np.column_stack([x, radius * np.sin(angle), radius * np.cos(angle)])
        for angle in (0.0, 0.5 * np.pi, np.pi, 1.5 * np.pi)
    ]
    return rings + lines


def _equal_3d(ax: Any, points: np.ndarray) -> None:
    """Fit a 3-D axis to points with the same scale along x, y and z."""
    low, high = points.min(axis=0), points.max(axis=0)
    middle, half = (low + high) / 2.0, max(float((high - low).max()) / 2.0, 1e-6)
    ranges = np.maximum(high - low, 0.02 * 2.0 * half)
    for setter, centre, extent in zip(
        (ax.set_xlim, ax.set_ylim, ax.set_zlim), middle, ranges, strict=True
    ):
        setter(centre - extent / 2.0, centre + extent / 2.0)
    ax.set_box_aspect(tuple(ranges))
    ax.locator_params(axis="y", nbins=3)
    ax.locator_params(axis="z", nbins=3)
    ax.tick_params(labelsize=7)


def _all_points(results: AvlResults) -> np.ndarray:
    """Every lattice corner and body point, for axis limits."""
    parts = [_corners(surface).reshape(-1, 3) for surface in results.lattice]
    parts += _body_rings(results)
    return np.vstack(parts) if parts else np.zeros((1, 3))


def plot_model(results: AvlResults) -> Figure:
    """Draw the vortex lattice and the body as AVL built them, in three views and in 3-D.

    Args:
        results: Results of the run.

    Returns:
        The matplotlib Figure instance.
    """
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.lines import Line2D
    from mpl_toolkits.mplot3d.art3d import Line3DCollection

    colors = _component_colors(results)
    fig = plt.figure(figsize=(12.0, 10.0))
    grid = fig.add_gridspec(3, 2, height_ratios=(1.0, 1.0, 1.5))
    views: list[tuple[Axes, int, int, str, str, str]] = [
        (fig.add_subplot(grid[0, :]), 0, 1, "Top", "x [m]", "y [m]"),
        (fig.add_subplot(grid[1, :]), 0, 2, "Side", "x [m]", "z [m]"),
        (fig.add_subplot(grid[2, 0]), 1, 2, "Rear, looking forward", "y [m]", "z [m]"),
    ]
    ax_3d = fig.add_subplot(grid[2, 1], projection="3d")

    for surface in results.lattice:
        corners = _corners(surface)
        lines = [corners[i] for i in range(corners.shape[0])]
        lines += [corners[:, j] for j in range(corners.shape[1])]
        color = colors[surface.component]
        for ax, first, second, *_ in views:
            ax.add_collection(
                LineCollection([line[:, [first, second]] for line in lines], colors=color, linewidths=0.5)
            )
        ax_3d.add_collection3d(Line3DCollection(lines, colors=color, linewidths=0.5))

    if results.body_profile:
        x, radius = np.array(results.body_profile).T
        for ax, first, _second, *_ in views:
            if first == 0:
                ax.plot(x, radius, color=_BODY_COLOR, lw=1.0)
                ax.plot(x, -radius, color=_BODY_COLOR, lw=1.0)
            else:
                turn = np.linspace(0.0, 2.0 * np.pi, 97)
                ax.plot(radius.max() * np.sin(turn), radius.max() * np.cos(turn), color=_BODY_COLOR, lw=1.0)
        ax_3d.add_collection3d(Line3DCollection(_body_rings(results), colors=_BODY_COLOR, linewidths=0.6))

    for ax, first, _second, title, xlabel, ylabel in views:
        if first == 0:
            ax.plot(results.moment_origin_x, 0.0, "o", mfc="white", mec="black", ms=8, zorder=5)
            ax.plot(results.neutral_point, 0.0, "^", color="black", ms=8, zorder=5)
        ax.set_title(title)
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.autoscale_view()
        ax.set_aspect("equal", adjustable="box")
        ax.grid(True, alpha=0.3)

    points = _all_points(results)
    _equal_3d(ax_3d, points)
    ax_3d.view_init(elev=22.0, azim=-58.0)
    ax_3d.set_xlabel("x [m]")
    ax_3d.set_ylabel("y [m]")
    ax_3d.set_zlabel("z [m]")
    ax_3d.set_title("3-D")

    handles = [Line2D([], [], color=color, lw=1.5, label=name) for name, color in colors.items()]
    if results.body:
        handles.append(Line2D([], [], color=_BODY_COLOR, lw=1.5, label=f"{results.body} (body)"))
    handles += [
        Line2D([], [], ls="", marker="o", mfc="white", mec="black", ms=8,
               label=f"Moment reference {results.moment_origin_x:.3f} m"),
        Line2D([], [], ls="", marker="^", color="black", ms=8,
               label=f"Neutral point {results.neutral_point:.3f} m"),
    ]
    fig.legend(handles=handles, fontsize=8, loc="lower center", ncol=min(len(handles), 4))
    fig.suptitle(
        f"AVL model: {results.n_surfaces} surfaces, {results.n_vortices} vortices; "
        f"Sref {results.ref_area:.4g} m², Cref = Bref {results.ref_length:.4g} m"
    )
    fig.tight_layout(rect=(0.0, 0.05, 1.0, 1.0))
    return fig


def plot_loading(results: AvlResults) -> Figure:
    """Color the lattice by its loading at the design angle, and plot the spanwise loading.

    Args:
        results: Results of the run.

    Returns:
        The matplotlib Figure instance.
    """
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize
    from mpl_toolkits.mplot3d.art3d import Line3DCollection, Poly3DCollection

    colors = _component_colors(results)
    fig = plt.figure(figsize=(13.0, 5.8))
    grid = fig.add_gridspec(1, 2, width_ratios=(1.25, 1.0))
    ax_3d = fig.add_subplot(grid[0, 0], projection="3d")
    ax_span = fig.add_subplot(grid[0, 1])

    largest = max((abs(v) for s in results.lattice for row in s.delta_cp for v in row), default=1.0)
    norm = Normalize(vmin=-largest, vmax=largest)
    cmap = plt.get_cmap("RdBu_r")
    for surface in results.lattice:
        corners = _corners(surface)
        quads, loads = [], []
        for i, row in enumerate(surface.delta_cp):
            for j, value in enumerate(row):
                quads.append([corners[i, j], corners[i, j + 1], corners[i + 1, j + 1], corners[i + 1, j]])
                loads.append(value)
        ax_3d.add_collection3d(
            Poly3DCollection(quads, facecolors=cmap(norm(loads)), edgecolors="#b0b0ab", linewidths=0.2)
        )
    if results.body_profile:
        ax_3d.add_collection3d(Line3DCollection(_body_rings(results), colors=_BODY_COLOR, linewidths=0.5))
    _equal_3d(ax_3d, _all_points(results))
    ax_3d.view_init(elev=22.0, azim=-58.0)
    ax_3d.set_xlabel("x [m]")
    ax_3d.set_ylabel("y [m]")
    ax_3d.set_zlabel("z [m]")
    mappable = plt.cm.ScalarMappable(norm=norm, cmap=cmap)
    fig.colorbar(
        mappable, ax=ax_3d, shrink=0.7, pad=0.12, label="ΔCp, pushing up or to starboard [-]"
    )
    ax_3d.set_title(f"Loading at {results.alpha_design:g} deg, Mach {results.mach:g}")

    labelled: set[str] = set()
    for surface in results.lattice:
        loading = np.array(surface.strip_chord) * np.array(surface.strip_cl) / results.ref_length
        order = np.argsort(surface.strip_offset)
        label = None if surface.component in labelled else surface.component
        labelled.add(surface.component)
        ax_span.plot(
            np.array(surface.strip_offset)[order], loading[order], ".-",
            color=colors[surface.component], lw=1.2, ms=4, label=label,
        )
    ax_span.axhline(0.0, color="black", lw=0.6)
    ax_span.set_xlabel("Distance of the strip from the x axis [m]")
    ax_span.set_ylabel("c·cl / Cref [-]")
    ax_span.set_title("Spanwise loading, every surface")
    ax_span.grid(True, alpha=0.3)
    if len(labelled) > 1:
        ax_span.legend(fontsize=8)
    fig.tight_layout()
    return fig


def plot_coefficients(results: AvlResults) -> Figure:
    """Plot lift and pitching moment against the angle of attack, and the induced drag polar.

    Args:
        results: Results of the run.

    Returns:
        The matplotlib Figure instance.
    """
    import matplotlib.pyplot as plt

    alpha = [p.alpha for p in results.sweep]
    cl = [p.cl for p in results.sweep]
    cm = [p.cm for p in results.sweep]
    cdi = [p.cd_induced for p in results.sweep]
    fig, (ax_cl, ax_cm, ax_cd) = plt.subplots(1, 3, figsize=(13.0, 4.4))

    design = {"marker": "o", "mfc": "white", "mec": "black", "ms": 8, "ls": ""}
    ax_cl.plot(alpha, cl, ".-", color=COMPONENT_COLORS[0])
    ax_cl.plot(results.alpha_design, results.cl_design, **design,
               label=f"Design point, CLα {results.cl_alpha:.3f} /rad")
    ax_cl.set_xlabel("Angle of attack [deg]")
    ax_cl.set_ylabel("CL [-]")
    ax_cl.set_title("Lift")

    ax_cm.plot(alpha, cm, ".-", color=COMPONENT_COLORS[0])
    ax_cm.plot(results.alpha_design, results.cm_design, **design,
               label=f"Design point, Cmα {results.cm_alpha:.3f} /rad")
    ax_cm.axhline(0.0, color="black", lw=0.6)
    ax_cm.set_xlabel("Angle of attack [deg]")
    ax_cm.set_ylabel(f"Cm about x = {results.moment_origin_x:.3f} m [-]")
    ax_cm.set_title(f"Pitching moment: static margin {results.static_margin:.2f} cal")

    ax_cd.plot(cdi, cl, ".-", color=COMPONENT_COLORS[0])
    ax_cd.plot(results.cd_induced_design, results.cl_design, **design, label="Design point")
    ax_cd.set_xlim(left=0.0)
    ax_cd.set_xlabel("Induced drag CDi, Trefftz plane [-]")
    ax_cd.set_ylabel("CL [-]")
    ax_cd.set_title("Induced drag polar")

    for ax in (ax_cl, ax_cm, ax_cd):
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=8)
    fig.suptitle(f"AVL, Mach {results.mach:g}: Sref {results.ref_area:.4g} m², Cref {results.ref_length:.4g} m")
    fig.tight_layout()
    return fig
