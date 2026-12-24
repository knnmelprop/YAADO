"""UI-free solver catalog and execution shared by the Flight Deck and the bare CLI.

Holds the verified solver descriptors, their vehicle compatibility rules, and the
single run routine that executes a solver and saves its FlightLogs artifacts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import toml

from YAADO_Core.ComponentStore import (
    AERO_COMPONENTS,
    BODY_COMPONENTS,
    BOOSTER_COMPONENTS,
    RAMJET_COMPONENTS,
    WING_COMPONENTS,
    TurbojetEngine,
    Wings,
)
from YAADO_Core.FlightDeck.launch_angle_optimizer import (
    DEFAULT_ANGLE_BOUNDS_DEG,
    DEFAULT_FD_STEP_DEG,
    DEFAULT_INITIAL_ANGLE_DEG,
    LaunchAngleOptimizerAnalysis,
)
from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    BaseAnalysisResults,
    FidelityLevel,
)
from YAADO_Core.Foundation.cancellation import CancelToken, RunCancelledError
from YAADO_Core.Foundation.constants import LHV_KEROSENE
from YAADO_Core.Foundation.flight_logger import FlightLogger
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.containers import (
    GmshMeshResults,
    GmshSliceResults,
    OpenVSPExportResults,
)
from YAADO_Core.modules.airframe.generator_methods import openvsp
from YAADO_Core.modules.airframe.generator_methods.openvsp import OpenVSPExporter
from YAADO_Core.modules.airframe.gmsh_process import gmsh_problem
from YAADO_Core.modules.airframe.mesher_methods.gmsh_euler import GmshMeshAnalysis
from YAADO_Core.modules.airframe.outer_shape import outer_shape_from_vehicle
from YAADO_Core.modules.airframe.slicer_methods import gmsh as gmsh_slicer
from YAADO_Core.modules.airframe.slicer_methods.gmsh import GmshSliceAnalysis
from YAADO_Core.modules.flight_dynamics.containers import (
    LaunchAngleSweepPoint,
    ParachuteDescentResults,
    PointMassBoostResults,
)
from YAADO_Core.modules.flight_dynamics.methods.constraint_analysis.analysis import (
    ConstraintAnalysis,
    ConstraintResults,
    plot_constraints,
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
from YAADO_Core.modules.flight_dynamics.methods.wing_design_loop.analysis import (
    DEFAULT_AIRFOIL,
    DEFAULT_TAPER,
    DEFAULT_WEIGHTS,
    WingDesignLoop,
    WingDesignResults,
    plot_mass_passes,
    sized_vehicle,
)
from YAADO_Core.modules.powerplant.containers import (
    ConicalInletResults,
    GrzywkaCycleResults,
    HeiserPrattResults,
    MultiShockInletResults,
    RamjetCycleResults,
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
    plot_burn_profile,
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
    SU2ConfigResults,
    SU2EulerResults,
    XfoilPolarResults,
)
from YAADO_Core.modules.wind_tunnel.methods.avl import avl_runner
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import AVLAnalysis
from YAADO_Core.modules.wind_tunnel.methods.induced_drag.analysis import (
    TrefftzInducedDragAnalysis,
    TrefftzInducedDragResults,
    plot_load_distribution,
)
from YAADO_Core.modules.wind_tunnel.methods.su2 import su2_euler
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_config_template import (
    SU2ConfigGeneration,
)
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_euler import SU2EulerAnalysis
from YAADO_Core.modules.wind_tunnel.methods.twist_optimization.analysis import (
    TwistOptimization,
    TwistResults,
    format_points_csv,
    plot_twist,
)
from YAADO_Core.modules.wind_tunnel.methods.xfoil import (
    neuralfoil_comparison,
    xfoil_runner,
)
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
            optional: it may be left blank and the solver resolves the value.
        description: Informative parameter explanation tooltip/hint.
        min_value: Optional minimum numerical bound.
        max_value: Optional maximum numerical bound.
        placeholder: Source of the value while an optional parameter is blank.
        choices: Values a ``str`` parameter may take on a given vehicle, offered as a list.
        preselect: Whether the form fills a blank choice with the first entry. Otherwise
            blank stays a valid choice that means ``placeholder``.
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

    def parse(self, raw: str) -> Any:
        """Convert text input to this parameter's type and check its bounds.

        Args:
            raw: User-entered text value.

        Returns:
            The parsed value, or ``None`` for a blank optional parameter.

        Raises:
            ValueError: If the text does not parse or the value is out of bounds.
        """
        text = raw.strip()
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


def wing_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """The vehicle's wings."""
    return tuple(Choice(name, name) for name in vehicle.get_components_by_type(WING_COMPONENTS))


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


def body_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """The vehicle's bodies, with their diameters."""
    bodies = vehicle.get_components_by_type(BODY_COMPONENTS)
    return tuple(Choice(name, f"{name}: {body.diameter:g} m") for name, body in bodies.items())


def _body_param(description: str) -> SolverParam:
    """The body to use when a vehicle has several."""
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


# Solvers that fly the vehicle with the 3-DOF analysis and so need a motor, a body and fins.
_FLIGHT_SOLVER_IDS: tuple[str, ...] = (
    "point_mass_3dof_boost",
    "parachute_descent",
    "launch_angle_optimizer",
)


def _first_body(vehicle: BaseVehicleConfig) -> str | None:
    """Name of the body the form preselects, or None without one."""
    return next(iter(vehicle.get_components_by_type(BODY_COMPONENTS)), None)


def mesh_domain_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """How much of the vehicle to mesh."""
    labels = {"auto": "auto: half if symmetric", "half": "half vehicle", "full": "full vehicle"}
    return tuple(Choice(domain, labels[domain]) for domain in GmshMeshAnalysis.DOMAINS)


# Wind, rail and thrust-direction options the launch angle sweep shares with the main run.
_BOOST_ENVIRONMENT_PARAMS: tuple[str, ...] = (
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


def slice_axis_choices(vehicle: BaseVehicleConfig) -> tuple[Choice, ...]:
    """CAD axes a vehicle can lie along."""
    return tuple(Choice(axis, f"{axis} axis") for axis in gmsh_slicer.AXES)


# Form fields for the options above, shared by the 3-DOF run and the launch angle optimizer.
_BOOST_ENVIRONMENT_SOLVER_PARAMS: tuple[SolverParam, ...] = (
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


#: Shared by the constraint analysis and the wing design loop.
_CONSTRAINT_PARAMS: tuple[SolverParam, ...] = (
    SolverParam(
        name="mass",
        label="Take-off Mass",
        symbol="m",
        unit="kg",
        param_type=float,
        default=None,
        description="Total mass at take-off; blank reads the vehicle file",
        min_value=1e-3,
        placeholder="from vehicle",
    ),
    SolverParam(
        name="thrust",
        label="Static Thrust",
        symbol="T0",
        unit="N",
        param_type=float,
        default=None,
        description="Sea-level static, all engines; blank reads the vehicle file",
        min_value=1e-3,
        placeholder="from vehicle",
    ),
    SolverParam(
        name="wing_area",
        label="Wing Area",
        symbol="S",
        unit="m^2",
        param_type=float,
        default=None,
        description="Reference area; blank reads the vehicle file",
        min_value=1e-3,
        placeholder="from vehicle",
    ),
    SolverParam(
        name="aspect_ratio",
        label="Aspect Ratio",
        symbol="AR",
        unit="-",
        param_type=float,
        default=None,
        description="b^2 / S; blank reads the vehicle file",
        min_value=1e-3,
        placeholder="from vehicle",
    ),
    SolverParam(
        name="cd0",
        label="Zero-Lift Drag Coefficient",
        symbol="C_D0",
        unit="-",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["cd0"],
        description="Cruise, climb and turn drag at zero lift",
        min_value=0.0001,
        max_value=1.0,
    ),
    SolverParam(
        name="oswald_efficiency",
        label="Oswald Efficiency",
        symbol="e",
        unit="-",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["oswald_efficiency"],
        description="Span efficiency of the drag polar",
        min_value=0.1,
        max_value=1.0,
    ),
    SolverParam(
        name="cl_max",
        label="Max Lift, Landing",
        symbol="CL_max",
        unit="-",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["cl_max"],
        description="Sets the stall limit on wing loading",
        min_value=0.1,
        max_value=5.0,
    ),
    SolverParam(
        name="stall_speed",
        label="Stall Speed",
        symbol="V_s",
        unit="m/s",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["stall_speed"],
        description="Highest acceptable, sea level",
        min_value=1.0,
        max_value=100.0,
    ),
    SolverParam(
        name="cruise_speed",
        label="Cruise Speed",
        symbol="V_c",
        unit="m/s",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["cruise_speed"],
        description="Level flight; subsonic, incompressible drag polar",
        min_value=1.0,
        max_value=200.0,
    ),
    SolverParam(
        name="cruise_altitude",
        label="Cruise Altitude",
        symbol="h_c",
        unit="m",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["cruise_altitude"],
        description="ISA altitude, also used for the turn",
        min_value=0.0,
        max_value=20000.0,
    ),
    SolverParam(
        name="climb_rate",
        label="Climb Rate",
        symbol="ROC",
        unit="m/s",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["climb_rate"],
        description="Required at sea level",
        min_value=0.0,
        max_value=100.0,
    ),
    SolverParam(
        name="climb_speed",
        label="Climb Speed",
        symbol="V_y",
        unit="m/s",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["climb_speed"],
        description="Airspeed in the climb",
        min_value=1.0,
        max_value=200.0,
    ),
    SolverParam(
        name="turn_load_factor",
        label="Turn Load Factor",
        symbol="n",
        unit="-",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["turn_load_factor"],
        description="Sustained level turn",
        min_value=1.0,
        max_value=12.0,
    ),
    SolverParam(
        name="turn_speed",
        label="Turn Speed",
        symbol="V_t",
        unit="m/s",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["turn_speed"],
        description="Airspeed in the turn",
        min_value=1.0,
        max_value=200.0,
    ),
    SolverParam(
        name="takeoff_distance",
        label="Take-off Ground Run",
        symbol="S_G",
        unit="m",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["takeoff_distance"],
        description="Longest acceptable, sea level, paved",
        min_value=5.0,
        max_value=5000.0,
    ),
    SolverParam(
        name="cl_max_takeoff",
        label="Max Lift, Take-off",
        symbol="CL_max,TO",
        unit="-",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["cl_max_takeoff"],
        description="Sets the lift-off speed",
        min_value=0.1,
        max_value=5.0,
    ),
    SolverParam(
        name="cl_takeoff",
        label="Ground Run Lift",
        symbol="CL_TO",
        unit="-",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["cl_takeoff"],
        description="Lift coefficient while rolling",
        min_value=0.0,
        max_value=3.0,
    ),
    SolverParam(
        name="cd_takeoff",
        label="Ground Run Drag",
        symbol="CD_TO",
        unit="-",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["cd_takeoff"],
        description="Drag coefficient while rolling",
        min_value=0.0,
        max_value=1.0,
    ),
    SolverParam(
        name="rolling_friction",
        label="Rolling Friction",
        symbol="mu",
        unit="-",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["rolling_friction"],
        description="Wheels on the runway",
        min_value=0.0,
        max_value=0.5,
    ),
    SolverParam(
        name="thrust_lapse_exponent",
        label="Thrust Lapse Exponent",
        symbol="n_T",
        unit="-",
        param_type=float,
        default=ConstraintAnalysis.DEFAULTS["thrust_lapse_exponent"],
        description="T/T_sl = (rho/rho_sl)^n",
        min_value=0.0,
        max_value=2.0,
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
        required_components_desc="Booster motor (SolidMotor), body geometry (Fuselage diameter), positive total_mass.",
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
        required_components_desc="Booster motor (SolidMotor), body geometry (Fuselage diameter), positive total_mass.",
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
                    f"Blank uses {HeiserPrattCycleAnalysis.DEFAULT_GAMMA_HOT} for kerosene. "
                    "Required for other fuels"
                ),
                min_value=1.0,
                placeholder="kerosene",
            ),
            SolverParam(
                name="fuel_lhv",
                label="Fuel Heating Value",
                symbol="LHV",
                unit="J/kg",
                param_type=float,
                default=None,
                description=f"Blank uses {LHV_KEROSENE:.3g} for kerosene. Required for other fuels",
                min_value=0.0,
                placeholder="kerosene",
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
                    f"Blank uses {HeiserPrattCycleAnalysis.DEFAULT_GAMMA_HOT} for kerosene. "
                    "Required for other fuels"
                ),
                min_value=1.0,
                placeholder="kerosene",
            ),
            SolverParam(
                name="fuel_lhv",
                label="Fuel Heating Value",
                symbol="LHV",
                unit="J/kg",
                param_type=float,
                default=None,
                description=f"Blank uses {LHV_KEROSENE:.3g} for kerosene. Required for other fuels",
                min_value=0.0,
                placeholder="kerosene",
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
                description="Inlet capture area, full capture. Blank uses the TOML throat",
                min_value=0.0,
                placeholder="throat",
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
                    f"Blank uses {HeiserPrattCycleAnalysis.DEFAULT_GAMMA_HOT} for kerosene. "
                    "Required for other fuels"
                ),
                min_value=1.0,
                placeholder="kerosene",
            ),
            SolverParam(
                name="fuel_lhv",
                label="Fuel Heating Value",
                symbol="LHV",
                unit="J/kg",
                param_type=float,
                default=None,
                description=f"Blank uses {LHV_KEROSENE:.3g} for kerosene. Required for other fuels",
                min_value=0.0,
                placeholder="kerosene",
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
                description="External cone half-angle. Blank uses spike_half_angle",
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
                description="Subsonic-diffuser total-pressure ratio",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"{ConicalInletAnalysis.DEFAULT_PI_DIFFUSER}",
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
                default=MultiShockInletAnalysis.DEFAULT_N_OBLIQUE,
                description="Number of ramps for the optimum schedule",
                min_value=0,
                max_value=MultiShockInletAnalysis.MAX_N_OBLIQUE,
            ),
            SolverParam(
                name="deflections_deg",
                label="Ramp Angles",
                symbol="θ_i",
                unit="deg",
                param_type=tuple,
                default=None,
                description="Comma-separated ramp increments, e.g. 7.6, 8.5. Blank uses the optimum",
                min_value=0.0,
                max_value=45.0,
                placeholder="optimum",
            ),
            SolverParam(
                name="pi_diffuser",
                label="Diffuser pt Ratio",
                symbol="π_d",
                unit="-",
                param_type=float,
                default=None,
                description="Subsonic-diffuser total-pressure ratio",
                min_value=0.0,
                max_value=1.0,
                placeholder=f"{MultiShockInletAnalysis.DEFAULT_PI_DIFFUSER}",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="trefftz_induced_drag",
        name="Trefftz-Plane Induced Drag",
        discipline="AERODYNAMICS",
        fidelity=TrefftzInducedDragAnalysis.fidelity,
        solver_cls=TrefftzInducedDragAnalysis,
        description=(
            "Minimum induced drag of one wing at a given lift, from the Trefftz plane. Uses "
            "span, sweep and dihedral; adds vertical winglets and a root bending limit."
        ),
        required_components_desc="A wing (Wings).",
        headline_outputs=(
            ("induced_drag", "N", "Induced Drag"),
            ("span_efficiency_factor", "-", "K = 1/e"),
            ("cl", "-", "Lift Coefficient"),
            ("cdi", "-", "Induced Drag Coefficient"),
        ),
        parameters=(
            SolverParam(
                name="wing_name",
                label="Wing",
                symbol="wing",
                unit="-",
                param_type=str,
                default=None,
                description="Wing that carries the lift",
                choices=wing_choices,
                preselect=True,
            ),
            SolverParam(
                name="lift",
                label="Lift",
                symbol="L",
                unit="N",
                param_type=float,
                default=None,
                description="Required lift. Blank uses the weight from mass_properties",
                min_value=1e-3,
                placeholder="weight",
            ),
            SolverParam(
                name="airspeed",
                label="Airspeed",
                symbol="V",
                unit="m/s",
                param_type=float,
                default=TrefftzInducedDragAnalysis.DEFAULT_AIRSPEED,
                description="True airspeed; incompressible theory, warns above Mach 0.3",
                min_value=1e-3,
                max_value=150.0,
            ),
            SolverParam(
                name="altitude",
                label="Altitude",
                symbol="h",
                unit="m",
                param_type=float,
                default=0.0,
                description="ISA altitude",
                min_value=0.0,
                max_value=30000.0,
            ),
            SolverParam(
                name="winglet_height",
                label="Winglet Height",
                symbol="h_w",
                unit="m",
                param_type=float,
                default=0.0,
                description="Vertical winglet added at each tip, span unchanged; 0 for none",
                min_value=0.0,
            ),
            SolverParam(
                name="root_bending_ratio",
                label="Root Bending Limit",
                symbol="M_B/M_ell",
                unit="-",
                param_type=float,
                default=None,
                description="Root moment / elliptic wing's. Below 1: lighter spar, more drag. Blank: free",
                min_value=0.5,
                max_value=1.5,
                placeholder="free",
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
            ("neuralfoil_cl_rms", "-", "NeuralFoil RMS CL Difference"),
            ("neuralfoil_cd_rms", "-", "NeuralFoil RMS CD Difference"),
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
            SolverParam(
                name="xtr_top",
                label="Trip Upper x/c",
                symbol="xtr↑",
                unit="-",
                param_type=float,
                default=1.0,
                description="Forced transition on the upper surface; 1 leaves it free",
                min_value=0.001,
                max_value=1.0,
            ),
            SolverParam(
                name="xtr_bottom",
                label="Trip Lower x/c",
                symbol="xtr↓",
                unit="-",
                param_type=float,
                default=1.0,
                description="Forced transition on the lower surface; 1 leaves it free",
                min_value=0.001,
                max_value=1.0,
            ),
            SolverParam(
                name="compare_neuralfoil",
                label="Compare NeuralFoil",
                symbol="NF",
                unit="bool",
                param_type=bool,
                default=False,
                description="Overlay NeuralFoil on the XFOIL polar (needs the neuralfoil extra)",
            ),
        ),
    ),
    SolverDescriptor(
        solver_id="wing_twist",
        name="Multi-Point Wing Twist",
        discipline="AERODYNAMICS",
        fidelity=TwistOptimization.fidelity,
        solver_cls=TwistOptimization,
        description=(
            "One twist distribution with the least induced drag over several lift "
            "coefficients, weighted by how much of the mission each one is. Wing alone, "
            "AVL vortex lattice; compares with the untwisted wing and with each point's own "
            "best twist. Section profile drag can be added to the objective."
        ),
        required_components_desc="A wing (Wings).",
        headline_outputs=(
            ("verdict", "-", "Verdict"),
            ("twist_third", "deg", "Twist at 1/3 Semispan"),
            ("twist_two_thirds", "deg", "Twist at 2/3 Semispan"),
            ("twist_tip", "deg", "Twist at Tip"),
            ("camber", "-", "Camber [% chord]"),
            ("span_efficiency_untwisted", "-", "Span Efficiency, Untwisted"),
            ("span_efficiency", "-", "Span Efficiency, Twisted"),
            ("drag_saving", "-", "Drag Saved [%]"),
            ("compromise_cost", "-", "Cost of One Twist for All [%]"),
            ("trim_cost", "-", "Cost of Trim [%]"),
            ("profile_cd", "-", "Profile Drag CD, Weighted"),
            ("cg_from_apex", "m", "CG Aft of Root Leading Edge"),
        ),
        parameters=(
            SolverParam(
                name="cl_points",
                label="Lift Coefficients",
                symbol="CL_i",
                unit="-",
                param_type=tuple,
                default=TwistOptimization.DEFAULT_CL,
                description="Comma-separated, one per flight condition of the mission",
                min_value=0.01,
                max_value=1.5,
            ),
            SolverParam(
                name="weights",
                label="Weights",
                symbol="w_i",
                unit="-",
                param_type=tuple,
                default=TwistOptimization.DEFAULT_WEIGHTS,
                description="Share of each point, e.g. of the flight time; same count as CL",
                min_value=0.001,
            ),
            SolverParam(
                name="mach",
                label="Mach Number",
                symbol="M",
                unit="-",
                param_type=float,
                default=TwistOptimization.DEFAULT_MACH,
                description="Prandtl-Glauert correction",
                min_value=0.0,
                max_value=0.59,
            ),
            SolverParam(
                name="static_margin",
                label="Static Margin",
                symbol="SM",
                unit="-",
                param_type=float,
                default=None,
                description="Fraction of the mean chord S/b; places the CG and trims. Blank: no trim",
                min_value=-0.2,
                max_value=0.4,
                placeholder="no trim",
            ),
            SolverParam(
                name="trim_cl",
                label="Trim Lift Coefficient",
                symbol="CL_trim",
                unit="-",
                param_type=float,
                default=None,
                description="One of the lift coefficients above; blank takes the heaviest weight",
                min_value=0.01,
                max_value=1.5,
                placeholder="heaviest",
            ),
            SolverParam(
                name="camber",
                label="Camber",
                symbol="f/c",
                unit="%",
                param_type=float,
                default=None,
                description="Maximum camber of the sections; blank reads the root airfoil",
                min_value=-8.0,
                max_value=8.0,
                placeholder="from airfoil",
            ),
            SolverParam(
                name="optimize_camber",
                label="Optimize Camber",
                symbol="opt f",
                unit="-",
                param_type=bool,
                default=False,
                description="Treat camber as a design variable; needs a static margin",
            ),
            SolverParam(
                name="profile_drag",
                label="Add Profile Drag",
                symbol="cd",
                unit="-",
                param_type=bool,
                default=False,
                description="Section polar from NeuralFoil (uv sync --extra neuralfoil)",
            ),
            SolverParam(
                name="altitude",
                label="Altitude (for Re)",
                symbol="h",
                unit="m",
                param_type=float,
                default=0.0,
                description="ISA altitude of the Reynolds number for profile drag",
                min_value=0.0,
                max_value=20000.0,
            ),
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
            ("static_margin", "cal", "Static Margin"),
            ("neutral_point", "m", "Neutral Point from Nose"),
            ("moment_origin_x", "m", "Moment Reference from Nose"),
            ("cl_alpha", "1/rad", "Lift Slope CLα"),
            ("cm_alpha", "1/rad", "Pitching Moment Slope Cmα"),
            ("yaw_beta", "1/rad", "Yaw Stiffness Cnβ"),
            ("pitch_damping", "1/rad", "Pitch Damping Cmq"),
            ("roll_damping", "1/rad", "Roll Damping Clp"),
            ("cl_design", "-", "CL at the Design Angle"),
            ("cd_induced_design", "-", "Induced Drag at the Design Angle"),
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
                description="Blank uses the body's frontal area",
                min_value=1e-9,
                placeholder="body",
            ),
            SolverParam(
                name="ref_length",
                label="Reference Length",
                symbol="c_ref",
                unit="m",
                param_type=float,
                default=None,
                description="Chord and span of the moments; blank uses the body diameter (calibers)",
                min_value=1e-9,
                placeholder="body",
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
        solver_id="su2_euler_decks",
        name="SU2 Euler Config Decks",
        discipline="AERODYNAMICS",
        fidelity=SU2ConfigGeneration.fidelity,
        solver_cls=SU2ConfigGeneration,
        description=(
            "Writes one SU2 Euler deck per Mach number and angle of attack, with the ISA "
            "freestream and the body's frontal area and diameter as references. Decks only: "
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
                description="Force reference, e.g. a wing area. Blank uses the body frontal area",
                min_value=0.0,
                placeholder="body",
            ),
            SolverParam(
                name="ref_length",
                label="Reference Length",
                symbol="L_ref",
                unit="m",
                param_type=float,
                default=None,
                description="Moment reference, e.g. a mean chord. Blank uses the body diameter",
                min_value=0.0,
                placeholder="body",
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
        solver_id="su2_euler",
        name="SU2 Euler Flow",
        discipline="AERODYNAMICS",
        fidelity=SU2EulerAnalysis.fidelity,
        solver_cls=SU2EulerAnalysis,
        description=(
            "Meshes the vehicle (or takes a saved mesh), runs SU2's compressible Euler solver "
            "at every Mach number and angle of attack, and reads back drag, lift and pitching "
            "moment. Fits the normal-force slope and the aerodynamic center per Mach number."
        ),
        required_components_desc=(
            "SU2_CFD v8 on PATH. One axisymmetric body with nose_length, as for the Gmsh mesher, "
            "or a saved mesh."
        ),
        headline_outputs=(
            ("cd0", "-", "Drag Coefficient near 0 deg"),
            ("cd0_forebody", "-", "Drag Coefficient without Base"),
            ("cn_alpha", "1/rad", "Normal-Force Slope"),
            ("x_ac", "m", "Aerodynamic Center from Nose"),
            ("moment_origin_x", "m", "Moment Reference from Nose"),
            ("n_converged", "-", "Converged Cases"),
            ("n_tetrahedra", "-", "Mesh Cells"),
        ),
        parameters=(
            SolverParam(
                name="mach_list",
                label="Mach Numbers",
                symbol="M",
                unit="-",
                param_type=tuple,
                default=SU2EulerAnalysis.DEFAULT_MACH_LIST,
                description="Comma-separated freestream Mach numbers, 0.3 to 10",
                min_value=SU2EulerAnalysis.MIN_MACH,
                max_value=SU2EulerAnalysis.MAX_MACH,
            ),
            SolverParam(
                name="alpha_list_deg",
                label="Angles of Attack",
                symbol="α",
                unit="deg",
                param_type=tuple,
                default=SU2EulerAnalysis.DEFAULT_ALPHA_LIST_DEG,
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
                default=SU2EulerAnalysis.DEFAULT_ALTITUDE_M,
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
                default=SU2EulerAnalysis.DEFAULT_CELLS_PER_DIAMETER,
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
            SolverParam(
                name="iterations",
                label="Iteration Limit",
                symbol="N_it",
                unit="-",
                param_type=int,
                default=SU2EulerAnalysis.DEFAULT_ITERATIONS,
                description="Per case; a case stops earlier when its residual has converged",
                min_value=10,
                max_value=SU2EulerAnalysis.MAX_ITERATIONS,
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
        name="Gmsh Euler Mesh",
        discipline="AIRFRAME",
        fidelity=GmshMeshAnalysis.fidelity,
        solver_cls=GmshMeshAnalysis,
        description=(
            "Builds the body, fins and wings from the vehicle as one solid and fills the air "
            "around it with tetrahedra for inviscid flow. Saves the mesh in SU2 format with "
            "the markers the SU2 decks use, and a STEP file of the vehicle."
        ),
        required_components_desc=(
            "One axisymmetric body (AxisymmetricBody) with nose_length. Fins need chord_root and "
            "chord_tip; wings need root_le_from_nose to be meshed."
        ),
        headline_outputs=(
            ("n_tetrahedra", "-", "Tetrahedra"),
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
        required_components_desc="Booster motor (SolidMotor), body geometry (Fuselage diameter), positive total_mass.",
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
        solver_id="constraint_analysis",
        name="Constraint Analysis (T/W vs W/S)",
        discipline="FLIGHT DYNAMICS",
        fidelity=ConstraintAnalysis.fidelity,
        solver_cls=ConstraintAnalysis,
        description=(
            "Which requirement sizes the thrust and wing of a subsonic jet aircraft: cruise, "
            "climb, turn, take-off and stall. Draws the constraint diagram, and says what to "
            "change when the design point does not meet them."
        ),
        required_components_desc=(
            "Any vehicle; mass, turbojet thrust and wing are read from it or typed below."
        ),
        headline_outputs=(
            ("verdict", "-", "Verdict"),
            ("binding_constraint", "-", "Binding Constraint"),
            ("thrust", "N", "Static Thrust"),
            ("required_thrust", "N", "Required Thrust"),
            ("mass", "kg", "Take-off Mass"),
            ("max_mass", "kg", "Heaviest Feasible Mass"),
            ("wing_loading", "Pa", "Wing Loading"),
            ("max_wing_loading", "Pa", "Stall Limit W/S"),
            ("best_wing_area", "m^2", "Least-Thrust Wing Area"),
        ),
        parameters=_CONSTRAINT_PARAMS,
    ),
    SolverDescriptor(
        solver_id="wing_design_loop",
        name="Wing Design Loop",
        discipline="FLIGHT DYNAMICS",
        fidelity=WingDesignLoop.fidelity,
        solver_cls=WingDesignLoop,
        description=(
            "From requirements to a twisted wing in one run: constraint analysis, wing "
            "planform, then one twist for cruise, climb and turn. Saves the sized vehicle "
            "for the Hangar."
        ),
        required_components_desc="Any vehicle; mass and turbojet thrust from it or typed below.",
        headline_outputs=(
            ("verdict", "-", "Verdict"),
            ("mass_trace", "-", "Mass by Pass"),
            ("mass", "kg", "Take-off Mass"),
            ("airframe_mass", "kg", "Airframe Mass"),
            ("wing_loading", "Pa", "Wing Loading"),
            ("wing_area", "m^2", "Wing Area"),
            ("span", "m", "Span"),
            ("root_chord", "m", "Root Chord"),
            ("cl_cruise", "-", "CL, Cruise"),
            ("cl_climb", "-", "CL, Climb"),
            ("cl_turn", "-", "CL, Turn"),
            ("twist_tip", "deg", "Twist at Tip"),
            ("span_efficiency", "-", "Span Efficiency, Twisted"),
        ),
        parameters=(
            SolverParam(
                name="wing_loading",
                label="Design Wing Loading",
                symbol="W/S",
                unit="Pa",
                param_type=float,
                default=None,
                description="Blank takes the one that needs the least thrust",
                min_value=1.0,
                placeholder="least thrust",
            ),
            SolverParam(
                name="iterate_mass",
                label="Iterate Mass",
                symbol="m(S)",
                unit="-",
                param_type=bool,
                default=True,
                description="Airframe mass follows the wing (Noth fit) until it converges",
            ),
            SolverParam(
                name="airframe_factor",
                label="Airframe Mass Factor",
                symbol="k_af",
                unit="-",
                param_type=float,
                default=1.0,
                description="Above 1 for a heavier build than a sailplane",
                min_value=0.1,
                max_value=10.0,
            ),
            SolverParam(
                name="taper_ratio",
                label="Taper Ratio",
                symbol="lambda",
                unit="-",
                param_type=float,
                default=None,
                description=f"Blank: from the wing, else {DEFAULT_TAPER:g}",
                min_value=0.05,
                max_value=1.0,
                placeholder="from vehicle",
            ),
            SolverParam(
                name="sweep",
                label="Quarter-Chord Sweep",
                symbol="Lambda",
                unit="deg",
                param_type=float,
                default=None,
                description="Blank: from the wing, else unswept",
                min_value=-10.0,
                max_value=45.0,
                placeholder="from vehicle",
            ),
            SolverParam(
                name="airfoil",
                label="Airfoil",
                symbol="af",
                unit="-",
                param_type=str,
                default=None,
                description=f"Blank: from the wing, else {DEFAULT_AIRFOIL}",
                placeholder="from vehicle",
            ),
            SolverParam(
                name="weights",
                label="Weights: Cruise, Climb, Turn",
                symbol="w_i",
                unit="-",
                param_type=tuple,
                default=DEFAULT_WEIGHTS,
                description="Share of each condition in the twist",
            ),
            SolverParam(
                name="static_margin",
                label="Static Margin",
                symbol="SM",
                unit="-",
                param_type=float,
                default=None,
                description="Trims the wing in cruise. Blank: no trim",
                min_value=-0.2,
                max_value=0.4,
                placeholder="no trim",
            ),
            SolverParam(
                name="profile_drag",
                label="Add Profile Drag",
                symbol="cd",
                unit="-",
                param_type=bool,
                default=False,
                description="Section polar from NeuralFoil (uv sync --extra neuralfoil)",
            ),
            *(
                replace(p, description="With a wing: total. Without: mass without the airframe")
                if p.name == "mass"
                else p
                for p in _CONSTRAINT_PARAMS
                if p.name != "wing_area"
            ),
        ),
    ),
)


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
        boosters = vehicle.get_components_by_type(BOOSTER_COMPONENTS)
        if not boosters:
            return False, "Missing booster propulsion (SolidMotor / RocketMotor)"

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

        booster_name = next(iter(boosters.keys()))
        body_name = next(iter(bodies.keys()))
        return True, f"Ready ({booster_name}, {body_name}, {vehicle.total_mass:.1f} kg)"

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

    if descriptor.solver_id == "su2_euler_decks":
        bodies = vehicle.get_components_by_type(BODY_COMPONENTS)
        if not bodies:
            return True, "Ready; no body, so set the reference area and length"
        if len(bodies) > 1:
            return True, f"Ready; pick the body of the references among {', '.join(bodies)}"
        body_name, body = next(iter(bodies.items()))
        return True, f"Ready ({body_name}, diameter {body.diameter:g} m)"

    if descriptor.solver_id == "su2_euler":
        version, problem = su2_euler.su2_status()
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
        listed = f"Ready ({', '.join([shape.body.name, *modeled])})"
        return True, f"{listed}; not placed: {', '.join(shape.left_out)}" if shape.left_out else listed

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

    if descriptor.solver_id == "trefftz_induced_drag":
        wings = vehicle.get_components_by_type(WING_COMPONENTS)
        if not wings:
            return False, "Missing wing (Wings)"
        return True, f"Ready ({', '.join(wings)})"
    if descriptor.solver_id == "wing_twist":
        wings = vehicle.get_components_by_type((Wings,))
        if not wings:
            return False, "Missing wing (Wings)"
        problem = avl_runner.avl_problem()
        if problem is not None:
            return False, problem
        return True, f"Ready ({next(iter(wings))})"

    if descriptor.solver_id == "bates_grain":
        return True, "Ready; the grain comes from the options below, not from the vehicle"

    if descriptor.solver_id == "wing_design_loop":
        problem = avl_runner.avl_problem()
        if problem is not None:
            return False, problem
        missing = []
        if vehicle.total_mass is None:
            missing.append("mass")
        if not vehicle.get_components_by_type((TurbojetEngine,)):
            missing.append("thrust")
        if not vehicle.get_components_by_type((Wings,)):
            missing.append("aspect ratio")
        return True, f"Ready; enter below: {', '.join(missing)}" if missing else "Ready"

    if descriptor.solver_id == "constraint_analysis":
        missing = []
        if vehicle.total_mass is None:
            missing.append("mass")
        if not vehicle.get_components_by_type((TurbojetEngine,)):
            missing.append("thrust")
        if not vehicle.get_components_by_type((Wings,)):
            missing += ["wing area", "aspect ratio"]
        return True, f"Ready; enter below: {', '.join(missing)}" if missing else "Ready"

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
    elif isinstance(results, TrefftzInducedDragResults):
        logger.save_figure(plot_load_distribution(results), "load_distribution.png", show=False)
    elif isinstance(results, TwistResults):
        logger.save_figure(plot_twist(results), "twist.png", show=False)
        logger.save_artifact("points.csv", format_points_csv(results))
    elif isinstance(results, WingDesignResults):
        logger.save_figure(plot_constraints(results.constraint), "constraints.png", show=False)
        logger.save_figure(plot_twist(results.twist), "twist.png", show=False)
        if results.mass_passes:
            logger.save_figure(
                plot_mass_passes(results.mass_passes), "mass_convergence.png", show=False
            )
        logger.save_artifact("points.csv", format_points_csv(results.twist))
        logger.save_artifact(
            "sized_vehicle.toml",
            toml.dumps(
                sized_vehicle(vehicle, results.planform).model_dump(mode="json", exclude_none=True)
            ),
        )
    elif isinstance(results, ConstraintResults):
        logger.save_figure(plot_constraints(results), "constraints.png", show=False)
    elif isinstance(results, BatesGrainResults):
        if results.profile is not None:
            logger.save_figure(plot_burn_profile(results.profile), "burn_profile.png", show=False)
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
    elif isinstance(results, XfoilPolarResults):
        _save_xfoil_artifacts(logger, results, run_sweep, cancel_token)
    elif isinstance(results, AvlResults):
        logger.save_figure(avl_runner.plot_model(results), "avl_model.png", show=False)
        logger.save_figure(avl_runner.plot_loading(results), "loading.png", show=False)
        logger.save_figure(avl_runner.plot_coefficients(results), "coefficients.png", show=False)
        logger.save_artifact("sweep.csv", avl_runner.format_sweep_csv(results))
        if results.controls:
            logger.save_artifact("controls.csv", avl_runner.format_controls_csv(results))
    elif isinstance(results, SU2EulerResults):
        logger.save_figure(su2_euler.plot_coefficients(results), "coefficients.png", show=False)
        logger.save_figure(su2_euler.plot_residuals(results), "convergence.png", show=False)
        logger.save_artifact("coefficients.csv", su2_euler.format_points_csv(results))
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
    if isinstance(results, TwistResults):
        return results.assumptions
    if isinstance(results, WingDesignResults):
        return (*_constraint_warnings(results.constraint), *results.assumptions)
    if isinstance(results, ConstraintResults):
        return _constraint_warnings(results)
    if isinstance(results, HeiserPrattResults) and results.assumed_losses:
        return (f"Placeholder values used for: {', '.join(results.assumed_losses)}",)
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
    if isinstance(results, TrefftzInducedDragResults):
        return results.assumptions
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
            SU2ConfigResults,
            SU2EulerResults,
            GmshSliceResults,
            GmshMeshResults,
            OpenVSPExportResults,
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


def _constraint_warnings(results: ConstraintResults) -> tuple[str, ...]:
    """Say how to meet the requirements, and which inputs are still starting values."""
    warnings = []
    if not results.feasible:
        options = []
        if results.required_thrust > results.thrust:
            options.append(f"thrust of at least {results.required_thrust:.0f} N")
        if results.max_mass is not None:
            options.append(f"mass of at most {results.max_mass:.1f} kg")
        needed = results.requirements.envelope(results.best_wing_loading)
        if needed <= results.thrust_to_weight:
            options.append(f"a wing of about {results.best_wing_area:.2f} m^2")
        options.append("or a relaxed requirement")
        warnings.append(f"To meet all requirements: {', '.join(options)}.")
    if results.assumptions:
        names = ", ".join(a.split(" = ")[0] for a in results.assumptions)
        warnings.append(f"Still at starting values, check them: {names}.")
    return tuple(warnings)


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
    if results.neuralfoil is not None:
        logger.save_artifact(
            "neuralfoil.csv", neuralfoil_comparison.format_csv(results.neuralfoil)
        )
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
