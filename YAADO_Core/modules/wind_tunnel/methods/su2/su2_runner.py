"""Flow around a vehicle with SU2: mesh, run every case, and read the forces back.

Meshes the vehicle with the Gmsh mesher (or takes a mesh made before), writes one deck per
Mach number and angle of attack, runs ``SU2_CFD`` on each, and reads the last row of each
history file. The user picks the equations: Euler, laminar Navier-Stokes, or RANS. The viscous
ones need boundary-layer cells in the mesh and also give the skin friction. Normal-force and pitching-moment slopes are fitted over the angles of attack
of each Mach number; their ratio places the aerodynamic center.

Reference:
    Economon, T. D. et al., "SU2: An Open-Source Suite for Multiphysics Simulation and
    Design", AIAA Journal 54(3), 2016.
"""

from __future__ import annotations

import csv
import functools
import io
import math
import os
import re
import shutil
import signal
import subprocess
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np

if TYPE_CHECKING:
    from matplotlib.figure import Figure

from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.docs import readme_url
from YAADO_Core.Foundation.processes import run_process
from YAADO_Core.Foundation.solver_registry import DEFAULT_REGISTRY, SolverInfo
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.mesher_methods.gmsh_euler import (
    AIRFRAME,
    BASE,
    FARFIELD,
    SYMMETRY,
    GmshMeshAnalysis,
)
from YAADO_Core.modules.wind_tunnel.containers import (
    ResidualHistory,
    SU2Case,
    SU2MachSummary,
    SU2Point,
    SU2Results,
)
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_config_template import (
    DRAG_TOLERANCE,
    DRAG_WINDOW,
    RESIDUAL_ORDERS,
    FlowModel,
    References,
    build_su2_config,
    case_grid,
    forces_filename,
    resolve_flow_model,
    resolve_references,
)
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_files import (
    read_drag_parts,
    read_mesh_summary,
    read_vtu,
)

DEFAULT_REGISTRY.register(
    SolverInfo(name="su2", executable="SU2_CFD", description="SU2 compressible flow solver")
)

#: Installation instructions on GitHub, given in every message about a missing or broken SU2.
INSTALL_URL = readme_url(Path(__file__).parent, "Installing SU2")
MISSING_MESSAGE = f"SU2_CFD not found on PATH or in $SU2_RUN. Installing SU2: {INSTALL_URL}"
#: The runner keeps the surface solution only; the volume solution is large.
RUN_OUTPUT_FILES = "(SURFACE_CSV, SURFACE_PARAVIEW)"
_VERSION_PATTERN = re.compile(r"SU2 v(\d+)\.(\d+)\.(\d+)")
_MIN_MAJOR_VERSION = 8
_LOG_TAIL_LINES = 12
#: The decks give the residual target with two decimals.
_RESIDUAL_ROUNDING = 0.01
#: What each flow model leaves out.
_MODEL_LIMITS = {
    "euler": "Inviscid: no skin friction, and the base drag of an Euler solution is not reliable.",
    "navier_stokes": (
        "Laminar everywhere: real boundary layers turn turbulent at high Reynolds numbers, with "
        "several times the friction."
    ),
    "rans": (
        "Turbulent from the nose tip on: no laminar part and no transition. Steady RANS gives the "
        "base pressure only roughly."
    ),
}
#: The reported y+ leaves out the few nodes at corners, where the flow is singular.
Y_PLUS_PERCENTILE = 95.0


class SU2RunError(RuntimeError):
    """SU2_CFD stopped without a solution."""


@dataclass(frozen=True)
class HistoryEnd:
    """What a case's history file holds.

    Attributes:
        point: Coefficients of the last iteration.
        history: Density residual per iteration.
    """

    point: SU2Point
    history: ResidualHistory


def su2_executable() -> str | None:
    """Path of SU2_CFD on PATH, or in the folder named by ``$SU2_RUN``, or None."""
    name = DEFAULT_REGISTRY.get("su2").executable
    found = shutil.which(name)
    if found is None and os.environ.get("SU2_RUN"):
        found = shutil.which(name, path=os.environ["SU2_RUN"])
    return found


@functools.lru_cache(maxsize=4)
def _probe(executable: str, modified: float) -> tuple[str, str | None]:
    """Version of an SU2_CFD build, and why it cannot be used (or None)."""
    try:
        done = subprocess.run(
            [executable, "--help"], capture_output=True, text=True, timeout=30.0, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "", f"SU2_CFD at {executable} does not run: {exc}. Installing SU2: {INSTALL_URL}"
    if done.returncode == -signal.SIGILL:
        return "", (
            f"SU2_CFD at {executable} uses instructions this processor lacks: build SU2 for "
            f"this machine. Installing SU2: {INSTALL_URL}"
        )
    match = _VERSION_PATTERN.search(done.stdout + done.stderr)
    if match is None:
        return "", f"{executable} does not report an SU2 version. Installing SU2: {INSTALL_URL}"
    version = ".".join(match.groups())
    if int(match.group(1)) < _MIN_MAJOR_VERSION:
        return version, (
            f"SU2 v{version} is too old: the decks need v{_MIN_MAJOR_VERSION} or newer. "
            f"Installing SU2: {INSTALL_URL}"
        )
    return version, None


def su2_status() -> tuple[str, str | None]:
    """Version of the SU2_CFD that would run, and why it cannot (or None if it can).

    The check runs SU2_CFD once per executable and file version, then reuses the answer.
    """
    executable = su2_executable()
    if executable is None:
        return "", MISSING_MESSAGE
    try:
        modified = Path(executable).stat().st_mtime
    except OSError as exc:
        return "", f"SU2_CFD at {executable} does not run: {exc}. Installing SU2: {INSTALL_URL}"
    return _probe(executable, modified)


def su2_problem() -> str | None:
    """Why SU2_CFD cannot run here, or None if it can."""
    return su2_status()[1]


def _column(row: dict[str, str], name: str) -> float:
    """A history value; SU2 pads and quotes its column names."""
    return float(row[name])


def _drag_change(drag: list[float]) -> float | None:
    """Spread of the drag over the last ``DRAG_WINDOW`` iterations, as a fraction of its maximum.

    SU2 adds up the relative steps between the same iterations. That sum is never smaller than
    this spread, so a case that SU2 stopped for its settled drag always passes here too.
    """
    window = drag[-DRAG_WINDOW - 1 :]
    largest = max(abs(value) for value in window)
    if len(window) <= DRAG_WINDOW or largest == 0.0:
        return None
    return (max(window) - min(window)) / largest


def parse_history(text: str, case: SU2Case, freestream_density: float) -> HistoryEnd:
    """Read a case's SU2 history file.

    A case has converged when its density residual is ``RESIDUAL_ORDERS`` below the freestream
    density, or else when its drag has settled.

    Args:
        text: History CSV written by SU2 with ``AERO_COEFF`` and ``AERO_COEFF_SURF``.
        case: The case.
        freestream_density: Density that the residual is compared with [kg/m^3].

    Returns:
        The last iteration's coefficients and the residual history.

    Raises:
        SU2RunError: If the file has no iterations or lacks a column.
    """
    reader = csv.reader(io.StringIO(text))
    header = [name.strip().strip('"') for name in next(reader, [])]
    rows = [dict(zip(header, (v.strip() for v in row), strict=False)) for row in reader if row]
    if not rows:
        raise SU2RunError(f"SU2 wrote no iterations for Mach {case.mach:g}, {case.alpha:g} deg")
    last = rows[-1]
    try:
        residuals = [_column(row, "rms[Rho]") for row in rows]
        iterations = [int(float(row["Inner_Iter"])) for row in rows]
        drag_change = _drag_change([_column(row, "CD") for row in rows])
        convergence = "none"
        if residuals[-1] <= math.log10(freestream_density) - RESIDUAL_ORDERS + _RESIDUAL_ROUNDING:
            convergence = "residual"
        elif drag_change is not None and drag_change <= DRAG_TOLERANCE:
            convergence = "drag"
        point = SU2Point(
            mach=case.mach,
            alpha=case.alpha,
            cd=_column(last, "CD"),
            cl=_column(last, "CL"),
            cm=_column(last, "CMy"),
            ca=_column(last, "CFx"),
            cn=_column(last, "CFz"),
            cd_forebody=_column(last, f"CD({AIRFRAME})"),
            cd_base=_column(last, f"CD({BASE})") if f"CD({BASE})" in last else 0.0,
            iterations=iterations[-1] + 1,
            residual_drop=max(residuals) - residuals[-1],
            drag_change=drag_change,
            convergence=convergence,
        )
    except (KeyError, ValueError) as exc:
        raise SU2RunError(f"The SU2 history lacks {exc}: set HISTORY_OUTPUT as the decks do") from exc
    history = ResidualHistory(case.mach, case.alpha, tuple(iterations), tuple(residuals))
    return HistoryEnd(point, history)


def add_wall_values(point: SU2Point, folder: Path, case: SU2Case) -> SU2Point:
    """Add the pressure and friction drag and the wall distance of a viscous case.

    Args:
        point: Solution read from the history.
        folder: Folder SU2 ran in.
        case: The case.

    Returns:
        The solution with its viscous values.

    Raises:
        SU2RunError: If SU2 did not write the forces or the surface solution.
    """
    stem = case.filename.rsplit(".", 1)[0]
    try:
        drag = read_drag_parts((folder / forces_filename(case)).read_text(encoding="utf-8"))
        _, values = read_vtu(folder / f"surface_{stem}.vtu")
        # SU2 leaves Y_Plus at zero without a turbulence model.
        y_plus = float(np.percentile(values["Y_Plus"], Y_PLUS_PERCENTILE)) or None
    except (OSError, ValueError, KeyError) as exc:
        raise SU2RunError(
            f"No wall values for Mach {case.mach:g}, {case.alpha:g} deg: {exc}"
        ) from exc
    return replace(point, cd_pressure=drag.pressure, cd_friction=drag.friction, y_plus=y_plus)


def summarize(
    points: tuple[SU2Point, ...], moment_origin_x: float, ref_length: float
) -> tuple[SU2MachSummary, ...]:
    """Zero-lift drag and normal-force and moment slopes per Mach number.

    The slopes are least-squares lines through all angles of attack of a Mach number.

    Args:
        points: Solutions.
        moment_origin_x: Moment reference point from the nose tip [m].
        ref_length: Moment reference length [m].

    Returns:
        One summary per Mach number, in the order of the points.
    """
    summaries = []
    for mach in dict.fromkeys(point.mach for point in points):
        at_mach = [point for point in points if point.mach == mach]
        nearest = min(at_mach, key=lambda point: abs(point.alpha))
        cn_alpha = cm_alpha = x_ac = None
        if len({point.alpha for point in at_mach}) >= 2:
            alpha = np.radians([point.alpha for point in at_mach])
            cn_alpha = float(np.polyfit(alpha, [point.cn for point in at_mach], 1)[0])
            cm_alpha = float(np.polyfit(alpha, [point.cm for point in at_mach], 1)[0])
            if abs(cn_alpha) > 1e-9:
                x_ac = moment_origin_x - cm_alpha / cn_alpha * ref_length
        summaries.append(
            SU2MachSummary(
                mach=mach,
                cd0=nearest.cd,
                cd0_forebody=nearest.cd_forebody,
                cd0_friction=nearest.cd_friction,
                cn_alpha=cn_alpha,
                cm_alpha=cm_alpha,
                x_ac=x_ac,
            )
        )
    return tuple(summaries)


class SU2Analysis(BaseAnalysis[SU2Results]):
    """SU2 solutions of a vehicle over a grid of Mach numbers and angles of attack.

    Example:
        analysis = SU2Analysis()
        analysis.setup(vehicle, flow_model="euler", mach_list=(2.0,))
        results = analysis.execute()
        slope = results.cn_alpha
    """

    fidelity = FidelityLevel.LEVEL_2

    DEFAULT_MACH_LIST: ClassVar[tuple[float, ...]] = (2.0,)
    DEFAULT_ALPHA_LIST_DEG: ClassVar[tuple[float, ...]] = (0.0, 4.0)
    DEFAULT_ALTITUDE_M: ClassVar[float] = 0.0
    DEFAULT_ITERATIONS: ClassVar[int] = 3000
    DEFAULT_CELLS_PER_DIAMETER: ClassVar[int] = GmshMeshAnalysis.DEFAULT_CELLS_PER_DIAMETER
    #: The compressible solvers without low-speed preconditioning converge poorly below this.
    MIN_MACH: ClassVar[float] = 0.3
    MAX_MACH: ClassVar[float] = 10.0
    MAX_CASES: ClassVar[int] = 60
    MAX_ITERATIONS: ClassVar[int] = 50000
    #: A residual that falls fewer orders than this is reported.
    MIN_RESIDUAL_DROP: ClassVar[float] = 3.0
    #: The viscous sublayer: a first cell above this y+ does not resolve the friction.
    MAX_Y_PLUS: ClassVar[float] = 5.0

    def __init__(self, name: str = "su2") -> None:
        super().__init__(name)
        self._vehicle_name = ""
        self._cases: tuple[SU2Case, ...] = ()
        self._altitude = self.DEFAULT_ALTITUDE_M
        self._flow = FlowModel("euler")
        self._references = References(1.0, 1.0, 0.0, 1.0)
        self._mesher: GmshMeshAnalysis | None = None
        self._mesh_file: Path | None = None
        self._is_half = True
        self._iterations = self.DEFAULT_ITERATIONS
        self._threads = 1
        self._executable = ""
        self._version = ""

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        flow_model: str | None = None,
        turbulence_model: str | None = None,
        mach_list: tuple[float, ...] = DEFAULT_MACH_LIST,
        alpha_list_deg: tuple[float, ...] = DEFAULT_ALPHA_LIST_DEG,
        altitude_m: float = DEFAULT_ALTITUDE_M,
        mesh_file: str | None = None,
        cells_per_diameter: int = DEFAULT_CELLS_PER_DIAMETER,
        surfaces: str | None = None,
        fin_thickness_ratio: float = GmshMeshAnalysis.DEFAULT_FIN_THICKNESS_RATIO,
        y_plus: float = GmshMeshAnalysis.DEFAULT_Y_PLUS,
        layer_growth: float = GmshMeshAnalysis.DEFAULT_LAYER_GROWTH,
        n_layers: int | None = None,
        iterations: int = DEFAULT_ITERATIONS,
        threads: int | None = None,
        ref_area: float | None = None,
        ref_length: float | None = None,
        cg_from_nose: float | None = None,
        body_name: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Check SU2, resolve the references and the cases, and set up the mesh.

        Args:
            vehicle: Vehicle with one axisymmetric body, unless both references are set
                and a mesh is given.
            flow_model: ``euler``, ``navier_stokes`` (laminar) or ``rans``. Has no default.
            turbulence_model: ``sa`` or ``sst``, for ``rans`` only.
            mach_list: Freestream Mach numbers.
            alpha_list_deg: Angles of attack [deg].
            altitude_m: ISA altitude of the freestream [m].
            mesh_file: SU2 mesh with the mesher's markers. Defaults to meshing the vehicle.
            cells_per_diameter: Resolution of a new mesh.
            surfaces: Lifting surfaces of a new mesh, as for the mesher.
            fin_thickness_ratio: Thickness of fins without one, for a new mesh.
            y_plus: Wall distance y+ of the first cell of a new mesh, for viscous flow.
            layer_growth: Growth ratio of its boundary-layer cells.
            n_layers: Number of its boundary layers. Defaults to covering the boundary layer.
            iterations: Iteration limit of each case.
            threads: OpenMP threads of SU2_CFD. Defaults to half of the processors.
            ref_area: Force reference area [m^2]. Defaults to the reference wing's area, or
                the body's frontal area without one.
            ref_length: Moment reference length [m]. Defaults to the reference wing's mean
                chord, or the body diameter.
            cg_from_nose: Moment reference point [m]. Defaults to the vehicle CG.
            body_name: Body to use if the vehicle has more than one.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            RuntimeError: If SU2_CFD or Gmsh cannot run.
            ValueError: If the cases, the references or the mesh are not usable.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        flow = resolve_flow_model(flow_model, turbulence_model)
        version, problem = su2_status()
        executable = su2_executable()
        if problem is not None or executable is None:
            raise RuntimeError(problem or MISSING_MESSAGE)
        if not mach_list or not alpha_list_deg:
            raise ValueError("Give at least one Mach number and one angle of attack")
        if any(not self.MIN_MACH <= mach <= self.MAX_MACH for mach in mach_list):
            raise ValueError(
                f"Mach numbers must lie within {self.MIN_MACH:g} and {self.MAX_MACH:g}: SU2 "
                "without low-speed preconditioning does not converge below"
            )
        if len(mach_list) * len(alpha_list_deg) > self.MAX_CASES:
            raise ValueError(f"The grid has more than {self.MAX_CASES} cases")
        if not 10 <= iterations <= self.MAX_ITERATIONS:
            raise ValueError(f"iterations must lie within 10 and {self.MAX_ITERATIONS}")
        processors = os.cpu_count() or 1
        threads = max(1, processors // 2) if threads is None else threads
        if not 1 <= threads <= processors:
            raise ValueError(f"threads must lie within 1 and {processors}, got {threads}")

        self._mesher = None
        self._mesh_file = None
        if mesh_file:
            path = Path(mesh_file).expanduser().resolve()
            if not path.is_file():
                raise ValueError(f"Mesh '{mesh_file}' does not exist")
            summary = read_mesh_summary(path)
            markers = set(summary.markers)
            if not {AIRFRAME, FARFIELD} <= markers or markers - {AIRFRAME, BASE, FARFIELD, SYMMETRY}:
                raise ValueError(
                    f"Mesh '{mesh_file}' has the markers {sorted(markers)}; it needs {AIRFRAME} "
                    f"and {FARFIELD}, and may have {BASE} and {SYMMETRY}"
                )
            if flow.is_viscous and not summary.has_layers:
                raise ValueError(
                    f"Mesh '{mesh_file}' has no boundary-layer cells, which {flow.name} needs: "
                    "make it with boundary_layers=true, or leave mesh_file empty"
                )
            self._mesh_file = path
            self._is_half = SYMMETRY in markers
        else:
            mesher = GmshMeshAnalysis()
            mesher.setup(
                vehicle,
                enable_logging=False,
                cancel_token=self.cancel_token,
                cells_per_diameter=cells_per_diameter,
                surfaces=surfaces,
                fin_thickness_ratio=fin_thickness_ratio,
                body_name=body_name,
                boundary_layers=flow.is_viscous,
                mach=max(mach_list),
                altitude_m=altitude_m,
                y_plus=y_plus,
                layer_growth=layer_growth,
                n_layers=n_layers,
            )
            self._mesher = mesher
            self._is_half = mesher.is_half

        self._references = resolve_references(
            vehicle,
            ref_area=ref_area,
            ref_length=ref_length,
            cg_from_nose=cg_from_nose,
            body_name=body_name,
        )
        self._cases = case_grid(mach_list, alpha_list_deg)
        self._flow = flow
        self._vehicle_name = vehicle.name
        self._altitude = altitude_m
        self._iterations = iterations
        self._threads = threads
        self._executable = executable
        self._version = version
        self.logger.info(
            "SU2 v%s at %s, %s: %d cases on %s with %d threads",
            version,
            executable,
            flow.label,
            len(self._cases),
            self._mesh_file or "a new mesh",
            threads,
        )

    def _compute(self) -> SU2Results:
        """Mesh if needed, then run and read every case."""
        if self.logger.enabled:
            return self._run_in(self.logger.artifacts_dir)
        with tempfile.TemporaryDirectory(prefix="yaado_su2_") as folder:
            return self._run_in(Path(folder))

    def _run_in(self, folder: Path) -> SU2Results:
        """Run every case in a folder; SU2 runs inside it, so a new mesh is named alone."""
        assumptions: list[str] = [*self._references.assumptions]
        n_tetrahedra: int | None = None
        n_prisms: int | None = None
        if self._mesher is not None:
            mesh = self._mesher.mesh_into(folder)
            n_tetrahedra, n_prisms = mesh.n_tetrahedra, mesh.n_prisms
            self.logger.info(
                "Meshed: %d tetrahedra, %d prisms, %d nodes", n_tetrahedra, n_prisms, mesh.n_nodes
            )
            assumptions += mesh.assumptions
            mesh_name = mesh.mesh_file
        else:
            assert self._mesh_file is not None
            mesh_name = str(self._mesh_file)
            assumptions.append(f"Runs on the mesh {mesh_name}; check that it is of this vehicle.")

        freestream = isa_atmosphere(self._altitude)
        reynolds = freestream.density * self._cases[0].mach * freestream.speed_of_sound
        reynolds *= self._references.flow_length / freestream.dynamic_viscosity
        points: list[SU2Point] = []
        histories: list[ResidualHistory] = []
        for number, case in enumerate(self._cases, start=1):
            self.cancel_token.raise_if_cancelled()
            deck = build_su2_config(
                self._vehicle_name,
                case,
                self._flow,
                self._altitude,
                freestream,
                self._references,
                half_model=self._is_half,
                iterations=self._iterations,
                output_files=RUN_OUTPUT_FILES,
                mesh_filename=mesh_name,
            )
            (folder / case.filename).write_text(deck, encoding="utf-8")
            self.logger.info(
                "Case %d of %d: Mach %g, %g deg", number, len(self._cases), case.mach, case.alpha
            )
            done = run_process(
                [self._executable, "-t", str(self._threads), case.filename],
                cwd=folder,
                cancel_token=self.cancel_token,
            )
            stem = case.filename.rsplit(".", 1)[0]
            (folder / f"su2_{stem}.log").write_text(done.stdout + done.stderr, encoding="utf-8")
            history_path = folder / f"history_{stem}.csv"
            if done.returncode != 0 or not history_path.is_file():
                tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-_LOG_TAIL_LINES:])
                raise SU2RunError(
                    f"SU2_CFD stopped with status {done.returncode} at Mach {case.mach:g}, "
                    f"{case.alpha:g} deg:\n{tail}"
                )
            end = parse_history(history_path.read_text(encoding="utf-8"), case, freestream.density)
            viscous = self._flow.is_viscous
            points.append(add_wall_values(end.point, folder, case) if viscous else end.point)
            histories.append(end.history)

        stalled = [p for p in points if not p.converged or p.residual_drop < self.MIN_RESIDUAL_DROP]
        if stalled:
            shown = ", ".join(f"Mach {p.mach:g} at {p.alpha:g} deg" for p in stalled[:6])
            assumptions.append(
                f"{len(stalled)} of {len(points)} cases did not converge ({shown}): raise iterations "
                "or check the mesh."
            )
        by_drag = [p for p in points if p.convergence == "drag"]
        if by_drag:
            assumptions.append(
                f"{len(by_drag)} of {len(points)} cases passed the drag check, not the residual check: "
                f"C_D changed by at most {DRAG_TOLERANCE:.1%} over the last {DRAG_WINDOW} iterations."
            )
        coarse = [p.y_plus for p in points if p.y_plus is not None and p.y_plus > self.MAX_Y_PLUS]
        if coarse:
            assumptions.append(
                f"y+ reaches {max(coarse):.1f} at the wall, above {self.MAX_Y_PLUS:g}: the friction is "
                "not resolved, so set a smaller y_plus."
            )
        if self._is_half:
            assumptions.append("Half model: no sideslip, side force, roll or yaw.")
        assumptions.append(_MODEL_LIMITS[self._flow.name])

        summaries = summarize(
            tuple(points), self._references.moment_origin_x, self._references.length
        )
        first = summaries[0]
        return SU2Results(
            name=self.name,
            fidelity=self.fidelity,
            flow_model=self._flow.name,
            turbulence_model=self._flow.turbulence,
            points=tuple(points),
            summaries=summaries,
            histories=tuple(histories),
            n_cases=len(points),
            n_converged=sum(point.converged for point in points),
            cd0=first.cd0,
            cd0_forebody=first.cd0_forebody,
            cd0_pressure=None if first.cd0_friction is None else first.cd0 - first.cd0_friction,
            cd0_friction=first.cd0_friction,
            cn_alpha=first.cn_alpha,
            x_ac=first.x_ac,
            altitude=self._altitude,
            freestream_temperature=freestream.temperature,
            freestream_pressure=freestream.pressure,
            freestream_density=freestream.density,
            ref_area=self._references.area,
            ref_length=self._references.length,
            moment_origin_x=self._references.moment_origin_x,
            is_half=self._is_half,
            mesh_file=mesh_name,
            n_tetrahedra=n_tetrahedra,
            n_prisms=n_prisms,
            reynolds=reynolds,
            su2_version=self._version,
            threads=self._threads,
            assumptions=tuple(assumptions),
        )

    def validate_results(self, results: SU2Results) -> bool:
        """Check for one finite solution per case and positive drag.

        Args:
            results: Results produced by :meth:`execute`.

        Returns:
            True if all checks pass.
        """
        return (
            results.n_cases == len(results.points) > 0
            and all(
                math.isfinite(p.cd) and math.isfinite(p.cl) and math.isfinite(p.cm)
                for p in results.points
            )
            and all(p.cd > 0.0 for p in results.points if p.converged)
        )


def format_points_csv(results: SU2Results) -> str:
    """Solutions as CSV, one row per case. Values that a flow model does not have stay empty."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        ["mach", "alpha_deg", "cd", "cl", "cm", "ca", "cn", "cd_forebody", "cd_base",
         "cd_pressure", "cd_friction", "y_plus", "iterations", "residual_drop", "drag_change",
         "convergence"]
    )
    for p in results.points:
        numbers = (p.cd, p.cl, p.cm, p.ca, p.cn, p.cd_forebody, p.cd_base, p.cd_pressure,
                   p.cd_friction, p.y_plus)
        writer.writerow(
            [f"{p.mach:g}", f"{p.alpha:g}", *("" if n is None else f"{n:.6g}" for n in numbers),
             p.iterations, f"{p.residual_drop:.2f}",
             "" if p.drag_change is None else f"{p.drag_change:.2e}", p.convergence]
        )
    return buffer.getvalue()


def plot_coefficients(results: SU2Results) -> Figure:
    """Plot drag against Mach number, and normal force and moment against angle of attack.

    Args:
        results: SU2 solutions.

    Returns:
        The figure.
    """
    import matplotlib.pyplot as plt

    fig, (ax_cd, ax_cn, ax_cm) = plt.subplots(1, 3, figsize=(13.0, 4.2))
    summaries = results.summaries
    machs = [s.mach for s in summaries]
    flow = FlowModel(results.flow_model, results.turbulence_model)
    ax_cd.plot(machs, [s.cd0 for s in summaries], "o-", label="Total")
    ax_cd.plot(machs, [s.cd0_forebody for s in summaries], "s--", label="Without base")
    if flow.is_viscous:
        ax_cd.plot(machs, [s.cd0_friction for s in summaries], "^:", label="Skin friction")
    ax_cd.set(xlabel="Mach number", ylabel="C_D near zero angle of attack", title=f"Drag ({flow.label})")
    ax_cd.set_ylim(bottom=0.0)
    ax_cd.legend()
    for mach in machs:
        at_mach = sorted((p for p in results.points if p.mach == mach), key=lambda p: p.alpha)
        alpha = [p.alpha for p in at_mach]
        ax_cn.plot(alpha, [p.cn for p in at_mach], "o-", label=f"M {mach:g}")
        ax_cm.plot(alpha, [p.cm for p in at_mach], "o-", label=f"M {mach:g}")
    ax_cn.set(xlabel="Angle of attack [deg]", ylabel="C_N", title="Normal force")
    ax_cm.set(
        xlabel="Angle of attack [deg]",
        ylabel="C_m (nose up +)",
        title=f"Pitching moment about x = {results.moment_origin_x:.3g} m",
    )
    for ax in (ax_cd, ax_cn, ax_cm):
        ax.grid(True, alpha=0.3)
    ax_cn.legend()
    fig.tight_layout()
    return fig


def plot_residuals(results: SU2Results) -> Figure:
    """Plot the density residual of every case against the iterations.

    Args:
        results: SU2 solutions.

    Returns:
        The figure.
    """
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8.0, 4.5))
    for history in results.histories:
        ax.plot(history.iteration, history.rms_density, label=f"M {history.mach:g}, {history.alpha:g} deg")
    ax.set(xlabel="Iteration", ylabel="log10 RMS density residual", title="Convergence")
    ax.grid(True, alpha=0.3)
    if len(results.histories) <= 12:
        ax.legend(fontsize="small")
    fig.tight_layout()
    return fig
