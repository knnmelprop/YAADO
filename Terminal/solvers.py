"""UI-free solver catalog and execution shared by the Flight Deck and the bare CLI.

Holds the verified solver descriptors, their vehicle compatibility rules, and the
single run routine that executes a solver and saves its FlightLogs artifacts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from YAADO_Core.ComponentStore import (
    AERO_COMPONENTS,
    BODY_COMPONENTS,
    BOOSTER_COMPONENTS,
    PROPELLER_COMPONENTS,
    RAMJET_COMPONENTS,
    TURBOJET_COMPONENTS,
)
from YAADO_Core.FlightDeck.launch_angle_optimizer import (
    DEFAULT_ANGLE_BOUNDS_DEG,
    DEFAULT_FD_STEP_DEG,
    DEFAULT_INITIAL_ANGLE_DEG,
    LaunchAngleOptimizerAnalysis,
    LaunchAngleOptimizerResults,
)
from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    BaseAnalysisResults,
    FidelityLevel,
)
from YAADO_Core.Foundation.cancellation import CancelToken, RunCancelledError
from YAADO_Core.Foundation.flight_logger import FlightLogger
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.containers import (
    GmshMeshResults,
    GmshSliceResults,
    InertiaBuildupResults,
    OpenVSPExportResults,
)
from YAADO_Core.modules.airframe.generator_methods import openvsp
from YAADO_Core.modules.airframe.generator_methods.openvsp import OpenVSPExporter
from YAADO_Core.modules.airframe.gmsh_process import gmsh_problem
from YAADO_Core.modules.airframe.mass_methods.inertia_buildup import (
    InertiaBuildupAnalysis,
    format_cases_csv,
    format_mass_properties_toml,
    format_parts_csv,
    plot_breakdown,
    plot_cg_travel,
)
from YAADO_Core.modules.airframe.mesher_methods.gmsh_euler import GmshMeshAnalysis
from YAADO_Core.modules.airframe.outer_shape import outer_shape_from_vehicle
from YAADO_Core.modules.airframe.slicer_methods import gmsh as gmsh_slicer
from YAADO_Core.modules.airframe.slicer_methods.gmsh import GmshSliceAnalysis
from YAADO_Core.modules.flight_dynamics.containers import (
    AircraftPerformanceResults,
    LandingDispersionResults,
    LaunchAngleSweepPoint,
    ParachuteDescentResults,
    PointMassBoostResults,
)
from YAADO_Core.modules.flight_dynamics.methods.aircraft_performance import (
    aircraft_performance,
)
from YAADO_Core.modules.flight_dynamics.methods.aircraft_performance.aircraft_performance import (
    AircraftPerformanceAnalysis,
)
from YAADO_Core.modules.flight_dynamics.methods.landing_dispersion import (
    N_RUNS_MAX,
    N_RUNS_MIN,
    RECOVERY_MODES,
    LandingDispersionAnalysis,
    build_kml,
    format_runs_csv,
    plot_apogee_histogram,
    plot_landing_map,
)
from YAADO_Core.modules.flight_dynamics.methods.parachute_descent import (
    ParachuteDescentAnalysis,
    plot_descent,
)
from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
    THRUST_DIRECTION_MODES,
    PointMass3DOFBoostAnalysis,
    format_sweep_csv,
    plot_boost_phase,
    plot_full_flight,
    plot_launch_angle_sweep,
    run_launch_angle_sweep,
)
from YAADO_Core.modules.powerplant.containers import (
    ConicalInletResults,
    GrzywkaCycleResults,
    HeiserPrattResults,
    MultiShockInletResults,
    RamjetCycleResults,
    SolidMotorResults,
)
from YAADO_Core.modules.powerplant.cycle_methods import grzywka, mattingly
from YAADO_Core.modules.powerplant.cycle_methods.grzywka import GrzywkaNozzleAnalysis
from YAADO_Core.modules.powerplant.cycle_methods.heiser_pratt import (
    HeiserPrattCycleAnalysis,
    format_mach_sweep_csv,
    plot_cycle_stations,
    plot_mach_sweep,
    run_mach_sweep,
)
from YAADO_Core.modules.powerplant.cycle_methods.mattingly import MattinglyCycleAnalysis
from YAADO_Core.modules.powerplant.inlet_methods import taylor_maccoll, wedge
from YAADO_Core.modules.powerplant.inlet_methods.taylor_maccoll import (
    ConicalInletAnalysis,
)
from YAADO_Core.modules.powerplant.inlet_methods.wedge import MultiShockInletAnalysis
from YAADO_Core.modules.powerplant.motor_methods.bates import (
    BatesGrainAnalysis,
    BatesGrainResults,
    bates_thrust_curve,
    plot_burn_profile,
)
from YAADO_Core.modules.powerplant.motor_methods.solid_motor import (
    SolidMotorPerformanceAnalysis,
    plot_thrust_curve,
)
from YAADO_Core.modules.powerplant.motor_methods.thrust_curve import (
    format_eng,
    format_toml,
)
from YAADO_Core.modules.powerplant.thrust_methods.thrust_sources import (
    propulsion_from_vehicle,
)
from YAADO_Core.modules.stability_control.containers import (
    AckeretFinResults,
    BarrowmanExtendedResults,
    BarrowmanStabilityResults,
    DatcomStabilityResults,
)
from YAADO_Core.modules.stability_control.methods.ackeret import ackeret_fin_check
from YAADO_Core.modules.stability_control.methods.ackeret.ackeret_fin_check import (
    AckeretFinAnalysis,
)
from YAADO_Core.modules.stability_control.methods.barrowman import (
    barrowman_extended,
    barrowman_stability,
)
from YAADO_Core.modules.stability_control.methods.barrowman.barrowman_extended import (
    BarrowmanExtendedAnalysis,
)
from YAADO_Core.modules.stability_control.methods.barrowman.barrowman_stability import (
    BarrowmanStabilityAnalysis,
    geometry_from_vehicle,
)
from YAADO_Core.modules.stability_control.methods.datcom import datcom_class_sweep
from YAADO_Core.modules.stability_control.methods.datcom.datcom_class_sweep import (
    DatcomStabilityAnalysis,
)
from YAADO_Core.modules.wind_tunnel.containers import (
    AvlResults,
    DragBuildupResults,
    SU2ConfigResults,
    SU2Results,
    XfoilPolarResults,
)
from YAADO_Core.modules.wind_tunnel.methods.avl import avl_runner
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import AVLAnalysis
from YAADO_Core.modules.wind_tunnel.methods.drag_buildup import drag_buildup
from YAADO_Core.modules.wind_tunnel.methods.drag_buildup.drag_buildup import (
    DragBuildupAnalysis,
)
from YAADO_Core.modules.wind_tunnel.methods.su2 import su2_runner
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_config_template import (
    FLOW_MODELS,
    TURBULENCE_MODELS,
    SU2ConfigGeneration,
)
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_runner import SU2Analysis
from YAADO_Core.modules.wind_tunnel.methods.xfoil import xfoil_runner
from YAADO_Core.modules.wind_tunnel.methods.xfoil.xfoil_runner import XFOILAnalysis

_TRUE_STRINGS = frozenset({"true", "1", "yes"})
_FALSE_STRINGS = frozenset({"false", "0", "no"})


@dataclass(frozen=True)
class Choice:
    """One entry of a choice parameter's list.

    Attributes:
        value: Value passed to the solver.
        label: Text shown in the list.
    """

    value: str
    label: str


@dataclass(frozen=True)
class SolverParam:
    """Metadata and validation rules for a tunable solver parameter.

    Attributes:
        name: Internal parameter keyword name passed to solver.setup().
        label: Human-readable form label.
        symbol: Compact aerospace symbol (e.g. γ₀, h₀, M, α).
        unit: Canonical SI unit string (e.g. deg, m, s).
        param_type: Python type (float, int, bool, str, or tuple for comma-separated floats).
        default: Default value in canonical SI units. ``None`` makes the parameter
            optional, unless it is ``required``: it may be left blank and the solver resolves
            the value.
        description: Informative parameter explanation tooltip/hint.
        min_value: Optional minimum numerical bound.
        max_value: Optional maximum numerical bound.
        placeholder: Source of the value while an optional parameter is blank.
        choices: Values a ``str`` parameter may take on a given vehicle, offered as a list.
        preselect: Whether the form fills a blank choice with the first entry. Otherwise
            blank stays a valid choice that means ``placeholder``.
        required: Whether the user must give a value, because no default would be right. The
            form then starts empty.
    """

    name: str
    label: str
    symbol: str
    unit: str
    param_type: type
    default: Any
    description: str = ""
    min_value: float | None = None
    max_value: float | None = None
    placeholder: str = ""
    choices: Callable[[BaseVehicleConfig], tuple[Choice, ...]] | None = None
    preselect: bool = False
    required: bool = False

    def parse(self, raw: str) -> Any:
        """Convert text input to this parameter's type and check its bounds.

        Args:
            raw: User-entered text value.

        Returns:
            The parsed value, or ``None`` for a blank optional parameter.

        Raises:
            ValueError: If the text does not parse, the value is out of bounds, or a required
                value is missing.
        """
        text = raw.strip()
        if not text and self.required:
            raise ValueError("Enter a value")
        if not text and self.default is None:
            return None
        if self.param_type is bool:
            if text.lower() in _TRUE_STRINGS:
                return True
            if text.lower() in _FALSE_STRINGS:
                return False
            raise ValueError("Value must be true or false")
        if self.param_type is str:
            return text
        if self.param_type is tuple:
            values = tuple(float(item) for item in text.split(",") if item.strip())
            if not values:
                raise ValueError("Enter one or more comma-separated numbers")
            for item in values:
                self._check_bounds(item)
            return values

        value: float = int(text) if self.param_type is int else float(text)
        self._check_bounds(value)
        return value

    def _check_bounds(self, value: float) -> None:
        """Raise ValueError if ``value`` is outside the parameter bounds."""
        if self.min_value is not None and value < self.min_value:
            raise ValueError(f"Value must be >= {self.min_value}")
        if self.max_value is not None and value > self.max_value:
            raise ValueError(f"Value must be <= {self.max_value}")


@dataclass(frozen=True)
class SolverDescriptor:
    """Metadata descriptor for verified physics solvers in YAADO.

    Attributes:
        solver_id: Unique string identifier for the solver method.
        name: Human-readable display name.
        discipline: Engineering discipline category.
        fidelity: Solver fidelity level (Level 0 through Level 3).
        solver_cls: Concrete solver implementation class inheriting from BaseAnalysis.
        description: Methodological and physics summary.
        required_components_desc: Required vehicle components and attributes.
        headline_outputs: Sequence of (field_name, unit_str, display_title) tuples.
        parameters: Sequence of tunable SolverParam definitions with symbols and defaults.
    """

    solver_id: str
    name: str
    discipline: str
    fidelity: FidelityLevel
    solver_cls: type[BaseAnalysis[Any]]
    description: str
    required_components_desc: str
    headline_outputs: tuple[tuple[str, str, str], ...]
    parameters: tuple[SolverParam, ...]

    @property
    def default_params(self) -> dict[str, Any]:
        """Canonical default parameters in SI units."""
        return {p.name: p.default for p in self.parameters}


@dataclass
class PipelineStage:
    """A configured solver stage in an execution pipeline.

    Attributes:
        descriptor: Metadata descriptor for the solver.
        params: Configured execution parameters in SI units.
    """

    descriptor: SolverDescriptor
    params: dict[str, Any]


@dataclass(frozen=True)
class SolverRun:
    """Outcome of a single solver execution.

    Attributes:
        results: Typed results returned by the solver.
        params: Parameters passed to solver.setup(), including auto-detected component names.
        output_dir: FlightLogs run directory, or None when logging was disabled.
        warnings: Conditions that limit how far the user can trust the results.
    """

    results: BaseAnalysisResults
    params: dict[str, Any]
    output_dir: Path | None
    warnings: tuple[str, ...] = ()


#: Folder whose ``.dat`` coordinate files the airfoil list offers.
AIRFOIL_LIBRARY = Path("Hangar") / "airfoils"
#: STEP file endings the STEP file list offers.
STEP_SUFFIXES = frozenset({".step", ".stp"})
#: Sections the airfoil list offers for every vehicle.
COMMON_AIRFOILS: tuple[str, ...] = (
    "NACA0006", "NACA0008", "NACA0009", "NACA0010", "NACA0012", "NACA0015",
    "NACA2412", "NACA2415", "NACA4412", "NACA4415", "NACA23012", "NACA23015",
)


def aero_surface_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """The vehicle's wings and fin sets with their airfoils, those with an airfoil first."""
    surfaces = vehicle.get_components_by_type(AERO_COMPONENTS)
    names = sorted(surfaces, key=lambda name: surfaces[name].section_airfoil is None)
    return tuple(
        Choice(name, f"{name}: {surfaces[name].section_airfoil or 'no airfoil'}") for name in names
    )


def airfoil_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """Airfoils on the vehicle, common NACA sections, and coordinate files in Hangar/airfoils."""
    surfaces = vehicle.get_components_by_type(AERO_COMPONENTS).values()
    on_vehicle = sorted({s.section_airfoil for s in surfaces if s.section_airfoil})
    names = [*on_vehicle, *(name for name in COMMON_AIRFOILS if name not in on_vehicle)]
    files = (
        sorted(p for p in AIRFOIL_LIBRARY.iterdir() if p.suffix.lower() == ".dat")
        if AIRFOIL_LIBRARY.is_dir()
        else []
    )
    return (*(Choice(name, name) for name in names), *(Choice(str(p), p.name) for p in files))


def step_file_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """STEP files in the Hangar, and those saved by the vehicle's runs, newest run first."""
    hangar = sorted(p for p in Path("Hangar").rglob("*") if p.suffix.lower() in STEP_SUFFIXES)
    logs = Path("FlightLogs") / vehicle.name
    runs = sorted(logs.glob("*/artifacts/*.step"), reverse=True) if logs.is_dir() else []
    return (
        *(Choice(str(p), str(p.relative_to("Hangar"))) for p in hangar),
        *(Choice(str(p), str(p.relative_to(logs))) for p in runs),
    )


def mesh_surface_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """The body alone, or the body with one lifting surface."""
    names = vehicle.get_components_by_type(AERO_COMPONENTS)
    return (Choice("none", "body only"), *(Choice(name, f"body + {name}") for name in names))


def mesh_file_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """SU2 meshes saved by the vehicle's runs, newest run first."""
    logs = Path("FlightLogs") / vehicle.name
    meshes = sorted(logs.glob("*/artifacts/*.su2"), reverse=True) if logs.is_dir() else []
    return tuple(Choice(str(path), str(path.relative_to(logs))) for path in meshes)


def motor_file_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """Motor files in the Hangar, and those saved by the vehicle's runs, newest run first."""
    hangar = sorted(p for p in Path("Hangar").rglob("*") if p.suffix.lower() == ".eng")
    logs = Path("FlightLogs") / vehicle.name
    runs = sorted(logs.glob("*/artifacts/*.eng"), reverse=True) if logs.is_dir() else []
    return (
        *(Choice(str(p), str(p.relative_to("Hangar"))) for p in hangar),
        *(Choice(str(p), str(p.relative_to(logs))) for p in runs),
    )


def body_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """The bodies that can be the main one, with their diameters."""
    return tuple(
        Choice(name, f"{name}: {body.diameter:g} m")
        for name, body in vehicle.get_components_by_type(BODY_COMPONENTS).items()
        if body.is_at_origin
    )


def _body_param(description: str) -> SolverParam:
    """The main body, when several start at the origin."""
    return SolverParam(
        name="body_name",
        label="Body",
        symbol="body",
        unit="",
        param_type=str,
        default=None,
        description=description,
        placeholder="only body",
        choices=body_choices,
        preselect=True,
    )


_MOTOR_FILE_PARAM = SolverParam(
    name="motor_file",
    label="Motor File",
    symbol="motor",
    unit="",
    param_type=str,
    default=None,
    description=(
        "Thrust curve of a real motor (RASP .eng file) instead of the vehicle's motor. "
        "The launch mass stays that of the vehicle"
    ),
    placeholder="vehicle's motor",
    choices=motor_file_choices,
)


def _inertia_fill_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """How the body's mass is spread when its TOML has no inertia table."""
    return (
        Choice("solid", "solid of revolution"),
        Choice("shell", "thin shell with a flat base"),
    )


def _drag_params() -> tuple[SolverParam, ...]:
    """Settings of the drag model, shared by the solvers that use it."""
    return (
        SolverParam(
            name="oswald_efficiency",
            label="Oswald Efficiency",
            symbol="e",
            unit="-",
            param_type=float,
            default=None,
            description="Efficiency of the lift, with its viscous drag. Blank estimates it from the wing",
            min_value=0.05,
            max_value=1.5,
            placeholder="estimated",
        ),
        SolverParam(
            name="excrescence_fraction",
            label="Interference, Gaps and Leaks",
            symbol="f_ex",
            unit="-",
            param_type=float,
            default=drag_buildup.DEFAULT_EXCRESCENCE_FRACTION,
            description="Added drag, as a share of the drag of the bodies and surfaces",
            min_value=0.0,
            max_value=2.0,
        ),
        SolverParam(
            name="transition_reynolds",
            label="Transition Reynolds Number",
            symbol="Re_t",
            unit="-",
            param_type=float,
            default=drag_buildup.DEFAULT_TRANSITION_REYNOLDS,
            description="Where the boundary layer turns turbulent; 0 is turbulent from the nose",
            min_value=0.0,
        ),
        SolverParam(
            name="max_laminar_fraction",
            label="Largest Laminar Share",
            symbol="x_t",
            unit="-",
            param_type=float,
            default=drag_buildup.DEFAULT_MAX_LAMINAR_FRACTION,
            description="Limit of the laminar share of the length of a part",
            min_value=0.0,
            max_value=1.0,
        ),
    )


# Solvers that fly the vehicle with the 3-DOF analysis and so need a motor, a body and fins.
_FLIGHT_SOLVER_IDS: tuple[str, ...] = (
    "point_mass_3dof_boost",
    "parachute_descent",
    "landing_dispersion",
    "launch_angle_optimizer",
)


def _first_body(vehicle: BaseVehicleConfig) -> str | None:
    """Name of the body the form preselects, or None without one."""
    return next((choice.value for choice in body_choices(vehicle)), None)


def mesh_domain_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """How much of the vehicle to mesh."""
    labels = {"auto": "auto: half if symmetric", "half": "half vehicle", "full": "full vehicle"}
    return tuple(Choice(domain, labels[domain]) for domain in GmshMeshAnalysis.DOMAINS)


def flow_model_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """The equations SU2 can solve."""
    return tuple(Choice(name, label) for name, (_, label) in FLOW_MODELS.items())


def turbulence_model_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """The turbulence models of a RANS run."""
    return tuple(Choice(name, label) for name, label in TURBULENCE_MODELS.items())


#: Choice of the equations, shared by the SU2 run and the decks.
_FLOW_MODEL_PARAMS: tuple[SolverParam, ...] = (
    SolverParam(
        name="flow_model",
        label="Flow Model",
        symbol="flow",
        unit="",
        param_type=str,
        default=None,
        description="euler (no friction), navier_stokes (laminar) or rans (turbulent)",
        placeholder="required",
        choices=flow_model_choices,
        required=True,
    ),
    SolverParam(
        name="turbulence_model",
        label="Turbulence Model",
        symbol="turb",
        unit="",
        param_type=str,
        default=None,
        description="sa or sst. RANS needs one; the other flow models take none",
        placeholder="none",
        choices=turbulence_model_choices,
    ),
)
#: Size of the boundary-layer cells, shared by the mesher and the SU2 run.
_LAYER_PARAMS: tuple[SolverParam, ...] = (
    SolverParam(
        name="y_plus",
        label="First Cell y+",
        symbol="y+",
        unit="-",
        param_type=float,
        default=GmshMeshAnalysis.DEFAULT_Y_PLUS,
        description="Height of the first cell at the wall, in viscous units. For viscous flow only",
        min_value=GmshMeshAnalysis.MIN_Y_PLUS,
        max_value=GmshMeshAnalysis.MAX_Y_PLUS,
    ),
    SolverParam(
        name="layer_growth",
        label="Layer Growth",
        symbol="r",
        unit="-",
        param_type=float,
        default=GmshMeshAnalysis.DEFAULT_LAYER_GROWTH,
        description="Height of a boundary-layer cell over the one below it. For viscous flow only",
        min_value=GmshMeshAnalysis.MIN_LAYER_GROWTH,
        max_value=GmshMeshAnalysis.MAX_LAYER_GROWTH,
    ),
    SolverParam(
        name="n_layers",
        label="Layers",
        symbol="n",
        unit="-",
        param_type=int,
        default=None,
        description="Boundary-layer cells on top of each other. Blank covers the boundary layer",
        min_value=2,
        max_value=GmshMeshAnalysis.MAX_LAYERS,
        placeholder="auto",
    ),
)


# Motor, wind, rail and thrust-direction options the launch angle sweep shares with the main run.
_BOOST_ENVIRONMENT_PARAMS: tuple[str, ...] = (
    "motor_file",
    "wind_speed_ms",
    "wind_ref_height_m",
    "wind_shear_exponent",
    "rail_length_m",
    "thrust_direction",
    "pitch_over_time_s",
    "burnout_elevation_deg",
)


def thrust_direction_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """Ways the thrust can point once the vehicle has left the launch rail."""
    labels = {
        "fixed": "fixed at the launch angle",
        "gravity_turn": "along the velocity (gravity turn)",
        "pitch_schedule": "pitch-over schedule",
    }
    return tuple(Choice(mode, labels[mode]) for mode in THRUST_DIRECTION_MODES)


def recovery_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """Recovery modes for landing dispersion."""
    labels = {
        "ballistic": "none, falls ballistically",
        "parachute": "drogue and main parachute",
    }
    return tuple(Choice(mode, labels[mode]) for mode in RECOVERY_MODES)


def slice_axis_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """CAD axes a vehicle can lie along."""
    return tuple(Choice(axis, f"{axis} axis") for axis in gmsh_slicer.AXES)


# Form fields for the options above, shared by the 3-DOF run and the launch angle optimizer.
_BOOST_ENVIRONMENT_SOLVER_PARAMS: tuple[SolverParam, ...] = (
    _MOTOR_FILE_PARAM,
    SolverParam(
        name="wind_speed_ms",
        label="Wind Speed",
        symbol="v_w",
        unit="m/s",
        param_type=float,
        default=PointMass3DOFBoostAnalysis.DEFAULT_WIND_SPEED_MS,
        description="Horizontal wind at the reference height; positive is a tailwind",
    ),
    SolverParam(
        name="wind_ref_height_m",
        label="Wind Reference Height",
        symbol="h_w",
        unit="m",
        param_type=float,
        default=PointMass3DOFBoostAnalysis.DEFAULT_WIND_REF_HEIGHT_M,
        description="Height above ground at which the wind speed is given",
        min_value=0.1,
    ),
    SolverParam(
        name="wind_shear_exponent",
        label="Wind Shear Exponent",
        symbol="α_w",
        unit="-",
        param_type=float,
        default=PointMass3DOFBoostAnalysis.DEFAULT_WIND_SHEAR_EXPONENT,
        description="Power-law exponent of the wind profile; 0 is a constant wind",
        min_value=0.0,
    ),
    SolverParam(
        name="rail_length_m",
        label="Launch Rail Length",
        symbol="L_rail",
        unit="m",
        param_type=float,
        default=PointMass3DOFBoostAnalysis.DEFAULT_RAIL_LENGTH_M,
        description="Rail that holds the launch angle; 0 means no rail",
        min_value=0.0,
    ),
    SolverParam(
        name="thrust_direction",
        label="Thrust Direction",
        symbol="dir",
        unit="",
        param_type=str,
        default=PointMass3DOFBoostAnalysis.DEFAULT_THRUST_DIRECTION,
        description="Where the thrust points after the rail",
        choices=thrust_direction_choices,
        preselect=True,
    ),
    SolverParam(
        name="pitch_over_time_s",
        label="Pitch-Over Start",
        symbol="t_po",
        unit="s",
        param_type=float,
        default=PointMass3DOFBoostAnalysis.DEFAULT_PITCH_OVER_TIME_S,
        description="Start of the pitch-over schedule, after ignition",
        min_value=0.0,
    ),
    SolverParam(
        name="burnout_elevation_deg",
        label="Burnout Elevation",
        symbol="γ_bo",
        unit="deg",
        param_type=float,
        default=None,
        description="Thrust elevation at burnout; needed for the pitch-over schedule",
        min_value=0.0,
        max_value=90.0,
        placeholder="none",
    ),
)


REPAIRED_SOLVERS: tuple[SolverDescriptor, ...] = (
    SolverDescriptor(
        solver_id="point_mass_3dof_boost",
        name="Point-Mass 3-DOF Boost",
        discipline="FLIGHT DYNAMICS",
        fidelity=FidelityLevel.LEVEL_0,
        solver_cls=PointMass3DOFBoostAnalysis,
        description=(
            "Integrates vertical-plane point-mass equations of motion for rocket booster stage "
            "from ignition to motor burnout or ground impact under ISA atmosphere and empirical drag."
        ),
        required_components_desc=(
            "Booster motor (SolidMotor) or a motor file, body geometry (Fuselage diameter), "
            "positive total_mass."
        ),
        headline_outputs=(
            ("burnout_mach", "-", "Burnout Mach"),
            ("burnout_velocity", "m/s", "Burnout Velocity"),
            ("burnout_altitude", "m", "Burnout Altitude"),
            ("apogee_altitude", "m", "Apogee Altitude"),
            ("q_max", "Pa", "Max Dynamic Pressure"),
            ("nominal_burn_time", "s", "Nominal Burn Time"),
            ("range_at_burnout", "m", "Burnout Range"),
            ("final_x", "m", "Final Range"),
            ("flight_time", "s", "Flight Time"),
            ("rail_departure_velocity", "m/s", "Rail Departure Speed"),
        ),
        parameters=(
            SolverParam(
                name="launch_angle_deg",
                label="Launch Angle",
                symbol="γ₀",
                unit="deg",
                param_type=float,
                default=83.0,
                description="Elevation launch rail angle above horizon",
                min_value=0.0,
                max_value=90.0,
            ),
            SolverParam(
                name="altitude_m",
                label="Launch Altitude",
                symbol="h₀",
                unit="m",
                param_type=float,
                default=100.0,
                description="Initial launch pad altitude above MSL",
                min_value=0.0,
            ),
            SolverParam(
                name="ground_altitude_m",
                label="Ground Altitude",
                symbol="h_g",
                unit="m",
                param_type=float,
                default=0.0,
                description="Ground elevation for ballistic impact termination",
                min_value=0.0,
            ),
            SolverParam(
                name="t_max_s",
                label="Max Flight Time",
                symbol="t_max",
                unit="s",
                param_type=float,
                default=300.0,
                description="Maximum simulation integration duration",
                min_value=1.0,
            ),
            SolverParam(
                name="stop_at_burnout",
                label="Stop at Burnout",
                symbol="stop_burnout",
                unit="bool",
                param_type=bool,
                default=True,
                description="Terminate integration at motor burnout",
            ),
            *_BOOST_ENVIRONMENT_SOLVER_PARAMS,
        ),
    ),
    SolverDescriptor(
        solver_id="parachute_descent",
        name="Parachute Descent",
        discipline="FLIGHT DYNAMICS",
        fidelity=ParachuteDescentAnalysis.fidelity,
        solver_cls=ParachuteDescentAnalysis,
        description=(
            "Flies the vehicle to apogee with the 3-DOF analysis, then integrates the drogue and "
            "main parachute descent to the ground. The parachute values are starting points: "
            "replace them with your own. Blank main diameter sizes it for the landing speed."
        ),
        required_components_desc=(
            "Booster motor (SolidMotor) or a motor file, body geometry (Fuselage diameter), "
            "positive total_mass."
        ),
        headline_outputs=(
            ("drogue_descent_speed", "m/s", "Drogue Descent Speed"),
            ("main_descent_speed", "m/s", "Landing Speed"),
            ("descent_time", "s", "Descent Time"),
            ("main_deployment_time", "s", "Main Opens After"),
            ("landing_x", "m", "Landing Range"),
            ("peak_deceleration", "m/s^2", "Peak Deceleration"),
        ),
        parameters=(
            SolverParam(
                name="launch_angle_deg",
                label="Launch Angle",
                symbol="γ₀",
                unit="deg",
                param_type=float,
                default=ParachuteDescentAnalysis.DEFAULT_LAUNCH_ANGLE_DEG,
                description="Launch angle of the flight to apogee",
                min_value=0.0,
                max_value=90.0,
            ),
            SolverParam(
                name="altitude_m",
                label="Launch Altitude",
                symbol="h₀",
                unit="m",
                param_type=float,
                default=PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M,
                description="Launch pad altitude above MSL",
                min_value=0.0,
            ),
            _MOTOR_FILE_PARAM,
            SolverParam(
                name="drogue_cd",
                label="Drogue Cd",
                symbol="Cd_d",
                unit="-",
                param_type=float,
                default=ParachuteDescentAnalysis.DEFAULT_DROGUE_CD,
                description="Drogue drag coefficient on its reference area",
                min_value=0.01,
            ),
            SolverParam(
                name="drogue_diameter_m",
                label="Drogue Diameter",
                symbol="D_d",
                unit="m",
                param_type=float,
                default=None,
                description="Drogue reference diameter. Blank sizes it for the drogue speed below",
                min_value=0.01,
                placeholder="sized",
            ),
            SolverParam(
                name="drogue_speed_target_ms",
                label="Sizing Drogue Speed",
                symbol="v_drogue",
                unit="m/s",
                param_type=float,
                default=ParachuteDescentAnalysis.DEFAULT_DROGUE_SPEED_TARGET_MS,
                description="Descent speed under the drogue at the main altitude, if its diameter is blank",
                min_value=0.1,
            ),
            SolverParam(
                name="main_cd",
                label="Main Cd",
                symbol="Cd_m",
                unit="-",
                param_type=float,
                default=ParachuteDescentAnalysis.DEFAULT_MAIN_CD,
                description="Main parachute drag coefficient",
                min_value=0.01,
            ),
            SolverParam(
                name="main_diameter_m",
                label="Main Diameter",
                symbol="D_m",
                unit="m",
                param_type=float,
                default=None,
                description="Main reference diameter. Blank sizes it for the landing speed below",
                min_value=0.01,
                placeholder="sized",
            ),
            SolverParam(
                name="landing_speed_target_ms",
                label="Sizing Landing Speed",
                symbol="v_land",
                unit="m/s",
                param_type=float,
                default=ParachuteDescentAnalysis.DEFAULT_LANDING_SPEED_TARGET_MS,
                description="Landing speed the main is sized for, if its diameter is blank",
                min_value=0.1,
            ),
            SolverParam(
                name="main_deployment_altitude_m",
                label="Main Opens At",
                symbol="h_main",
                unit="m",
                param_type=float,
                default=ParachuteDescentAnalysis.DEFAULT_MAIN_DEPLOYMENT_ALTITUDE_M,
                description="Altitude above ground where the main opens",
                min_value=1.0,
            ),
            SolverParam(
                name="descent_speed_limit_ms",
                label="Landing Speed Limit",
                symbol="v_max",
                unit="m/s",
                param_type=float,
                default=None,
                description="Limit the landing speed is checked against. Blank checks none",
                min_value=0.1,
                placeholder="none",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="landing_dispersion",
        name="Landing Dispersion",
        discipline="FLIGHT DYNAMICS",
        fidelity=LandingDispersionAnalysis.fidelity,
        solver_cls=LandingDispersionAnalysis,
        description=(
            "Flies the vehicle many times with random scatter in mass, propulsion, drag, launch "
            "direction and wind: how high it gets, the chance of a required apogee, and a map of "
            "the landing points for Google Earth."
        ),
        required_components_desc="Booster motor (SolidMotor), body geometry (Fuselage diameter), positive total_mass.",
        headline_outputs=(
            ("apogee_mean", "m", "Mean Apogee"),
            ("apogee_std", "m", "Apogee Standard Deviation"),
            ("apogee_p05", "m", "5% Stay Below"),
            ("apogee_p95", "m", "95% Stay Below"),
            ("apogee_probability", "-", "Share Reaching the Required Apogee"),
            ("landing_semi_major", "m", "Landing Ellipse Half Length (2σ)"),
            ("landing_semi_minor", "m", "Landing Ellipse Half Width (2σ)"),
            ("nominal_downrange", "m", "Nominal Downrange"),
        ),
        parameters=(
            SolverParam(
                name="n_runs",
                label="Flights",
                symbol="N",
                unit="-",
                param_type=int,
                default=LandingDispersionAnalysis.DEFAULT_N_RUNS,
                description="Number of flights with random scatter",
                min_value=N_RUNS_MIN,
                max_value=N_RUNS_MAX,
            ),
            SolverParam(
                name="seed",
                label="Random Seed",
                symbol="seed",
                unit="-",
                param_type=int,
                default=LandingDispersionAnalysis.DEFAULT_SEED,
                description="The same seed gives the same flights",
                min_value=0,
            ),
            SolverParam(
                name="launch_angle_deg",
                label="Launch Angle",
                symbol="γ₀",
                unit="deg",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_LAUNCH_ANGLE_DEG,
                description="Launch elevation above the horizon, without scatter",
                min_value=0.0,
                max_value=90.0,
            ),
            SolverParam(
                name="altitude_m",
                label="Launch Altitude",
                symbol="h₀",
                unit="m",
                param_type=float,
                default=PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M,
                description="Altitude of the launch site and the ground above sea level",
                min_value=0.0,
            ),
            SolverParam(
                name="t_max_s",
                label="Max Flight Time",
                symbol="t_max",
                unit="s",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_T_MAX_S,
                description="Longest time of one flight",
                min_value=1.0,
            ),
            SolverParam(
                name="required_apogee_m",
                label="Required Apogee",
                symbol="h_req",
                unit="m",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_REQUIRED_APOGEE_M,
                description="Altitude above sea level that the flight must reach",
                min_value=0.0,
            ),
            SolverParam(
                name="latitude_deg",
                label="Launch Latitude",
                symbol="φ₀",
                unit="deg",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_LATITUDE_DEG,
                description="Latitude of your launch site. The default is only an example",
                min_value=-89.0,
                max_value=89.0,
            ),
            SolverParam(
                name="longitude_deg",
                label="Launch Longitude",
                symbol="λ₀",
                unit="deg",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_LONGITUDE_DEG,
                description="Longitude of your launch site. The default is only an example",
                min_value=-180.0,
                max_value=180.0,
            ),
            SolverParam(
                name="launch_azimuth_deg",
                label="Launch Azimuth",
                symbol="ψ₀",
                unit="deg",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_LAUNCH_AZIMUTH_DEG,
                description="Launch direction clockwise from north, without scatter",
                min_value=0.0,
                max_value=360.0,
            ),
            SolverParam(
                name="recovery",
                label="Recovery",
                symbol="rec",
                unit="",
                param_type=str,
                default=LandingDispersionAnalysis.DEFAULT_RECOVERY,
                description="How the vehicle comes down. The parachute settings below apply only with parachutes",
                choices=recovery_choices,
                preselect=True,
            ),
            SolverParam(
                name="launch_mass_sigma_percent",
                label="Launch Mass Spread",
                symbol="σ_m",
                unit="%",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_LAUNCH_MASS_SIGMA_PERCENT,
                description="Standard deviation of the launch mass, in percent",
                min_value=0.0,
            ),
            SolverParam(
                name="propellant_mass_sigma_percent",
                label="Propellant Mass Spread",
                symbol="σ_mp",
                unit="%",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_PROPELLANT_MASS_SIGMA_PERCENT,
                description="Standard deviation of the propellant mass, in percent",
                min_value=0.0,
            ),
            SolverParam(
                name="isp_sigma_percent",
                label="Isp Spread",
                symbol="σ_Isp",
                unit="%",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_ISP_SIGMA_PERCENT,
                description="Standard deviation of the specific impulse, in percent of the sea-level value",
                min_value=0.0,
            ),
            SolverParam(
                name="drag_sigma_percent",
                label="Drag Spread",
                symbol="σ_Cd",
                unit="%",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_DRAG_SIGMA_PERCENT,
                description="Standard deviation of all drag coefficients, in percent",
                min_value=0.0,
            ),
            SolverParam(
                name="launch_angle_sigma_deg",
                label="Launch Angle Spread",
                symbol="σ_γ",
                unit="deg",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_LAUNCH_ANGLE_SIGMA_DEG,
                description="Standard deviation of the launch elevation",
                min_value=0.0,
            ),
            SolverParam(
                name="launch_azimuth_sigma_deg",
                label="Launch Azimuth Spread",
                symbol="σ_ψ",
                unit="deg",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_LAUNCH_AZIMUTH_SIGMA_DEG,
                description="Standard deviation of the launch direction",
                min_value=0.0,
            ),
            SolverParam(
                name="wind_speed_sigma_ms",
                label="Wind Speed Spread",
                symbol="σ_vw",
                unit="m/s",
                param_type=float,
                default=LandingDispersionAnalysis.DEFAULT_WIND_SPEED_SIGMA_MS,
                description="Standard deviation of the wind along the flight direction",
                min_value=0.0,
            ),
            *_BOOST_ENVIRONMENT_SOLVER_PARAMS,
            SolverParam(
                name="drogue_cd",
                label="Drogue Cd",
                symbol="Cd_d",
                unit="-",
                param_type=float,
                default=ParachuteDescentAnalysis.DEFAULT_DROGUE_CD,
                description="Drogue drag coefficient",
                min_value=0.01,
            ),
            SolverParam(
                name="drogue_diameter_m",
                label="Drogue Diameter",
                symbol="D_d",
                unit="m",
                param_type=float,
                default=None,
                description="Drogue reference diameter. Blank sizes it for the drogue speed",
                min_value=0.01,
                placeholder="sized",
            ),
            SolverParam(
                name="drogue_speed_target_ms",
                label="Sizing Drogue Speed",
                symbol="v_drogue",
                unit="m/s",
                param_type=float,
                default=ParachuteDescentAnalysis.DEFAULT_DROGUE_SPEED_TARGET_MS,
                description="Drogue descent speed at main altitude if diameter is blank",
                min_value=0.1,
            ),
            SolverParam(
                name="main_cd",
                label="Main Cd",
                symbol="Cd_m",
                unit="-",
                param_type=float,
                default=ParachuteDescentAnalysis.DEFAULT_MAIN_CD,
                description="Main parachute drag coefficient",
                min_value=0.01,
            ),
            SolverParam(
                name="main_diameter_m",
                label="Main Diameter",
                symbol="D_m",
                unit="m",
                param_type=float,
                default=None,
                description="Main reference diameter. Blank sizes it for the landing speed",
                min_value=0.01,
                placeholder="sized",
            ),
            SolverParam(
                name="landing_speed_target_ms",
                label="Sizing Landing Speed",
                symbol="v_land",
                unit="m/s",
                param_type=float,
                default=ParachuteDescentAnalysis.DEFAULT_LANDING_SPEED_TARGET_MS,
                description="Landing speed the main is sized for if diameter is blank",
                min_value=0.1,
            ),
            SolverParam(
                name="main_deployment_altitude_m",
                label="Main Opens At",
                symbol="h_main",
                unit="m",
                param_type=float,
                default=ParachuteDescentAnalysis.DEFAULT_MAIN_DEPLOYMENT_ALTITUDE_M,
                description="Altitude above ground where the main opens",
                min_value=1.0,
            ),
            SolverParam(
                name="descent_speed_limit_ms",
                label="Landing Speed Limit",
                symbol="v_max",
                unit="m/s",
                param_type=float,
                default=None,
                description="Optional landing speed limit",
                min_value=0.1,
                placeholder="none",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="aircraft_performance",
        name="Aircraft Performance",
        discipline="FLIGHT DYNAMICS",
        fidelity=AircraftPerformanceAnalysis.fidelity,
        solver_cls=AircraftPerformanceAnalysis,
        description=(
            "Steady flight of an aircraft with turbojets or electric propellers: stall and "
            "highest speed, climb, ceiling, best glide, range and endurance on the fuel tanks or "
            "batteries. The drag comes from the subsonic drag buildup. Mach below 0.6."
        ),
        required_components_desc=(
            "A wing with is_reference and root_le_from_nose, one axisymmetric body "
            "(AxisymmetricBody), a total mass, and turbojets (TurbojetEngine) or electric "
            "propellers (ElectricPropeller). Fuel tanks or batteries give range and endurance."
        ),
        headline_outputs=(
            ("stall_speed", "m/s", "Stall Speed"),
            ("max_speed", "m/s", "Highest Speed"),
            ("climb_rate", "m/s", "Best Climb Rate"),
            ("service_ceiling", "m", "Service Ceiling"),
            ("max_lift_to_drag", "-", "Best Glide Ratio"),
            ("cruise_speed", "m/s", "Cruise Speed"),
            ("cruise_range", "m", "Range at the Cruise Speed"),
            ("cruise_endurance", "s", "Endurance at the Cruise Speed"),
            ("cruise_throttle", "-", "Share of the Largest Thrust in Cruise"),
            ("best_endurance", "s", "Longest Endurance"),
            ("best_endurance_speed", "m/s", "Speed of the Longest Endurance"),
            ("climb_speed", "m/s", "Speed of the Best Climb"),
            ("glide_speed", "m/s", "Speed of the Best Glide"),
        ),
        parameters=(
            SolverParam(
                name="altitude_m",
                label="Altitude",
                symbol="h",
                unit="m",
                param_type=float,
                default=AircraftPerformanceAnalysis.DEFAULT_ALTITUDE_M,
                description="ISA altitude of the speeds, the climb and the cruise",
                min_value=0.0,
                max_value=aircraft_performance.MAX_ALTITUDE,
            ),
            SolverParam(
                name="cruise_speed",
                label="Cruise Speed",
                symbol="V_c",
                unit="m/s",
                param_type=float,
                default=None,
                description="True airspeed; blank takes the speed of the longest range",
                min_value=1e-3,
                placeholder="best range",
            ),
            SolverParam(
                name="cl_max",
                label="Largest Lift Coefficient",
                symbol="CL_max",
                unit="-",
                param_type=float,
                default=None,
                description="Of the whole aircraft at the stall. Blank takes a typical value without flaps",
                min_value=0.05,
                max_value=6.0,
                placeholder="typical",
            ),
            SolverParam(
                name="speed_margin",
                label="Speed Margin",
                symbol="k_s",
                unit="-",
                param_type=float,
                default=AircraftPerformanceAnalysis.DEFAULT_SPEED_MARGIN,
                description="Lowest speed of climb, cruise and loiter, over the stall speed",
                min_value=1.0,
                max_value=5.0,
            ),
            SolverParam(
                name="energy_reserve",
                label="Fuel or Energy Reserve",
                symbol="f_r",
                unit="-",
                param_type=float,
                default=AircraftPerformanceAnalysis.DEFAULT_ENERGY_RESERVE,
                description="Share of the fuel or battery energy that stays unused",
                min_value=0.0,
                max_value=0.99,
            ),
            SolverParam(
                name="engines",
                label="Engines",
                symbol="eng",
                unit="-",
                param_type=str,
                default=None,
                description="Engines that run, separated by commas. Blank runs all of them",
                placeholder="all",
            ),
            *_drag_params(),
            _body_param("Main body, if several are at the origin"),
        ),
    ),
    SolverDescriptor(
        solver_id="heiser_pratt_cycle",
        name="Heiser & Pratt Ramjet Cycle",
        discipline="PROPULSION",
        fidelity=HeiserPrattCycleAnalysis.fidelity,
        solver_cls=HeiserPrattCycleAnalysis,
        description=(
            "Evaluates a 1-D two-gas ramjet station cycle at one flight condition: inlet recovery, "
            "combustor heat addition, and expansion through the finite nozzle area ratio. "
            "Set the losses on the ramjet or below: other values are placeholders."
        ),
        required_components_desc=(
            "One ramjet (RamjetEngine) with nozzle_throat_diameter, or an air mass flow set below."
        ),
        headline_outputs=(
            ("thrust_real", "N", "Net Thrust"),
            ("thrust_ideal", "N", "Ideal Thrust"),
            ("specific_impulse", "s", "Specific Impulse"),
            ("mdot_air", "kg/s", "Air Mass Flow"),
            ("fuel_air_ratio", "-", "Fuel-Air Ratio"),
            ("capture_area", "m^2", "Required Capture Area"),
            ("mach_exit", "-", "Exit Mach"),
            ("v_exit", "m/s", "Exit Velocity"),
            ("p_exit_over_p0", "-", "Exit Pressure Ratio p_e/p0"),
            ("a_throat", "m^2", "Throat Area"),
            ("a_exit", "m^2", "Exit Area"),
        ),
        parameters=(
            SolverParam(
                name="mach",
                label="Flight Mach",
                symbol="M",
                unit="-",
                param_type=float,
                default=None,
                description="Flight Mach number (> 1). Blank uses design_mach",
                min_value=1.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="altitude_m",
                label="Flight Altitude",
                symbol="h",
                unit="m",
                param_type=float,
                default=HeiserPrattCycleAnalysis.DEFAULT_ALTITUDE_M,
                description="ISA flight altitude above MSL",
                min_value=0.0,
                max_value=80000.0,
            ),
            SolverParam(
                name="tt4",
                label="Combustor Exit Temp",
                symbol="Tt₄",
                unit="K",
                param_type=float,
                default=None,
                description="Combustor-exit total temperature. Blank uses combustor_temp",
                min_value=0.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="mdot_air",
                label="Air Mass Flow",
                symbol="ṁ_air",
                unit="kg/s",
                param_type=float,
                default=None,
                description="Blank derives the flow from the choked nozzle throat",
                min_value=0.0,
                placeholder="throat",
            ),
            SolverParam(
                name="eta_inlet",
                label="Inlet Recovery",
                symbol="η_i",
                unit="-",
                param_type=float,
                default=None,
                description="Inlet total-pressure recovery pt2/pt0. Blank uses inlet_recovery",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{HeiserPrattCycleAnalysis.DEFAULT_ETA_INLET}",
            ),
            SolverParam(
                name="pi_cc",
                label="Combustor pt Ratio",
                symbol="π_cc",
                unit="-",
                param_type=float,
                default=None,
                description="Combustor total-pressure ratio pt4/pt2. Blank uses combustor_pressure_ratio",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{HeiserPrattCycleAnalysis.DEFAULT_PI_CC}",
            ),
            SolverParam(
                name="pi_nozzle",
                label="Nozzle pt Ratio",
                symbol="π_n",
                unit="-",
                param_type=float,
                default=None,
                description="Nozzle total-pressure ratio. Blank uses nozzle_pressure_ratio",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{HeiserPrattCycleAnalysis.DEFAULT_PI_NOZZLE}",
            ),
            SolverParam(
                name="eta_b",
                label="Combustion Efficiency",
                symbol="η_b",
                unit="-",
                param_type=float,
                default=None,
                description="Fraction of fuel energy released. Blank uses combustion_efficiency",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{HeiserPrattCycleAnalysis.DEFAULT_ETA_B}",
            ),
            SolverParam(
                name="gamma_hot",
                label="Products Gamma",
                symbol="γ_h",
                unit="-",
                param_type=float,
                default=None,
                description=(
                    f"Blank uses {HeiserPrattCycleAnalysis.DEFAULT_GAMMA_HOT}, also for other "
                    "fuels, where it is listed as assumed"
                ),
                min_value=1.0,
                placeholder=f"{HeiserPrattCycleAnalysis.DEFAULT_GAMMA_HOT}",
            ),
            SolverParam(
                name="fuel_lhv",
                label="Fuel Heating Value",
                symbol="LHV",
                unit="J/kg",
                param_type=float,
                default=None,
                description=(
                    "Blank uses the fuel table value for fuel_type. Required for fuels not in the table"
                ),
                min_value=0.0,
                placeholder="fuel table",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="mattingly_cycle",
        name="Parametric Ramjet Cycle (Mattingly)",
        discipline="PROPULSION",
        fidelity=MattinglyCycleAnalysis.fidelity,
        solver_cls=MattinglyCycleAnalysis,
        description=(
            "Mattingly's real-ramjet cycle per unit air mass flow: specific thrust, TSFC, "
            "specific impulse and efficiencies at one flight condition, and their trend with "
            "Mach. Engine size does not enter: use it to choose Mach and Tt4 before sizing."
        ),
        required_components_desc="One ramjet (RamjetEngine). Losses come from it or below.",
        headline_outputs=(
            ("specific_thrust", "N*s/kg", "Specific Thrust F/m0"),
            ("tsfc", "kg/(N*s)", "TSFC"),
            ("specific_impulse", "s", "Specific Impulse"),
            ("fuel_air_ratio", "-", "Fuel-Air Ratio"),
            ("overall_efficiency", "-", "Overall Efficiency"),
            ("thermal_efficiency", "-", "Thermal Efficiency"),
            ("propulsive_efficiency", "-", "Propulsive Efficiency"),
            ("pi_d", "-", "Inlet Recovery Used"),
            ("mach_exit", "-", "Exit Mach"),
            ("lossless_specific_thrust", "N*s/kg", "Lossless Specific Thrust"),
        ),
        parameters=(
            SolverParam(
                name="mach",
                label="Flight Mach",
                symbol="M",
                unit="-",
                param_type=float,
                default=None,
                description="Flight Mach number. Blank uses design_mach",
                min_value=0.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="altitude_m",
                label="Flight Altitude",
                symbol="h",
                unit="m",
                param_type=float,
                default=MattinglyCycleAnalysis.DEFAULT_ALTITUDE_M,
                description="ISA flight altitude above MSL",
                min_value=0.0,
                max_value=80000.0,
            ),
            SolverParam(
                name="tt4",
                label="Combustor Exit Temp",
                symbol="Tt₄",
                unit="K",
                param_type=float,
                default=None,
                description="Combustor-exit total temperature. Blank uses combustor_temp",
                min_value=0.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="pi_d_max",
                label="Diffuser pt Ratio",
                symbol="π_d,max",
                unit="-",
                param_type=float,
                default=None,
                description=(
                    "Diffuser ratio without shock losses; pi_d = pi_d_max x MIL-E-5007D term. "
                    "Blank derives it from inlet_recovery"
                ),
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{MattinglyCycleAnalysis.DEFAULT_PI_D_MAX}",
            ),
            SolverParam(
                name="pi_b",
                label="Combustor pt Ratio",
                symbol="π_b",
                unit="-",
                param_type=float,
                default=None,
                description="Combustor total-pressure ratio. Blank uses combustor_pressure_ratio",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{HeiserPrattCycleAnalysis.DEFAULT_PI_CC}",
            ),
            SolverParam(
                name="pi_n",
                label="Nozzle pt Ratio",
                symbol="π_n",
                unit="-",
                param_type=float,
                default=None,
                description="Nozzle total-pressure ratio. Blank uses nozzle_pressure_ratio",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{HeiserPrattCycleAnalysis.DEFAULT_PI_NOZZLE}",
            ),
            SolverParam(
                name="eta_b",
                label="Combustion Efficiency",
                symbol="η_b",
                unit="-",
                param_type=float,
                default=None,
                description="Fraction of fuel energy released. Blank uses combustion_efficiency",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{HeiserPrattCycleAnalysis.DEFAULT_ETA_B}",
            ),
            SolverParam(
                name="p0_over_p9",
                label="Exit Pressure Ratio",
                symbol="P0/P9",
                unit="-",
                param_type=float,
                default=1.0,
                description="Ambient over exit static pressure; 1 is a perfectly expanded nozzle",
                min_value=0.0,
            ),
            SolverParam(
                name="gamma_hot",
                label="Products Gamma",
                symbol="γ_t",
                unit="-",
                param_type=float,
                default=None,
                description=(
                    f"Blank uses {HeiserPrattCycleAnalysis.DEFAULT_GAMMA_HOT}, also for other "
                    "fuels, where it is listed as assumed"
                ),
                min_value=1.0,
                placeholder=f"{HeiserPrattCycleAnalysis.DEFAULT_GAMMA_HOT}",
            ),
            SolverParam(
                name="fuel_lhv",
                label="Fuel Heating Value",
                symbol="LHV",
                unit="J/kg",
                param_type=float,
                default=None,
                description=(
                    "Blank uses the fuel table value for fuel_type. Required for fuels not in the table"
                ),
                min_value=0.0,
                placeholder="fuel table",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="grzywka_nozzle",
        name="Combustor and Nozzle Sizing (Grzywka)",
        discipline="PROPULSION",
        fidelity=GrzywkaNozzleAnalysis.fidelity,
        solver_cls=GrzywkaNozzleAnalysis,
        description=(
            "Sizes the choked throat and the exit that fully expands the flow at one flight "
            "condition, with ideal, combustor-loss and real thrust (Grzywka stations 1-2-21-3). "
            "Put the sized diameters on the ramjet, then use Heiser & Pratt off design."
        ),
        required_components_desc=(
            "One ramjet (RamjetEngine), and a capture area or air flow set below unless the "
            "ramjet has nozzle_throat_diameter."
        ),
        headline_outputs=(
            ("thrust_real", "N", "Net Thrust (real)"),
            ("thrust_ideal", "N", "Ideal Thrust"),
            ("specific_impulse", "s", "Specific Impulse"),
            ("throat_diameter", "m", "Throat Diameter"),
            ("exit_diameter", "m", "Exit Diameter (full expansion)"),
            ("area_ratio", "-", "Area Ratio A3/A21"),
            ("mdot_air", "kg/s", "Air Mass Flow"),
            ("capture_area", "m^2", "Capture Area"),
            ("fuel_air_ratio", "-", "Fuel-Air Ratio"),
            ("mach_exit", "-", "Exit Mach"),
        ),
        parameters=(
            SolverParam(
                name="mach",
                label="Flight Mach",
                symbol="M",
                unit="-",
                param_type=float,
                default=None,
                description="Flight Mach number (> 1). Blank uses design_mach",
                min_value=1.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="altitude_m",
                label="Flight Altitude",
                symbol="h",
                unit="m",
                param_type=float,
                default=GrzywkaNozzleAnalysis.DEFAULT_ALTITUDE_M,
                description="ISA flight altitude above MSL",
                min_value=0.0,
                max_value=80000.0,
            ),
            SolverParam(
                name="tt4",
                label="Combustor Exit Temp",
                symbol="Tt₄",
                unit="K",
                param_type=float,
                default=None,
                description="Combustor-exit total temperature. Blank uses combustor_temp",
                min_value=0.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="capture_area",
                label="Capture Area",
                symbol="A_c",
                unit="m^2",
                param_type=float,
                default=None,
                description=(
                    "Inlet capture area, full capture. Blank uses the inlet capture area, "
                    "then the TOML throat"
                ),
                min_value=0.0,
                placeholder="inlet or throat",
            ),
            SolverParam(
                name="mdot_air",
                label="Air Mass Flow",
                symbol="ṁ_air",
                unit="kg/s",
                param_type=float,
                default=None,
                description="Air mass flow instead of a capture area. Blank uses the TOML throat",
                min_value=0.0,
                placeholder="throat",
            ),
            SolverParam(
                name="eta_inlet",
                label="Inlet Recovery",
                symbol="η_i",
                unit="-",
                param_type=float,
                default=None,
                description="Inlet total-pressure recovery. Blank uses inlet_recovery",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{HeiserPrattCycleAnalysis.DEFAULT_ETA_INLET}",
            ),
            SolverParam(
                name="pi_cc",
                label="Combustor pt Ratio",
                symbol="π_cc",
                unit="-",
                param_type=float,
                default=None,
                description="Combustor total-pressure ratio. Blank uses combustor_pressure_ratio",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{HeiserPrattCycleAnalysis.DEFAULT_PI_CC}",
            ),
            SolverParam(
                name="pi_nozzle",
                label="Nozzle pt Ratio",
                symbol="π_n",
                unit="-",
                param_type=float,
                default=None,
                description="Nozzle total-pressure ratio. Blank uses nozzle_pressure_ratio",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{HeiserPrattCycleAnalysis.DEFAULT_PI_NOZZLE}",
            ),
            SolverParam(
                name="eta_b",
                label="Combustion Efficiency",
                symbol="η_b",
                unit="-",
                param_type=float,
                default=None,
                description="Fraction of fuel energy released. Blank uses combustion_efficiency",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{HeiserPrattCycleAnalysis.DEFAULT_ETA_B}",
            ),
            SolverParam(
                name="gamma_hot",
                label="Products Gamma",
                symbol="γ_t",
                unit="-",
                param_type=float,
                default=None,
                description=(
                    f"Blank uses {HeiserPrattCycleAnalysis.DEFAULT_GAMMA_HOT}, also for other "
                    "fuels, where it is listed as assumed"
                ),
                min_value=1.0,
                placeholder=f"{HeiserPrattCycleAnalysis.DEFAULT_GAMMA_HOT}",
            ),
            SolverParam(
                name="fuel_lhv",
                label="Fuel Heating Value",
                symbol="LHV",
                unit="J/kg",
                param_type=float,
                default=None,
                description=(
                    "Blank uses the fuel table value for fuel_type. Required for fuels not in the table"
                ),
                min_value=0.0,
                placeholder="fuel table",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="conical_inlet",
        name="Conical Spike Inlet (Taylor-Maccoll)",
        discipline="PROPULSION",
        fidelity=ConicalInletAnalysis.fidelity,
        solver_cls=ConicalInletAnalysis,
        description=(
            "Total-pressure recovery of a single-cone external-compression inlet: Taylor-Maccoll "
            "conical shock, terminal normal shock and subsonic-diffuser loss, compared with "
            "MIL-E-5007D. Feeds inlet_recovery of the ramjet cycle."
        ),
        required_components_desc=(
            "One ramjet (RamjetEngine) with spike_half_angle, or a spike half-angle set below."
        ),
        headline_outputs=(
            ("recovery", "-", "Total-Pressure Recovery pt2/pt0"),
            ("mil_e_5007d_recovery", "-", "MIL-E-5007D Reference"),
            ("recovery_margin", "-", "Margin to Reference"),
            ("shock_angle", "deg", "Conical Shock Angle"),
            ("mach_behind_shock", "-", "Mach Behind Conical Shock"),
            ("max_attached_half_angle", "deg", "Max Attached Spike Half-Angle"),
            ("cone_half_angle", "deg", "Spike Half-Angle"),
        ),
        parameters=(
            SolverParam(
                name="mach",
                label="Flight Mach",
                symbol="M",
                unit="-",
                param_type=float,
                default=None,
                description="Flight Mach number (> 1). Blank uses design_mach",
                min_value=1.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="cone_half_angle_deg",
                label="Spike Half-Angle",
                symbol="θ_c",
                unit="deg",
                param_type=float,
                default=None,
                description=(
                    "External cone half-angle. Blank uses spike_half_angle, then the inlet "
                    "spike dimensions"
                ),
                min_value=0.0,
                max_value=90.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="pi_diffuser",
                label="Diffuser pt Ratio",
                symbol="π_d",
                unit="-",
                param_type=float,
                default=None,
                description=(
                    "Subsonic-diffuser total-pressure ratio. Blank uses the inlet "
                    "diffuser_pressure_ratio"
                ),
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{ConicalInletAnalysis.DEFAULT_PI_DIFFUSER}",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="multi_shock_inlet",
        name="Multi-Ramp Inlet (Oblique Shocks)",
        discipline="PROPULSION",
        fidelity=MultiShockInletAnalysis.fidelity,
        solver_cls=MultiShockInletAnalysis,
        description=(
            "Total-pressure recovery of an external-compression inlet with several oblique "
            "shocks, a terminal normal shock and a diffuser. Without given ramp angles it finds "
            "the Oswatitsch optimum (equal normal Mach). Also shows how many shocks reach "
            "MIL-E-5007D."
        ),
        required_components_desc="One ramjet (RamjetEngine) for the design Mach, or a Mach set below.",
        headline_outputs=(
            ("recovery", "-", "Total-Pressure Recovery pt2/pt0"),
            ("mil_e_5007d_recovery", "-", "MIL-E-5007D Reference"),
            ("recovery_margin", "-", "Margin to Reference"),
            ("total_turning", "deg", "Total Ramp Turning"),
            ("mach_before_normal", "-", "Mach Before Normal Shock"),
        ),
        parameters=(
            SolverParam(
                name="mach",
                label="Flight Mach",
                symbol="M",
                unit="-",
                param_type=float,
                default=None,
                description="Flight Mach number (> 1). Blank uses design_mach",
                min_value=1.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="n_oblique_shocks",
                label="Oblique Shocks",
                symbol="n",
                unit="-",
                param_type=int,
                default=None,
                description=(
                    "Number of ramps for the optimum schedule. Blank uses the TOML ramp count, "
                    "else the default"
                ),
                min_value=0,
                max_value=MultiShockInletAnalysis.MAX_N_OBLIQUE,
                placeholder=f"TOML/{MultiShockInletAnalysis.DEFAULT_N_OBLIQUE}",
            ),
            SolverParam(
                name="deflections_deg",
                label="Ramp Angles",
                symbol="θ_i",
                unit="deg",
                param_type=tuple,
                default=None,
                description=(
                    "Comma-separated ramp increments, e.g. 7.6, 8.5. Blank uses the TOML ramp "
                    "angles, else the optimum"
                ),
                min_value=0.0,
                max_value=45.0,
                placeholder="TOML/optimum",
            ),
            SolverParam(
                name="pi_diffuser",
                label="Diffuser pt Ratio",
                symbol="π_d",
                unit="-",
                param_type=float,
                default=None,
                description=(
                    "Subsonic-diffuser total-pressure ratio. Blank uses the inlet "
                    "diffuser_pressure_ratio"
                ),
                min_value=0.0,
                max_value=1.0,
                placeholder=f"TOML/{MultiShockInletAnalysis.DEFAULT_PI_DIFFUSER}",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="xfoil_polar",
        name="XFOIL Section Polar",
        discipline="AERODYNAMICS",
        fidelity=XFOILAnalysis.fidelity,
        solver_cls=XFOILAnalysis,
        description=(
            "Viscous 2-D polar of the section of one wing or fin set with XFOIL: lift, drag "
            "and moment against angle of attack at the Reynolds number of the surface's mean "
            "chord. Also runs the section at other Reynolds numbers. A finite surface has a "
            "lower lift slope and adds induced drag."
        ),
        required_components_desc=(
            "A wing (Wings) or fin set (Fins with chord_root and chord_tip), an airfoil on it "
            "or set below, and the xfoil executable on PATH."
        ),
        headline_outputs=(
            ("cl_max", "-", "Max Lift Coefficient CLmax"),
            ("alpha_cl_max", "deg", "Angle at CLmax"),
            ("max_lift_to_drag", "-", "Max Lift-to-Drag (L/D)max"),
            ("alpha_max_lift_to_drag", "deg", "Angle at (L/D)max"),
            ("cd_min", "-", "Min Drag Coefficient"),
            ("cl_alpha", "1/rad", "Lift Slope"),
            ("alpha_zero_lift", "deg", "Zero-Lift Angle"),
            ("cm_zero_lift", "-", "Pitching Moment at Zero Lift"),
            ("reynolds", "-", "Reynolds Number"),
            ("velocity", "m/s", "Flight Speed"),
            ("chord", "m", "Chord"),
            ("thickness_to_chord", "-", "Thickness t/c"),
            ("surface", "-", "Surface"),
            ("airfoil", "-", "Airfoil"),
            ("n_converged", "-", "Converged Angles"),
        ),
        parameters=(
            SolverParam(
                name="surface",
                label="Surface",
                symbol="surf",
                unit="",
                param_type=str,
                default=None,
                description="Wing or fin set to analyse. The list shows each one's airfoil",
                placeholder="only one",
                choices=aero_surface_choices,
                preselect=True,
            ),
            SolverParam(
                name="airfoil",
                label="Airfoil",
                symbol="foil",
                unit="",
                param_type=str,
                default=None,
                description=(
                    "Blank uses the surface's airfoil; pick one for a surface without. "
                    "Lists NACA sections and .dat files in Hangar/airfoils"
                ),
                placeholder="surface's own",
                choices=airfoil_choices,
            ),
            SolverParam(
                name="mach",
                label="Flight Mach",
                symbol="M",
                unit="-",
                param_type=float,
                default=XFOILAnalysis.DEFAULT_MACH,
                description="Flight Mach number; 0.06 is 20 m/s at sea level",
                min_value=0.0,
                max_value=XFOILAnalysis.MAX_MACH,
            ),
            SolverParam(
                name="altitude_m",
                label="Flight Altitude",
                symbol="h",
                unit="m",
                param_type=float,
                default=XFOILAnalysis.DEFAULT_ALTITUDE_M,
                description="ISA flight altitude above MSL",
                min_value=0.0,
                max_value=80000.0,
            ),
            SolverParam(
                name="alpha_start_deg",
                label="First Angle",
                symbol="α₁",
                unit="deg",
                param_type=float,
                default=XFOILAnalysis.DEFAULT_ALPHA_START_DEG,
                description="First angle of attack of the sweep",
                min_value=-XFOILAnalysis.MAX_ALPHA_DEG,
                max_value=XFOILAnalysis.MAX_ALPHA_DEG,
            ),
            SolverParam(
                name="alpha_end_deg",
                label="Last Angle",
                symbol="α₂",
                unit="deg",
                param_type=float,
                default=XFOILAnalysis.DEFAULT_ALPHA_END_DEG,
                description="Last angle of attack; past stall to find CLmax",
                min_value=-XFOILAnalysis.MAX_ALPHA_DEG,
                max_value=XFOILAnalysis.MAX_ALPHA_DEG,
            ),
            SolverParam(
                name="alpha_step_deg",
                label="Angle Step",
                symbol="Δα",
                unit="deg",
                param_type=float,
                default=XFOILAnalysis.DEFAULT_ALPHA_STEP_DEG,
                description="Step between angles; small steps help XFOIL converge",
                min_value=0.05,
                max_value=5.0,
            ),
            SolverParam(
                name="n_crit",
                label="Transition Ncrit",
                symbol="Ncrit",
                unit="-",
                param_type=float,
                default=XFOILAnalysis.DEFAULT_N_CRIT,
                description="e^n transition exponent: 9 average wind tunnel, 11-13 clean free flight, 4-8 turbulent air",
                min_value=0.1,
                max_value=20.0,
            ),
            SolverParam(
                name="chord",
                label="Chord",
                symbol="c",
                unit="m",
                param_type=float,
                default=None,
                description="Chord of the Reynolds number. Blank uses the mean aerodynamic chord",
                min_value=0.0,
                placeholder="MAC",
            ),
            SolverParam(
                name="reynolds",
                label="Reynolds Number",
                symbol="Re",
                unit="-",
                param_type=float,
                default=None,
                description="Set for a wind tunnel case. Blank uses chord, Mach and altitude",
                min_value=XFOILAnalysis.MIN_REYNOLDS,
                placeholder="flight",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="drag_buildup",
        name="Subsonic Drag Buildup",
        discipline="AERODYNAMICS",
        fidelity=DragBuildupAnalysis.fidelity,
        solver_cls=DragBuildupAnalysis,
        description=(
            "Drag polar of an aircraft: flat plate friction with form factors on the exposed "
            "surface of every body, wing and fin set, base drag, the drag areas of the equipment "
            "and an estimate of the induced drag. Lists the drag of every part. Mach below 0.6."
        ),
        required_components_desc=(
            "One axisymmetric body (AxisymmetricBody) and a wing with is_reference and "
            "root_le_from_nose. A total mass gives the default speed."
        ),
        headline_outputs=(
            ("cd0", "-", "Zero-Lift Drag Coefficient"),
            ("induced_factor", "-", "Induced Drag Factor K"),
            ("oswald_efficiency", "-", "Oswald Efficiency"),
            ("max_lift_to_drag", "-", "Best Lift-to-Drag Ratio"),
            ("cl_best_glide", "-", "CL of the Best Glide"),
            ("lift_to_drag", "-", "Lift-to-Drag Ratio in Level Flight"),
            ("velocity", "m/s", "Airspeed"),
            ("wetted_area", "m^2", "Wetted Area"),
        ),
        parameters=(
            SolverParam(
                name="velocity",
                label="Airspeed",
                symbol="V",
                unit="m/s",
                param_type=float,
                default=None,
                description="Blank uses the speed of level flight at a lift coefficient of 0.5",
                min_value=1e-3,
                placeholder="from the mass",
            ),
            SolverParam(
                name="altitude_m",
                label="Altitude",
                symbol="h",
                unit="m",
                param_type=float,
                default=DragBuildupAnalysis.DEFAULT_ALTITUDE_M,
                description="ISA altitude of the density and viscosity",
                min_value=0.0,
                max_value=20000.0,
            ),
            *_drag_params(),
            _body_param("Main body, if several are at the origin"),
        ),
    ),
    SolverDescriptor(
        solver_id="avl_vortex_lattice",
        name="AVL Vortex Lattice",
        discipline="AERODYNAMICS",
        fidelity=AVLAnalysis.fidelity,
        solver_cls=AVLAnalysis,
        description=(
            "Builds an AVL model of the body, fins and placed wings and solves it with the "
            "vortex-lattice method (OptVL) over a sweep of angles of attack. Gives lift and "
            "moment slopes, the neutral point and static margin, damping and control "
            "derivatives, and pictures of the lattice and its loading. Subsonic: Mach below 0.6."
        ),
        required_components_desc=(
            "One axisymmetric body (AxisymmetricBody) with nose_length. Fins need chord_root "
            "and chord_tip; wings need root_le_from_nose to be modeled."
        ),
        headline_outputs=(
            ("static_margin", "-", "Static Margin over Reference Length"),
            ("neutral_point", "m", "Neutral Point from Nose"),
            ("moment_origin_x", "m", "Moment Reference from Nose"),
            ("cl_alpha", "1/rad", "Lift Slope CLα"),
            ("cm_alpha", "1/rad", "Pitching Moment Slope Cmα"),
            ("yaw_beta", "1/rad", "Yaw Stiffness Cnβ"),
            ("pitch_damping", "1/rad", "Pitch Damping Cmq"),
            ("roll_damping", "1/rad", "Roll Damping Clp"),
            ("cl_design", "-", "CL at the Design Angle"),
            ("cd_induced_design", "-", "Induced Drag at the Design Angle"),
            ("span_efficiency", "-", "Span Efficiency at the Design Angle"),
            ("alpha_trim", "deg", "Trim Angle"),
            ("n_vortices", "-", "Vortices"),
        ),
        parameters=(
            SolverParam(
                name="mach",
                label="Mach Number",
                symbol="M",
                unit="-",
                param_type=float,
                default=AVLAnalysis.DEFAULT_MACH,
                description="Freestream Mach number for the Prandtl-Glauert correction, below 0.6",
                min_value=0.0,
                max_value=AVLAnalysis.MAX_MACH - 1e-6,
            ),
            SolverParam(
                name="alpha_list_deg",
                label="Angles of Attack",
                symbol="α",
                unit="deg",
                param_type=tuple,
                default=AVLAnalysis.DEFAULT_ALPHA_LIST_DEG,
                description="Comma-separated angles of the sweep",
                min_value=-AVLAnalysis.MAX_ALPHA_DEG,
                max_value=AVLAnalysis.MAX_ALPHA_DEG,
            ),
            SolverParam(
                name="alpha_design_deg",
                label="Design Angle",
                symbol="α_d",
                unit="deg",
                param_type=float,
                default=AVLAnalysis.DEFAULT_ALPHA_DESIGN_DEG,
                description="Angle of the derivatives and the loading picture",
                min_value=-AVLAnalysis.MAX_ALPHA_DEG,
                max_value=AVLAnalysis.MAX_ALPHA_DEG,
            ),
            SolverParam(
                name="include_body",
                label="Model the Body",
                symbol="body",
                unit="bool",
                param_type=bool,
                default=True,
                description="Slender-body source line for nose lift and the body's moment",
            ),
            SolverParam(
                name="carry_through",
                label="Fins through the Body",
                symbol="carry",
                unit="bool",
                param_type=bool,
                default=True,
                description="Fins continue inside the body to the axis, for the lift it carries",
            ),
            SolverParam(
                name="fin_roll_deg",
                label="Fin Roll",
                symbol="φ",
                unit="deg",
                param_type=float,
                default=None,
                description="First fin of every set from straight up. Blank: a cross for an even set",
                min_value=-360.0,
                max_value=360.0,
                placeholder="auto",
            ),
            SolverParam(
                name="chordwise_vortices",
                label="Chordwise Vortices",
                symbol="N_c",
                unit="-",
                param_type=int,
                default=AVLAnalysis.DEFAULT_CHORDWISE_VORTICES,
                description="Vortices along the chord of every surface",
                min_value=1,
                max_value=AVLAnalysis.MAX_CHORDWISE_VORTICES,
            ),
            SolverParam(
                name="spanwise_vortices",
                label="Spanwise Vortices",
                symbol="N_s",
                unit="-",
                param_type=int,
                default=AVLAnalysis.DEFAULT_SPANWISE_VORTICES,
                description="Vortices along the longest fin or wing half; shorter ones get fewer",
                min_value=4,
                max_value=AVLAnalysis.MAX_SPANWISE_VORTICES,
            ),
            SolverParam(
                name="ref_area",
                label="Reference Area",
                symbol="S_ref",
                unit="m^2",
                param_type=float,
                default=None,
                description="Blank uses the reference wing or the body's frontal area",
                min_value=1e-9,
                placeholder="vehicle",
            ),
            SolverParam(
                name="ref_length",
                label="Reference Length",
                symbol="c_ref",
                unit="m",
                param_type=float,
                default=None,
                description="Chord of the pitching moment; blank uses the reference wing or the body diameter",
                min_value=1e-9,
                placeholder="vehicle",
            ),
            SolverParam(
                name="ref_span",
                label="Reference Span",
                symbol="b_ref",
                unit="m",
                param_type=float,
                default=None,
                description="Span of the roll and yaw moments; blank uses the reference wing or the reference length",
                min_value=1e-9,
                placeholder="vehicle",
            ),
            SolverParam(
                name="cg_from_nose",
                label="Moment Reference",
                symbol="x_ref",
                unit="m",
                param_type=float,
                default=None,
                description="Moment point from the nose tip, e.g. the CG. Blank uses mass_properties",
                min_value=0.0,
                placeholder="TOML",
            ),
            _body_param("Body to model, if the vehicle has several"),
        ),
    ),
    SolverDescriptor(
        solver_id="su2_decks",
        name="SU2 Config Decks",
        discipline="AERODYNAMICS",
        fidelity=SU2ConfigGeneration.fidelity,
        solver_cls=SU2ConfigGeneration,
        description=(
            "Writes one SU2 deck per Mach number and angle of attack for Euler, laminar or RANS "
            "flow, with the ISA freestream and the body's frontal area and diameter as references. Decks only: "
            "mesh the vehicle with the Gmsh mesher and run SU2_CFD on each deck yourself."
        ),
        required_components_desc=(
            "One axisymmetric body (AxisymmetricBody), or a reference area and length set below."
        ),
        headline_outputs=(
            ("n_configs", "-", "Decks Written"),
            ("ref_area", "m^2", "Reference Area"),
            ("ref_length", "m", "Reference Length"),
            ("moment_origin_x", "m", "Moment Reference from Nose"),
            ("freestream_pressure", "Pa", "Freestream Pressure"),
            ("freestream_temperature", "K", "Freestream Temperature"),
            ("freestream_density", "kg/m^3", "Freestream Density"),
            ("mesh_filename", "-", "Mesh File Expected"),
        ),
        parameters=(
            *_FLOW_MODEL_PARAMS,
            SolverParam(
                name="mach_list",
                label="Mach Numbers",
                symbol="M",
                unit="-",
                param_type=tuple,
                default=SU2ConfigGeneration.DEFAULT_MACH_LIST,
                description="Comma-separated freestream Mach numbers",
                min_value=0.01,
                max_value=10.0,
            ),
            SolverParam(
                name="alpha_list_deg",
                label="Angles of Attack",
                symbol="α",
                unit="deg",
                param_type=tuple,
                default=SU2ConfigGeneration.DEFAULT_ALPHA_LIST_DEG,
                description="Comma-separated angles; every Mach gets every angle",
                min_value=-30.0,
                max_value=30.0,
            ),
            SolverParam(
                name="altitude_m",
                label="Altitude",
                symbol="h",
                unit="m",
                param_type=float,
                default=SU2ConfigGeneration.DEFAULT_ALTITUDE_M,
                description="ISA altitude of the freestream pressure and temperature",
                min_value=0.0,
                max_value=80000.0,
            ),
            SolverParam(
                name="domain",
                label="Mesh Domain",
                symbol="dom",
                unit="",
                param_type=str,
                default=SU2ConfigGeneration.DEFAULT_DOMAIN,
                description="Half or full model mesh; auto decides as the mesher does",
                choices=mesh_domain_choices,
                preselect=True,
            ),
            _body_param("Body of the references, if the vehicle has several"),
            SolverParam(
                name="ref_area",
                label="Reference Area",
                symbol="A_ref",
                unit="m^2",
                param_type=float,
                default=None,
                description="Force reference. Blank uses the reference wing or the body frontal area",
                min_value=0.0,
                placeholder="vehicle",
            ),
            SolverParam(
                name="ref_length",
                label="Reference Length",
                symbol="L_ref",
                unit="m",
                param_type=float,
                default=None,
                description="Moment reference. Blank uses the reference wing's mean chord or the body diameter",
                min_value=0.0,
                placeholder="vehicle",
            ),
            SolverParam(
                name="cg_from_nose",
                label="Moment Reference",
                symbol="x_ref",
                unit="m",
                param_type=float,
                default=None,
                description="Moment point from the nose tip. Blank uses the vehicle CG",
                min_value=0.0,
                placeholder="TOML",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="su2",
        name="SU2 Flow",
        discipline="AERODYNAMICS",
        fidelity=SU2Analysis.fidelity,
        solver_cls=SU2Analysis,
        description=(
            "Meshes the vehicle (or takes a saved mesh), runs SU2 at every Mach number and angle "
            "of attack with the flow model you pick, and reads back drag, lift and pitching "
            "moment, and the skin friction of viscous flow. Fits the normal-force slope and the "
            "aerodynamic center per Mach number."
        ),
        required_components_desc=(
            "SU2_CFD v8 on PATH. One axisymmetric body with nose_length, as for the Gmsh mesher, "
            "or a saved mesh."
        ),
        headline_outputs=(
            ("cd0", "-", "Drag Coefficient near 0 deg"),
            ("cd0_forebody", "-", "Drag Coefficient without Base"),
            ("cd0_pressure", "-", "Pressure Drag Coefficient"),
            ("cd0_friction", "-", "Friction Drag Coefficient"),
            ("cn_alpha", "1/rad", "Normal-Force Slope"),
            ("x_ac", "m", "Aerodynamic Center from Nose"),
            ("moment_origin_x", "m", "Moment Reference from Nose"),
            ("n_converged", "-", "Converged Cases"),
            ("flow_model", "-", "Flow Model"),
            ("turbulence_model", "-", "Turbulence Model"),
            ("reynolds", "-", "Reynolds Number"),
            ("n_tetrahedra", "-", "Tetrahedra"),
            ("n_prisms", "-", "Boundary-Layer Cells"),
        ),
        parameters=(
            *_FLOW_MODEL_PARAMS,
            SolverParam(
                name="mach_list",
                label="Mach Numbers",
                symbol="M",
                unit="-",
                param_type=tuple,
                default=SU2Analysis.DEFAULT_MACH_LIST,
                description="Comma-separated freestream Mach numbers, 0.3 to 10",
                min_value=SU2Analysis.MIN_MACH,
                max_value=SU2Analysis.MAX_MACH,
            ),
            SolverParam(
                name="alpha_list_deg",
                label="Angles of Attack",
                symbol="α",
                unit="deg",
                param_type=tuple,
                default=SU2Analysis.DEFAULT_ALPHA_LIST_DEG,
                description="Comma-separated; two or more give the normal-force slope",
                min_value=-30.0,
                max_value=30.0,
            ),
            SolverParam(
                name="altitude_m",
                label="Altitude",
                symbol="h",
                unit="m",
                param_type=float,
                default=SU2Analysis.DEFAULT_ALTITUDE_M,
                description="ISA altitude of the freestream",
                min_value=0.0,
                max_value=80000.0,
            ),
            SolverParam(
                name="mesh_file",
                label="Mesh",
                symbol="mesh",
                unit="",
                param_type=str,
                default=None,
                description="A mesh saved by the Gmsh mesher. Blank meshes the vehicle first",
                placeholder="mesh now",
                choices=mesh_file_choices,
            ),
            SolverParam(
                name="cells_per_diameter",
                label="Cells per Diameter",
                symbol="N",
                unit="-",
                param_type=int,
                default=SU2Analysis.DEFAULT_CELLS_PER_DIAMETER,
                description="Resolution of a new mesh (12 coarse, 16 medium, 24 fine)",
                min_value=GmshMeshAnalysis.MIN_CELLS_PER_DIAMETER,
                max_value=GmshMeshAnalysis.MAX_CELLS_PER_DIAMETER,
            ),
            SolverParam(
                name="surfaces",
                label="Surfaces",
                symbol="surf",
                unit="",
                param_type=str,
                default=None,
                description="Lifting surfaces of a new mesh. Blank takes every placed one",
                placeholder="all placed",
                choices=mesh_surface_choices,
            ),
            SolverParam(
                name="fin_thickness_ratio",
                label="Fin Thickness Ratio",
                symbol="t/c",
                unit="-",
                param_type=float,
                default=GmshMeshAnalysis.DEFAULT_FIN_THICKNESS_RATIO,
                description="Double wedge for fins without airfoil or thickness_ratio in the TOML",
                min_value=0.005,
                max_value=0.49,
            ),
            *_LAYER_PARAMS,
            SolverParam(
                name="iterations",
                label="Iteration Limit",
                symbol="N_it",
                unit="-",
                param_type=int,
                default=SU2Analysis.DEFAULT_ITERATIONS,
                description="Per case; a case stops earlier when it has converged",
                min_value=10,
                max_value=SU2Analysis.MAX_ITERATIONS,
            ),
            SolverParam(
                name="threads",
                label="Threads",
                symbol="thr",
                unit="-",
                param_type=int,
                default=None,
                description="Processor threads for SU2. Blank uses half of them",
                min_value=1,
                placeholder="half",
            ),
            SolverParam(
                name="cg_from_nose",
                label="Moment Reference",
                symbol="x_ref",
                unit="m",
                param_type=float,
                default=None,
                description="Moment point from the nose tip, e.g. the CG. Blank uses mass_properties",
                min_value=0.0,
                placeholder="TOML",
            ),
            _body_param("Body to mesh and of the references, if the vehicle has several"),
        ),
    ),
    SolverDescriptor(
        solver_id="gmsh_euler_mesh",
        name="Gmsh Flow Mesh",
        discipline="AIRFRAME",
        fidelity=GmshMeshAnalysis.fidelity,
        solver_cls=GmshMeshAnalysis,
        description=(
            "Builds the body, fins and wings from the vehicle as one solid and fills the air "
            "around it with tetrahedra, and with thin prisms on the walls for viscous flow if "
            "you ask for boundary layers. Saves the mesh in SU2 format with the markers the SU2 "
            "decks use, and a STEP file of the vehicle."
        ),
        required_components_desc=(
            "One axisymmetric body (AxisymmetricBody) with nose_length. Fins need chord_root and "
            "chord_tip; wings need root_le_from_nose to be meshed."
        ),
        headline_outputs=(
            ("n_tetrahedra", "-", "Tetrahedra"),
            ("n_prisms", "-", "Boundary-Layer Cells"),
            ("first_layer_height", "m", "First Cell Height"),
            ("layer_height", "m", "Height of All Layers"),
            ("n_nodes", "-", "Nodes"),
            ("n_wall_triangles", "-", "Triangles on the Vehicle"),
            ("min_quality", "-", "Worst Cell Quality"),
            ("wetted_area", "m^2", "Wetted Area"),
            ("base_area", "m^2", "Base Area"),
            ("volume", "m^3", "Vehicle Volume"),
            ("farfield_radius", "m", "Far-Field Radius"),
        ),
        parameters=(
            SolverParam(
                name="cells_per_diameter",
                label="Cells per Diameter",
                symbol="N",
                unit="-",
                param_type=int,
                default=GmshMeshAnalysis.DEFAULT_CELLS_PER_DIAMETER,
                description="Cells across the body; sets the whole mesh (12 coarse, 16 medium, 24 fine)",
                min_value=GmshMeshAnalysis.MIN_CELLS_PER_DIAMETER,
                max_value=GmshMeshAnalysis.MAX_CELLS_PER_DIAMETER,
            ),
            SolverParam(
                name="surfaces",
                label="Surfaces",
                symbol="surf",
                unit="",
                param_type=str,
                default=None,
                description="Lifting surfaces to mesh. Blank takes every placed one; bare mode takes a list",
                placeholder="all placed",
                choices=mesh_surface_choices,
            ),
            SolverParam(
                name="domain",
                label="Domain",
                symbol="dom",
                unit="",
                param_type=str,
                default=GmshMeshAnalysis.DEFAULT_DOMAIN,
                description="A half vehicle needs half the cells but allows no sideslip",
                choices=mesh_domain_choices,
                preselect=True,
            ),
            SolverParam(
                name="boundary_layers",
                label="Boundary Layers",
                symbol="BL",
                unit="bool",
                param_type=bool,
                default=False,
                description="Thin prisms on the walls, which viscous flow needs. Set the values below",
            ),
            SolverParam(
                name="fin_roll_deg",
                label="Fin Roll",
                symbol="φ",
                unit="deg",
                param_type=float,
                default=None,
                description="First fin of every set from straight up. Blank: a cross for an even set",
                min_value=-360.0,
                max_value=360.0,
                placeholder="auto",
            ),
            SolverParam(
                name="fin_thickness_ratio",
                label="Fin Thickness Ratio",
                symbol="t/c",
                unit="-",
                param_type=float,
                default=GmshMeshAnalysis.DEFAULT_FIN_THICKNESS_RATIO,
                description="Double wedge for fins without airfoil or thickness_ratio in the TOML",
                min_value=0.005,
                max_value=0.49,
            ),
            SolverParam(
                name="farfield_lengths",
                label="Far-Field Radius",
                symbol="R_far",
                unit="L",
                param_type=float,
                default=GmshMeshAnalysis.DEFAULT_FARFIELD_LENGTHS,
                description="Radius of the far field in body lengths",
                min_value=GmshMeshAnalysis.MIN_FARFIELD_LENGTHS,
                max_value=100.0,
            ),
            SolverParam(
                name="mach",
                label="Layer Mach Number",
                symbol="M",
                unit="-",
                param_type=float,
                default=GmshMeshAnalysis.DEFAULT_MACH,
                description="Highest Mach number of the flow, which sizes the first cell",
                min_value=0.01,
                max_value=10.0,
            ),
            SolverParam(
                name="altitude_m",
                label="Layer Altitude",
                symbol="h",
                unit="m",
                param_type=float,
                default=GmshMeshAnalysis.DEFAULT_ALTITUDE_M,
                description="ISA altitude of the flow, which sizes the first cell",
                min_value=0.0,
                max_value=80000.0,
            ),
            *_LAYER_PARAMS,
            _body_param("Body to mesh, if the vehicle has several"),
        ),
    ),
    SolverDescriptor(
        solver_id="gmsh_step_slicer",
        name="STEP Cross-Section Slicer",
        discipline="AIRFRAME",
        fidelity=GmshSliceAnalysis.fidelity,
        solver_cls=GmshSliceAnalysis,
        description=(
            "Cuts a STEP model of the vehicle with planes along its axis and measures each "
            "section: material area, area inside the outline, and largest radius. Compares "
            "the model's length, diameter and span with the vehicle."
        ),
        required_components_desc=(
            "A STEP file with solid bodies in Hangar/geometry (or any Hangar folder)."
        ),
        headline_outputs=(
            ("length", "m", "Length"),
            ("max_radius", "m", "Largest Radius"),
            ("equivalent_diameter", "m", "Largest Equivalent Diameter"),
            ("max_outline_area", "m^2", "Largest Section Area"),
            ("volume", "m^3", "Material Volume"),
            ("outline_volume", "m^3", "Outline Volume"),
            ("n_solids", "-", "Solids"),
        ),
        parameters=(
            SolverParam(
                name="step_file",
                label="STEP File",
                symbol="file",
                unit="",
                param_type=str,
                default=None,
                description="STEP model in the Hangar, or saved by a mesher run of this vehicle",
                placeholder="none found",
                choices=step_file_choices,
                preselect=True,
            ),
            SolverParam(
                name="axis",
                label="Vehicle Axis",
                symbol="axis",
                unit="",
                param_type=str,
                default=GmshSliceAnalysis.DEFAULT_AXIS,
                description="CAD axis that runs along the vehicle",
                choices=slice_axis_choices,
                preselect=True,
            ),
            SolverParam(
                name="reverse",
                label="Nose at Positive End",
                symbol="rev",
                unit="bool",
                param_type=bool,
                default=False,
                description="Set if the CAD axis points from the tail to the nose",
            ),
            SolverParam(
                name="n_stations",
                label="Stations",
                symbol="N",
                unit="-",
                param_type=int,
                default=GmshSliceAnalysis.DEFAULT_N_STATIONS,
                description="Number of sections along the model",
                min_value=2,
                max_value=GmshSliceAnalysis.MAX_STATIONS,
            ),
            SolverParam(
                name="tolerance",
                label="Tolerance",
                symbol="tol",
                unit="-",
                param_type=float,
                default=GmshSliceAnalysis.DEFAULT_TOLERANCE,
                description="Relative difference from the vehicle that is still accepted",
                min_value=0.001,
                max_value=0.999,
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="openvsp_model",
        name="OpenVSP Model",
        discipline="AIRFRAME",
        fidelity=OpenVSPExporter.fidelity,
        solver_cls=OpenVSPExporter,
        description=(
            "Writes an OpenVSP script of the body, fins and placed wings, from the same shape as "
            "the Gmsh mesher. With OpenVSP installed it builds the model (.vsp3), checks its "
            "volume against YAADO's shape and draws it. Open the .vsp3 in OpenVSP to edit the "
            "vehicle or analyse it there."
        ),
        required_components_desc=(
            "One axisymmetric body (AxisymmetricBody) with nose_length. Fins need chord_root and "
            "chord_tip; wings need root_le_from_nose. OpenVSP's vspscript on PATH builds the "
            "model; without it only the script is written."
        ),
        headline_outputs=(
            ("n_geoms", "-", "OpenVSP Geoms"),
            ("volume", "m^3", "Volume in OpenVSP"),
            ("expected_volume", "m^3", "Volume of YAADO's Shape"),
            ("volume_error", "-", "Volume Difference"),
            ("wetted_area", "m^2", "Wetted Area"),
            ("openvsp_version", "-", "OpenVSP Version"),
            ("model_file", "-", "Model File"),
            ("script_file", "-", "Script File"),
        ),
        parameters=(
            SolverParam(
                name="build_model",
                label="Build the Model",
                symbol="build",
                unit="bool",
                param_type=bool,
                default=True,
                description="Run OpenVSP to build the .vsp3, if it is installed",
            ),
            SolverParam(
                name="surfaces",
                label="Surfaces",
                symbol="surf",
                unit="",
                param_type=str,
                default=None,
                description="Lifting surfaces of the model. Blank takes every placed one",
                placeholder="all placed",
                choices=mesh_surface_choices,
            ),
            SolverParam(
                name="fin_roll_deg",
                label="Fin Roll",
                symbol="φ",
                unit="deg",
                param_type=float,
                default=None,
                description="First fin of every set from straight up. Blank: a cross for an even set",
                min_value=-360.0,
                max_value=360.0,
                placeholder="auto",
            ),
            SolverParam(
                name="fin_thickness_ratio",
                label="Fin Thickness Ratio",
                symbol="t/c",
                unit="-",
                param_type=float,
                default=OpenVSPExporter.DEFAULT_FIN_THICKNESS_RATIO,
                description="Double wedge for fins without airfoil or thickness_ratio in the TOML",
                min_value=0.005,
                max_value=0.49,
            ),
            _body_param("Body of the model, if the vehicle has several"),
        ),
    ),
    SolverDescriptor(
        solver_id="inertia_buildup",
        name="Mass and Inertia Buildup",
        discipline="AIRFRAME",
        fidelity=InertiaBuildupAnalysis.fidelity,
        solver_cls=InertiaBuildupAnalysis,
        description=(
            "Builds the mass, center of gravity and inertia tensor of the vehicle from its parts, "
            "with all, half and none of its fuel, and without its payload. A part's inertia comes "
            "from its TOML inertia table, or from a simple shape: bodies as solids or thin shells, "
            "motors and fuel as cylinders, fins and wings as thin plates."
        ),
        required_components_desc=(
            "One axisymmetric body (AxisymmetricBody), and parts with a mass. The total mass and "
            "the CG come from mass_properties."
        ),
        headline_outputs=(
            ("total_mass", "kg", "Launch Mass"),
            ("cg_from_nose", "m", "Launch CG"),
            ("ixx", "kg*m^2", "Roll Inertia"),
            ("iyy", "kg*m^2", "Pitch Inertia"),
            ("izz", "kg*m^2", "Yaw Inertia"),
            ("burnout_total_mass", "kg", "Burnout Mass"),
            ("burnout_cg_from_nose", "m", "Burnout CG"),
            ("radius_of_gyration_pitch", "m", "Pitch Radius of Gyration"),
        ),
        parameters=(
            SolverParam(
                name="body_fill",
                label="Body Fill",
                symbol="fill",
                unit="-",
                param_type=str,
                default=InertiaBuildupAnalysis.DEFAULT_BODY_FILL,
                description="Body without an inertia table: solid of revolution, or a thin shell",
                choices=_inertia_fill_choices,
                preselect=True,
            ),
            SolverParam(
                name="components",
                label="Parts",
                symbol="parts",
                unit="-",
                param_type=str,
                default=None,
                description="Parts to include, separated by commas. Blank takes every part that the outer shape places",
                placeholder="all placed",
            ),
            _body_param("Body to use, if the vehicle has several"),
        ),
    ),
    SolverDescriptor(
        solver_id="barrowman_stability",
        name="Barrowman Static Stability",
        discipline="STABILITY & CONTROL",
        fidelity=BarrowmanStabilityAnalysis.fidelity,
        solver_cls=BarrowmanStabilityAnalysis,
        description=(
            "Barrowman component build-up of the normal-force slope and center of pressure "
            "of a slender finned rocket, and its static margin at one Mach number. Every fin "
            "set counts. Subsonic method: values above Mach 0.8 are estimates."
        ),
        required_components_desc=(
            "One axisymmetric body with nose_length, at least one fin set (Fins) with "
            "chord_root and chord_tip, and a CG (mass_properties or set below)."
        ),
        headline_outputs=(
            ("static_margin", "cal", "Static Margin"),
            ("sm_required", "cal", "Required Static Margin"),
            ("margin", "cal", "Margin Above Required"),
            ("cp", "m", "Center of Pressure"),
            ("cg", "m", "Center of Gravity"),
            ("cn_alpha", "1/rad", "Normal-Force Slope"),
            ("fineness_ratio", "-", "Fineness Ratio L/d"),
        ),
        parameters=(
            SolverParam(
                name="mach",
                label="Mach Number",
                symbol="M",
                unit="-",
                param_type=float,
                default=BarrowmanStabilityAnalysis.DEFAULT_MACH,
                description="Mach number of the evaluation. Barrowman is valid below 0.8",
                min_value=0.0,
                max_value=5.0,
            ),
            SolverParam(
                name="cg_from_nose",
                label="CG Position",
                symbol="x_cg",
                unit="m",
                param_type=float,
                default=None,
                description="CG from the nose tip, e.g. at burnout. Blank uses mass_properties",
                min_value=0.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="sm_required",
                label="Required Static Margin",
                symbol="SM_req",
                unit="cal",
                param_type=float,
                default=None,
                description=(
                    "Design rule for the margin. Blank uses "
                    f"{BarrowmanStabilityAnalysis.SM_REQUIRED_LENGTH_FRACTION:.0%} of the body length"
                ),
                placeholder=f"{BarrowmanStabilityAnalysis.SM_REQUIRED_LENGTH_FRACTION:.0%} L",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="barrowman_extended",
        name="Extended Barrowman: Body Lift and Fin Sizing",
        discipline="STABILITY & CONTROL",
        fidelity=BarrowmanExtendedAnalysis.fidelity,
        solver_cls=BarrowmanExtendedAnalysis,
        description=(
            "Barrowman build-up plus Galejs body lift, 1.1 (A_plan/A_ref) sin^2(alpha) at the "
            "planform centroid, at the angle of attack of a gust or a launch in wind. Also finds "
            "the tail-fin span that meets the required static margin."
        ),
        required_components_desc=(
            "Same as Barrowman: one axisymmetric body with nose_length, at least one fin set "
            "(Fins) with chord_root and chord_tip, and a CG."
        ),
        headline_outputs=(
            ("static_margin", "cal", "Static Margin (with body lift)"),
            ("static_margin_basic", "cal", "Static Margin (Barrowman)"),
            ("sm_required", "cal", "Required Static Margin"),
            ("cp", "m", "Center of Pressure (with body lift)"),
            ("body_cn_alpha", "1/rad", "Body Lift Slope at alpha"),
            ("tail_span", "m", "Tail Fin Span"),
            ("required_tail_span", "m", "Tail Fin Span for Required Margin"),
            ("neutral_tail_span", "m", "Tail Fin Span for Zero Margin"),
        ),
        parameters=(
            SolverParam(
                name="mach",
                label="Mach Number",
                symbol="M",
                unit="-",
                param_type=float,
                default=BarrowmanExtendedAnalysis.DEFAULT_MACH,
                description="Mach number of the evaluation. Barrowman is valid below 0.8",
                min_value=0.0,
                max_value=5.0,
            ),
            SolverParam(
                name="alpha_deg",
                label="Angle of Attack",
                symbol="α",
                unit="deg",
                param_type=float,
                default=BarrowmanExtendedAnalysis.DEFAULT_ALPHA_DEG,
                description="Angle of attack for the body lift, e.g. from wind at rail exit",
                min_value=0.0,
                max_value=30.0,
            ),
            SolverParam(
                name="cg_from_nose",
                label="CG Position",
                symbol="x_cg",
                unit="m",
                param_type=float,
                default=None,
                description="CG from the nose tip, e.g. at burnout. Blank uses mass_properties",
                min_value=0.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="sm_required",
                label="Required Static Margin",
                symbol="SM_req",
                unit="cal",
                param_type=float,
                default=None,
                description=(
                    "Design rule for the margin. Blank uses "
                    f"{BarrowmanStabilityAnalysis.SM_REQUIRED_LENGTH_FRACTION:.0%} of the body length"
                ),
                placeholder=f"{BarrowmanStabilityAnalysis.SM_REQUIRED_LENGTH_FRACTION:.0%} L",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="datcom_class_stability",
        name="DATCOM-Class Supersonic Stability",
        discipline="STABILITY & CONTROL",
        fidelity=DatcomStabilityAnalysis.fidelity,
        solver_cls=DatcomStabilityAnalysis,
        description=(
            "Supersonic component build-up of the center of pressure and static margin: "
            "slender-body nose, Ackeret fin slope with Puckett tip loss on every fin set, "
            "the fin CP at the planform centroid, and the lift an aft fin set loses in the "
            "vortices of a fin set ahead of it (NACA R-1307). For flight above Mach 1.2, "
            "or 1.6 with fin sets one behind the other."
        ),
        required_components_desc=(
            "Same as Barrowman: one axisymmetric body with nose_length, at least one fin set "
            "(Fins) with chord_root and chord_tip, and a CG."
        ),
        headline_outputs=(
            ("static_margin", "cal", "Static Margin"),
            ("sm_required", "cal", "Required Static Margin"),
            ("margin", "cal", "Margin Above Required"),
            ("cp", "m", "Center of Pressure"),
            ("cg", "m", "Center of Gravity"),
            ("cn_alpha", "1/rad", "Normal-Force Slope"),
        ),
        parameters=(
            SolverParam(
                name="mach",
                label="Mach Number",
                symbol="M",
                unit="-",
                param_type=float,
                default=DatcomStabilityAnalysis.DEFAULT_MACH,
                description="Supersonic Mach number of the evaluation (> 1)",
                min_value=1.0,
                max_value=10.0,
            ),
            SolverParam(
                name="cg_from_nose",
                label="CG Position",
                symbol="x_cg",
                unit="m",
                param_type=float,
                default=None,
                description="CG from the nose tip, e.g. at burnout. Blank uses mass_properties",
                min_value=0.0,
                placeholder="TOML",
            ),
            SolverParam(
                name="sm_required",
                label="Required Static Margin",
                symbol="SM_req",
                unit="cal",
                param_type=float,
                default=None,
                description=(
                    "Design rule for the margin. Blank uses "
                    f"{DatcomStabilityAnalysis.SM_REQUIRED_LENGTH_FRACTION:.0%} of the body length"
                ),
                placeholder=f"{DatcomStabilityAnalysis.SM_REQUIRED_LENGTH_FRACTION:.0%} L",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="ackeret_fin_check",
        name="Ackeret Supersonic Fin Check",
        discipline="STABILITY & CONTROL",
        fidelity=AckeretFinAnalysis.fidelity,
        solver_cls=AckeretFinAnalysis,
        description=(
            "Supersonic static margin with every fin set from linearized (Ackeret) thin-airfoil "
            "theory, compared with the Barrowman build-up at the same Mach number. A "
            "cross-check of Barrowman above Mach 1, not a design value."
        ),
        required_components_desc=(
            "Same as Barrowman: one axisymmetric body with nose_length, at least one fin set "
            "(Fins) with chord_root and chord_tip, and a CG."
        ),
        headline_outputs=(
            ("static_margin", "cal", "Static Margin (Ackeret)"),
            ("barrowman_static_margin", "cal", "Static Margin (Barrowman)"),
            ("cp", "m", "Center of Pressure (Ackeret)"),
            ("barrowman_cp", "m", "Center of Pressure (Barrowman)"),
            ("cg", "m", "Center of Gravity"),
            ("tail_fin_cp_difference", "cal", "Tail Fin CP Gap (Ackeret - Barrowman)"),
            ("cn_alpha", "1/rad", "Normal-Force Slope (Ackeret)"),
        ),
        parameters=(
            SolverParam(
                name="mach",
                label="Mach Number",
                symbol="M",
                unit="-",
                param_type=float,
                default=AckeretFinAnalysis.DEFAULT_MACH,
                description="Supersonic Mach number of the check (> 1)",
                min_value=1.0,
                max_value=10.0,
            ),
            SolverParam(
                name="cg_from_nose",
                label="CG Position",
                symbol="x_cg",
                unit="m",
                param_type=float,
                default=None,
                description="CG from the nose tip, e.g. at burnout. Blank uses mass_properties",
                min_value=0.0,
                placeholder="TOML",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="launch_angle_optimizer",
        name="Launch Angle Optimizer",
        discipline="FLIGHT DYNAMICS",
        fidelity=LaunchAngleOptimizerAnalysis.fidelity,
        solver_cls=LaunchAngleOptimizerAnalysis,
        description=(
            "Finds the launch angle for maximum ground range with OpenMDAO: a gradient-based "
            "search that runs the full 3-DOF flight about 20 to 30 times, so it takes a minute or two."
        ),
        required_components_desc=(
            "Booster motor (SolidMotor) or a motor file, body geometry (Fuselage diameter), "
            "positive total_mass."
        ),
        headline_outputs=(
            ("launch_angle_deg", "deg", "Best Launch Angle"),
            ("flight_range", "m", "Maximum Range"),
            ("n_simulations", "-", "Simulations Run"),
        ),
        parameters=(
            SolverParam(
                name="initial_angle_deg",
                label="Starting Angle",
                symbol="γ_start",
                unit="deg",
                param_type=float,
                default=DEFAULT_INITIAL_ANGLE_DEG,
                description="Angle the search starts from. The best angle is flat, so it is found to about 0.1-0.3 deg",
                min_value=0.0,
                max_value=90.0,
            ),
            SolverParam(
                name="lower_bound_deg",
                label="Lowest Angle",
                symbol="γ_min",
                unit="deg",
                param_type=float,
                default=DEFAULT_ANGLE_BOUNDS_DEG[0],
                description="Lowest launch angle searched",
                min_value=0.0,
                max_value=89.0,
            ),
            SolverParam(
                name="upper_bound_deg",
                label="Highest Angle",
                symbol="γ_max",
                unit="deg",
                param_type=float,
                default=DEFAULT_ANGLE_BOUNDS_DEG[1],
                description="Highest launch angle searched",
                min_value=1.0,
                max_value=90.0 - DEFAULT_FD_STEP_DEG,
            ),
            SolverParam(
                name="altitude_m",
                label="Launch Altitude",
                symbol="h₀",
                unit="m",
                param_type=float,
                default=PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M,
                description="Launch pad altitude above MSL",
                min_value=0.0,
            ),
            SolverParam(
                name="ground_altitude_m",
                label="Ground Altitude",
                symbol="h_g",
                unit="m",
                param_type=float,
                default=PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M,
                description="Ground elevation for the ballistic impact",
                min_value=0.0,
            ),
            SolverParam(
                name="t_max_s",
                label="Max Flight Time",
                symbol="t_max",
                unit="s",
                param_type=float,
                default=PointMass3DOFBoostAnalysis.DEFAULT_T_MAX_S,
                description="Longest simulated flight",
                min_value=1.0,
            ),
            *_BOOST_ENVIRONMENT_SOLVER_PARAMS,
        ),
    ),
    SolverDescriptor(
        solver_id="bates_grain",
        name="BATES Grain Ballistics",
        discipline="PROPULSION",
        fidelity=BatesGrainAnalysis.fidelity,
        solver_cls=BatesGrainAnalysis,
        description=(
            "Analytical internal ballistics of a BATES solid grain: chamber pressure, thrust and "
            "propellant mass over the burn. The motor comes from the options below, not from the "
            "vehicle file; the defaults are a small motor to start from."
        ),
        required_components_desc="Any vehicle; the grain, propellant and nozzle are set below.",
        headline_outputs=(
            ("burn_time", "s", "Burn Time"),
            ("peak_thrust", "N", "Peak Thrust"),
            ("average_thrust", "N", "Average Thrust"),
            ("total_impulse", "N*s", "Total Impulse"),
            ("specific_impulse", "s", "Specific Impulse"),
            ("peak_chamber_pressure", "Pa", "Peak Chamber Pressure"),
            ("propellant_mass", "kg", "Propellant Mass"),
        ),
        parameters=(
            SolverParam(
                name="outer_diameter_m",
                label="Grain Outer Diameter",
                symbol="D_o",
                unit="m",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_OUTER_DIAMETER_M,
                description="Outer diameter of the grain",
                min_value=0.001,
            ),
            SolverParam(
                name="core_diameter_m",
                label="Core Diameter",
                symbol="D_i",
                unit="m",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_CORE_DIAMETER_M,
                description="Initial core diameter, smaller than the outer one",
                min_value=0.001,
            ),
            SolverParam(
                name="segment_length_m",
                label="Segment Length",
                symbol="L",
                unit="m",
                param_type=float,
                default=None,
                description="Length of one segment. Blank takes the length that burns neutrally",
                min_value=0.001,
                placeholder="neutral",
            ),
            SolverParam(
                name="n_segments",
                label="Segments",
                symbol="N",
                unit="-",
                param_type=int,
                default=BatesGrainAnalysis.DEFAULT_N_SEGMENTS,
                description="Number of segments",
                min_value=1,
            ),
            SolverParam(
                name="burn_rate_ref_ms",
                label="Burn Rate",
                symbol="r_ref",
                unit="m/s",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_BURN_RATE_REF_MS,
                description="Burn rate at the reference pressure",
                min_value=1e-06,
            ),
            SolverParam(
                name="burn_rate_ref_pressure_pa",
                label="Burn Rate Pressure",
                symbol="P_ref",
                unit="Pa",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_BURN_RATE_REF_PRESSURE_PA,
                description="Pressure at which the burn rate is given",
                min_value=1.0,
            ),
            SolverParam(
                name="burn_rate_exponent",
                label="Burn Rate Exponent",
                symbol="n",
                unit="-",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_BURN_RATE_EXPONENT,
                description="Pressure exponent of the burn rate, from 0 up to 1",
                min_value=0.0,
                max_value=0.99,
            ),
            SolverParam(
                name="propellant_density",
                label="Propellant Density",
                symbol="ρ",
                unit="kg/m^3",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_PROPELLANT_DENSITY,
                description="Density of the propellant",
                min_value=1.0,
            ),
            SolverParam(
                name="characteristic_velocity",
                label="Characteristic Velocity",
                symbol="c*",
                unit="m/s",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_CHARACTERISTIC_VELOCITY,
                description="Characteristic velocity of the propellant",
                min_value=1.0,
            ),
            SolverParam(
                name="throat_diameter_m",
                label="Throat Diameter",
                symbol="D_t",
                unit="m",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_THROAT_DIAMETER_M,
                description="Nozzle throat diameter",
                min_value=0.001,
            ),
            SolverParam(
                name="nozzle_area_ratio",
                label="Nozzle Area Ratio",
                symbol="ε",
                unit="-",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_AREA_RATIO,
                description="Exit to throat area ratio",
                min_value=1.01,
            ),
            SolverParam(
                name="nozzle_half_angle_deg",
                label="Nozzle Half-Angle",
                symbol="α",
                unit="deg",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_HALF_ANGLE_DEG,
                description="Half-angle of the conical divergent section",
                min_value=0.0,
                max_value=45.0,
            ),
            SolverParam(
                name="gamma",
                label="Gamma",
                symbol="γ",
                unit="-",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_GAMMA,
                description="Ratio of specific heats of the exhaust",
                min_value=1.01,
            ),
            SolverParam(
                name="ambient_pressure_pa",
                label="Ambient Pressure",
                symbol="p_a",
                unit="Pa",
                param_type=float,
                default=BatesGrainAnalysis.DEFAULT_AMBIENT_PRESSURE_PA,
                description="Ambient pressure over the burn",
                min_value=0.0,
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="solid_motor",
        name="Solid Motor Performance",
        discipline="PROPULSION",
        fidelity=SolidMotorPerformanceAnalysis.fidelity,
        solver_cls=SolidMotorPerformanceAnalysis,
        description=(
            "Impulse, thrust and propellant use of the vehicle's solid motor, or of a real motor "
            "from a RASP .eng file, with the thrust-to-weight ratio and the ideal velocity it "
            "gives the vehicle."
        ),
        required_components_desc=(
            "Booster motor (SolidMotor) or a motor file, positive total_mass."
        ),
        headline_outputs=(
            ("total_impulse", "N*s", "Total Impulse"),
            ("impulse_class", "-", "Impulse Class"),
            ("burn_time", "s", "Burn Time"),
            ("average_thrust", "N", "Average Thrust"),
            ("peak_thrust", "N", "Peak Thrust"),
            ("specific_impulse", "s", "Specific Impulse"),
            ("propellant_mass", "kg", "Propellant Mass"),
            ("thrust_to_weight", "-", "Thrust to Weight"),
            ("ideal_velocity", "m/s", "Ideal Velocity Gain"),
        ),
        parameters=(_MOTOR_FILE_PARAM,),
    ),
)


def _drag_readiness(vehicle: BaseVehicleConfig) -> tuple[bool, str]:
    """Whether the drag of the vehicle can be built up from its parts."""
    try:
        model, _ = drag_buildup.drag_model_from_vehicle(vehicle, body_name=_first_body(vehicle))
    except (KeyError, TypeError, ValueError) as exc:
        return False, str(exc)
    return True, f"Ready ({', '.join(part.name for part in model.parts)})"


def _aircraft_engine_reason(vehicle: BaseVehicleConfig) -> str | None:
    """Why a rocket solver does not fit a vehicle that only has aircraft engines, or None."""
    engines = vehicle.get_components_by_type((*TURBOJET_COMPONENTS, *PROPELLER_COMPONENTS))
    if not engines:
        return None
    return (
        f"For rockets with a solid motor. The engine here is '{', '.join(engines)}': "
        "use Aircraft Performance"
    )


def _performance_readiness(vehicle: BaseVehicleConfig) -> tuple[bool, str]:
    """Whether the vehicle has the wing, the engine and the mass to fly level."""
    try:
        propulsion = propulsion_from_vehicle(vehicle)
    except ValueError as exc:
        return False, str(exc)
    has_drag, reason = _drag_readiness(vehicle)
    if not has_drag:
        return False, reason
    if vehicle.total_mass is None:
        return False, "Needs the takeoff mass: set mass_properties.total_mass"
    listed = f"Ready ({', '.join(propulsion.names)}, {vehicle.total_mass:g} kg)"
    if propulsion.stored > 0.0:
        return True, listed
    missing = "battery" if propulsion.is_electric else "fuel tank"
    return True, f"{listed}; no {missing}, so no range and endurance"


def check_solver_compatibility(
    descriptor: SolverDescriptor,
    vehicle: BaseVehicleConfig | None,
) -> tuple[bool, str]:
    """Evaluate whether the given vehicle configuration satisfies the solver's prerequisites.

    Args:
        descriptor: Solver descriptor to evaluate.
        vehicle: Currently loaded vehicle configuration, or None.

    Returns:
        Tuple of (is_compatible, status_message).
    """
    if vehicle is None:
        return False, "No active vehicle loaded in Hangar"

    if descriptor.solver_id in _FLIGHT_SOLVER_IDS:
        bodies = vehicle.get_components_by_type(BODY_COMPONENTS)
        if not bodies:
            return False, "Missing fuselage/body component"

        has_diameter = any(
            getattr(b, "diameter", None) is not None for b in bodies.values()
        )
        if not has_diameter:
            return False, "Fuselage/body component missing diameter specification"

        if vehicle.total_mass is None or vehicle.total_mass <= 0:
            return False, "Mass properties missing positive total_mass"

        body_name = _first_body(vehicle)
        boosters = vehicle.get_components_by_type(BOOSTER_COMPONENTS)
        if not boosters:
            if (aircraft := _aircraft_engine_reason(vehicle)) is not None:
                return False, aircraft
            return True, f"Ready ({body_name}); no solid motor on the vehicle, so pick a motor file"
        booster_name = next(iter(boosters.keys()))
        return True, f"Ready ({booster_name}, {body_name}, {vehicle.total_mass:.1f} kg)"

    if descriptor.solver_id == "solid_motor":
        if vehicle.total_mass is None:
            return False, "Mass properties missing total_mass"
        boosters = vehicle.get_components_by_type(BOOSTER_COMPONENTS)
        if not boosters:
            if (aircraft := _aircraft_engine_reason(vehicle)) is not None:
                return False, aircraft
            return True, "Ready; no solid motor on the vehicle, so pick a motor file"
        return True, f"Ready ({', '.join(boosters)}, {vehicle.total_mass:.1f} kg)"

    if descriptor.solver_id == "heiser_pratt_cycle":
        ramjets = vehicle.get_components_by_type(RAMJET_COMPONENTS)
        if not ramjets:
            return False, "Missing ramjet propulsion (RamjetEngine)"
        if len(ramjets) > 1:
            return False, f"Flight Deck runs one ramjet at a time; found {sorted(ramjets)}"

        ramjet_name, ramjet = next(iter(ramjets.items()))
        if ramjet.nozzle_throat_diameter is None:
            return True, f"Ready ({ramjet_name}); no nozzle throat, so set the air mass flow"
        return True, f"Ready ({ramjet_name}, design Mach {ramjet.design_mach:g})"

    if descriptor.solver_id == "mattingly_cycle":
        ramjets = vehicle.get_components_by_type(RAMJET_COMPONENTS)
        if len(ramjets) != 1:
            return False, "Needs exactly one ramjet (RamjetEngine)"
        ramjet_name, ramjet = next(iter(ramjets.items()))
        return True, f"Ready ({ramjet_name}, design Mach {ramjet.design_mach:g})"

    if descriptor.solver_id == "grzywka_nozzle":
        ramjets = vehicle.get_components_by_type(RAMJET_COMPONENTS)
        if len(ramjets) != 1:
            return False, "Needs exactly one ramjet (RamjetEngine)"
        ramjet_name, ramjet = next(iter(ramjets.items()))
        if ramjet.nozzle_throat_diameter is None:
            return True, f"Ready ({ramjet_name}); no nozzle throat, so set a capture area or air flow"
        return True, f"Ready ({ramjet_name}, throat {ramjet.nozzle_throat_diameter:g} m)"

    if descriptor.solver_id == "multi_shock_inlet":
        ramjets = vehicle.get_components_by_type(RAMJET_COMPONENTS)
        if len(ramjets) != 1:
            return False, "Needs exactly one ramjet (RamjetEngine)"
        ramjet_name, ramjet = next(iter(ramjets.items()))
        return True, f"Ready ({ramjet_name}, design Mach {ramjet.design_mach:g})"

    if descriptor.solver_id == "conical_inlet":
        ramjets = vehicle.get_components_by_type(RAMJET_COMPONENTS)
        if len(ramjets) != 1:
            return False, "Needs exactly one ramjet (RamjetEngine)"
        ramjet_name, ramjet = next(iter(ramjets.items()))
        if ramjet.spike_half_angle is None:
            return True, f"Ready ({ramjet_name}); no spike_half_angle, so set it below"
        return True, f"Ready ({ramjet_name}, {ramjet.spike_half_angle:g} deg spike)"

    if descriptor.solver_id == "su2_decks":
        if vehicle.reference_wing is not None:
            wing_name, wing = vehicle.reference_wing
            return True, f"Ready ({wing_name}, area {wing.area:.3g} m^2)"
        candidates = [choice.value for choice in body_choices(vehicle)]
        if not candidates:
            return True, "Ready; no main body, so set the reference area and length"
        if len(candidates) > 1:
            return True, f"Ready; pick the body of the references among {', '.join(candidates)}"
        body_name, body = vehicle.main_body()
        return True, f"Ready ({body_name}, diameter {body.diameter:g} m)"

    if descriptor.solver_id == "su2":
        version, problem = su2_runner.su2_status()
        if problem is not None:
            return False, problem
        saved = len(mesh_file_choices(vehicle))
        mesh_problem = gmsh_problem()
        if mesh_problem is None:
            try:
                outer_shape_from_vehicle(vehicle, body_name=_first_body(vehicle))
            except (KeyError, TypeError, ValueError) as exc:
                mesh_problem = str(exc)
        if mesh_problem is not None:
            # A mesh file can still be given, so the run itself says what is missing.
            return True, f"Ready (SU2 v{version}) with a saved mesh only: {mesh_problem}"
        return True, f"Ready (SU2 v{version}; {saved} saved mesh{'es' if saved != 1 else ''})"

    if descriptor.solver_id == "gmsh_euler_mesh":
        problem = gmsh_problem()
        if problem is not None:
            return False, problem
        try:
            shape = outer_shape_from_vehicle(vehicle, body_name=_first_body(vehicle))
        except (KeyError, TypeError, ValueError) as exc:
            return False, str(exc)
        meshed = sorted({panel.surface for panel in shape.panels})
        listed = f"Ready ({', '.join([shape.body.name, *meshed])})"
        return True, f"{listed}; not placed: {', '.join(shape.left_out)}" if shape.left_out else listed

    if descriptor.solver_id == "openvsp_model":
        try:
            shape = outer_shape_from_vehicle(vehicle, body_name=_first_body(vehicle))
        except (KeyError, TypeError, ValueError) as exc:
            return False, str(exc)
        parts = ", ".join([shape.body.name, *sorted({panel.surface for panel in shape.panels})])
        vsp_version, vsp_problem = openvsp.openvsp_status()
        if vsp_problem is not None:
            return True, f"Ready ({parts}), script only: {vsp_problem}"
        return True, f"Ready ({parts}; OpenVSP {vsp_version})"

    if descriptor.solver_id == "gmsh_step_slicer":
        problem = gmsh_problem()
        if problem is not None:
            return False, problem
        n_files = len(step_file_choices(vehicle))
        if not n_files:
            return True, "Ready; no STEP file found, so put one in Hangar/geometry"
        return True, f"Ready ({n_files} STEP file{'s' if n_files > 1 else ''})"

    if descriptor.solver_id == "avl_vortex_lattice":
        problem = avl_runner.avl_problem()
        if problem is not None:
            return False, problem
        try:
            shape = outer_shape_from_vehicle(vehicle, body_name=_first_body(vehicle))
        except (KeyError, TypeError, ValueError) as exc:
            return False, str(exc)
        modeled = sorted({panel.surface for panel in shape.panels})
        if not modeled:
            return False, "AVL needs at least one fin set or a wing with root_le_from_nose"
        wrong = next((p for p in vehicle.control_problems() if p.surface in modeled), None)
        if wrong is not None:
            return False, wrong.message
        listed = f"Ready ({', '.join([shape.body.name, *modeled])})"
        return True, f"{listed}; not placed: {', '.join(shape.left_out)}" if shape.left_out else listed

    if descriptor.solver_id == "drag_buildup":
        return _drag_readiness(vehicle)

    if descriptor.solver_id == "aircraft_performance":
        return _performance_readiness(vehicle)

    if descriptor.solver_id == "xfoil_polar":
        surfaces = vehicle.get_components_by_type(AERO_COMPONENTS)
        if not surfaces:
            return False, "Missing aerodynamic surface (Wings or Fins)"
        problem = xfoil_runner.xfoil_problem()
        if problem is not None:
            return False, problem
        bare = [name for name, surface in surfaces.items() if surface.section_airfoil is None]
        ready = [name for name in surfaces if name not in bare]
        listed = f"Ready ({', '.join(ready)})" if ready else "Ready"
        return True, f"{listed}; pick an airfoil for {', '.join(bare)}" if bare else listed

    if descriptor.solver_id == "inertia_buildup":
        bodies = vehicle.get_components_by_type(BODY_COMPONENTS)
        if not bodies:
            return False, "Missing axisymmetric body (AxisymmetricBody)"
        has_mass = vehicle.total_mass is not None or any(
            getattr(component, "mass", None) is not None
            for component in vehicle.all_components().values()
        )
        if not has_mass:
            return False, "No part has a mass: set mass_properties or give the parts a mass"
        body_name = _first_body(vehicle)
        return True, f"Ready ({body_name}, {len(vehicle.all_components())} components)"

    if descriptor.solver_id in (
        "barrowman_stability",
        "barrowman_extended",
        "datcom_class_stability",
        "ackeret_fin_check",
    ):
        try:
            geometry = geometry_from_vehicle(vehicle)
        except ValueError as exc:
            return False, str(exc)
        fin_names = ", ".join(f.name for f in geometry.fin_sets)
        return True, f"Ready ({fin_names}, CG {geometry.cg_from_nose:.2f} m)"

    if descriptor.solver_id == "bates_grain":
        return True, "Ready; the grain comes from the options below, not from the vehicle"

    return False, "Unknown solver compatibility rule"


def resolve_fins_name(vehicle: BaseVehicleConfig) -> str | None:
    """Auto-detect appropriate aerodynamic fin surface for 3-DOF boost trajectory.

    Args:
        vehicle: Vehicle configuration.

    Returns:
        Name of aerodynamic surface to use for fin drag, or None.
    """
    candidate_fins = vehicle.get_components_by_type(AERO_COMPONENTS)
    if not candidate_fins:
        return None
    for name in candidate_fins:
        if "fin" in name.lower() or "tail" in name.lower():
            return name
    return next(iter(candidate_fins.keys()))


def execute_solver(
    descriptor: SolverDescriptor,
    vehicle: BaseVehicleConfig,
    params: dict[str, Any] | None = None,
    *,
    enable_logging: bool = True,
    run_sweep: bool = True,
    cancel_token: CancelToken | None = None,
) -> SolverRun:
    """Execute a solver on a vehicle and save its FlightLogs artifacts.

    Args:
        descriptor: Solver to execute.
        vehicle: Vehicle configuration to analyze.
        params: Parameter overrides, merged over ``descriptor.default_params``.
        enable_logging: Whether FlightLogger writes results, figures and artifacts to disk.
        run_sweep: Whether a logged run also computes and saves the solver's sweep (launch
            angle, Mach number).
        cancel_token: Lets another thread stop the run. A cancelled run deletes its
            FlightLogs directory.

    Returns:
        The typed results, the parameters used, and the run directory.

    Raises:
        ValueError: If the vehicle does not satisfy the solver's prerequisites.
        RunCancelledError: If the run was cancelled.
    """
    is_ready, msg = check_solver_compatibility(descriptor, vehicle)
    if not is_ready:
        raise ValueError(f"Cannot run {descriptor.name}: {msg}")

    exec_params = {**descriptor.default_params, **(params or {})}
    if descriptor.solver_id in _FLIGHT_SOLVER_IDS:
        fins_name = resolve_fins_name(vehicle)
        if fins_name:
            exec_params["fins_name"] = fins_name

    token = cancel_token or CancelToken()
    solver = descriptor.solver_cls(descriptor.solver_id)
    solver.setup(vehicle, enable_logging=enable_logging, cancel_token=token, **exec_params)
    try:
        results = solver.execute()
        warnings = _run_warnings(results)
        if not solver.logger.enabled:
            return SolverRun(
                results=results, params=exec_params, output_dir=None, warnings=warnings
            )
        _save_run_artifacts(solver.logger, vehicle, results, exec_params, run_sweep, token)
        token.raise_if_cancelled()
        solver.logger.save_results(results)
    except RunCancelledError:
        solver.logger.discard()
        raise
    finally:
        solver.logger.close()
    return SolverRun(
        results=results,
        params=exec_params,
        output_dir=solver.logger.output_dir,
        warnings=warnings,
    )


# Solver errors shown to the user as a failed run; other exceptions propagate.
_RUN_ERRORS: tuple[type[Exception], ...] = (RuntimeError, ValueError, KeyError, OSError, TypeError)


@dataclass(frozen=True)
class StageOutcome:
    """Outcome of one solver stage run from a graphical interface.

    Attributes:
        descriptor: Solver that ran.
        vehicle_name: Name of the vehicle it ran on.
        run: Solver outcome, or None if the solver failed or was cancelled.
        error: Why the solver failed, or None.
        cancelled: Whether the run was cancelled before it finished.
    """

    descriptor: SolverDescriptor
    vehicle_name: str
    run: SolverRun | None
    error: str | None = None
    cancelled: bool = False


def run_stage(
    vehicle: BaseVehicleConfig,
    stage: PipelineStage,
    enable_logging: bool = True,
    cancel_token: CancelToken | None = None,
) -> StageOutcome:
    """Execute one solver stage, turning the expected solver errors into an outcome.

    Args:
        vehicle: Vehicle configuration to analyze.
        stage: Solver and parameter overrides to run.
        enable_logging: Whether FlightLogger writes the run to disk.
        cancel_token: Lets another thread stop the solver.

    Returns:
        The solver outcome, the error message if the solver failed, or a cancelled
        outcome.
    """
    try:
        run = execute_solver(
            stage.descriptor,
            vehicle,
            stage.params,
            enable_logging=enable_logging,
            cancel_token=cancel_token,
        )
    except RunCancelledError:
        return StageOutcome(stage.descriptor, vehicle.name, None, cancelled=True)
    except _RUN_ERRORS as exc:
        return StageOutcome(stage.descriptor, vehicle.name, None, str(exc))
    return StageOutcome(stage.descriptor, vehicle.name, run)


def _save_run_artifacts(
    logger: FlightLogger,
    vehicle: BaseVehicleConfig,
    results: BaseAnalysisResults,
    exec_params: dict[str, Any],
    run_sweep: bool,
    cancel_token: CancelToken,
) -> None:
    """Save the figures, CSVs and sweeps of one solver's results."""
    if isinstance(results, PointMassBoostResults):
        _save_point_mass_artifacts(logger, vehicle, results, exec_params, run_sweep)
    elif isinstance(results, ParachuteDescentResults):
        if results.samples is not None:
            logger.save_figure(plot_descent(results.samples), "descent.png", show=False)
    elif isinstance(results, LandingDispersionResults):
        logger.save_figure(plot_apogee_histogram(results), "apogee_histogram.png", show=False)
        logger.save_figure(plot_landing_map(results), "landing_map.png", show=False)
        logger.save_artifact("runs.csv", format_runs_csv(results))
        logger.save_artifact("landing.kml", build_kml(results))
    elif isinstance(results, BatesGrainResults):
        logger.save_figure(plot_burn_profile(results.profile), "burn_profile.png", show=False)
        curve = bates_thrust_curve(results.grain, results.profile)
        logger.save_artifact("motor.eng", format_eng(curve, "BATES grain computed by YAADO."))
    elif isinstance(results, SolidMotorResults):
        logger.save_figure(plot_thrust_curve(results), "thrust_curve.png", show=False)
        logger.save_artifact("motor.eng", format_eng(results.curve))
        if exec_params.get("motor_file"):
            try:
                logger.save_artifact("motor.toml", format_toml(results.curve))
            except ValidationError as exc:
                logger.warning(f"No motor.toml: the motor does not fit the schema.\n{exc}")
    elif isinstance(results, HeiserPrattResults):
        _save_ramjet_artifacts(logger, results, run_sweep)
    elif isinstance(results, ConicalInletResults):
        _save_inlet_artifacts(logger, results, run_sweep)
    elif isinstance(results, MultiShockInletResults):
        _save_multi_shock_artifacts(logger, results, run_sweep)
    elif isinstance(results, RamjetCycleResults):
        _save_cycle_artifacts(logger, results, run_sweep)
    elif isinstance(results, GrzywkaCycleResults):
        _save_nozzle_artifacts(logger, results, run_sweep)
    elif isinstance(results, BarrowmanStabilityResults):
        _save_stability_artifacts(logger, results, run_sweep)
    elif isinstance(results, AckeretFinResults):
        _save_ackeret_artifacts(logger, results, run_sweep)
    elif isinstance(results, DatcomStabilityResults):
        _save_datcom_artifacts(logger, results, run_sweep)
    elif isinstance(results, BarrowmanExtendedResults):
        _save_extended_artifacts(logger, results, run_sweep)
    elif isinstance(results, InertiaBuildupResults):
        _save_inertia_artifacts(logger, results)
    elif isinstance(results, XfoilPolarResults):
        _save_xfoil_artifacts(logger, results, run_sweep, cancel_token)
    elif isinstance(results, AircraftPerformanceResults):
        speeds, envelope = (
            aircraft_performance.plot_speeds(results), aircraft_performance.plot_envelope(results)
        )
        logger.save_figure(speeds, "speeds.png", show=False)
        logger.save_figure(envelope, "flight_envelope.png", show=False)
        logger.save_artifact("speeds.csv", aircraft_performance.format_speeds_csv(results))
        logger.save_artifact("envelope.csv", aircraft_performance.format_envelope_csv(results))
    elif isinstance(results, DragBuildupResults):
        logger.save_figure(drag_buildup.plot_breakdown(results), "drag_breakdown.png", show=False)
        logger.save_figure(drag_buildup.plot_polar(results), "drag_polar.png", show=False)
        logger.save_artifact("drag_parts.csv", drag_buildup.format_parts_csv(results))
    elif isinstance(results, AvlResults):
        logger.save_figure(avl_runner.plot_model(results), "avl_model.png", show=False)
        logger.save_figure(avl_runner.plot_loading(results), "loading.png", show=False)
        logger.save_figure(avl_runner.plot_coefficients(results), "coefficients.png", show=False)
        logger.save_artifact("sweep.csv", avl_runner.format_sweep_csv(results))
        if results.controls:
            logger.save_artifact("controls.csv", avl_runner.format_controls_csv(results))
    elif isinstance(results, SU2Results):
        logger.save_figure(su2_runner.plot_coefficients(results), "coefficients.png", show=False)
        logger.save_figure(su2_runner.plot_residuals(results), "convergence.png", show=False)
        logger.save_artifact("coefficients.csv", su2_runner.format_points_csv(results))
    elif isinstance(results, OpenVSPExportResults) and results.stl_file is not None:
        stl = (logger.artifacts_dir / results.stl_file).read_text(encoding="utf-8")
        logger.save_figure(
            openvsp.plot_model(openvsp.read_stl(stl), results), "openvsp_model.png", show=False
        )
    elif isinstance(results, GmshSliceResults):
        logger.save_figure(gmsh_slicer.plot_sections(results), "sections.png", show=False)
        logger.save_artifact("sections.csv", gmsh_slicer.format_sections_csv(results))


def _run_warnings(results: BaseAnalysisResults) -> tuple[str, ...]:
    """List the conditions that limit how far the user can trust a run."""
    if isinstance(results, HeiserPrattResults):
        warnings = list(results.notes)
        if results.assumed_losses:
            warnings.append(f"Placeholder values used for: {', '.join(results.assumed_losses)}")
        return tuple(warnings)
    if isinstance(results, RamjetCycleResults) and results.assumed:
        return (f"Placeholder values used for: {', '.join(results.assumed)}",)
    if isinstance(results, GrzywkaCycleResults):
        warnings = list(results.notes)
        if results.assumed_losses:
            warnings.append(f"Placeholder values used for: {', '.join(results.assumed_losses)}")
        return tuple(warnings)
    if isinstance(results, (ConicalInletResults, MultiShockInletResults)):
        return results.assumptions
    if isinstance(
        results, (BarrowmanStabilityResults, DatcomStabilityResults, BarrowmanExtendedResults)
    ):
        warnings = [*results.assumptions, *_margin_warnings(results)]
        if isinstance(results, BarrowmanExtendedResults) and results.required_tail_span is None:
            warnings.append(
                f"No tail fin span up to {BarrowmanExtendedAnalysis.SPAN_SEARCH_MAX_FACTOR:g}x "
                "today's reaches the required margin."
            )
        return tuple(warnings)
    if isinstance(results, AvlResults):
        warnings = list(results.assumptions)
        if results.static_margin < 0.0:
            warnings.append(
                f"Statically unstable at Mach {results.mach:g}: the neutral point is ahead of "
                "the moment reference."
            )
        return tuple(warnings)
    if isinstance(
        results,
        (
            XfoilPolarResults,
            DragBuildupResults,
            AircraftPerformanceResults,
            SU2ConfigResults,
            SU2Results,
            GmshSliceResults,
            GmshMeshResults,
            OpenVSPExportResults,
            InertiaBuildupResults,
            LandingDispersionResults,
            PointMassBoostResults,
            ParachuteDescentResults,
            LaunchAngleOptimizerResults,
            SolidMotorResults,
        ),
    ):
        return results.assumptions
    if isinstance(results, AckeretFinResults):
        warnings = list(results.assumptions)
        if abs(results.tail_fin_cp_difference) > AckeretFinAnalysis.CP_DIFFERENCE_WARNING:
            warnings.append(
                f"Ackeret and Barrowman tail fin CPs differ by "
                f"{results.tail_fin_cp_difference:+.2f} cal: check the fin geometry."
            )
        if results.static_margin < 0.0:
            warnings.append(f"Statically unstable at Mach {results.mach:g} with Ackeret fins.")
        return tuple(warnings)
    return ()


def _margin_warnings(
    results: BarrowmanStabilityResults | DatcomStabilityResults | BarrowmanExtendedResults,
) -> list[str]:
    """Warn about instability or a static margin below the required value."""
    if results.static_margin < 0.0:
        return [f"Statically unstable at Mach {results.mach:g}: CP is ahead of the CG."]
    if results.margin < 0.0:
        return [
            (
                f"Static margin {results.static_margin:.2f} cal is below the required "
                f"{results.sm_required:.2f} cal."
            )
        ]
    return []


def _save_xfoil_artifacts(
    logger: FlightLogger,
    results: XfoilPolarResults,
    run_sweep: bool,
    cancel_token: CancelToken,
) -> None:
    """Save the polar figure and CSV, and optionally the Reynolds number sweep."""
    logger.save_figure(xfoil_runner.plot_polar(results), "polar.png", show=False)
    logger.save_artifact("polar.csv", xfoil_runner.format_polar_csv(results.polar))
    if not run_sweep:
        return
    points = xfoil_runner.run_reynolds_sweep(results, cancel_token=cancel_token)
    logger.save_figure(
        xfoil_runner.plot_reynolds_sweep(points, results), "polar_vs_reynolds.png", show=False
    )
    logger.save_artifact(
        "polar_vs_reynolds.csv", xfoil_runner.format_reynolds_sweep_csv(points)
    )


def _save_inlet_artifacts(
    logger: FlightLogger, results: ConicalInletResults, run_sweep: bool
) -> None:
    """Save the recovery-vs-Mach figure and CSV of an inlet run."""
    if not run_sweep:
        return
    points = taylor_maccoll.run_mach_sweep(results)
    logger.save_figure(
        taylor_maccoll.plot_recovery_vs_mach(points, results), "recovery_vs_mach.png", show=False
    )
    logger.save_artifact("recovery_vs_mach.csv", taylor_maccoll.format_mach_sweep_csv(points))


def _save_cycle_artifacts(
    logger: FlightLogger, results: RamjetCycleResults, run_sweep: bool
) -> None:
    """Save the cycle-vs-Mach figure and CSV of a parametric cycle run."""
    if not run_sweep:
        return
    points = mattingly.run_mach_sweep(results)
    logger.save_figure(mattingly.plot_mach_sweep(points, results), "cycle_vs_mach.png", show=False)
    logger.save_artifact("cycle_vs_mach.csv", mattingly.format_mach_sweep_csv(points))


def _save_nozzle_artifacts(
    logger: FlightLogger, results: GrzywkaCycleResults, run_sweep: bool
) -> None:
    """Save the nozzle-sizing-vs-Mach figure and CSV."""
    if not run_sweep:
        return
    points = grzywka.run_mach_sweep(results)
    logger.save_figure(grzywka.plot_mach_sweep(points, results), "nozzle_vs_mach.png", show=False)
    logger.save_artifact("nozzle_vs_mach.csv", grzywka.format_mach_sweep_csv(points))


def _save_multi_shock_artifacts(
    logger: FlightLogger, results: MultiShockInletResults, run_sweep: bool
) -> None:
    """Save the shock-count and off-design figure and CSV of a multi-ramp inlet run."""
    if not run_sweep:
        return
    by_count = wedge.recovery_by_shock_count(
        results.mach, results.chain.pt_diffuser, MultiShockInletAnalysis.MAX_N_OBLIQUE
    )
    by_mach = wedge.recovery_vs_mach(results)
    logger.save_figure(
        wedge.plot_design_curves(by_count, by_mach, results), "inlet_design.png", show=False
    )
    logger.save_artifact("inlet_design.csv", wedge.format_design_csv(by_count, by_mach))


def _save_extended_artifacts(
    logger: FlightLogger, results: BarrowmanExtendedResults, run_sweep: bool
) -> None:
    """Save the tail-fin span sizing figure and its CSV."""
    if not run_sweep:
        return
    points = barrowman_extended.run_span_sweep(results.geometry, results.mach, results.alpha)
    logger.save_figure(
        barrowman_extended.plot_span_sweep(points, results), "fin_span_sizing.png", show=False
    )
    logger.save_artifact("fin_span_sizing.csv", barrowman_extended.format_span_sweep_csv(points))


def _save_inertia_artifacts(logger: FlightLogger, results: InertiaBuildupResults) -> None:
    """Save the parts and loading cases, a ready mass_properties table and the figures."""
    logger.save_artifact("parts.csv", format_parts_csv(results))
    logger.save_artifact("mass_properties.toml", format_mass_properties_toml(results))
    logger.save_figure(plot_breakdown(results), "mass_breakdown.png", show=False)
    if len(results.cases) > 1:
        logger.save_artifact("loading_cases.csv", format_cases_csv(results))
        logger.save_figure(plot_cg_travel(results), "cg_travel.png", show=False)


def _save_datcom_artifacts(
    logger: FlightLogger, results: DatcomStabilityResults, run_sweep: bool
) -> None:
    """Save the supersonic CP-vs-Mach figure and its CSV."""
    if not run_sweep:
        return
    mach_max = max(DatcomStabilityAnalysis.SWEEP_MACH_MAX, results.mach)
    points = datcom_class_sweep.run_mach_sweep(results.geometry, mach_max)
    logger.save_figure(
        datcom_class_sweep.plot_cp_vs_mach(points, results.geometry), "cp_vs_mach.png", show=False
    )
    logger.save_artifact(
        "cp_vs_mach.csv", datcom_class_sweep.format_mach_sweep_csv(points, results.geometry)
    )


def _save_ackeret_artifacts(
    logger: FlightLogger, results: AckeretFinResults, run_sweep: bool
) -> None:
    """Save the Ackeret-Barrowman comparison figure and its CSV."""
    if not run_sweep:
        return
    mach_max = max(AckeretFinAnalysis.SWEEP_MACH_MAX, results.mach)
    points = ackeret_fin_check.run_mach_sweep(results.geometry, mach_max)
    logger.save_figure(
        ackeret_fin_check.plot_method_comparison(points, results.mach),
        "method_comparison.png",
        show=False,
    )
    logger.save_artifact("method_comparison.csv", ackeret_fin_check.format_mach_sweep_csv(points))


def _save_stability_artifacts(
    logger: FlightLogger, results: BarrowmanStabilityResults, run_sweep: bool
) -> None:
    """Save the CP-vs-Mach figure and its CSV for a stability run."""
    if not run_sweep:
        return
    mach_max = max(BarrowmanStabilityAnalysis.SWEEP_MACH_MAX, results.mach)
    points = barrowman_stability.run_mach_sweep(results.geometry, mach_max)
    logger.save_figure(
        barrowman_stability.plot_cp_vs_mach(points, results.geometry), "cp_vs_mach.png", show=False
    )
    logger.save_artifact("cp_vs_mach.csv", barrowman_stability.format_mach_sweep_csv(points))


def _save_ramjet_artifacts(
    logger: FlightLogger, results: HeiserPrattResults, run_sweep: bool
) -> None:
    """Save the station figure and, optionally, the Mach sweep for a ramjet run."""
    logger.save_figure(plot_cycle_stations(results), "cycle_stations.png", show=False)
    if not run_sweep:
        return

    points = run_mach_sweep(results)
    sweep_fig = plot_mach_sweep(
        points, design_mach=results.inputs.mach, design_capture_area=results.capture_area
    )
    logger.save_figure(sweep_fig, "mach_sweep.png", show=False)
    logger.save_artifact("mach_sweep.csv", format_mach_sweep_csv(points))


def _save_point_mass_artifacts(
    logger: FlightLogger,
    vehicle: BaseVehicleConfig,
    results: PointMassBoostResults,
    exec_params: dict[str, Any],
    run_sweep: bool,
) -> None:
    """Save trajectory figures and, optionally, the launch angle sweep for a 3-DOF run."""
    ground_alt = exec_params.get(
        "ground_altitude_m", PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M
    )
    stop_at_burnout = exec_params.get(
        "stop_at_burnout", PointMass3DOFBoostAnalysis.DEFAULT_STOP_AT_BURNOUT
    )
    if results.boost_samples is not None:
        fig_boost = plot_boost_phase(
            results.boost_samples,
            burn_time_s=results.nominal_burn_time,
            ground_altitude_m=ground_alt,
        )
        logger.save_figure(fig_boost, "boost_phase.png", show=False)
    if not stop_at_burnout and results.samples is not None:
        fig_full = plot_full_flight(
            results.samples,
            burn_time_s=results.nominal_burn_time,
            ground_altitude_m=ground_alt,
        )
        logger.save_figure(fig_full, "full_flight.png", show=False)

    if not run_sweep:
        return

    sweep_results: list[LaunchAngleSweepPoint] = run_launch_angle_sweep(
        vehicle,
        angles_deg=PointMass3DOFBoostAnalysis.DEFAULT_SWEEP_ANGLES_DEG,
        altitude_m=exec_params.get(
            "altitude_m", PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M
        ),
        ground_altitude_m=ground_alt,
        fins_name=exec_params.get("fins_name"),
        motor_name=exec_params.get("motor_name"),
        body_name=exec_params.get("body_name"),
        stop_at_burnout=stop_at_burnout,
        t_max_s=exec_params.get("t_max_s", PointMass3DOFBoostAnalysis.DEFAULT_T_MAX_S),
        **{key: exec_params[key] for key in _BOOST_ENVIRONMENT_PARAMS if key in exec_params},
    )
    sweep_fig = plot_launch_angle_sweep(sweep_results, ground_altitude_m=ground_alt)
    logger.save_figure(sweep_fig, "launch_angle_sweep.png", show=False)
    logger.save_artifact("launch_angle_sweep.csv", format_sweep_csv(sweep_results))
