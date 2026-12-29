"""SU2 configuration decks for a Mach number and angle-of-attack grid.

Writes one SU2 ``.cfg`` deck per (Mach, angle of attack) pair for SU2's compressible
Euler, laminar Navier-Stokes or RANS solver. The freestream state comes from the ISA
atmosphere at the chosen altitude, and the force and moment references from the vehicle:
the body's frontal area and diameter, about the vehicle CG, unless overridden (for example
with a wing area and mean chord). The decks name the mesh and the markers that the Gmsh
mesher writes. ``su2_runner`` runs them.

Reference:
    Economon, T. D. et al., "SU2: An Open-Source Suite for Multiphysics Simulation and
    Design", AIAA Journal 54(3), 2016.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, ClassVar

from YAADO_Core.ComponentStore import AERO_COMPONENTS, BODY_COMPONENTS
from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.atmosphere import AtmosphereState, isa_atmosphere
from YAADO_Core.Foundation.constants import SUTHERLAND_MU0, SUTHERLAND_T, T0_ISA
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.mesher_methods.gmsh_euler import (
    AIRFRAME,
    BASE,
    FARFIELD,
    MESH_FILENAME,
    SYMMETRY,
)
from YAADO_Core.modules.airframe.outer_shape import outer_shape_from_vehicle
from YAADO_Core.modules.wind_tunnel.containers import SU2Case, SU2ConfigResults

MANIFEST_FILENAME = "run_manifest.json"

#: Flow models by setting, with SU2's name of the solver and the name shown to the user.
FLOW_MODELS: dict[str, tuple[str, str]] = {
    "euler": ("EULER", "Euler"),
    "navier_stokes": ("NAVIER_STOKES", "Laminar Navier-Stokes"),
    "rans": ("RANS", "RANS"),
}
#: Turbulence models of ``rans`` by setting, with the name shown to the user.
TURBULENCE_MODELS: dict[str, str] = {"sa": "Spalart-Allmaras", "sst": "Menter SST"}

#: Numerics shared by every deck. Option names follow SU2 v8; a test has SU2_CFD read a deck
#: of every flow model.
SOLVER_SETTINGS: tuple[tuple[str, str], ...] = (
    ("MATH_PROBLEM", "DIRECT"),
    ("REF_DIMENSIONALIZATION", "DIMENSIONAL"),
    ("MARKER_FAR", f"( {FARFIELD} )"),
    ("MARKER_MONITORING", f"( {AIRFRAME}, {BASE} )"),
    ("MARKER_PLOTTING", f"( {AIRFRAME}, {BASE} )"),
    ("CONV_NUM_METHOD_FLOW", "JST"),
    ("CFL_NUMBER", "5.0"),
    ("HISTORY_OUTPUT", "(ITER, RMS_RES, AERO_COEFF, AERO_COEFF_SURF)"),
)
#: Largest number of iterations of a deck.
DEFAULT_ITERATIONS = 5000
#: A case has converged when the density residual is this many orders below the
#: freestream density, ...
RESIDUAL_ORDERS = 8.0
#: ... or when the drag coefficient stays within this fraction of itself ...
DRAG_TOLERANCE = 1e-3
#: ... over this many iterations.
DRAG_WINDOW = 200
#: Files a deck writes: a restart, the volume and surface solutions, and surface values.
DECK_OUTPUT_FILES = "(RESTART, PARAVIEW, SURFACE_PARAVIEW, SURFACE_CSV)"

#: Extra lines of an inviscid deck.
_EULER_SETTINGS: tuple[tuple[str, str], ...] = (
    ("MARKER_EULER", f"( {AIRFRAME}, {BASE} )"),
    ("NUM_METHOD_GRAD", "WEIGHTED_LEAST_SQUARES"),
    ("CONV_FIELD", "RMS_DENSITY"),
)
#: Extra lines of a viscous deck: adiabatic no-slip walls, Sutherland viscosity as in the ISA,
#: and a CFL number that grows, as the thin wall cells need. SU2's Cauchy value is the mean
#: relative change per iteration, so the drag cannot drift further than DRAG_TOLERANCE.
_VISCOUS_SETTINGS: tuple[tuple[str, str], ...] = (
    ("MARKER_HEATFLUX", f"( {AIRFRAME}, 0.0, {BASE}, 0.0 )"),
    ("INIT_OPTION", "TD_CONDITIONS"),
    ("VISCOSITY_MODEL", "SUTHERLAND"),
    ("MU_REF", f"{SUTHERLAND_MU0:g}"),
    ("MU_T_REF", f"{T0_ISA:g}"),
    ("SUTHERLAND_CONSTANT", f"{SUTHERLAND_T:g}"),
    ("NUM_METHOD_GRAD", "GREEN_GAUSS"),
    ("CFL_ADAPT", "YES"),
    ("CFL_ADAPT_PARAM", "( 0.1, 1.2, 1.0, 100.0, 0.001 )"),
    ("LINEAR_SOLVER", "FGMRES"),
    ("LINEAR_SOLVER_PREC", "ILU"),
    ("LINEAR_SOLVER_ERROR", "1E-2"),
    ("LINEAR_SOLVER_ITER", "10"),
    ("CONV_FIELD", "DRAG"),
    ("CONV_CAUCHY_ELEMS", f"{DRAG_WINDOW}"),
    ("CONV_CAUCHY_EPS", f"{DRAG_TOLERANCE / DRAG_WINDOW:g}"),
    ("CONV_STARTITER", f"{DRAG_WINDOW}"),
    ("WRT_FORCES_BREAKDOWN", "YES"),
)
#: Extra lines of a RANS deck: first-order upwind turbulence equations.
_RANS_SETTINGS: tuple[tuple[str, str], ...] = (
    ("CONV_NUM_METHOD_TURB", "SCALAR_UPWIND"),
    ("MUSCL_TURB", "NO"),
    ("TIME_DISCRE_TURB", "EULER_IMPLICIT"),
)
#: Extra lines of each turbulence model. The SST freestream is the calm atmosphere: with
#: 0.1% turbulence its specific dissipation is a few times speed over length, as Menter asks.
_TURBULENCE_SETTINGS: dict[str, tuple[tuple[str, str], ...]] = {
    "sa": (("KIND_TURB_MODEL", "SA"),),
    "sst": (
        ("KIND_TURB_MODEL", "SST"),
        ("SST_OPTIONS", "V2003m"),
        ("FREESTREAM_TURBULENCEINTENSITY", "0.001"),
        ("FREESTREAM_TURB2LAMVISCRATIO", "10.0"),
    ),
}


@dataclass(frozen=True)
class FlowModel:
    """Equations that SU2 solves.

    Attributes:
        name: A key of ``FLOW_MODELS``.
        turbulence: A key of ``TURBULENCE_MODELS`` for ``rans``, else None.
    """

    name: str
    turbulence: str | None = None

    @property
    def is_viscous(self) -> bool:
        """Whether the walls hold the flow, so that the mesh needs boundary-layer cells."""
        return self.name != "euler"

    @property
    def label(self) -> str:
        """Name shown to the user."""
        name = FLOW_MODELS[self.name][1]
        return f"{name}, {TURBULENCE_MODELS[self.turbulence]}" if self.turbulence else name

    @property
    def settings(self) -> tuple[tuple[str, str], ...]:
        """Deck lines that depend on the model."""
        solver = (("SOLVER", FLOW_MODELS[self.name][0]),)
        if not self.is_viscous:
            return solver + _EULER_SETTINGS
        if self.turbulence is None:
            return solver + _VISCOUS_SETTINGS
        return solver + _TURBULENCE_SETTINGS[self.turbulence] + _VISCOUS_SETTINGS + _RANS_SETTINGS


def resolve_flow_model(flow_model: str | None, turbulence_model: str | None) -> FlowModel:
    """Check the user's choice of the equations.

    Args:
        flow_model: A key of ``FLOW_MODELS``. There is no default: each model gives a
            different kind of result.
        turbulence_model: A key of ``TURBULENCE_MODELS``, for ``rans`` only.

    Returns:
        The flow model.

    Raises:
        ValueError: If a choice is missing, unknown or does not apply.
    """
    models, turbulence = ", ".join(FLOW_MODELS), ", ".join(TURBULENCE_MODELS)
    if not flow_model:
        raise ValueError(f"Set flow_model: one of {models}")
    if flow_model not in FLOW_MODELS:
        raise ValueError(f"flow_model must be one of {models}, got '{flow_model}'")
    if flow_model != "rans":
        if turbulence_model:
            raise ValueError(f"turbulence_model is for flow_model=rans only, not {flow_model}")
        return FlowModel(flow_model)
    if not turbulence_model:
        raise ValueError(f"flow_model=rans needs turbulence_model: one of {turbulence}")
    if turbulence_model not in TURBULENCE_MODELS:
        raise ValueError(f"turbulence_model must be one of {turbulence}, got '{turbulence_model}'")
    return FlowModel(flow_model, turbulence_model)


@dataclass(frozen=True)
class References:
    """Reference quantities of the force and moment coefficients.

    Attributes:
        area: Force reference area [m^2].
        length: Moment reference length [m].
        moment_origin_x: Moment reference point from the nose tip [m].
        flow_length: Length of the Reynolds number [m]: the body, or ``length`` without one.
        span: Reference length of the rolling and yawing moments [m]; 0 takes ``length``.
        moment_origin_z: Height of the moment reference point [m].
        wing: Reference wing, or None if the body or the settings give the references.
        notes: Lines describing the vehicle.
        assumptions: Choices made where the vehicle gives no value.
    """

    area: float
    length: float
    moment_origin_x: float
    flow_length: float
    span: float = 0.0
    moment_origin_z: float = 0.0
    wing: str | None = None
    notes: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()


def su2_config_filename(mach: float, alpha_deg: float) -> str:
    """Deck name of one case, e.g. ``su2_mach2p50_aoam2p00.cfg`` for Mach 2.5 at -2 deg."""
    mach_tag = f"{mach:.2f}".replace(".", "p")
    sign = "m" if alpha_deg < 0 else ""
    alpha_tag = f"{abs(alpha_deg):.2f}".replace(".", "p")
    return f"su2_mach{mach_tag}_aoa{sign}{alpha_tag}.cfg"


def build_su2_config(
    vehicle_name: str,
    case: SU2Case,
    flow: FlowModel,
    altitude_m: float,
    freestream: AtmosphereState,
    references: References,
    *,
    half_model: bool = False,
    iterations: int = DEFAULT_ITERATIONS,
    output_files: str = DECK_OUTPUT_FILES,
    mesh_filename: str = MESH_FILENAME,
) -> str:
    """Render the SU2 deck of one case.

    Args:
        vehicle_name: Vehicle the deck belongs to, for the header.
        case: Mach number, angle of attack and deck name, which also names the outputs.
        flow: Equations to solve.
        altitude_m: ISA altitude of ``freestream`` [m].
        freestream: Atmospheric state at ``altitude_m``.
        references: Reference quantities of the coefficients.
        half_model: Whether the mesh holds half of the vehicle. SU2 then integrates half of
            the forces, so half of the reference area keeps the coefficients of the whole
            vehicle.
        iterations: Largest number of iterations.
        output_files: SU2 ``OUTPUT_FILES`` list.
        mesh_filename: Mesh the deck reads, relative to the deck or absolute.

    Returns:
        The deck text.
    """
    stem = case.filename.rsplit(".", 1)[0]
    residual = math.log10(freestream.density) - RESIDUAL_ORDERS
    viscous_state = [
        f"REYNOLDS_LENGTH= {references.flow_length:.6g}",
        f"BREAKDOWN_FILENAME= {forces_filename(case)}",
    ]
    lines = [
        f"% YAADO SU2 case for vehicle {vehicle_name!r}: {flow.label}",
        f"% Mach {case.mach:g}, angle of attack {case.alpha:g} deg, ISA {altitude_m:g} m",
        f"% To run: SU2_CFD {case.filename} (needs the mesh {mesh_filename})",
        *(f"% {note}" for note in references.notes),
        "%",
        *(f"{key}= {value}" for key, value in (*flow.settings, *SOLVER_SETTINGS)),
        *([f"MARKER_SYM= ( {SYMMETRY} )"] if half_model else []),
        f"CONV_RESIDUAL_MINVAL= {residual:.2f}",
        f"ITER= {iterations}",
        f"OUTPUT_FILES= {output_files}",
        "%",
        f"MACH_NUMBER= {case.mach:g}",
        f"AOA= {case.alpha:g}",
        f"FREESTREAM_TEMPERATURE= {freestream.temperature:.3f}",
        f"FREESTREAM_PRESSURE= {freestream.pressure:.2f}",
        *(viscous_state if flow.is_viscous else []),
        "%",
        f"REF_ORIGIN_MOMENT_X= {references.moment_origin_x:.4f}",
        "REF_ORIGIN_MOMENT_Y= 0.0",
        f"REF_ORIGIN_MOMENT_Z= {references.moment_origin_z:g}",
        f"REF_AREA= {references.area / 2.0 if half_model else references.area:.6g}",
        f"REF_LENGTH= {references.length:.6g}",
        "%",
        f"MESH_FILENAME= {mesh_filename}",
        "MESH_FORMAT= SU2",
        f"SOLUTION_FILENAME= restart_{stem}.dat",
        f"RESTART_FILENAME= restart_{stem}.dat",
        f"VOLUME_FILENAME= flow_{stem}",
        f"SURFACE_FILENAME= surface_{stem}",
        f"CONV_FILENAME= history_{stem}",
    ]
    return "\n".join(lines) + "\n"


def forces_filename(case: SU2Case) -> str:
    """Name of the file with a case's pressure and friction forces."""
    return f"forces_{case.filename.rsplit('.', 1)[0]}.dat"


def resolve_references(
    vehicle: BaseVehicleConfig,
    *,
    ref_area: float | None = None,
    ref_length: float | None = None,
    ref_span: float | None = None,
    cg_from_nose: float | None = None,
    body_name: str | None = None,
) -> References:
    """Reference area, lengths and moment point about the vehicle CG, unless set.

    A wing with ``is_reference`` gives its area, mean aerodynamic chord and span. Without
    one they are the body's frontal area and, twice, its diameter.

    Args:
        vehicle: Vehicle with a reference wing or an axisymmetric body, unless the area and
            the length are set.
        ref_area: Force reference area [m^2].
        ref_length: Moment reference length [m].
        ref_span: Reference length of the rolling and yawing moments [m].
        cg_from_nose: Moment reference point [m].
        body_name: Main body, if several are at the origin.

    Returns:
        The references.

    Raises:
        ValueError: If no reference can be found or one is not positive.
    """
    notes: list[str] = []
    assumptions: list[str] = []
    bodies = vehicle.get_components_by_type(BODY_COMPONENTS)
    flow_length = max((body.length for body in bodies.values()), default=None)
    reference = vehicle.reference_wing
    if reference is not None:
        name, wing = reference
        ref_area = wing.area if ref_area is None else ref_area
        ref_length = wing.mean_aerodynamic_chord if ref_length is None else ref_length
        ref_span = wing.span if ref_span is None else ref_span
        notes.append(f"reference wing {name}: area {wing.area:g} m^2, span {wing.span:g} m")
    elif ref_area is None or ref_length is None:
        _, body = vehicle.main_body(body_name)
        flow_length = body.length
        ref_area = math.pi / 4.0 * body.diameter**2 if ref_area is None else ref_area
        ref_length = body.diameter if ref_length is None else ref_length
        notes.append(f"body: length {body.length:g} m, diameter {body.diameter:g} m")
    ref_span = ref_length if ref_span is None else ref_span
    if min(ref_area, ref_length, ref_span) <= 0.0:
        raise ValueError("ref_area, ref_length and ref_span must be positive")
    for surface_name, surface in vehicle.get_components_by_type(AERO_COMPONENTS).items():
        notes.append(f"surface {surface_name}: span {surface.span:g} m")
    if cg_from_nose is None:
        if vehicle.mass_properties is not None:
            cg_from_nose = vehicle.mass_properties.cg_from_nose
        else:
            cg_from_nose = 0.0
            assumptions.append("No vehicle CG: moments are taken about the nose tip.")
    mass = vehicle.mass_properties
    return References(
        area=ref_area,
        length=ref_length,
        moment_origin_x=cg_from_nose,
        flow_length=flow_length or ref_length,
        span=ref_span,
        moment_origin_z=0.0 if mass is None or mass.cg_z is None else mass.cg_z,
        wing=None if reference is None else reference[0],
        notes=tuple(notes),
        assumptions=tuple(assumptions),
    )


def case_grid(mach_list: tuple[float, ...], alpha_list_deg: tuple[float, ...]) -> tuple[SU2Case, ...]:
    """Every Mach number with every angle of attack, Mach-major.

    Raises:
        ValueError: If two cases would share a deck name.
    """
    cases = tuple(
        SU2Case(mach=mach, alpha=alpha, filename=su2_config_filename(mach, alpha))
        for mach in mach_list
        for alpha in alpha_list_deg
    )
    if len({case.filename for case in cases}) != len(cases):
        raise ValueError("Mach numbers and angles of attack must differ at two decimals")
    return cases


class SU2ConfigGeneration(BaseAnalysis[SU2ConfigResults]):
    """SU2 decks for every (Mach, angle of attack) pair of a grid.

    Example:
        analysis = SU2ConfigGeneration()
        analysis.setup(vehicle, flow_model="euler", mach_list=(1.5, 2.5))
        results = analysis.execute()
        n_decks = results.n_configs
    """

    fidelity = FidelityLevel.LEVEL_2

    DEFAULT_MACH_LIST: ClassVar[tuple[float, ...]] = (0.8, 1.5, 2.0, 2.5, 3.0)
    DEFAULT_ALPHA_LIST_DEG: ClassVar[tuple[float, ...]] = (0.0,)
    DEFAULT_ALTITUDE_M: ClassVar[float] = 0.0
    DEFAULT_DOMAIN: ClassVar[str] = "auto"
    DOMAINS: ClassVar[tuple[str, ...]] = ("auto", "half", "full")
    MAX_CASES: ClassVar[int] = 400

    def __init__(self, name: str = "su2_decks") -> None:
        super().__init__(name)
        self._vehicle_name = ""
        self._cases: tuple[SU2Case, ...] = ()
        self._altitude = self.DEFAULT_ALTITUDE_M
        self._freestream = isa_atmosphere(self.DEFAULT_ALTITUDE_M)
        self._flow = FlowModel("euler")
        self._references = References(1.0, 1.0, 0.0, 1.0)
        self._half_model = False
        self._assumptions: tuple[str, ...] = ()

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        flow_model: str | None = None,
        turbulence_model: str | None = None,
        mach_list: tuple[float, ...] = DEFAULT_MACH_LIST,
        alpha_list_deg: tuple[float, ...] = DEFAULT_ALPHA_LIST_DEG,
        altitude_m: float = DEFAULT_ALTITUDE_M,
        ref_area: float | None = None,
        ref_length: float | None = None,
        cg_from_nose: float | None = None,
        domain: str = DEFAULT_DOMAIN,
        body_name: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Resolve the flow model, the reference quantities and the case grid.

        Args:
            vehicle: Vehicle with a reference wing or an axisymmetric body, unless both
                references are set.
            flow_model: ``euler``, ``navier_stokes`` (laminar) or ``rans``. Has no default.
            turbulence_model: ``sa`` or ``sst``, for ``rans`` only.
            mach_list: Freestream Mach numbers.
            alpha_list_deg: Angles of attack [deg].
            altitude_m: ISA altitude of the freestream [m].
            ref_area: Force reference area [m^2]. Defaults to the reference wing's area, or
                the body's frontal area without one.
            ref_length: Moment reference length [m]. Defaults to the reference wing's mean
                chord, or the body diameter.
            cg_from_nose: Moment reference point [m]. Defaults to the vehicle CG.
            domain: ``half`` or ``full`` model mesh. ``auto`` takes half if the vehicle is
                symmetric about y = 0, as the Gmsh mesher decides with its defaults.
            body_name: Main body, if several are at the origin.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            ValueError: If no flow model is set, no reference can be found, or a setting is
                out of range.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        flow = resolve_flow_model(flow_model, turbulence_model)
        if not mach_list or not alpha_list_deg:
            raise ValueError("Give at least one Mach number and one angle of attack")
        if any(mach <= 0.0 for mach in mach_list):
            raise ValueError(f"Mach numbers must be positive, got {mach_list}")
        if len(mach_list) * len(alpha_list_deg) > self.MAX_CASES:
            raise ValueError(f"The grid has more than {self.MAX_CASES} cases")
        if domain not in self.DOMAINS:
            raise ValueError(f"domain must be one of {', '.join(self.DOMAINS)}, got '{domain}'")

        references = resolve_references(
            vehicle, ref_area=ref_area, ref_length=ref_length, cg_from_nose=cg_from_nose,
            body_name=body_name,
        )
        cases = case_grid(mach_list, alpha_list_deg)
        assumptions = list(references.assumptions)
        half_model = domain == "half"
        if domain == "auto":
            try:
                half_model = outer_shape_from_vehicle(vehicle, body_name=body_name).has_symmetry_plane
            except (KeyError, TypeError, ValueError):
                assumptions.append(
                    "The vehicle's shape cannot be resolved, so the decks are for a full model; "
                    "set domain=half for a half-model mesh."
                )

        self._vehicle_name = vehicle.name
        self._cases = cases
        self._flow = flow
        self._altitude = altitude_m
        self._freestream = isa_atmosphere(altitude_m)
        self._references = references
        self._half_model = half_model
        layers = (
            f" with boundary_layers=true, mach={max(mach_list):g} and altitude_m={altitude_m:g}"
            if flow.is_viscous
            else ""
        )
        decks_only = (
            f"Decks only, for a {'half' if half_model else 'full'} model: make {MESH_FILENAME} "
            f"with the Gmsh mesher{layers}, then run SU2_CFD on each deck next to it."
        )
        self._assumptions = (decks_only, *assumptions)
        self.logger.info(
            "Configured %d SU2 decks (%s) for vehicle '%s' at %.0f m (A_ref %.4g m^2, L_ref %.4g m)",
            len(cases),
            flow.label,
            vehicle.name,
            altitude_m,
            references.area,
            references.length,
        )

    def _compute(self, **kwargs: Any) -> SU2ConfigResults:
        """Render every deck and save the decks and their manifest through the logger."""
        for case in self._cases:
            deck = build_su2_config(
                self._vehicle_name,
                case,
                self._flow,
                self._altitude,
                self._freestream,
                self._references,
                half_model=self._half_model,
            )
            self.logger.save_artifact(case.filename, deck)
        self.logger.save_json(self._cases, MANIFEST_FILENAME)
        return SU2ConfigResults(
            name=self.name,
            fidelity=self.fidelity,
            cases=self._cases,
            n_configs=len(self._cases),
            flow_model=self._flow.name,
            turbulence_model=self._flow.turbulence,
            altitude=self._altitude,
            freestream_temperature=self._freestream.temperature,
            freestream_pressure=self._freestream.pressure,
            freestream_density=self._freestream.density,
            ref_area=self._references.area,
            ref_length=self._references.length,
            moment_origin_x=self._references.moment_origin_x,
            mesh_filename=MESH_FILENAME,
            is_half=self._half_model,
            assumptions=self._assumptions,
        )

    def validate_results(self, results: SU2ConfigResults) -> bool:
        """Check one uniquely named deck per case and a physical freestream.

        Args:
            results: Results produced by :meth:`execute`.

        Returns:
            True if all checks pass.
        """
        names = {case.filename for case in results.cases}
        return (
            results.n_configs == len(names) > 0
            and results.freestream_pressure > 0.0
            and results.freestream_temperature > 0.0
        )
