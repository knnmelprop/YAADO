"""Unit tests for YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof."""

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scipy.optimize import brentq

from YAADO_Core.ComponentStore import MassProperties
from YAADO_Core.ComponentStore.aero_surfaces import Fins
from YAADO_Core.ComponentStore.body import AxisymmetricBody
from YAADO_Core.ComponentStore.propulsion import SolidMotor
from YAADO_Core.Foundation.analysis_base import FidelityLevel
from YAADO_Core.Foundation.constants import G0
from YAADO_Core.Foundation.flight_logger import FlightLogger
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig, ComponentNotFoundError
from YAADO_Core.modules.flight_dynamics.containers import (
    LaunchAngleSweepPoint,
    PointMassBoostResults,
)
from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
    PointMass3DOFBoostAnalysis,
    boost_dynamics,
    mass_at_time,
    resolve_booster_params_from_vehicle,
    run_launch_angle_sweep,
    thrust_at,
    thrust_elevation_rad,
    wind_velocity_ms,
)
from YAADO_Core.modules.powerplant.motor_methods.thrust_curve import (
    curve_from_motor,
    format_eng,
    motor_from_curve,
    read_eng,
)


def _build_generic_solid_rocket() -> BaseVehicleConfig:
    """Build a minimal, generic, schema-valid solid-rocket vehicle config.

    Uses realistic small sounding-rocket values (consistent Isp/mdot/thrust,
    slender body, cruciform fins) so all cross-field validators pass.
    """
    motor = SolidMotor(
        isp_sl=180.0,
        isp_vacuum=210.0,
        propellant_mass=8.0,
        burn_time=4.0,
        thrust_mean=180.0 * (8.0 / 4.0) * 9.80665,
        thrust_peak=180.0 * (8.0 / 4.0) * 9.80665 * 1.2,
        propellant_density=1750.0,
    )
    body = AxisymmetricBody(
        length=2.0,
        diameter=0.15,
        nose_length=0.4,
        nose_diameter=0.15,
        total_length=2.0,
    )
    fins = Fins(
        count=4,
        span=0.08,
        sweep=30.0,
        chord_root=0.15,
        chord_tip=0.05,
    )
    mass = MassProperties(cg_from_nose=1.2, total_mass=20.0)

    return BaseVehicleConfig(
        name="generic_test_sounding_rocket",
        propulsion={"stage_1": motor},
        bodies={"body": body},
        aero_surfaces={"fins": fins},
        mass_properties=mass,
    )


@pytest.fixture
def vehicle() -> BaseVehicleConfig:
    """A generic, schema-valid solid-rocket vehicle for trajectory tests."""
    return _build_generic_solid_rocket()


def test_resolve_booster_params_from_vehicle_reads_components(
    vehicle: BaseVehicleConfig,
) -> None:
    """Booster params are correctly resolved from vehicle composition."""
    params = resolve_booster_params_from_vehicle(vehicle)

    assert params.launch_mass_kg == pytest.approx(20.0)
    assert params.propellant_mass_kg == pytest.approx(8.0)
    assert params.burnout_mass_kg == pytest.approx(12.0)
    assert params.burn_time_s == pytest.approx(4.0)
    assert params.mdot_kg_s == pytest.approx(2.0)
    assert params.launch_angle_deg == pytest.approx(
        PointMass3DOFBoostAnalysis.DEFAULT_LAUNCH_ANGLE_DEG
    )
    assert params.a_ref_m2 == pytest.approx(math.pi / 4.0 * 0.15**2)


def test_resolve_booster_params_launch_angle_override(vehicle: BaseVehicleConfig) -> None:
    """Explicit kwargs override the default launch angle."""
    params = resolve_booster_params_from_vehicle(
        vehicle, launch_angle_deg=45.0
    )
    assert params.launch_angle_deg == pytest.approx(45.0)


def test_resolve_booster_params_drag_overrides(vehicle: BaseVehicleConfig) -> None:
    """Explicit kwargs override empirical drag and Isp parameters."""
    params = resolve_booster_params_from_vehicle(
        vehicle,
        cd_body_subsonic=0.15,
        cd_body_transonic=0.40,
        cd_body_supersonic=0.30,
        cd_wave_per_fin=0.02,
        isp_alt_ref_m=25000.0,
    )
    assert params.cd_body_subsonic == pytest.approx(0.15)
    assert params.cd_body_transonic == pytest.approx(0.40)
    assert params.cd_body_supersonic == pytest.approx(0.30)
    # Fins count is 4, so 4 * 0.02 = 0.08
    assert params.cd_fins == pytest.approx(0.08)
    assert params.isp_alt_ref_m == pytest.approx(25000.0)


def test_resolve_booster_params_requires_mass_properties() -> None:
    """A vehicle missing mass_properties raises ValueError."""
    vehicle = _build_generic_solid_rocket()
    vehicle.mass_properties = None
    with pytest.raises(ValueError):
        resolve_booster_params_from_vehicle(vehicle)


def test_point_mass_3dof_setup_execute_new_contract(
    vehicle: BaseVehicleConfig,
) -> None:
    """setup(vehicle, ...) + execute() follow the BaseAnalysis contract."""
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(
        vehicle,
        launch_angle_deg=83.0,
        altitude_m=PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M,
        enable_logging=False,
    )
    results = analysis.execute()

    assert isinstance(results, PointMassBoostResults)
    assert results.fidelity == FidelityLevel.LEVEL_0
    units = results.units()
    assert units["burnout_time"] == "s"
    assert units["burnout_velocity"] == "m/s"
    assert units["burnout_mach"] == "-"
    assert units["burnout_altitude"] == "m"
    assert units["q_max"] == "Pa"
    assert units["range_at_burnout"] == "m"

    assert results.burnout_time > 0.0
    assert results.burnout_velocity >= 0.0
    assert results.burnout_altitude >= 0.0
    assert results.range_at_burnout >= 0.0
    assert results.q_max >= 0.0
    assert math.isfinite(results.burnout_mach)


def test_point_mass_3dof_setup_defaults(
    vehicle: BaseVehicleConfig,
) -> None:
    """setup() falls back to module defaults when called without kwargs."""
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(vehicle, enable_logging=False)
    results = analysis.execute()
    assert results.burnout_time > 0.0


def test_point_mass_3dof_execute_before_setup_raises() -> None:
    """execute() before setup() raises RuntimeError per the BaseAnalysis contract."""
    analysis = PointMass3DOFBoostAnalysis()
    with pytest.raises(RuntimeError):
        analysis.execute()


def test_resolve_booster_params_explicit_names(vehicle: BaseVehicleConfig) -> None:
    """Explicit component names can be passed as kwargs."""
    params_kw = resolve_booster_params_from_vehicle(
        vehicle, motor_name="stage_1", body_name="body", fins_name="fins"
    )
    assert params_kw.propellant_mass_kg == pytest.approx(8.0)


def test_resolve_booster_params_multiple_motors_requires_name(
    vehicle: BaseVehicleConfig,
) -> None:
    """Multiple booster motors raise ValueError unless motor_name is explicitly specified."""
    vehicle.propulsion["stage_2"] = SolidMotor(
        isp_sl=200.0,
        isp_vacuum=230.0,
        propellant_mass=3.0,
        burn_time=2.0,
        thrust_mean=200.0 * 1.5 * 9.80665,
        thrust_peak=200.0 * 1.5 * 9.80665 * 1.2,
        propellant_density=1750.0,
    )

    with pytest.raises(ValueError, match="multiple components matching"):
        resolve_booster_params_from_vehicle(vehicle)

    params = resolve_booster_params_from_vehicle(vehicle, motor_name="stage_2")
    assert params.propellant_mass_kg == pytest.approx(3.0)
    assert params.burn_time_s == pytest.approx(2.0)


def test_resolve_booster_params_multiple_fins_requires_name(
    vehicle: BaseVehicleConfig,
) -> None:
    """Multiple aero surfaces raise ValueError unless fins_name is specified."""
    vehicle.aero_surfaces["canards"] = Fins(
        count=4, span=0.04, sweep=20.0, chord_root=0.08, chord_tip=0.03
    )

    with pytest.raises(ValueError, match="Multiple aero surfaces found"):
        resolve_booster_params_from_vehicle(vehicle)

    params = resolve_booster_params_from_vehicle(vehicle, fins_name="canards")
    # count=4 with default CD_WAVE_PER_FIN (0.012) -> 0.048
    assert params.cd_fins == pytest.approx(
        4 * PointMass3DOFBoostAnalysis.CD_WAVE_PER_FIN
    )


def test_resolve_booster_params_nonexistent_name_raises(
    vehicle: BaseVehicleConfig,
) -> None:
    """Requesting a non-existent component name raises ComponentNotFoundError."""
    with pytest.raises(ComponentNotFoundError, match="Component 'missing_stage' not found"):
        resolve_booster_params_from_vehicle(vehicle, motor_name="missing_stage")

    with pytest.raises(ComponentNotFoundError, match="Component 'missing_fins' not found"):
        resolve_booster_params_from_vehicle(vehicle, fins_name="missing_fins")

    with pytest.raises(ComponentNotFoundError, match="Component 'missing_body' not found"):
        resolve_booster_params_from_vehicle(vehicle, body_name="missing_body")


def test_resolve_booster_params_wrong_type_raises(
    vehicle: BaseVehicleConfig,
) -> None:
    """Targeting a component outside the registered component tuples raises TypeError."""
    # Intentionally inject invalid types to verify runtime TypeError checks.
    vehicle.propulsion["invalid_motor"] = object()  # type: ignore[assignment]
    with pytest.raises(TypeError, match="expected"):
        resolve_booster_params_from_vehicle(vehicle, motor_name="invalid_motor")

    vehicle.bodies["invalid_body"] = object()  # type: ignore[assignment]
    with pytest.raises(TypeError, match="expected"):
        resolve_booster_params_from_vehicle(vehicle, body_name="invalid_body")

    vehicle.aero_surfaces["invalid_surface"] = object()  # type: ignore[assignment]
    with pytest.raises(TypeError, match="expected"):
        resolve_booster_params_from_vehicle(vehicle, fins_name="invalid_surface")


def test_resolve_booster_params_finless_vehicle(vehicle: BaseVehicleConfig) -> None:
    """Finless vehicles resolve with cd_fins = 0.0 without error."""
    vehicle.aero_surfaces.clear()
    params = resolve_booster_params_from_vehicle(vehicle)
    assert params.cd_fins == pytest.approx(0.0)


def test_resolve_booster_params_multi_propulsion_auto_selects_booster(
    vehicle: BaseVehicleConfig,
) -> None:
    """Auto-discovery resolves the booster even when non-booster propulsion (e.g. Ramjet) is present."""
    from YAADO_Core.ComponentStore.propulsion import RamjetEngine

    vehicle.propulsion["sustainer"] = RamjetEngine(
        design_mach=2.6,
        fuel_type="kerosene",
        combustor_temp=2150.0,
        nozzle_area_ratio=2.25,
    )
    # Auto-discovery should ignore the ramjet because it has no burn_time/propellant_mass
    params = resolve_booster_params_from_vehicle(vehicle)
    assert params.propellant_mass_kg == pytest.approx(8.0)

    # Explicitly requesting the non-booster raises TypeError
    with pytest.raises(TypeError, match="expected"):
        resolve_booster_params_from_vehicle(vehicle, motor_name="sustainer")


def test_point_mass_3dof_setup_with_named_components(
    vehicle: BaseVehicleConfig,
) -> None:
    """PointMass3DOFBoostAnalysis executes successfully when component names are passed via kwargs."""
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(
        vehicle,
        motor_name="stage_1",
        body_name="body",
        fins_name="fins",
        enable_logging=False,
    )
    results = analysis.execute()
    assert results.burnout_time > 0.0
    assert results.burnout_velocity > 0.0


def test_point_mass_3dof_setup_auto_initializes_logger(vehicle: BaseVehicleConfig) -> None:
    """setup() automatically initializes self.logger from vehicle and analysis names."""
    analysis = PointMass3DOFBoostAnalysis()
    with pytest.raises(RuntimeError, match="has not been setup yet"):
        _ = analysis.logger

    analysis.setup(vehicle, enable_logging=False)
    assert isinstance(analysis.logger, FlightLogger)
    assert analysis.logger.vehicle_name == vehicle.name
    assert analysis.logger.analysis_name == analysis.name
    assert analysis.logger.enabled is False


def test_point_mass_3dof_executes_with_enabled_logger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, vehicle: BaseVehicleConfig
) -> None:
    """Enabled FlightLogger logs execution; saving results is explicit or via study."""
    monkeypatch.chdir(tmp_path)
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(vehicle, enable_logging=True)
    assert analysis.logger is not None
    assert analysis.logger.enabled is True
    results = analysis.execute()

    assert results.burnout_time > 0.0
    assert analysis.logger.log_file_path.is_file()
    log_content = analysis.logger.log_file_path.read_text(encoding="utf-8")
    assert "Starting boost trajectory integration" in log_content
    assert "Burnout reached" in log_content

    # execute() does not automatically save results to avoid redundant disk I/O in studies
    results_json = analysis.logger.output_dir / "results.json"
    summary_csv = analysis.logger.output_dir / "summary.csv"
    assert not results_json.exists()
    assert not summary_csv.exists()

    # Explicit save_results produces the checkpoint
    analysis.logger.save_results(results)
    assert results_json.is_file()
    assert summary_csv.is_file()

    analysis.logger.close()


def test_point_mass_3dof_executes_with_disabled_logger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, vehicle: BaseVehicleConfig
) -> None:
    """Disabled FlightLogger performs zero disk I/O."""
    monkeypatch.chdir(tmp_path)
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(vehicle, enable_logging=False)
    results = analysis.execute()

    assert results.burnout_time > 0.0
    assert analysis.logger is not None
    assert not analysis.logger.output_dir.exists()


def test_run_boost_study_with_flight_logger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, vehicle: BaseVehicleConfig
) -> None:
    """run_boost_study runs end-to-end generating figures, artifacts, and checkpoints."""
    from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
        run_boost_study,
    )

    monkeypatch.chdir(tmp_path)
    results = run_boost_study(vehicle, enable_logging=True)
    assert isinstance(results, PointMassBoostResults)
    assert results.burnout_time > 0.0
    run_dir = next((tmp_path / "FlightLogs" / vehicle.name).glob("point_mass_3dof_boost_*"))
    assert (run_dir / "execution.log").is_file()
    assert (run_dir / "results.json").is_file()
    assert (run_dir / "summary.csv").is_file()
    assert (run_dir / "figures" / "boost_phase.png").is_file()
    assert (run_dir / "figures" / "launch_angle_sweep.png").is_file()
    assert (run_dir / "artifacts" / "launch_angle_sweep.csv").is_file()


def test_run_boost_study_rejects_path_input(
    tmp_path: Path, vehicle: BaseVehicleConfig
) -> None:
    """run_boost_study strictly requires a BaseVehicleConfig instance, not a path."""
    from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
        run_boost_study,
    )

    config_file = tmp_path / "test_vehicle.toml"
    vehicle.to_toml(config_file)

    with pytest.raises(TypeError, match="BaseVehicleConfig"):
        run_boost_study(config_file, enable_logging=False)  # type: ignore[arg-type]


def test_point_mass_3dof_full_flight_simulation(
    vehicle: BaseVehicleConfig,
) -> None:
    """stop_at_burnout=False simulates full trajectory past burnout to ground impact."""
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(vehicle, stop_at_burnout=False, enable_logging=False)
    results = analysis.execute()

    assert isinstance(results, PointMassBoostResults)
    # Burnout metrics are still present and positive
    assert results.burnout_time == pytest.approx(4.0)
    assert results.burnout_velocity > 0.0
    assert results.burnout_altitude > 0.0
    # Full flight metrics are computed
    assert results.apogee_altitude is not None
    assert results.apogee_altitude > results.burnout_altitude
    assert results.apogee_time is not None
    assert results.apogee_time > results.burnout_time
    assert results.flight_time is not None
    assert results.flight_time > results.apogee_time
    assert results.flight_range is not None
    assert results.flight_range > results.range_at_burnout
    assert results.impact_velocity is not None
    assert results.impact_velocity > 0.0
    units = results.units()
    assert units["apogee_altitude"] == "m"
    assert units["flight_time"] == "s"
    assert units["flight_range"] == "m"
    assert results.stopped_reason == "ground_impact"


def test_point_mass_3dof_full_flight_via_setup_override(
    vehicle: BaseVehicleConfig,
) -> None:
    """Explicit stop_at_burnout=False on setup() activates full flight."""
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(vehicle, stop_at_burnout=False, enable_logging=False)
    results = analysis.execute()
    assert results.flight_time is not None
    assert results.flight_time > results.burnout_time
    assert results.apogee_altitude is not None
    assert results.apogee_altitude > results.burnout_altitude


def test_run_boost_study_full_flight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, vehicle: BaseVehicleConfig
) -> None:
    """run_boost_study with stop_at_burnout=False generates full_flight.png and full metrics."""
    from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
        run_boost_study,
    )

    monkeypatch.chdir(tmp_path)
    results = run_boost_study(vehicle, stop_at_burnout=False, enable_logging=True)
    assert isinstance(results, PointMassBoostResults)
    assert results.flight_time is not None
    assert results.flight_time > results.burnout_time
    assert results.apogee_altitude is not None
    assert results.apogee_altitude > results.burnout_altitude

    run_dir = next((tmp_path / "FlightLogs" / vehicle.name).glob("point_mass_3dof_boost_*"))
    boost_png = run_dir / "figures" / "boost_phase.png"
    full_png = run_dir / "figures" / "full_flight.png"
    sweep_png = run_dir / "figures" / "launch_angle_sweep.png"
    sweep_csv = run_dir / "artifacts" / "launch_angle_sweep.csv"

    assert boost_png.is_file()
    assert full_png.is_file()
    assert sweep_png.is_file()
    assert sweep_csv.is_file()

    # Crucial check: boost_phase.png and full_flight.png must not be identical
    assert boost_png.read_bytes() != full_png.read_bytes()

    # Samples should contain both boost_samples (0-4s) and samples (0-flight_time)
    assert results.boost_samples is not None
    assert results.samples is not None
    assert results.boost_samples.t_s[-1] == pytest.approx(4.0)
    assert results.samples.t_s[-1] > 4.0


def test_plot_boost_phase_and_full_flight() -> None:
    """plot_boost_phase slices full samples and plot_full_flight plots full trajectory."""
    import matplotlib.pyplot as plt

    from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
        TrajectorySamples,
        plot_boost_phase,
        plot_full_flight,
    )

    t_s = np.array([0.0, 2.0, 4.0, 6.0, 8.0, 10.0])
    samples = TrajectorySamples(
        t_s=t_s,
        x_m=np.array([0.0, 100.0, 300.0, 600.0, 800.0, 900.0]),
        h_m=np.array([0.0, 200.0, 600.0, 900.0, 800.0, 0.0]),
        v_ms=np.array([0.0, 100.0, 250.0, 200.0, 100.0, 80.0]),
        mach=np.array([0.0, 0.3, 0.8, 0.6, 0.3, 0.2]),
        q_pa=np.array([0.0, 5000.0, 25000.0, 15000.0, 4000.0, 2000.0]),
        thrust_n=np.array([3500.0, 3500.0, 3500.0, 0.0, 0.0, 0.0]),
        mass_kg=np.array([20.0, 16.0, 12.0, 12.0, 12.0, 12.0]),
        q_max_idx=2,
        apogee_idx=3,
        burn_time_s=4.0,
    )

    fig_boost = plot_boost_phase(samples, burn_time_s=4.0)
    assert fig_boost is not None
    # X-limits on boost figure should end around 4.0 s
    ax_speed = fig_boost.axes[0]
    assert np.asarray(ax_speed.get_lines()[0].get_xdata())[-1] == pytest.approx(4.0)
    plt.close(fig_boost)

    fig_full = plot_full_flight(samples, burn_time_s=4.0)
    assert fig_full is not None
    ax_full_speed = fig_full.axes[0]
    assert np.asarray(ax_full_speed.get_lines()[0].get_xdata())[-1] == pytest.approx(10.0)
    plt.close(fig_full)


def test_resolve_booster_params_preserves_ground_altitude(
    vehicle: BaseVehicleConfig,
) -> None:
    """resolve_booster_params_from_vehicle correctly propagates ground_altitude_m."""
    params_default = resolve_booster_params_from_vehicle(vehicle)
    assert (
        params_default.ground_altitude_m
        == PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M
    )

    params_custom = resolve_booster_params_from_vehicle(
        vehicle, ground_altitude_m=250.0
    )
    assert params_custom.ground_altitude_m == 250.0

    params_arg = resolve_booster_params_from_vehicle(
        vehicle, ground_altitude_m=500.0
    )
    assert params_arg.ground_altitude_m == 500.0


def test_booster_params_derived_properties_and_initial_altitude(
    vehicle: BaseVehicleConfig,
) -> None:
    """BoosterParams computes burnout_mass_kg and mdot_kg_s dynamically, and carries initial_altitude_m."""
    params = resolve_booster_params_from_vehicle(
        vehicle, altitude_m=1200.0
    )
    assert params.initial_altitude_m == pytest.approx(1200.0)
    assert params.burnout_mass_kg == pytest.approx(params.launch_mass_kg - params.propellant_mass_kg)
    assert params.mdot_kg_s == pytest.approx(params.propellant_mass_kg / params.burn_time_s)
    # Ensure launch_angle_rad is not a field
    assert not hasattr(params, "launch_angle_rad")


def test_sweep_results_standardized_q_max(
    vehicle: BaseVehicleConfig,
) -> None:
    """run_launch_angle_sweep uses standardized q_max and does not emit max_q."""
    from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
        run_launch_angle_sweep,
    )

    sweep = run_launch_angle_sweep(vehicle, angles_deg=[80.0, 85.0])
    for point in sweep:
        assert isinstance(point, LaunchAngleSweepPoint)
        assert point.q_max > 0.0
        assert point.apogee_altitude is None
        assert point.flight_time is None
        assert point.flight_range is None


def test_validate_results_supports_below_sea_level(
    vehicle: BaseVehicleConfig,
) -> None:
    """validate_results accepts flight where ground altitude is below sea level."""
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(
        vehicle,
        altitude_m=-350.0,
        ground_altitude_m=-400.0,
        launch_angle_deg=85.0,
        enable_logging=False,
    )
    results = analysis.execute()
    assert results.burnout_altitude > -400.0
    assert analysis.validate_results(results) is True


def test_plots_clip_y_axis_to_zero_and_ground() -> None:
    """Plotting functions clip velocity, mach, and q to 0.0, and altitude to ground."""
    import matplotlib.pyplot as plt

    from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
        TrajectorySamples,
        plot_boost_phase,
        plot_full_flight,
        plot_launch_angle_sweep,
    )

    t_s = np.array([0.0, 2.0, 4.0])
    samples = TrajectorySamples(
        t_s=t_s,
        x_m=np.array([0.0, 100.0, 300.0]),
        h_m=np.array([100.0, 200.0, 400.0]),
        v_ms=np.array([0.0, 150.0, 300.0]),
        mach=np.array([0.0, 0.45, 0.9]),
        q_pa=np.array([0.0, 12000.0, 35000.0]),
        thrust_n=np.array([3500.0, 3500.0, 3500.0]),
        mass_kg=np.array([20.0, 16.0, 12.0]),
        q_max_idx=2,
        apogee_idx=2,
        burn_time_s=4.0,
        ground_altitude_m=50.0,
    )

    fig_boost = plot_boost_phase(samples)
    assert fig_boost.axes[0].get_ylim()[0] == pytest.approx(0.0)  # speed
    assert fig_boost.axes[1].get_ylim()[0] == pytest.approx(50.0)  # altitude bottom at ground
    assert fig_boost.axes[2].get_ylim()[0] == pytest.approx(0.0)  # mach
    assert fig_boost.axes[3].get_ylim()[0] == pytest.approx(0.0)  # dynamic pressure
    plt.close(fig_boost)

    fig_full = plot_full_flight(samples)
    assert fig_full.axes[0].get_ylim()[0] == pytest.approx(0.0)
    assert fig_full.axes[1].get_ylim()[0] == pytest.approx(50.0)
    assert fig_full.axes[2].get_ylim()[0] == pytest.approx(0.0)
    assert fig_full.axes[3].get_ylim()[0] == pytest.approx(0.0)
    plt.close(fig_full)

    sweep_results = [
        LaunchAngleSweepPoint(10.0, 1.2, 200.0, 150.0, 20000.0, False, None, None, None),
        LaunchAngleSweepPoint(20.0, 1.3, 400.0, 300.0, 22000.0, False, None, None, None),
    ]
    fig_sweep = plot_launch_angle_sweep(sweep_results, ground_altitude_m=0.0)
    assert len(fig_sweep.axes) == 2
    assert fig_sweep.axes[1].get_ylim()[0] == pytest.approx(0.0)  # burnout altitude
    plt.close(fig_sweep)

    sweep_results_full = [
        LaunchAngleSweepPoint(10.0, 1.2, 200.0, 150.0, 20000.0, False, 5000.0, 30.0, 1000.0),
        LaunchAngleSweepPoint(20.0, 1.3, 400.0, 300.0, 22000.0, False, 8000.0, 35.0, 1200.0),
    ]
    fig_sweep_full = plot_launch_angle_sweep(sweep_results_full, ground_altitude_m=0.0)
    assert len(fig_sweep_full.axes) == 3
    assert fig_sweep_full.axes[1].get_ylim()[0] == pytest.approx(0.0)  # burnout altitude
    assert fig_sweep_full.axes[2].get_ylim()[0] == pytest.approx(0.0)  # apogee altitude
    plt.close(fig_sweep_full)


def test_run_boost_study_with_explicit_kwargs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, vehicle: BaseVehicleConfig
) -> None:
    """run_boost_study runs end-to-end with explicit kwargs (no operating_state dict)."""
    from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
        run_boost_study,
    )

    monkeypatch.chdir(tmp_path)
    results = run_boost_study(
        vehicle,
        launch_angle_deg=80.0,
        altitude_m=100.0,
        stop_at_burnout=False,
        enable_logging=False,
    )
    assert isinstance(results, PointMassBoostResults)
    assert results.burnout_time > 0.0
    assert results.burnout_altitude > 100.0
    assert results.apogee_altitude is not None
    assert results.apogee_altitude > results.burnout_altitude


def test_full_flight_sweep_populates_typed_optional_metrics(
    vehicle: BaseVehicleConfig,
) -> None:
    """Full-flight sweeps populate all optional trajectory metrics."""
    from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
        run_launch_angle_sweep,
    )

    points = run_launch_angle_sweep(
        vehicle, angles_deg=[80.0, 85.0], stop_at_burnout=False
    )
    assert all(point.apogee_altitude is not None for point in points)
    assert all(point.flight_time is not None for point in points)
    assert all(point.flight_range is not None for point in points)


def test_format_sweep_csv_preserves_columns_for_both_modes(
    vehicle: BaseVehicleConfig,
) -> None:
    """CSV headers remain the same for burnout-only and full-flight sweeps."""
    from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
        format_sweep_csv,
        run_launch_angle_sweep,
    )

    burnout_csv = format_sweep_csv(
        run_launch_angle_sweep(vehicle, angles_deg=[80.0, 85.0])
    )
    full_flight_csv = format_sweep_csv(
        run_launch_angle_sweep(
            vehicle, angles_deg=[80.0, 85.0], stop_at_burnout=False
        )
    )

    assert burnout_csv.splitlines()[0] == (
        "launch_angle_deg,burnout_mach,burnout_altitude,burnout_range,q_max,ground_impact_flag"
    )
    assert full_flight_csv.splitlines()[0] == (
        "launch_angle_deg,burnout_mach,burnout_altitude,burnout_range,q_max,"
        "ground_impact_flag,apogee_altitude,flight_time,flight_range"
    )


# ---------------------------------------------------------------------------
# Wind (#72) and launch rail / gravity turn (#73)
# ---------------------------------------------------------------------------


def _full_flight(vehicle: BaseVehicleConfig, **setup_kwargs: Any) -> PointMassBoostResults:
    """Run a full flight (``stop_at_burnout=False``) with the given setup overrides."""
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(vehicle, stop_at_burnout=False, enable_logging=False, **setup_kwargs)
    return analysis.execute()


def test_tailwind_increases_and_headwind_decreases_range(vehicle: BaseVehicleConfig) -> None:
    """A tailwind lengthens and a headwind shortens the ground range."""
    calm = _full_flight(vehicle).flight_range
    tail = _full_flight(vehicle, wind_speed_ms=10.0).flight_range
    head = _full_flight(vehicle, wind_speed_ms=-10.0).flight_range
    assert tail > calm > head


def test_zero_wind_matches_baseline_exactly(vehicle: BaseVehicleConfig) -> None:
    """Wind speed 0 (with any shear setting) gives the baseline trajectory exactly."""
    base = _full_flight(vehicle)
    zero = _full_flight(vehicle, wind_speed_ms=0.0, wind_shear_exponent=0.3)
    assert zero.flight_range == base.flight_range
    assert zero.apogee_altitude == base.apogee_altitude
    assert zero.flight_time == base.flight_time


def test_wind_profile_power_law() -> None:
    """The wind follows v_ref * (h_agl / h_ref) ** alpha, and is constant for alpha = 0."""
    params = resolve_booster_params_from_vehicle(
        _build_generic_solid_rocket(),
        ground_altitude_m=50.0,
        wind_speed_ms=8.0,
        wind_ref_height_m=10.0,
        wind_shear_exponent=0.25,
    )
    assert wind_velocity_ms(60.0, params) == pytest.approx(8.0)
    assert wind_velocity_ms(50.0 + 160.0, params) == pytest.approx(8.0 * 16.0**0.25)
    assert wind_velocity_ms(50.0, params) == pytest.approx(0.0)
    constant = replace(params, wind_shear_exponent=0.0)
    assert wind_velocity_ms(50.0, constant) == pytest.approx(8.0)
    assert wind_velocity_ms(5000.0, constant) == pytest.approx(8.0)


def test_drag_opposes_relative_wind(vehicle: BaseVehicleConfig) -> None:
    """A vehicle at rest and unpowered is pushed along the wind by drag."""
    params = resolve_booster_params_from_vehicle(vehicle, wind_speed_ms=20.0)
    state = np.array([0.0, 1000.0, 0.0, 0.0])
    t_after_burnout = params.burn_time_s + 1.0
    ax_wind = boost_dynamics(t_after_burnout, state, params)[2]
    ax_calm = boost_dynamics(t_after_burnout, state, replace(params, wind_speed_ms=0.0))[2]
    assert ax_calm == pytest.approx(0.0)
    assert ax_wind > 0.0
    headwind = boost_dynamics(t_after_burnout, state, replace(params, wind_speed_ms=-20.0))[2]
    assert headwind == pytest.approx(-ax_wind)


def test_wind_shear_changes_trajectory(vehicle: BaseVehicleConfig) -> None:
    """The altitude-dependent profile gives a different range than the constant wind."""
    constant = _full_flight(vehicle, wind_speed_ms=10.0).flight_range
    shear = _full_flight(vehicle, wind_speed_ms=10.0, wind_shear_exponent=0.2).flight_range
    assert shear != pytest.approx(constant, rel=1e-3)


def test_wind_and_rail_settings_are_validated(vehicle: BaseVehicleConfig) -> None:
    """Invalid wind, rail and thrust-direction settings raise ValueError."""
    for bad in (
        {"wind_ref_height_m": 0.0},
        {"wind_shear_exponent": -0.1},
        {"rail_length_m": -1.0},
        {"pitch_over_time_s": -1.0},
        {"thrust_direction": "spiral"},
        {"thrust_direction": "pitch_schedule"},
        {"thrust_direction": "pitch_schedule", "burnout_elevation_deg": 40.0, "pitch_over_time_s": 100.0},
    ):
        with pytest.raises(ValueError):
            resolve_booster_params_from_vehicle(vehicle, **bad)  # type: ignore[arg-type]


def test_rail_departure_speed_matches_analytic_solution(vehicle: BaseVehicleConfig) -> None:
    """Without drag, the rail departure speed follows from T/m(t) - g sin(theta) along the rail."""
    rail_m = 6.0
    angle_deg = 80.0
    results = _full_flight(
        vehicle,
        rail_length_m=rail_m,
        launch_angle_deg=angle_deg,
        cd_body_subsonic=0.0,
        cd_body_transonic=0.0,
        cd_body_supersonic=0.0,
        cd_wave_per_fin=0.0,
    )
    params = resolve_booster_params_from_vehicle(vehicle, launch_angle_deg=angle_deg)
    thrust = params.isp_sl_s * params.mdot_kg_s * G0
    g_along = G0 * math.sin(math.radians(angle_deg))

    def speed(t: float) -> float:
        return -(thrust / params.mdot_kg_s) * math.log(1.0 - params.mdot_kg_s * t / params.launch_mass_kg) - g_along * t

    def distance(t: float) -> float:
        ts = np.linspace(0.0, t, 2001)
        return float(np.trapezoid([speed(x) for x in ts], ts))

    t_exit = brentq(lambda t: distance(t) - rail_m, 0.01, 2.0)
    assert results.left_rail
    assert results.rail_departure_time == pytest.approx(t_exit, rel=2e-3)
    assert results.rail_departure_velocity == pytest.approx(speed(t_exit), rel=2e-3)


def test_vehicle_stays_on_rail_line_until_departure(vehicle: BaseVehicleConfig) -> None:
    """On the rail the velocity direction equals the launch angle; the vehicle never moves back."""
    angle_deg = 70.0
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(vehicle, rail_length_m=8.0, launch_angle_deg=angle_deg, enable_logging=False)
    results = analysis.execute()
    assert results.samples is not None
    s = results.samples
    on_rail = (s.t_s > 0.0) & (s.t_s < results.rail_departure_time * 0.98)
    assert on_rail.any()
    path_angle_deg = np.degrees(np.arctan2(s.h_m[on_rail] - 100.0, s.x_m[on_rail]))
    assert path_angle_deg == pytest.approx(angle_deg, abs=1e-4)
    assert np.all(np.diff(s.v_ms[on_rail]) >= 0.0)


def test_underpowered_vehicle_does_not_slide_back_on_rail(vehicle: BaseVehicleConfig) -> None:
    """If thrust cannot lift the vehicle, it stays at rest on the rail instead of sliding back."""
    params = resolve_booster_params_from_vehicle(vehicle, rail_length_m=5.0, launch_angle_deg=60.0)
    heavy = replace(params, launch_mass_kg=5000.0)
    deriv = boost_dynamics(0.5, np.array([0.0, heavy.initial_altitude_m, 0.0, 0.0]), heavy)
    assert deriv == [0.0, 0.0, 0.0, 0.0]


def test_rail_never_left_is_reported() -> None:
    """A rail longer than the whole flight path is reported as not left."""
    vehicle = _build_generic_solid_rocket()
    results = _full_flight(vehicle, rail_length_m=1.0e6)
    assert not results.left_rail
    assert results.rail_departure_velocity == 0.0


def test_no_rail_reports_zero_departure(vehicle: BaseVehicleConfig) -> None:
    """Without a rail the departure fields are zero and left_rail is True."""
    results = _full_flight(vehicle)
    assert results.left_rail
    assert results.rail_departure_time == 0.0
    assert results.rail_departure_velocity == 0.0


def test_thrust_direction_modes(vehicle: BaseVehicleConfig) -> None:
    """Fixed, gravity-turn and pitch-schedule thrust directions after the rail."""
    base = resolve_booster_params_from_vehicle(vehicle, launch_angle_deg=80.0)
    velocity = (30.0, 40.0)
    launch = math.radians(80.0)

    assert thrust_elevation_rad(1.0, velocity, base, on_rail=False) == pytest.approx(launch)

    turn = replace(base, thrust_direction="gravity_turn")
    assert thrust_elevation_rad(1.0, velocity, turn, on_rail=False) == pytest.approx(math.atan2(40.0, 30.0))
    assert thrust_elevation_rad(1.0, velocity, turn, on_rail=True) == pytest.approx(launch)
    assert thrust_elevation_rad(1.0, (0.0, 0.0), turn, on_rail=False) == pytest.approx(launch)

    sched = replace(base, thrust_direction="pitch_schedule", pitch_over_time_s=1.0, burnout_elevation_deg=40.0)
    assert thrust_elevation_rad(0.5, velocity, sched, on_rail=False) == pytest.approx(launch)
    assert thrust_elevation_rad(1.0, velocity, sched, on_rail=False) == pytest.approx(launch)
    mid_s = 1.0 + 0.5 * (base.burn_time_s - 1.0)
    assert thrust_elevation_rad(mid_s, velocity, sched, on_rail=False) == pytest.approx(
        0.5 * (launch + math.radians(40.0))
    )
    assert thrust_elevation_rad(base.burn_time_s, velocity, sched, on_rail=False) == pytest.approx(math.radians(40.0))
    assert thrust_elevation_rad(2.0, velocity, sched, on_rail=True) == pytest.approx(launch)


def test_gravity_turn_follows_the_air_relative_velocity(vehicle: BaseVehicleConfig) -> None:
    """With wind, the gravity turn points the thrust along the velocity relative to the air."""
    params = resolve_booster_params_from_vehicle(
        vehicle,
        launch_angle_deg=80.0,
        thrust_direction="gravity_turn",
        wind_speed_ms=-15.0,
        wind_shear_exponent=0.0,
        cd_body_subsonic=0.0,
        cd_body_transonic=0.0,
        cd_body_supersonic=0.0,
        cd_wave_per_fin=0.0,
    )
    vx, vh = 30.0, 40.0
    _, _, ax, ah = boost_dynamics(0.5, np.array([50.0, 300.0, vx, vh]), params)
    assert math.atan2(ah + G0, ax) == pytest.approx(math.atan2(vh, vx + 15.0), rel=1e-9)


def test_gravity_turn_curves_the_trajectory(vehicle: BaseVehicleConfig) -> None:
    """After the rail, the gravity turn flattens the flight path angle monotonically during boost."""
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(vehicle, rail_length_m=6.0, thrust_direction="gravity_turn", launch_angle_deg=80.0, enable_logging=False)
    results = analysis.execute()
    assert results.samples is not None
    s = results.samples
    t_exit = results.rail_departure_time
    dt = np.diff(s.t_s)
    vx = np.diff(s.x_m) / dt
    vh = np.diff(s.h_m) / dt
    gamma_deg = np.degrees(np.arctan2(vh, vx))
    after = s.t_s[1:] > t_exit + 0.05
    assert gamma_deg[after][0] < 80.0
    assert np.all(np.diff(gamma_deg[after]) < 1e-3)
    assert gamma_deg[after][-1] < gamma_deg[after][0] - 1.0


def test_pitch_schedule_lowers_apogee_and_extends_range(vehicle: BaseVehicleConfig) -> None:
    """Pitching over to 45 deg at burnout trades apogee for downrange compared with a fixed angle."""
    fixed = _full_flight(vehicle, rail_length_m=6.0)
    pitched = _full_flight(
        vehicle,
        rail_length_m=6.0,
        thrust_direction="pitch_schedule",
        pitch_over_time_s=0.5,
        burnout_elevation_deg=45.0,
    )
    assert pitched.flight_range > fixed.flight_range
    assert pitched.apogee_altitude < fixed.apogee_altitude


MOTORS = Path("Hangar/examples/motors").resolve()
C6 = MOTORS / "Estes_C6.eng"


def _build_small_rocket() -> BaseVehicleConfig:
    """A 58 g model rocket, motor included, without a motor of its own in the file."""
    return BaseVehicleConfig(
        name="small_rocket",
        bodies={
            "body": AxisymmetricBody(
                length=0.35, diameter=0.0248, nose_length=0.07, nose_diameter=0.0248,
                total_length=0.35,
            )
        },
        aero_surfaces={
            "fins": Fins(count=3, span=0.04, sweep=30.0, chord_root=0.05, chord_tip=0.03)
        },
        mass_properties=MassProperties(cg_from_nose=0.2, total_mass=0.058),
    )


def _fly(vehicle: BaseVehicleConfig, **options: Any) -> PointMassBoostResults:
    """Fly to the ground without writing files."""
    analysis = PointMass3DOFBoostAnalysis("motor_flight")
    options = {
        "launch_angle_deg": 85.0, "altitude_m": 0.0, "stop_at_burnout": False, **options
    }
    analysis.setup(vehicle, enable_logging=False, **options)
    return analysis.execute()


def test_real_motor_flight_matches_a_fine_integration() -> None:
    """Apogee on the C6 curve, against a separate RK4 integration with 0.5 ms steps."""
    results = _fly(_build_small_rocket(), motor_file=str(C6), fins_name="fins")
    assert results.apogee_altitude == pytest.approx(574.98, abs=0.05)
    assert results.apogee_time == pytest.approx(10.35, abs=0.01)
    assert results.motor == "C6"
    assert "launch mass stays 0.058 kg" in results.assumptions[0]


def test_real_motor_as_constant_thrust() -> None:
    """The SolidMotor of the curve gives a finite apogee close to that of the curve itself."""
    vehicle = _build_small_rocket()
    vehicle.propulsion["c6"] = motor_from_curve(read_eng(C6))
    constant = _fly(vehicle, fins_name="fins").apogee_altitude
    curve = _fly(vehicle, motor_file=str(C6), fins_name="fins").apogee_altitude
    assert constant == pytest.approx(curve, rel=0.02)
    assert constant != pytest.approx(curve, rel=1e-3)


def test_flat_curve_flies_like_the_constant_motor(
    vehicle: BaseVehicleConfig, tmp_path: Path
) -> None:
    """A flat thrust curve reproduces the constant-thrust flight of the same motor."""
    motor = next(iter(vehicle.propulsion.values()))
    assert isinstance(motor, SolidMotor)
    motor.isp_vacuum = motor.isp_sl
    curve = curve_from_motor(motor, "flat")
    path = tmp_path / "flat.eng"
    path.write_text(format_eng(curve), encoding="utf-8")
    constant, flat = _fly(vehicle), _fly(vehicle, motor_file=str(path))
    assert flat.apogee_altitude == pytest.approx(constant.apogee_altitude, rel=2e-3)
    assert flat.q_max == pytest.approx(constant.q_max, rel=2e-3)


def test_samples_carry_thrust_and_mass(vehicle: BaseVehicleConfig) -> None:
    """The samples show the thrust and mass that the flight was integrated with."""
    params = resolve_booster_params_from_vehicle(vehicle)
    samples = _fly(vehicle).samples
    assert samples is not None
    for i in (0, 50, len(samples.t_s) - 1):
        t_s, h_m = float(samples.t_s[i]), float(samples.h_m[i])
        assert samples.thrust_n[i] == pytest.approx(thrust_at(t_s, h_m, params))
        assert samples.mass_kg[i] == pytest.approx(mass_at_time(t_s, params))
    real = _fly(_build_small_rocket(), motor_file=str(C6)).samples
    assert real is not None
    curve = read_eng(C6)
    np.testing.assert_allclose(real.thrust_n, np.interp(real.t_s, curve.time, curve.thrust))
    assert real.mass_kg[[0, -1]] == pytest.approx([0.058, 0.058 - 0.0108])


@pytest.mark.parametrize("rail_length_m", [0.0, 1.0])
def test_vehicle_waits_for_the_thrust(tmp_path: Path, rail_length_m: float) -> None:
    """A slow start holds the vehicle on the pad, and the wait does not count as a landing."""
    path = tmp_path / "slow.eng"
    path.write_text("SLOW 18 70 0 .0108 .0231 X\n0.8 0.1\n0.9 14\n1.5 0\n", encoding="utf-8")
    results = _fly(_build_small_rocket(), motor_file=str(path), rail_length_m=rail_length_m)
    samples = results.samples
    assert samples is not None
    waiting = samples.t_s < 0.8
    assert waiting.sum() > 10
    assert not samples.h_m[waiting].any()
    assert results.apogee_altitude > 50.0
    assert results.stopped_reason == "ground_impact"


def test_motor_that_cannot_fly_the_vehicle(vehicle: BaseVehicleConfig) -> None:
    """Too little thrust and too much propellant are found before the flight."""
    with pytest.raises(ValueError, match="cannot lift the vehicle"):
        _fly(vehicle, motor_file=str(C6))
    with pytest.raises(ValueError, match="weighs as much as the vehicle"):
        _fly(_build_small_rocket(), motor_file=str(MOTORS / "Cesaroni_O25000.eng"))
    with pytest.raises(FileNotFoundError):
        _fly(vehicle, motor_file="no_such_motor.eng")


def test_sweep_flies_the_motor_file() -> None:
    """The launch angle sweep uses the same motor as the main run."""
    points = run_launch_angle_sweep(
        _build_small_rocket(), angles_deg=(85.0,), altitude_m=0.0, stop_at_burnout=False,
        motor_file=str(C6), fins_name="fins",
    )
    assert points[0].apogee_altitude == pytest.approx(574.98, abs=0.05)
