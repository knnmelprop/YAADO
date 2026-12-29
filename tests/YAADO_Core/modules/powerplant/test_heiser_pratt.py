"""Unit tests for YAADO_Core.modules.powerplant.cycle_methods.heiser_pratt."""

import dataclasses
import json
import math
from pathlib import Path
from typing import Any

import pytest

from YAADO_Core.ComponentStore import AxisymmetricBody, InletGeometry, RamjetEngine
from YAADO_Core.Foundation.analysis_base import FidelityLevel
from YAADO_Core.Foundation.constants import GAMMA_AIR, LHV_KEROSENE
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.powerplant.containers import (
    HeiserPrattInputs,
    HeiserPrattResults,
)
from YAADO_Core.modules.powerplant.cycle_methods.heiser_pratt import (
    HeiserPrattCycleAnalysis,
    area_ratio_from_mach,
    choked_mass_flux,
    evaluate_cycle,
    format_mach_sweep_csv,
    plot_cycle_stations,
    plot_mach_sweep,
    run_mach_sweep,
    supersonic_mach_from_area_ratio,
)

HANGAR_EXAMPLES = Path(__file__).resolve().parents[4] / "Hangar" / "examples"


def _inputs(**overrides: float | None) -> HeiserPrattInputs:
    """Build valid cycle inputs with typical ramjet values."""
    values: dict[str, float | None] = {
        "mach": 2.5,
        "altitude": 10000.0,
        "tt4": 2000.0,
        "nozzle_area_ratio": 2.0,
        "eta_inlet": 0.9,
        "pi_cc": 0.9,
        "pi_nozzle": 0.97,
        "eta_b": 0.95,
        "gamma_hot": 1.28,
        "gamma_cold": GAMMA_AIR,
        "fuel_lhv": LHV_KEROSENE,
        "mdot_air": 10.0,
    }
    values.update(overrides)
    return HeiserPrattInputs(**values)  # type: ignore[arg-type]


@pytest.fixture()
def alvrj() -> BaseVehicleConfig:
    """The ALVRJ example vehicle, the only example with a ramjet."""
    return BaseVehicleConfig.from_toml(HANGAR_EXAMPLES / "ALVRJ" / "ALVRJ.toml")


# ---------------------------------------------------------------------------
# Gas-dynamic helpers
# ---------------------------------------------------------------------------


def test_area_ratio_matches_isentropic_table() -> None:
    """A/A* at Mach 2, gamma 1.4, is the tabulated 1.6875."""
    assert area_ratio_from_mach(2.0, 1.4) == pytest.approx(1.6875, abs=1e-4)


def test_supersonic_mach_inverts_area_ratio() -> None:
    """The root search returns the supersonic branch of the area-Mach relation."""
    assert supersonic_mach_from_area_ratio(1.6875, 1.4) == pytest.approx(2.0, abs=1e-3)
    assert supersonic_mach_from_area_ratio(1.0, 1.4) == 1.0


def test_supersonic_mach_rejects_area_ratio_below_one() -> None:
    """No supersonic solution exists below A/A* = 1."""
    with pytest.raises(ValueError, match="no supersonic solution"):
        supersonic_mach_from_area_ratio(0.9, 1.4)


def test_choked_mass_flux_matches_textbook_constant() -> None:
    """For air, mdot*sqrt(Tt)/(A*pt) = 0.0404 in SI units."""
    flux = choked_mass_flux(101325.0, 288.15, 1.4, 287.05287)
    assert flux * math.sqrt(288.15) / 101325.0 == pytest.approx(0.04042, rel=1e-3)


# ---------------------------------------------------------------------------
# Cycle hand checks
# ---------------------------------------------------------------------------


def test_ideal_ramjet_matches_closed_form_hand_calculation() -> None:
    """One gas, no losses, perfectly expanded: the classic ideal ramjet.

    Hand values at sea level, Mach 2, Tt4 = 2000 K, mdot_air = 1 kg/s:
    V0 = 2 * 340.294 = 680.59 m/s, Tt0 = 288.15 * 1.8 = 518.67 K,
    f = 1004.685 * (2000 - 518.67) / (43e6 - 1004.685 * 2000) = 0.036308,
    Ve = V0 * sqrt(Tt4 / Tt0) = 1336.4 m/s, F = 1.036308 * Ve - V0 = 704.4 N.
    """
    results = evaluate_cycle(
        _inputs(
            mach=2.0,
            altitude=0.0,
            tt4=2000.0,
            nozzle_area_ratio=area_ratio_from_mach(2.0, GAMMA_AIR),
            eta_inlet=1.0,
            pi_cc=1.0,
            pi_nozzle=1.0,
            eta_b=1.0,
            gamma_hot=GAMMA_AIR,
            mdot_air=1.0,
        )
    )

    assert results.v0 == pytest.approx(680.59, rel=1e-3)
    assert results.tt0 == pytest.approx(518.67, rel=1e-3)
    assert results.fuel_air_ratio == pytest.approx(0.036308, rel=1e-3)
    assert results.mach_exit == pytest.approx(2.0, abs=1e-6)
    assert results.v_exit == pytest.approx(1336.4, rel=1e-3)
    assert results.p_exit_over_p0 == pytest.approx(1.0, rel=1e-6)
    assert results.pressure_thrust == pytest.approx(0.0, abs=1e-2)
    assert results.thrust_real == pytest.approx(704.4, rel=1e-3)
    # Hand value: Isp = 704.4 / (0.036308 * 9.80665) = 1978 s.
    assert results.specific_impulse == pytest.approx(1978.0, rel=1e-3)
    assert results.thrust_ideal == pytest.approx(results.thrust_real, rel=1e-9)
    assert results.thrust_cc_loss == pytest.approx(results.thrust_real, rel=1e-9)


def test_total_pressure_chain() -> None:
    """Stations 2 and 4 apply the recovery and the combustor loss in sequence."""
    results = evaluate_cycle(_inputs())

    assert results.pt2 == pytest.approx(0.9 * results.pt0)
    assert results.pt4 == pytest.approx(0.9 * results.pt2)


def test_loss_models_differ_by_their_closed_form_terms() -> None:
    """The same mass flow and exit velocity leave only pressure terms between models.

    The nozzle loss scales the exit pressure at fixed area. The combustor loss
    scales total pressure and inversely the throat area, so p_exit * A_exit is
    unchanged and only the ambient term ``p0 * A_exit`` differs.
    """
    inputs = _inputs()
    results = evaluate_cycle(inputs)

    p_exit_no_nozzle_loss = results.p_exit / inputs.pi_nozzle
    nozzle_loss_term = (1.0 - inputs.pi_nozzle) * p_exit_no_nozzle_loss * results.a_exit
    assert results.thrust_cc_loss - results.thrust_real == pytest.approx(nozzle_loss_term)

    a_exit_ideal = results.a_exit * inputs.pi_cc
    ambient_term = results.p0 * (results.a_exit - a_exit_ideal)
    assert results.thrust_ideal - results.thrust_cc_loss == pytest.approx(ambient_term)


def test_throat_area_sets_the_mass_flow() -> None:
    """A throat area gives the flow that an explicit mdot_air reproduces."""
    from_throat = evaluate_cycle(_inputs(mdot_air=None, throat_area=0.05))
    assert from_throat.a_throat == pytest.approx(0.05)

    from_flow = evaluate_cycle(_inputs(mdot_air=from_throat.mdot_air))
    assert from_flow.a_throat == pytest.approx(0.05)
    assert from_flow.thrust_real == pytest.approx(from_throat.thrust_real)


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"mach": 1.0}, "mach"),
        ({"nozzle_area_ratio": 0.9}, "nozzle_area_ratio"),
        ({"eta_inlet": 0.0}, "eta_inlet"),
        ({"pi_cc": 1.1}, "pi_cc"),
        ({"pi_nozzle": -0.5}, "pi_nozzle"),
        ({"eta_b": 1.5}, "eta_b"),
        ({"gamma_hot": 1.0}, "gamma_hot"),
        ({"mdot_air": None}, "exactly one"),
        ({"throat_area": 0.05}, "exactly one"),
        ({"mdot_air": -1.0}, "mdot_air"),
    ],
)
def test_inputs_reject_values_outside_the_model(overrides: dict, match: str) -> None:
    """Out-of-range inputs fail at construction."""
    with pytest.raises(ValueError, match=match):
        _inputs(**overrides)


def test_cycle_rejects_tt4_below_recovered_temperature() -> None:
    """No heat can be added if the combustor exit is colder than the inlet."""
    with pytest.raises(ValueError, match="must exceed"):
        evaluate_cycle(_inputs(tt4=400.0))


def test_cycle_rejects_unreachable_tt4() -> None:
    """The burner energy balance has no solution for a too-weak fuel."""
    with pytest.raises(ValueError, match="not reachable"):
        evaluate_cycle(_inputs(fuel_lhv=1.0e6))


# ---------------------------------------------------------------------------
# Analysis on real vehicle configurations
# ---------------------------------------------------------------------------


def test_analysis_runs_on_alvrj_toml(alvrj: BaseVehicleConfig) -> None:
    """Mach, Tt4 and the nozzle come from the TOML and reproduce its geometry."""
    engine = alvrj.find_single_component(RamjetEngine)
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(alvrj, enable_logging=False)
    results = analysis.execute()

    assert isinstance(results, HeiserPrattResults)
    assert results.fidelity is FidelityLevel.LEVEL_2
    assert results.inputs.mach == engine.design_mach
    assert results.inputs.tt4 == engine.combustor_temp
    assert results.inputs.nozzle_area_ratio == engine.nozzle_area_ratio

    assert engine.nozzle_throat_diameter is not None
    assert engine.nozzle_exit_diameter is not None
    assert results.a_throat == pytest.approx(math.pi / 4.0 * engine.nozzle_throat_diameter**2)
    assert results.a_exit == pytest.approx(math.pi / 4.0 * engine.nozzle_exit_diameter**2)

    # Hand value: cp_hot = 1312.0, cp_cold = 1004.7, Tt0 = 524.8 K,
    # f = (1312.0 * 2150 - 1004.7 * 524.8) / (0.95 * 43e6 - 1312.0 * 2150) = 0.0603.
    assert results.fuel_air_ratio == pytest.approx(0.0603, abs=2e-4)
    assert results.thrust_real == pytest.approx(14450.0, rel=0.01)
    assert results.underexpanded
    assert results.thrust_real < results.thrust_cc_loss < results.thrust_ideal

    # The required capture stream must fit inside the body's frontal area.
    body = alvrj.find_single_component(AxisymmetricBody)
    assert 0.0 < results.capture_area < math.pi / 4.0 * body.diameter**2


@pytest.mark.parametrize("example", ["AGM-84_HARPOON"])
def test_analysis_rejects_vehicle_without_ramjet(example: str) -> None:
    """A turbojet vehicle gets a clear error, not a fabricated ramjet result."""
    vehicle = BaseVehicleConfig.from_toml(HANGAR_EXAMPLES / example / f"{example}.toml")
    with pytest.raises(ValueError, match="no component matching"):
        HeiserPrattCycleAnalysis().setup(vehicle, enable_logging=False)


def test_settings_override_vehicle_values(alvrj: BaseVehicleConfig) -> None:
    """Keyword settings replace the design-point values from the vehicle."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(alvrj, enable_logging=False, mach=3.0, tt4=1900.0, altitude_m=15000.0, mdot_air=12.0)
    results = analysis.execute()

    assert results.inputs.mach == 3.0
    assert results.inputs.tt4 == 1900.0
    assert results.mdot_air == 12.0
    assert results.t0 == pytest.approx(216.65, abs=0.1)  # stratosphere, above the old model's limit


def test_unknown_setting_is_rejected(alvrj: BaseVehicleConfig) -> None:
    """A mistyped setting must not silently fall back to a default."""
    with pytest.raises(TypeError, match="eta_inlett"):
        HeiserPrattCycleAnalysis().setup(alvrj, enable_logging=False, eta_inlett=0.8)


def test_mass_flow_is_required_without_throat(generic_ramjet_vehicle: BaseVehicleConfig) -> None:
    """Without a throat diameter the flow must be passed explicitly."""
    analysis = HeiserPrattCycleAnalysis()
    with pytest.raises(ValueError, match="nozzle_throat_diameter"):
        analysis.setup(generic_ramjet_vehicle, enable_logging=False)

    analysis.setup(generic_ramjet_vehicle, enable_logging=False, mdot_air=15.0)
    assert analysis.execute().mdot_air == 15.0


def test_multiple_ramjets_need_an_engine_name() -> None:
    """Two ramjets are ambiguous until one is named."""
    small = RamjetEngine(design_mach=2.0, combustor_temp=1800.0, nozzle_area_ratio=1.5)
    large = RamjetEngine(design_mach=3.0, combustor_temp=2100.0, nozzle_area_ratio=3.0)
    vehicle = BaseVehicleConfig(name="twin", propulsion={"small": small, "large": large})

    analysis = HeiserPrattCycleAnalysis()
    with pytest.raises(ValueError, match="multiple components"):
        analysis.setup(vehicle, enable_logging=False, mdot_air=10.0)

    analysis.setup(vehicle, enable_logging=False, mdot_air=10.0, engine_name="large")
    assert analysis.execute().inputs.mach == 3.0


def _ramjet_vehicle(fuel_type: str = "kerosene", inlet: InletGeometry | None = None) -> BaseVehicleConfig:
    """Build a ramjet vehicle with the given fuel and optional inlet."""
    engine = RamjetEngine(
        design_mach=2.6,
        fuel_type=fuel_type,
        combustor_temp=2150.0,
        nozzle_area_ratio=2.25,
        nozzle_throat_diameter=0.25,
        inlet=inlet,
    )
    return BaseVehicleConfig(name=f"{fuel_type}_ramjet", propulsion={"ramjet": engine})


def test_table_fuel_sets_its_heating_value_and_lists_gamma() -> None:
    """A fuel from the table takes its heating value; gamma_hot is listed as assumed."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(_ramjet_vehicle("JP-10"), enable_logging=False, mdot_air=10.0)
    results = analysis.execute()
    assert results.inputs.fuel_lhv == pytest.approx(42.1e6)
    assert "gamma_hot" in results.assumed_losses


def test_kerosene_does_not_assume_gamma() -> None:
    """The kerosene default is not flagged as an assumption."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(_ramjet_vehicle("kerosene"), enable_logging=False, mdot_air=10.0)
    assert "gamma_hot" not in analysis.execute().assumed_losses


def test_unknown_fuel_needs_fuel_lhv() -> None:
    """A fuel outside the table fails and names the known fuels."""
    analysis = HeiserPrattCycleAnalysis()
    with pytest.raises(ValueError, match="known fuels: kerosene.*Pass fuel_lhv"):
        analysis.setup(_ramjet_vehicle("unobtainium"), enable_logging=False, mdot_air=10.0)

    analysis.setup(
        _ramjet_vehicle("unobtainium"), enable_logging=False, mdot_air=10.0, fuel_lhv=40.0e6, gamma_hot=1.27
    )
    assert analysis.execute().inputs.fuel_lhv == 40.0e6


def test_setting_fuel_lhv_overrides_the_table() -> None:
    """A given heating value wins over the table entry."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(_ramjet_vehicle("hydrogen"), enable_logging=False, mdot_air=10.0, fuel_lhv=40.0e6)
    assert analysis.execute().inputs.fuel_lhv == 40.0e6


def test_hydrogen_needs_less_fuel_than_kerosene() -> None:
    """Same engine and air flow: the higher heating value needs less fuel."""
    kerosene = HeiserPrattCycleAnalysis()
    kerosene.setup(_ramjet_vehicle("kerosene"), enable_logging=False, mdot_air=10.0)
    hydrogen = HeiserPrattCycleAnalysis()
    hydrogen.setup(_ramjet_vehicle("hydrogen"), enable_logging=False, mdot_air=10.0)
    assert hydrogen.execute().fuel_air_ratio < kerosene.execute().fuel_air_ratio


def test_inlet_capture_below_engine_need_is_noted() -> None:
    """An inlet smaller than the cycle's air capture adds a note to the run."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(_ramjet_vehicle(inlet=InletGeometry(capture_area=0.01)), enable_logging=False)
    results = analysis.execute()
    assert results.notes == (
        f"The inlet captures 0.01 m^2, but the engine needs {results.capture_area:.4g} m^2.",
    )


def test_inlet_capture_above_engine_need_adds_no_note() -> None:
    """A large enough inlet leaves the run without notes."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(_ramjet_vehicle(inlet=InletGeometry(capture_area=1.0)), enable_logging=False)
    assert analysis.execute().notes == ()


# ---------------------------------------------------------------------------
# BaseAnalysis contract
# ---------------------------------------------------------------------------


def test_execute_before_setup_raises() -> None:
    """The lifecycle is enforced by BaseAnalysis."""
    with pytest.raises(RuntimeError, match="before setup"):
        HeiserPrattCycleAnalysis().execute()


def test_results_are_frozen_and_expose_si_units(alvrj: BaseVehicleConfig) -> None:
    """Scalars and units reflect from the typed fields."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(alvrj, enable_logging=False)
    results = analysis.execute()

    with pytest.raises(dataclasses.FrozenInstanceError):
        results.thrust_real = 0.0  # type: ignore[misc]

    assert "inputs" not in results.scalars()
    assert "underexpanded" not in results.scalars()
    units = results.units()
    assert units["thrust_real"] == "N"
    assert units["mdot_air"] == "kg/s"
    assert units["a_exit"] == "m^2"
    assert units["fuel_air_ratio"] == "-"
    assert set(results.headline_metrics()) <= set(results.scalars())


@pytest.mark.parametrize(
    "broken",
    [
        {"fuel_air_ratio": -0.01},
        {"mach_exit": 0.9},
        {"thrust_real": math.nan},
        {"thrust_real": 1.0e9},
        {"thrust_ideal": 0.0},
    ],
)
def test_validate_results_flags_unphysical_output(alvrj: BaseVehicleConfig, broken: dict) -> None:
    """Non-physical values fail the checks; good results pass."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(alvrj, enable_logging=False)
    results = analysis.execute()

    assert analysis.validate_results(results)
    assert not analysis.validate_results(dataclasses.replace(results, **broken))


def test_logger_writes_results_when_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, alvrj: BaseVehicleConfig
) -> None:
    """Results, including the nested inputs, serialize through FlightLogger."""
    monkeypatch.chdir(tmp_path)
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(alvrj, enable_logging=True)
    results = analysis.execute()

    path = analysis.logger.save_results(results)
    analysis.logger.close()

    assert path is not None
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert "Thrust ideal/cc-loss/real" in analysis.logger.log_file_path.read_text(encoding="utf-8")
    assert saved["data"]["thrust_real"] == pytest.approx(results.thrust_real)
    assert saved["units"]["thrust_real"] == "N"
    assert saved["details"]["inputs"]["mach"] == results.inputs.mach


def test_disabled_logger_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, alvrj: BaseVehicleConfig
) -> None:
    """Diskless runs create no files."""
    monkeypatch.chdir(tmp_path)
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(alvrj, enable_logging=False)
    analysis.execute()

    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# Losses as inputs
# ---------------------------------------------------------------------------


def _vehicle_with_losses(**losses: Any) -> BaseVehicleConfig:
    """Build a vehicle whose ramjet carries the given loss fields."""
    engine = RamjetEngine(
        design_mach=2.5,
        combustor_temp=2000.0,
        nozzle_area_ratio=2.0,
        nozzle_throat_diameter=0.25,
        **losses,
    )
    return BaseVehicleConfig(name="with_losses", propulsion={"ramjet": engine})


ALL_LOSSES = {
    "inlet_recovery": 0.8,
    "combustor_pressure_ratio": 0.9,
    "nozzle_pressure_ratio": 0.95,
    "combustion_efficiency": 0.92,
}


def test_losses_come_from_the_vehicle() -> None:
    """Loss fields on the ramjet reach the cycle, and nothing is assumed."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(_vehicle_with_losses(**ALL_LOSSES), enable_logging=False)
    results = analysis.execute()

    assert results.inputs.eta_inlet == 0.8
    assert results.inputs.pi_cc == 0.9
    assert results.inputs.pi_nozzle == 0.95
    assert results.inputs.eta_b == 0.92
    assert results.assumed_losses == ()


def test_setting_overrides_the_vehicle_loss() -> None:
    """A keyword setting wins over the value in the TOML."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(_vehicle_with_losses(**ALL_LOSSES), enable_logging=False, eta_inlet=0.7)

    assert analysis.execute().inputs.eta_inlet == 0.7


def test_missing_losses_use_placeholders_and_are_reported() -> None:
    """Only the fields with no value are listed as assumed."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(
        _vehicle_with_losses(inlet_recovery=0.8, combustion_efficiency=0.92),
        enable_logging=False,
        pi_cc=0.9,
    )
    results = analysis.execute()

    assert results.assumed_losses == ("nozzle_pressure_ratio",)
    assert results.inputs.pi_nozzle == HeiserPrattCycleAnalysis.DEFAULT_PI_NOZZLE


def test_alvrj_example_reports_all_losses_as_assumed(alvrj: BaseVehicleConfig) -> None:
    """The example has no loss data, so its result must say so."""
    analysis = HeiserPrattCycleAnalysis()
    analysis.setup(alvrj, enable_logging=False)

    assert analysis.execute().assumed_losses == tuple(ALL_LOSSES)


def test_a_larger_inlet_loss_lowers_thrust_through_the_fixed_throat() -> None:
    """A fixed throat passes less air at a lower total pressure."""
    thrust = []
    for recovery in (0.9, 0.7):
        analysis = HeiserPrattCycleAnalysis()
        analysis.setup(_vehicle_with_losses(inlet_recovery=recovery), enable_logging=False)
        thrust.append(analysis.execute().thrust_real)

    assert thrust[1] < thrust[0]


# ---------------------------------------------------------------------------
# Mach sweep and figures
# ---------------------------------------------------------------------------


def test_mach_sweep_reproduces_the_design_point() -> None:
    """The sweep centers on the run Mach and keeps the nozzle throat of the run."""
    results = evaluate_cycle(_inputs(mdot_air=None, throat_area=0.05))

    points = run_mach_sweep(results)

    assert len(points) == 21
    assert points[0].mach == pytest.approx(1.5)
    assert points[-1].mach == pytest.approx(3.5)
    middle = points[10]
    assert middle.mach == pytest.approx(2.5)
    assert middle.thrust_real == pytest.approx(results.thrust_real)
    assert middle.mdot_air == pytest.approx(results.mdot_air)


def test_mach_sweep_with_explicit_flow_keeps_the_resulting_throat() -> None:
    """A run with a set mass flow sweeps a fixed engine, not a fixed flow."""
    results = evaluate_cycle(_inputs())

    points = run_mach_sweep(results, machs=[2.5, 3.0])

    assert points[0].mdot_air == pytest.approx(results.mdot_air)
    assert points[1].mdot_air != pytest.approx(results.mdot_air)


def test_mach_sweep_skips_points_without_heat_addition() -> None:
    """Above the Mach number where Tt0 reaches Tt4, the cycle has no solution."""
    results = evaluate_cycle(_inputs(tt4=1200.0))

    points = run_mach_sweep(results, machs=[2.5, 6.0])

    assert [point.mach for point in points] == [2.5]


def test_mach_sweep_csv_has_one_row_per_point() -> None:
    """The CSV lists every field of the sweep point."""
    results = evaluate_cycle(_inputs())
    lines = format_mach_sweep_csv(run_mach_sweep(results, machs=[2.0, 2.5])).splitlines()

    assert lines[0].split(",")[:2] == ["mach", "thrust_real"]
    assert len(lines) == 3


def test_figures_have_expected_panels() -> None:
    """Both figures build without a display and without showing a window."""
    import matplotlib.pyplot as plt

    results = evaluate_cycle(_inputs())
    stations = plot_cycle_stations(results)
    sweep = plot_mach_sweep(
        run_mach_sweep(results),
        design_mach=results.inputs.mach,
        design_capture_area=results.capture_area,
    )
    empty = plot_mach_sweep([], design_mach=2.5, design_capture_area=0.05)

    assert len(stations.axes) == 3
    assert len(sweep.axes) == 4
    assert stations.axes[1].get_ylim()[0] == 0.0
    plt.close(stations)
    plt.close(sweep)
    plt.close(empty)

