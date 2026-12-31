"""Tests for the UI-free solver catalog: compatibility, parameter parsing and execution."""

from __future__ import annotations

import re
import signal
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest

from Terminal import solvers
from Terminal.solvers import (
    COMMON_AIRFOILS,
    REPAIRED_SOLVERS,
    Choice,
    PipelineStage,
    SolverDescriptor,
    SolverParam,
    SolverRun,
    aero_surface_choices,
    airfoil_choices,
    body_choices,
    check_solver_compatibility,
    execute_solver,
    mesh_domain_choices,
    mesh_file_choices,
    mesh_surface_choices,
    motor_file_choices,
    resolve_fins_name,
    run_stage,
    step_file_choices,
)
from YAADO_Core.ComponentStore import InletGeometry, MassProperties, RamjetEngine
from YAADO_Core.Foundation.analysis_base import FidelityLevel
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
from YAADO_Core.modules.airframe.gmsh_process import gmsh_problem
from YAADO_Core.modules.airframe.mesher_methods import gmsh_euler
from YAADO_Core.modules.flight_dynamics.containers import PointMassBoostResults
from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
    PointMass3DOFBoostAnalysis,
)
from YAADO_Core.modules.powerplant.containers import (
    ConicalInletResults,
    GrzywkaCycleResults,
    HeiserPrattResults,
    MultiShockInletResults,
    RamjetCycleResults,
    SolidMotorResults,
)
from YAADO_Core.modules.powerplant.cycle_methods.heiser_pratt import (
    HeiserPrattCycleAnalysis,
)
from YAADO_Core.modules.powerplant.motor_methods.bates import BatesGrainResults
from YAADO_Core.modules.stability_control.containers import (
    AckeretFinResults,
    BarrowmanExtendedResults,
    BarrowmanStabilityResults,
    DatcomStabilityResults,
)
from YAADO_Core.modules.stability_control.methods.barrowman.barrowman_stability import (
    BarrowmanStabilityAnalysis,
)
from YAADO_Core.modules.wind_tunnel.containers import (
    AvlResults,
    SU2ConfigResults,
    XfoilPolarResults,
)
from YAADO_Core.modules.wind_tunnel.methods.avl import avl_runner
from YAADO_Core.modules.wind_tunnel.methods.su2 import su2_runner
from YAADO_Core.modules.wind_tunnel.methods.xfoil import xfoil_runner

HARPOON_PATH = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")
ALVRJ_PATH = Path("Hangar/examples/ALVRJ/ALVRJ.toml").resolve()

# Pictographs. Greek letters, arrows and mathematical symbols stay allowed.
EMOJI = re.compile("[\U0001f1e6-\U0001faff\u2600-\u27bf]")


def test_catalog_lists_only_repaired_solvers() -> None:
    """The catalog holds the verified solvers, in the order the interfaces show them."""
    assert [d.solver_id for d in REPAIRED_SOLVERS] == [
        "point_mass_3dof_boost",
        "parachute_descent",
        "landing_dispersion",
        "aircraft_performance",
        "heiser_pratt_cycle",
        "mattingly_cycle",
        "grzywka_nozzle",
        "conical_inlet",
        "multi_shock_inlet",
        "xfoil_polar",
        "drag_buildup",
        "avl_vortex_lattice",
        "su2_decks",
        "su2",
        "gmsh_euler_mesh",
        "gmsh_step_slicer",
        "openvsp_model",
        "inertia_buildup",
        "barrowman_stability",
        "barrowman_extended",
        "datcom_class_stability",
        "ackeret_fin_check",
        "launch_angle_optimizer",
        "bates_grain",
        "solid_motor",
    ]

    trajectory = REPAIRED_SOLVERS[0]
    assert trajectory.solver_cls is PointMass3DOFBoostAnalysis
    assert trajectory.fidelity == FidelityLevel.LEVEL_0
    assert trajectory.discipline == "FLIGHT DYNAMICS"

    ramjet = _ramjet_descriptor()
    assert ramjet.solver_cls is HeiserPrattCycleAnalysis
    assert ramjet.fidelity == FidelityLevel.LEVEL_2
    assert ramjet.discipline == "PROPULSION"

    assert _stability_descriptor().solver_cls is BarrowmanStabilityAnalysis


def test_catalog_texts_have_no_emojis() -> None:
    """No text of a solver that an interface shows contains an emoji."""
    for d in REPAIRED_SOLVERS:
        texts = [d.name, d.discipline, d.description, d.required_components_desc]
        texts += [text for _, unit, title in d.headline_outputs for text in (unit, title)]
        texts += [text for p in d.parameters for text in (p.label, p.unit, p.description)]
        assert not [text for text in texts if EMOJI.search(text)], d.solver_id


def test_boost_compatibility_names_the_missing_part() -> None:
    """The boost needs a vehicle with a body and a mass, and says which is missing."""
    boost = REPAIRED_SOLVERS[0]
    ready, message = check_solver_compatibility(boost, None)
    assert not ready
    assert "No active vehicle loaded" in message

    no_body = BaseVehicleConfig.from_toml(HARPOON_PATH)
    no_body.bodies.clear()
    no_mass = BaseVehicleConfig.from_toml(HARPOON_PATH)
    no_mass.mass_properties = None
    for vehicle, missing in (
        (BaseVehicleConfig(name="EmptyRocket"), "fuselage/body"),
        (no_body, "fuselage/body"),
        (no_mass, "positive total_mass"),
    ):
        ready, message = check_solver_compatibility(boost, vehicle)
        assert not ready
        assert missing in message


@pytest.mark.parametrize(
    "solver_id",
    ["point_mass_3dof_boost", "parachute_descent", "launch_angle_optimizer", "solid_motor"],
)
def test_vehicle_without_a_motor_asks_for_a_motor_file(solver_id: str) -> None:
    """A motor file makes up for the missing motor, so the solver stays available."""
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == solver_id)
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    vehicle.propulsion.clear()
    ready, message = check_solver_compatibility(descriptor, vehicle)
    assert ready
    assert "pick a motor file" in message
    with pytest.raises(ValueError, match="no component matching"):
        execute_solver(descriptor, vehicle, enable_logging=False)


@pytest.mark.parametrize("path", [HARPOON_PATH, ALVRJ_PATH])
def test_boost_is_ready_for_the_reference_examples(path: Path) -> None:
    """Both reference vehicles can run the boost."""
    ready, message = check_solver_compatibility(
        REPAIRED_SOLVERS[0], BaseVehicleConfig.from_toml(path)
    )
    assert ready
    assert "Ready" in message


def test_boost_picks_the_fins_among_the_surfaces() -> None:
    """The fin set is chosen by its name, and a vehicle without surfaces has none."""
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    assert next(iter(vehicle.aero_surfaces)) != "aft_control_fins"
    assert resolve_fins_name(vehicle) == "aft_control_fins"

    vehicle.aero_surfaces.clear()
    assert resolve_fins_name(vehicle) is None


def _param(
    param_type: type, min_value: float | None = None, max_value: float | None = None
) -> SolverParam:
    return SolverParam(
        name="p",
        label="P",
        symbol="p",
        unit="-",
        param_type=param_type,
        default=0,
        min_value=min_value,
        max_value=max_value,
    )


def test_solver_param_parse_numbers_and_bounds() -> None:
    """Verify numeric parsing honors the declared type and min/max bounds."""
    angle = _param(float, min_value=0.0, max_value=90.0)
    assert angle.parse(" 45.5 ") == 45.5
    assert _param(int).parse("7") == 7
    with pytest.raises(ValueError, match="<= 90.0"):
        angle.parse("95")
    with pytest.raises(ValueError, match=">= 0.0"):
        angle.parse("-1")
    with pytest.raises(ValueError):
        angle.parse("abc")


def test_solver_param_parse_bool() -> None:
    """Verify boolean parsing accepts true/false spellings and rejects anything else."""
    flag = _param(bool)
    assert flag.parse("True") is True
    assert flag.parse("no") is False
    with pytest.raises(ValueError, match="true or false"):
        flag.parse("maybe")


def test_solver_param_parse_blank_only_for_optional() -> None:
    """Verify blank text means None for an optional parameter and is invalid otherwise."""
    optional = SolverParam(
        name="p", label="P", symbol="p", unit="-", param_type=float, default=None, min_value=1.0
    )
    assert optional.parse("  ") is None
    assert optional.parse("2.5") == 2.5
    with pytest.raises(ValueError, match=">= 1.0"):
        optional.parse("0.5")
    with pytest.raises(ValueError):
        _param(float).parse("")


def test_execute_solver_merges_defaults_without_logging() -> None:
    """Verify overrides merge over catalog defaults and a non-logged run has no output dir."""
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    desc = REPAIRED_SOLVERS[0]

    run = execute_solver(desc, vehicle, {"launch_angle_deg": 45.0}, enable_logging=False)

    assert isinstance(run.results, PointMassBoostResults)
    assert run.output_dir is None
    assert run.params["launch_angle_deg"] == 45.0
    assert run.params["altitude_m"] == desc.default_params["altitude_m"]
    assert run.params["fins_name"] == "aft_control_fins"


def test_execute_solver_rejects_incompatible_vehicle() -> None:
    """Verify an incompatible vehicle raises instead of failing inside the solver."""
    with pytest.raises(ValueError, match="fuselage/body"):
        execute_solver(REPAIRED_SOLVERS[0], BaseVehicleConfig(name="EmptyRocket"))


def test_execute_solver_skips_sweep_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify run_sweep=False still logs results and figures but writes no sweep files."""
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    monkeypatch.chdir(tmp_path)

    run = execute_solver(REPAIRED_SOLVERS[0], vehicle, run_sweep=False)

    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    assert (run_dir / "results.json").is_file()
    assert (run_dir / "figures" / "boost_phase.png").is_file()
    assert not (run_dir / "figures" / "launch_angle_sweep.png").exists()
    assert not (run_dir / "artifacts" / "launch_angle_sweep.csv").exists()


def _ramjet_descriptor() -> SolverDescriptor:
    return next(d for d in REPAIRED_SOLVERS if d.solver_id == "heiser_pratt_cycle")


def test_ramjet_compatibility_follows_the_vehicle_propulsion() -> None:
    """The ramjet cycle is ready only for a vehicle with exactly one ramjet."""
    descriptor = _ramjet_descriptor()
    ready, message = check_solver_compatibility(
        descriptor, BaseVehicleConfig.from_toml(ALVRJ_PATH)
    )
    assert ready
    assert "sustainer" in message

    ready, message = check_solver_compatibility(
        descriptor, BaseVehicleConfig.from_toml(HARPOON_PATH)
    )
    assert not ready
    assert "Missing ramjet" in message

    engine = RamjetEngine(design_mach=2.5, combustor_temp=2000.0, nozzle_area_ratio=2.0)
    twin = BaseVehicleConfig(name="twin", propulsion={"left": engine, "right": engine})
    ready, message = check_solver_compatibility(descriptor, twin)
    assert not ready
    assert "left" in message and "right" in message


def test_ramjet_takes_blank_parameters_from_the_vehicle() -> None:
    """Mach and Tt4 come from the TOML while blank, and given values replace them."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    results = execute_solver(_ramjet_descriptor(), vehicle, enable_logging=False).results
    assert isinstance(results, HeiserPrattResults)
    assert results.inputs.mach == 2.6
    assert results.inputs.tt4 == 2150.0
    assert results.thrust_real > 10000.0

    params = {"mach": 3.0, "altitude_m": 12000.0, "eta_inlet": 0.7}
    results = execute_solver(_ramjet_descriptor(), vehicle, params, enable_logging=False).results
    assert isinstance(results, HeiserPrattResults)
    assert results.inputs.mach == 3.0
    assert results.inputs.altitude == 12000.0
    assert results.inputs.eta_inlet == 0.7


def test_ramjet_without_a_throat_needs_a_mass_flow() -> None:
    """A throatless ramjet can run, but fails with a message until the flow is set."""
    engine = RamjetEngine(design_mach=2.5, combustor_temp=2000.0, nozzle_area_ratio=2.0)
    vehicle = BaseVehicleConfig(name="no_throat", propulsion={"ramjet": engine})
    descriptor = _ramjet_descriptor()
    ready, message = check_solver_compatibility(descriptor, vehicle)
    assert ready
    assert "air mass flow" in message

    failed = run_stage(vehicle, PipelineStage(descriptor, {}), enable_logging=False)
    assert failed.run is None
    assert failed.error

    stage = PipelineStage(descriptor, {"mdot_air": 12.0})
    outcome = run_stage(vehicle, stage, enable_logging=False)
    assert outcome.run is not None
    assert isinstance(outcome.run.results, HeiserPrattResults)
    assert outcome.run.results.mdot_air == 12.0


def test_execute_ramjet_saves_figures_and_mach_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a logged ramjet run saves both figures, the sweep CSV and the results."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    monkeypatch.chdir(tmp_path)

    run = execute_solver(_ramjet_descriptor(), vehicle)

    assert isinstance(run.results, HeiserPrattResults)
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    assert (run_dir / "results.json").is_file()
    assert (run_dir / "figures" / "cycle_stations.png").is_file()
    assert (run_dir / "figures" / "mach_sweep.png").is_file()
    assert (run_dir / "artifacts" / "mach_sweep.csv").is_file()


def test_execute_ramjet_skips_sweep_but_keeps_station_figure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify run_sweep=False removes only the sweep artifacts."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    monkeypatch.chdir(tmp_path)

    run = execute_solver(_ramjet_descriptor(), vehicle, run_sweep=False)

    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    assert (run_dir / "figures" / "cycle_stations.png").is_file()
    assert not (run_dir / "figures" / "mach_sweep.png").exists()
    assert not (run_dir / "artifacts" / "mach_sweep.csv").exists()


def test_execute_cancelled_while_saving_leaves_no_flightlogs_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run cancelled after it wrote its figures deletes its half-written run folder."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    monkeypatch.chdir(tmp_path)
    token = CancelToken()
    save = solvers._save_run_artifacts
    run_dirs: list[Path] = []

    def save_then_cancel(logger: FlightLogger, *args: Any) -> None:
        save(logger, *args)
        run_dirs.append(tmp_path / logger.output_dir)
        assert (run_dirs[0] / "figures" / "cycle_stations.png").is_file()
        token.cancel()

    monkeypatch.setattr(solvers, "_save_run_artifacts", save_then_cancel)
    with pytest.raises(RunCancelledError):
        execute_solver(_ramjet_descriptor(), vehicle, cancel_token=token)
    assert run_dirs and not run_dirs[0].exists()
    assert list((tmp_path / "FlightLogs").iterdir()) == []


def test_execute_with_a_cancelled_token_does_not_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    monkeypatch.chdir(tmp_path)
    token = CancelToken()
    token.cancel()
    with pytest.raises(RunCancelledError):
        execute_solver(_ramjet_descriptor(), vehicle, cancel_token=token)
    assert list((tmp_path / "FlightLogs").iterdir()) == []


def test_execute_ramjet_warns_until_every_loss_is_set() -> None:
    """Verify the run names placeholder losses and stops when all are given."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    desc = _ramjet_descriptor()

    run = execute_solver(desc, vehicle, {"eta_inlet": 0.8}, enable_logging=False)
    assert len(run.warnings) == 1
    assert "combustor_pressure_ratio" in run.warnings[0]
    assert "inlet_recovery" not in run.warnings[0]

    params = {"eta_inlet": 0.8, "pi_cc": 0.9, "pi_nozzle": 0.95, "eta_b": 0.9}
    assert execute_solver(desc, vehicle, params, enable_logging=False).warnings == ()



def _stability_descriptor() -> SolverDescriptor:
    return next(d for d in REPAIRED_SOLVERS if d.solver_id == "barrowman_stability")


def test_stability_compatibility_reports_the_method_error() -> None:
    """Verify the readiness check reuses the geometry validation of the method."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    ready, message = check_solver_compatibility(_stability_descriptor(), vehicle)
    assert ready
    assert "aft_control_fins" in message

    vehicle.aero_surfaces.pop("aft_control_fins")
    ready, message = check_solver_compatibility(_stability_descriptor(), vehicle)
    assert not ready
    assert "no fin set" in message


def test_execute_stability_saves_cp_sweep_and_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a logged stability run saves the CP sweep and flags a low margin."""
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)

    run = execute_solver(_stability_descriptor(), vehicle, {"mach": 0.5})

    assert isinstance(run.results, BarrowmanStabilityResults)
    assert run.results.mach == 0.5
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    assert (run_dir / "results.json").is_file()
    assert (run_dir / "figures" / "cp_vs_mach.png").is_file()
    assert (run_dir / "artifacts" / "cp_vs_mach.csv").is_file()
    assert any("below the required" in w for w in run.warnings)


def test_execute_stability_flags_an_unstable_vehicle() -> None:
    """Verify a CG behind the CP gives an instability warning."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    run = execute_solver(
        _stability_descriptor(), vehicle, {"cg_from_nose": 4.0}, enable_logging=False
    )
    assert isinstance(run.results, BarrowmanStabilityResults)
    assert run.results.static_margin < 0.0
    assert any("Statically unstable" in w for w in run.warnings)


def test_execute_ackeret_saves_comparison_and_flags_instability(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a logged Ackeret run saves the method comparison and warns when unstable."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    monkeypatch.chdir(tmp_path)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "ackeret_fin_check")

    run = execute_solver(descriptor, vehicle, {"mach": 2.5, "cg_from_nose": 4.0})

    assert isinstance(run.results, AckeretFinResults)
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    assert (run_dir / "figures" / "method_comparison.png").is_file()
    assert (run_dir / "artifacts" / "method_comparison.csv").is_file()
    assert any("Statically unstable at Mach 2.5" in w for w in run.warnings)


def test_execute_datcom_saves_supersonic_cp_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a logged DATCOM-class run saves its CP sweep and flags the unstable Harpoon.

    The aft fins lose their lift in the wing vortices, so the CP lies ahead of the CG.
    """
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "datcom_class_stability")

    run = execute_solver(descriptor, vehicle, {"mach": 2.5})

    assert isinstance(run.results, DatcomStabilityResults)
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    assert (run_dir / "figures" / "cp_vs_mach.png").is_file()
    assert (run_dir / "artifacts" / "cp_vs_mach.csv").is_file()
    assert any("Statically unstable" in w for w in run.warnings)
    assert any("trailing vortices" in w for w in run.warnings)


def test_execute_extended_saves_span_sizing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a logged extended run saves the fin span sizing and sizes the Harpoon tail."""
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "barrowman_extended")

    run = execute_solver(descriptor, vehicle, {"alpha_deg": 8.0})

    assert isinstance(run.results, BarrowmanExtendedResults)
    assert run.results.alpha == 8.0
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    assert (run_dir / "figures" / "fin_span_sizing.png").is_file()
    assert (run_dir / "artifacts" / "fin_span_sizing.csv").is_file()
    assert any("below the required" in w for w in run.warnings)


def test_extended_warns_when_no_span_meets_the_rule() -> None:
    """Verify an unreachable required margin gives a warning and no span."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "barrowman_extended")
    run = execute_solver(descriptor, vehicle, {"sm_required": 50.0}, enable_logging=False)
    assert isinstance(run.results, BarrowmanExtendedResults)
    assert run.results.required_tail_span is None
    assert any("No tail fin span" in w for w in run.warnings)


def test_execute_conical_inlet_saves_recovery_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a logged inlet run saves the recovery sweep and lists its flags."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    monkeypatch.chdir(tmp_path)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "conical_inlet")

    ready, message = check_solver_compatibility(descriptor, vehicle)
    assert ready
    assert "set it below" in message

    run = execute_solver(descriptor, vehicle, {"cone_half_angle_deg": 21.0})

    assert isinstance(run.results, ConicalInletResults)
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    assert (run_dir / "figures" / "recovery_vs_mach.png").is_file()
    assert (run_dir / "artifacts" / "recovery_vs_mach.csv").is_file()
    assert any("placeholder" in w for w in run.warnings)


def test_tuple_param_parses_a_comma_list_with_bounds() -> None:
    """Verify a tuple parameter reads comma-separated floats and checks each bound."""
    param = _param(tuple, min_value=0.0, max_value=45.0)
    assert param.parse("7.6, 8.5,9") == (7.6, 8.5, 9.0)
    with pytest.raises(ValueError):
        param.parse("7.6, 50")
    with pytest.raises(ValueError):
        param.parse(" , ")


def test_execute_multi_shock_inlet_saves_design_curves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a logged multi-ramp run saves the design figure and CSV."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    monkeypatch.chdir(tmp_path)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "multi_shock_inlet")

    run = execute_solver(descriptor, vehicle, {"n_oblique_shocks": 4})

    assert isinstance(run.results, MultiShockInletResults)
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    assert (run_dir / "figures" / "inlet_design.png").is_file()
    assert (run_dir / "artifacts" / "inlet_design.csv").is_file()


def test_execute_mattingly_saves_cycle_sweep_and_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a logged parametric cycle run saves its Mach sweep and lists placeholders."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    monkeypatch.chdir(tmp_path)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "mattingly_cycle")

    run = execute_solver(descriptor, vehicle, {"altitude_m": 12000.0})

    assert isinstance(run.results, RamjetCycleResults)
    assert run.results.inputs.altitude == 12000.0
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    assert (run_dir / "results.json").is_file()
    assert (run_dir / "figures" / "cycle_vs_mach.png").is_file()
    assert (run_dir / "artifacts" / "cycle_vs_mach.csv").is_file()
    assert any("combustion_efficiency" in w for w in run.warnings)


def test_execute_mattingly_without_placeholders_has_no_warning() -> None:
    """Verify that setting every loss removes the placeholder warning."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "mattingly_cycle")
    params = {"pi_d_max": 0.95, "pi_b": 0.95, "pi_n": 0.98, "eta_b": 0.97}
    run = execute_solver(descriptor, vehicle, params, enable_logging=False)
    assert run.warnings == ()


def test_execute_grzywka_saves_sizing_sweep_and_notes_the_nozzle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a logged nozzle sizing run saves its sweep and flags the TOML area ratio."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    monkeypatch.chdir(tmp_path)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "grzywka_nozzle")

    run = execute_solver(descriptor, vehicle)

    assert isinstance(run.results, GrzywkaCycleResults)
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    assert (run_dir / "figures" / "nozzle_vs_mach.png").is_file()
    assert (run_dir / "artifacts" / "nozzle_vs_mach.csv").is_file()
    assert any("underexpands" in w for w in run.warnings)
    assert any("Placeholder values" in w for w in run.warnings)


def _xfoil_descriptor() -> SolverDescriptor:
    return next(d for d in REPAIRED_SOLVERS if d.solver_id == "xfoil_polar")


def _fake_xfoil_run(
    args: list[str], *, input: str, cwd: Path, **kwargs: object
) -> subprocess.CompletedProcess[str]:
    """Stand-in for XFOIL: a thin symmetric section where every angle converges."""
    lines = input.splitlines()
    if any(line.startswith("SAVE ") for line in lines):
        coordinates = "1.0 0.0\n0.5 0.03\n0.0 0.0\n0.5 -0.03\n1.0 0.0\n" * 3
        (Path(cwd) / "section.dat").write_text("NACA 0006\n" + coordinates, encoding="utf-8")
    polar_file = lines[lines.index("PACC") + 1]
    alphas = [float(line.split()[1]) for line in lines if line.startswith("ALFA ")]
    rows = "\n".join(
        f"{a:8.3f} {0.1 * a:8.4f} {0.006 + 1e-4 * a * a:9.5f} 0.00100 0.0000 0.5000 0.5000"
        for a in alphas
    )
    (Path(cwd) / polar_file).write_text(" ------\n" + rows + "\n", encoding="utf-8")
    return subprocess.CompletedProcess(args, 0, stdout="", stderr="")


def test_surface_list_shows_airfoils_and_puts_them_first() -> None:
    choices = aero_surface_choices(BaseVehicleConfig.from_toml(HARPOON_PATH))
    assert choices == (
        Choice("planar_equivalent", "planar_equivalent: NACA0006"),
        Choice("mid_body_wings", "mid_body_wings: no airfoil"),
        Choice("aft_control_fins", "aft_control_fins: no airfoil"),
    )


def test_airfoil_list_has_the_vehicle_sections_common_ones_and_hangar_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)
    values = [choice.value for choice in airfoil_choices(vehicle)]
    assert values[0] == "NACA0006"
    assert values.count("NACA0006") == 1
    assert set(COMMON_AIRFOILS) <= set(values)

    library = tmp_path / "Hangar" / "airfoils"
    library.mkdir(parents=True)
    (library / "clarky.dat").write_text("CLARK Y\n1.0 0.0\n", encoding="utf-8")
    (library / "notes.txt").write_text("not an airfoil", encoding="utf-8")
    files = [c for c in airfoil_choices(vehicle) if c.label.endswith(".dat")]
    assert files == [Choice(str(Path("Hangar/airfoils/clarky.dat")), "clarky.dat")]


def test_xfoil_compatibility_needs_a_surface_and_the_executable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    desc = _xfoil_descriptor()
    monkeypatch.setattr(xfoil_runner, "xfoil_problem", lambda: None)
    is_ready, msg = check_solver_compatibility(desc, BaseVehicleConfig.from_toml(HARPOON_PATH))
    assert is_ready
    assert "planar_equivalent" in msg
    assert msg.endswith("pick an airfoil for mid_body_wings, aft_control_fins")

    is_ready, msg = check_solver_compatibility(desc, BaseVehicleConfig(name="Bare"))
    assert not is_ready and "Missing aerodynamic surface" in msg

    monkeypatch.undo()
    monkeypatch.setattr(xfoil_runner, "xfoil_executable", lambda: None)
    is_ready, msg = check_solver_compatibility(desc, BaseVehicleConfig.from_toml(HARPOON_PATH))
    assert not is_ready and "not found on PATH" in msg


def test_xfoil_compatibility_reports_a_crashing_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An XFOIL that dies with SIGFPE, like the Debian package, makes the solver inapplicable."""
    monkeypatch.setattr(xfoil_runner, "xfoil_executable", lambda: str(tmp_path / "xfoil"))
    (tmp_path / "xfoil").write_text("", encoding="utf-8")

    def crash(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, -signal.SIGFPE, stdout="", stderr="")

    monkeypatch.setattr(xfoil_runner.subprocess, "run", crash)
    is_ready, msg = check_solver_compatibility(
        _xfoil_descriptor(), BaseVehicleConfig.from_toml(HARPOON_PATH)
    )
    assert not is_ready and "SIGFPE" in msg and "wrapper" in msg


def test_xfoil_surface_and_airfoil_are_vehicle_choices() -> None:
    params = {p.name: p for p in _xfoil_descriptor().parameters}
    assert [p.name for p in _xfoil_descriptor().parameters][:2] == ["surface", "airfoil"]
    assert params["surface"].choices is aero_surface_choices and params["surface"].preselect
    assert params["airfoil"].choices is airfoil_choices and not params["airfoil"].preselect
    assert params["surface"].parse("  ") is None
    assert params["airfoil"].parse("Hangar/airfoils/clarky.dat") == "Hangar/airfoils/clarky.dat"


def test_execute_xfoil_saves_polar_and_reynolds_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(xfoil_runner, "xfoil_executable", lambda: "xfoil")
    monkeypatch.setattr(xfoil_runner, "_run_process", _fake_xfoil_run)
    monkeypatch.setattr(xfoil_runner, "xfoil_problem", lambda: None)
    monkeypatch.setattr(xfoil_runner.subprocess, "run", _fake_xfoil_run)

    run = execute_solver(
        _xfoil_descriptor(),
        vehicle,
        {"surface": "planar_equivalent", "alpha_start_deg": -2.0, "alpha_end_deg": 4.0},
    )

    assert isinstance(run.results, XfoilPolarResults)
    assert run.params["surface"] == "planar_equivalent"
    assert any("beyond the sweep" in w for w in run.warnings)
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    for name in ("figures/polar.png", "figures/polar_vs_reynolds.png", "artifacts/polar.csv",
                 "artifacts/polar_vs_reynolds.csv", "artifacts/xfoil_input.txt",
                 "artifacts/xfoil_output.log", "artifacts/xfoil_polar.txt", "results.json"):
        assert (run_dir / name).is_file(), name
    sweep_rows = (run_dir / "artifacts" / "polar_vs_reynolds.csv").read_text().splitlines()
    assert len(sweep_rows) == 1 + 1 + len(xfoil_runner.XFOILAnalysis.SWEEP_REYNOLDS_FACTORS)


def test_execute_xfoil_without_a_surface_on_a_multi_surface_vehicle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(xfoil_runner, "xfoil_executable", lambda: "xfoil")
    monkeypatch.setattr(xfoil_runner, "xfoil_problem", lambda: None)
    with pytest.raises(ValueError, match="pick one with surface=NAME"):
        execute_solver(
            _xfoil_descriptor(), BaseVehicleConfig.from_toml(HARPOON_PATH), enable_logging=False
        )


def _su2_descriptor() -> SolverDescriptor:
    return next(d for d in REPAIRED_SOLVERS if d.solver_id == "su2_decks")


def test_su2_compatibility_follows_the_body() -> None:
    is_ready, msg = check_solver_compatibility(
        _su2_descriptor(), BaseVehicleConfig.from_toml(HARPOON_PATH)
    )
    assert is_ready and "fuselage" in msg


def _two_bodies() -> BaseVehicleConfig:
    data = BaseVehicleConfig.from_toml(HARPOON_PATH).model_dump()
    data["bodies"]["pod"] = {**data["bodies"]["fuselage"], "diameter": 0.2, "length": 1.0, "nose_length": 0.3}
    return BaseVehicleConfig.model_validate(data)


def test_a_vehicle_with_two_bodies_picks_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """Decks, mesher and SU2 run all offer the bodies instead of refusing the vehicle."""
    vehicle = _two_bodies()
    assert [choice.value for choice in body_choices(vehicle)] == ["fuselage", "pod"]
    monkeypatch.setattr(solvers, "gmsh_problem", lambda: None)
    monkeypatch.setattr(su2_runner, "su2_status", lambda: ("8.5.0", None))
    for solver_id in ("su2_decks", "gmsh_euler_mesh", "su2"):
        descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == solver_id)
        assert "body_name" in {p.name for p in descriptor.parameters}
        is_ready, msg = check_solver_compatibility(descriptor, vehicle)
        assert is_ready, (solver_id, msg)
        assert "Flight Deck" not in msg

    run = execute_solver(
        _su2_descriptor(), vehicle,
        {"flow_model": "euler", "body_name": "pod", "mach_list": (2.0,)}, enable_logging=False,
    )
    assert run.results.scalars()["ref_length"] == 0.2

    is_ready, msg = check_solver_compatibility(_su2_descriptor(), BaseVehicleConfig(name="Glider"))
    assert is_ready and "set the reference area and length" in msg


def test_su2_needs_the_user_to_pick_a_flow_model() -> None:
    """Blank is refused in the form, and a run without it lists the choices."""
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    for descriptor in (_su2_descriptor(), _su2_run_descriptor()):
        params = {p.name: p for p in descriptor.parameters}
        flow = params["flow_model"]
        assert flow.required and flow.default is None and flow.choices is not None
        assert [c.value for c in flow.choices(vehicle)] == ["euler", "navier_stokes", "rans"]
        with pytest.raises(ValueError, match="Enter a value"):
            flow.parse(" ")
        assert params["turbulence_model"].parse("") is None
    with pytest.raises(ValueError, match="Set flow_model: one of euler, navier_stokes, rans"):
        execute_solver(_su2_descriptor(), vehicle, enable_logging=False)


def test_execute_su2_writes_one_deck_per_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)

    run = execute_solver(
        _su2_descriptor(), vehicle,
        {"flow_model": "euler", "mach_list": (1.5, 2.5), "alpha_list_deg": (0.0, 4.0)},
    )

    assert isinstance(run.results, SU2ConfigResults)
    assert run.results.n_configs == 4
    assert any("Decks only" in w for w in run.warnings)
    assert run.output_dir is not None
    artifacts = tmp_path / run.output_dir / "artifacts"
    assert len(list(artifacts.glob("su2_mach*.cfg"))) == 4
    assert (artifacts / "run_manifest.json").is_file()
    assert (tmp_path / run.output_dir / "results.json").is_file()


def _slicer_descriptor() -> SolverDescriptor:
    return next(d for d in REPAIRED_SOLVERS if d.solver_id == "gmsh_step_slicer")


def test_slicer_lists_hangar_and_run_step_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig(name="Rocket")
    monkeypatch.chdir(tmp_path)
    assert step_file_choices(vehicle) == ()

    files = ("Hangar/geometry/b.STP", "Hangar/a.step", "FlightLogs/Rocket/mesh_2/artifacts/hull.step",
             "FlightLogs/Rocket/mesh_1/artifacts/hull.step", "FlightLogs/Other/mesh_1/artifacts/o.step",
             "Hangar/notes.txt")
    for name in files:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).touch()
    assert [choice.label for choice in step_file_choices(vehicle)] == [
        "a.step", str(Path("geometry/b.STP")),
        str(Path("mesh_2/artifacts/hull.step")), str(Path("mesh_1/artifacts/hull.step")),
    ]


def test_slicer_compatibility_needs_gmsh_and_mentions_the_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig(name="Rocket")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(solvers, "gmsh_problem", lambda: "Gmsh does not load")
    assert check_solver_compatibility(_slicer_descriptor(), vehicle) == (False, "Gmsh does not load")

    monkeypatch.setattr(solvers, "gmsh_problem", lambda: None)
    is_ready, msg = check_solver_compatibility(_slicer_descriptor(), vehicle)
    assert is_ready and "no STEP file" in msg

    (tmp_path / "Hangar").mkdir()
    (tmp_path / "Hangar" / "a.step").touch()
    assert check_solver_compatibility(_slicer_descriptor(), vehicle) == (True, "Ready (1 STEP file)")


@pytest.mark.skipif(gmsh_problem() is not None, reason="Gmsh does not load here")
def test_execute_slicer_saves_sections(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import gmsh

    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)
    (tmp_path / "Hangar").mkdir()
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addCylinder(0, 0, 0, 3840, 0, 0, 171.5)
        gmsh.model.occ.synchronize()
        gmsh.write("Hangar/body.step")
    finally:
        gmsh.finalize()

    run = execute_solver(
        _slicer_descriptor(), vehicle, {"step_file": "Hangar/body.step", "n_stations": 10}
    )

    assert isinstance(run.results, GmshSliceResults)
    assert run.results.length == pytest.approx(3.84, abs=1e-5)
    assert len(run.warnings) == 1 and "max radius" in run.warnings[0]
    assert run.output_dir is not None
    for name in ("figures/sections.png", "artifacts/sections.csv", "artifacts/gmsh.log", "results.json"):
        assert (tmp_path / run.output_dir / name).is_file(), name


def _mesher_descriptor() -> SolverDescriptor:
    return next(d for d in REPAIRED_SOLVERS if d.solver_id == "gmsh_euler_mesh")


def test_mesher_compatibility_lists_what_it_meshes(monkeypatch: pytest.MonkeyPatch) -> None:
    harpoon = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.setattr(solvers, "gmsh_problem", lambda: None)
    assert check_solver_compatibility(_mesher_descriptor(), harpoon) == (
        True, "Ready (fuselage, aft_control_fins, mid_body_wings); not placed: planar_equivalent",
    )
    is_ready, msg = check_solver_compatibility(_mesher_descriptor(), BaseVehicleConfig(name="Empty"))
    assert not is_ready and "no component matching" in msg

    monkeypatch.setattr(solvers, "gmsh_problem", lambda: "Gmsh does not load")
    assert check_solver_compatibility(_mesher_descriptor(), harpoon) == (False, "Gmsh does not load")


def test_mesher_offers_surfaces_and_domains() -> None:
    harpoon = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    assert [choice.value for choice in mesh_surface_choices(harpoon)] == [
        "none", "mid_body_wings", "aft_control_fins", "planar_equivalent",
    ]
    assert [choice.value for choice in mesh_domain_choices(harpoon)] == ["auto", "half", "full"]


@pytest.mark.skipif(gmsh_problem() is not None, reason="Gmsh does not load here")
def test_execute_mesher_saves_the_mesh_and_a_step_file_the_slicer_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)

    run = execute_solver(
        _mesher_descriptor(), vehicle, {"cells_per_diameter": 6, "farfield_lengths": 3.0}
    )

    assert isinstance(run.results, GmshMeshResults)
    assert any("planar_equivalent" in warning for warning in run.warnings)
    assert run.output_dir is not None
    for name in ("artifacts/airframe.su2", "artifacts/airframe.step", "artifacts/gmsh.log",
                 "figures/mesh.png", "results.json"):
        assert (tmp_path / run.output_dir / name).is_file(), name
    assert [choice.value for choice in step_file_choices(vehicle)] == [
        str(run.output_dir / "artifacts/airframe.step")
    ]


def test_a_cancelled_mesher_run_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)
    # The run is cancelled before it needs Gmsh, so this also runs where Gmsh does not load.
    for module in (solvers, gmsh_euler):
        monkeypatch.setattr(module, "gmsh_problem", lambda: None)
    token = CancelToken()
    token.cancel()
    with pytest.raises(RunCancelledError):
        execute_solver(_mesher_descriptor(), vehicle, cancel_token=token)
    assert list(tmp_path.glob("FlightLogs/*/*")) == []


def _su2_run_descriptor() -> SolverDescriptor:
    return next(d for d in REPAIRED_SOLVERS if d.solver_id == "su2")


def test_su2_run_compatibility(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harpoon = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(su2_runner, "su2_status", lambda: ("", "SU2_CFD not found"))
    assert check_solver_compatibility(_su2_run_descriptor(), harpoon) == (False, "SU2_CFD not found")

    monkeypatch.setattr(su2_runner, "su2_status", lambda: ("8.5.0", None))
    monkeypatch.setattr(solvers, "gmsh_problem", lambda: None)
    assert check_solver_compatibility(_su2_run_descriptor(), harpoon) == (
        True, "Ready (SU2 v8.5.0; 0 saved meshes)",
    )

    monkeypatch.setattr(solvers, "gmsh_problem", lambda: "Gmsh does not load")
    assert check_solver_compatibility(_su2_run_descriptor(), harpoon) == (
        True, "Ready (SU2 v8.5.0) with a saved mesh only: Gmsh does not load",
    )
    mesh = tmp_path / "FlightLogs" / harpoon.name / "gmsh_euler_mesh_1" / "artifacts" / "airframe.su2"
    mesh.parent.mkdir(parents=True)
    mesh.write_text("MARKER_TAG= airframe\nMARKER_TAG= farfield\n", encoding="utf-8")
    is_ready, msg = check_solver_compatibility(_su2_run_descriptor(), harpoon)
    assert is_ready and "saved mesh only" in msg
    assert [c.label for c in mesh_file_choices(harpoon)] == [str(Path("gmsh_euler_mesh_1/artifacts/airframe.su2"))]


def test_execute_su2_run_saves_coefficients_and_figures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harpoon = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)
    mesh = tmp_path / "airframe.su2"
    mesh.write_text("MARKER_TAG= airframe\nMARKER_TAG= farfield\nMARKER_TAG= symmetry\n", encoding="utf-8")
    monkeypatch.setattr(su2_runner, "su2_status", lambda: ("8.5.0", None))
    monkeypatch.setattr(su2_runner, "su2_executable", lambda: "SU2_CFD")

    def fake(args: list[str], *, cwd: Path, **kwargs: object) -> subprocess.CompletedProcess[str]:
        deck = (Path(cwd) / args[-1]).read_text(encoding="utf-8")
        mesh_name = deck.split("MESH_FILENAME= ", 1)[1].splitlines()[0]
        assert (Path(cwd) / mesh_name).is_file(), "SU2 runs in the run folder and must find the mesh"
        stem = args[-1].rsplit(".", 1)[0]
        header = '"Inner_Iter","rms[Rho]","CD","CL","CMy","CFx","CFz","CD(airframe)","CD(base)"\n'
        (Path(cwd) / f"history_{stem}.csv").write_text(
            header + "0, -2, 0.4, 0.1, 0.0, 0.4, 0.1, 0.3, 0.1\n9, -9, 0.4, 0.1, 0.0, 0.4, 0.1, 0.3, 0.1\n",
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(su2_runner, "run_process", fake)
    run = execute_solver(
        _su2_run_descriptor(), harpoon,
        {"flow_model": "euler", "mesh_file": str(mesh), "threads": 1},
    )
    if gmsh_problem() is None:
        meshed = execute_solver(
            _su2_run_descriptor(), harpoon,
            {"flow_model": "euler", "cells_per_diameter": 6, "threads": 1, "alpha_list_deg": (0.0,)},
        )
        assert meshed.output_dir is not None
        assert (tmp_path / meshed.output_dir / "artifacts" / "airframe.su2").is_file()
        assert meshed.results.scalars()["n_tetrahedra"] > 0

    assert run.results.scalars()["cd0"] == pytest.approx(0.4)
    assert any("Inviscid" in warning for warning in run.warnings)
    assert run.output_dir is not None
    for name in ("figures/coefficients.png", "figures/convergence.png", "artifacts/coefficients.csv",
                 "artifacts/su2_mach2p00_aoa4p00.cfg", "artifacts/su2_su2_mach2p00_aoa4p00.log",
                 "results.json"):
        assert (tmp_path / run.output_dir / name).is_file(), name


def _avl_descriptor() -> SolverDescriptor:
    return next(d for d in REPAIRED_SOLVERS if d.solver_id == "avl_vortex_lattice")


def test_avl_compatibility_lists_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    is_ready, msg = check_solver_compatibility(
        _avl_descriptor(), BaseVehicleConfig.from_toml(HARPOON_PATH)
    )
    assert is_ready
    assert msg == "Ready (fuselage, aft_control_fins, mid_body_wings); not placed: planar_equivalent"

    is_ready, msg = check_solver_compatibility(_avl_descriptor(), BaseVehicleConfig(name="Glider"))
    assert not is_ready and "body" in msg.lower()

    bare = BaseVehicleConfig.from_toml(HARPOON_PATH).model_dump()
    bare["aero_surfaces"] = {}
    is_ready, msg = check_solver_compatibility(
        _avl_descriptor(), BaseVehicleConfig.model_validate(bare)
    )
    assert not is_ready and "at least one fin set" in msg

    overlapping = tomllib.loads(HARPOON_PATH.read_text(encoding="utf-8"))
    overlapping["aero_surfaces"]["aft_control_fins"]["control_surfaces"] *= 2
    is_ready, msg = check_solver_compatibility(
        _avl_descriptor(), BaseVehicleConfig.model_validate(overlapping)
    )
    assert not is_ready
    assert msg.startswith("On 'aft_control_fins', 'aft_fin_actuator_tab' overlaps")

    monkeypatch.setattr(avl_runner, "avl_problem", lambda: "OptVL does not load: boom")
    is_ready, msg = check_solver_compatibility(
        _avl_descriptor(), BaseVehicleConfig.from_toml(HARPOON_PATH)
    )
    assert (is_ready, msg) == (False, "OptVL does not load: boom")


@pytest.mark.skipif(avl_runner.avl_problem() is not None, reason="OptVL does not load")
def test_execute_avl_saves_the_model_pictures_and_deck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)

    run = execute_solver(_avl_descriptor(), vehicle, {"alpha_list_deg": (0.0, 4.0)})

    assert isinstance(run.results, AvlResults)
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    for figure in ("avl_model.png", "loading.png", "coefficients.png"):
        assert (run_dir / "figures" / figure).is_file()
    for artifact in ("AGM-84_HARPOON.avl", "fuselage_body.dat", "sweep.csv", "controls.csv"):
        assert (run_dir / "artifacts" / artifact).is_file()
    assert (run_dir / "results.json").is_file()
    assert any("slender-body source line" in w for w in run.warnings)
    headline = {name for name, _, _ in _avl_descriptor().headline_outputs}
    # The Harpoon has no reference wing and no trimmed angle.
    assert headline <= set(run.results.scalars()) | {"alpha_trim", "span_efficiency"}


def _openvsp_descriptor() -> SolverDescriptor:
    return next(d for d in REPAIRED_SOLVERS if d.solver_id == "openvsp_model")


def test_openvsp_compatibility_says_whether_openvsp_builds_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harpoon = BaseVehicleConfig.from_toml(HARPOON_PATH)
    monkeypatch.setattr(openvsp, "openvsp_status", lambda: ("3.57.1", None))
    assert check_solver_compatibility(_openvsp_descriptor(), harpoon) == (
        True,
        "Ready (fuselage, aft_control_fins, mid_body_wings; OpenVSP 3.57.1)",
    )
    monkeypatch.setattr(openvsp, "openvsp_status", lambda: (None, openvsp.MISSING_MESSAGE))
    is_ready, msg = check_solver_compatibility(_openvsp_descriptor(), harpoon)
    assert is_ready and msg.startswith("Ready (fuselage, aft_control_fins, mid_body_wings), script only")

    is_ready, msg = check_solver_compatibility(_openvsp_descriptor(), BaseVehicleConfig(name="Glider"))
    assert not is_ready


def test_execute_openvsp_without_openvsp_writes_the_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_PATH)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(openvsp, "openvsp_status", lambda: (None, openvsp.MISSING_MESSAGE))

    run = execute_solver(_openvsp_descriptor(), vehicle)

    assert isinstance(run.results, OpenVSPExportResults)
    assert run.results.model_file is None
    assert run.output_dir is not None
    assert (tmp_path / run.output_dir / "artifacts" / "ALVRJ.vspscript").is_file()
    assert not (tmp_path / run.output_dir / "figures" / "openvsp_model.png").exists()
    assert openvsp.MISSING_MESSAGE in run.warnings


@pytest.mark.skipif(openvsp.openvsp_status()[1] is not None, reason="OpenVSP is not available")
def test_execute_openvsp_builds_and_draws_the_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)

    run = execute_solver(_openvsp_descriptor(), vehicle, {"surfaces": "aft_control_fins"})

    assert isinstance(run.results, OpenVSPExportResults)
    assert run.results.surfaces == ("aft_control_fins",)
    assert run.results.n_geoms == 5
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    for artifact in ("AGM-84_HARPOON.vspscript", "AGM-84_HARPOON.vsp3", "AGM-84_HARPOON.stl"):
        assert (run_dir / "artifacts" / artifact).is_file()
    assert (run_dir / "figures" / "openvsp_model.png").is_file()
    assert (run_dir / "results.json").is_file()


def _run_logged(solver_id: str, vehicle: BaseVehicleConfig, **params: Any) -> SolverRun:
    """Run a solver with its FlightLogs folder in the current directory."""
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == solver_id)
    return execute_solver(descriptor, vehicle, params, run_sweep=False)


def test_computed_grain_flies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The motor.eng of a BATES run is offered as a motor file and flies the vehicle."""
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)
    assert motor_file_choices(vehicle) == ()
    grain = _run_logged(
        "bates_grain", vehicle, outer_diameter_m=0.3, core_diameter_m=0.12, n_segments=2,
        throat_diameter_m=0.06,
    )
    assert isinstance(grain.results, BatesGrainResults)
    (choice,) = motor_file_choices(vehicle)
    assert choice.label.endswith("artifacts/motor.eng")

    motor = _run_logged("solid_motor", vehicle, motor_file=choice.value)
    assert isinstance(motor.results, SolidMotorResults) and motor.output_dir is not None
    assert motor.results.total_impulse == pytest.approx(grain.results.total_impulse, rel=2e-3)
    saved = {path.name for path in (motor.output_dir / "artifacts").iterdir()}
    assert {"motor.eng", "motor.toml"} <= saved

    flight = _run_logged("point_mass_3dof_boost", vehicle, motor_file=choice.value)
    assert isinstance(flight.results, PointMassBoostResults)
    assert flight.results.nominal_burn_time == pytest.approx(grain.results.burn_time, rel=2e-3)
    assert flight.results.burnout_velocity > 50.0
    assert "launch mass stays 520 kg" in flight.warnings[0]


def test_vehicle_motor_saves_no_toml_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The vehicle file already holds its own motor."""
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)
    run = _run_logged("solid_motor", vehicle)
    assert run.output_dir is not None
    saved = {path.name for path in (run.output_dir / "artifacts").iterdir()}
    assert "motor.eng" in saved and "motor.toml" not in saved


def test_motor_outside_the_schema_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A motor with an Isp below the schema's limit has results, but no TOML block."""
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH.resolve())
    monkeypatch.chdir(tmp_path)
    Path("weak.eng").write_text("WEAK 18 70 0 1.0 2.0 X\n0.1 500\n1.0 0\n", encoding="utf-8")
    run = _run_logged("solid_motor", vehicle, motor_file="weak.eng")
    assert isinstance(run.results, SolidMotorResults) and run.output_dir is not None
    assert run.results.specific_impulse < 80.0
    assert not (run.output_dir / "artifacts" / "motor.toml").exists()


def test_hangar_motor_files_are_choices() -> None:
    """The example motors are offered for every vehicle."""
    labels = [choice.label for choice in motor_file_choices(BaseVehicleConfig(name="NoRuns"))]
    assert "examples/motors/Estes_C6.eng" in labels


def test_inlet_below_engine_need_is_a_run_warning() -> None:
    """A note from the ramjet cycle, such as a small inlet, reaches the run's warnings."""
    engine = RamjetEngine(
        design_mach=2.6,
        combustor_temp=2150.0,
        nozzle_area_ratio=2.25,
        nozzle_throat_diameter=0.25,
        inlet=InletGeometry(capture_area=0.01),
    )
    vehicle = BaseVehicleConfig(name="inlet_note", propulsion={"ramjet": engine})
    descriptor = next(d for d in solvers.REPAIRED_SOLVERS if d.solver_id == "heiser_pratt_cycle")
    run = solvers.execute_solver(descriptor, vehicle, enable_logging=False)
    assert any(warning.startswith("The inlet captures 0.01 m^2") for warning in run.warnings)


def test_execute_inertia_buildup_saves_a_table_for_the_vehicle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The saved mass_properties.toml loads as the mass properties of a vehicle."""
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "inertia_buildup")
    assert check_solver_compatibility(descriptor, vehicle)[0]
    bare = vehicle.model_copy(update={"mass_properties": None, "propulsion": {}, "aero_surfaces": {}, "bodies": {}})
    assert not check_solver_compatibility(descriptor, bare)[0]
    monkeypatch.chdir(tmp_path)

    run = execute_solver(descriptor, vehicle, {"body_fill": "shell"})

    assert isinstance(run.results, InertiaBuildupResults)
    assert run.output_dir is not None
    run_dir = tmp_path / run.output_dir
    table = tomllib.loads((run_dir / "artifacts" / "mass_properties.toml").read_text())
    saved = MassProperties.model_validate(table["mass_properties"])
    assert saved.inertia is not None
    assert saved.inertia.iyy == pytest.approx(run.results.iyy)
    rows = (run_dir / "artifacts" / "parts.csv").read_text().splitlines()
    assert len(rows) == 1 + len(run.results.parts)
    assert (run_dir / "figures" / "mass_breakdown.png").is_file()


VELIS_PATH = Path("Hangar/examples/VELIS_ELECTRO/VELIS_ELECTRO.toml").resolve()
AIRCRAFT_SOLVERS = {
    "aircraft_performance": ("figures/speeds.png", "figures/flight_envelope.png", "artifacts/speeds.csv", "artifacts/envelope.csv"),
    "drag_buildup": ("figures/drag_breakdown.png", "figures/drag_polar.png", "artifacts/drag_parts.csv"),
    "inertia_buildup": ("figures/cg_travel.png", "artifacts/loading_cases.csv", "artifacts/mass_properties.toml"),
}


@pytest.mark.parametrize("solver_id", AIRCRAFT_SOLVERS)
def test_an_aircraft_runs_from_its_file_and_saves_its_pictures(
    solver_id: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vehicle = BaseVehicleConfig.from_toml(VELIS_PATH)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == solver_id)
    monkeypatch.chdir(tmp_path)
    assert check_solver_compatibility(descriptor, vehicle)[0]

    run = execute_solver(descriptor, vehicle)

    assert run.output_dir is not None
    for path in AIRCRAFT_SOLVERS[solver_id]:
        assert (tmp_path / run.output_dir / path).is_file()
    assert run.warnings
    assert {name for name, _, _ in descriptor.headline_outputs} <= set(run.results.scalars())


def test_rocket_solvers_do_not_offer_themselves_to_an_aircraft() -> None:
    vehicle = BaseVehicleConfig.from_toml(VELIS_PATH)
    rocket = {
        "point_mass_3dof_boost", "parachute_descent", "landing_dispersion",
        "launch_angle_optimizer", "solid_motor",
    }
    for descriptor in REPAIRED_SOLVERS:
        ready, reason = check_solver_compatibility(descriptor, vehicle)
        if descriptor.solver_id in rocket:
            assert not ready and "use Aircraft Performance" in reason


def test_the_performance_needs_an_aircraft_engine() -> None:
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "aircraft_performance")
    ready, reason = check_solver_compatibility(descriptor, BaseVehicleConfig.from_toml(HARPOON_PATH))
    assert not ready and "is_reference = true" in reason
    ready, reason = check_solver_compatibility(descriptor, BaseVehicleConfig(name="empty"))
    assert not ready and "Needs a turbojet" in reason
