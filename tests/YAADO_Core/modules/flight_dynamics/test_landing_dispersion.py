"""Unit tests for the Monte Carlo landing dispersion analysis."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np
import pytest

from YAADO_Core.ComponentStore import SolidMotor
from YAADO_Core.Foundation.constants import WGS84_A
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.containers import (
    DispersionSpread,
    LandingDispersionResults,
    LaunchSite,
    PointMassBoostResults,
)
from YAADO_Core.modules.flight_dynamics.methods import landing_dispersion
from YAADO_Core.modules.flight_dynamics.methods.landing_dispersion import (
    KML_NS,
    LandingDispersionAnalysis,
    build_kml,
    format_runs_csv,
    landing_ellipse,
    landing_position,
    plot_apogee_histogram,
    plot_landing_map,
    sample_params,
)
from YAADO_Core.modules.flight_dynamics.methods.parachute_descent import (
    ParachuteDescentAnalysis,
)
from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
    PointMass3DOFBoostAnalysis,
    resolve_booster_params_from_vehicle,
)
from YAADO_Core.modules.powerplant.motor_methods.thrust_curve import (
    curve_from_motor,
    format_eng,
)

matplotlib.use("Agg")

HARPOON_PATH = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")
KML = {"k": KML_NS}
NO_SCATTER = {
    "launch_mass_sigma_percent": 0.0,
    "propellant_mass_sigma_percent": 0.0,
    "isp_sigma_percent": 0.0,
    "drag_sigma_percent": 0.0,
    "launch_angle_sigma_deg": 0.0,
    "launch_azimuth_sigma_deg": 0.0,
}
Disperse = Callable[..., LandingDispersionResults]


@pytest.fixture
def disperse(generic_rocket: BaseVehicleConfig) -> Disperse:
    """Run the analysis on the generic rocket with the given options."""

    def run(**options: Any) -> LandingDispersionResults:
        analysis = LandingDispersionAnalysis()
        analysis.setup(generic_rocket, enable_logging=False, **options)
        return analysis.execute()

    return run


@pytest.fixture(scope="module")
def harpoon_dispersion() -> LandingDispersionResults:
    """A small dispersion of a real vehicle file, launched to the north-east."""
    analysis = LandingDispersionAnalysis()
    analysis.setup(
        BaseVehicleConfig.from_toml(HARPOON_PATH),
        enable_logging=False,
        fins_name="aft_control_fins",
        n_runs=40,
        altitude_m=100.0,
        launch_azimuth_deg=45.0,
        required_apogee_m=4400.0,
    )
    return analysis.execute()


def test_same_seed_gives_the_same_flights(disperse: Disperse) -> None:
    """The seed alone decides the scatter."""
    first, again, other = (disperse(n_runs=6, seed=seed) for seed in (42, 42, 99))
    np.testing.assert_array_equal(first.samples.apogee_m, again.samples.apogee_m)
    np.testing.assert_array_equal(first.samples.east_m, again.samples.east_m)
    assert not np.allclose(first.samples.apogee_m, other.samples.apogee_m)


def test_without_scatter_every_flight_is_the_nominal_one(
    disperse: Disperse, full_flight: PointMassBoostResults
) -> None:
    """Zero spreads reproduce the 3-DOF analysis exactly."""
    results = disperse(
        n_runs=4,
        altitude_m=PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M,
        t_max_s=300.0,
        **NO_SCATTER,
    )
    # The 3-DOF analysis lands on sea level instead of the launch altitude, so it samples other times.
    assert results.nominal_apogee == pytest.approx(full_flight.apogee_altitude, rel=1e-6)
    np.testing.assert_array_equal(results.samples.apogee_m, results.nominal_apogee)
    np.testing.assert_array_equal(results.samples.downrange_m, results.nominal_downrange)
    assert results.apogee_std == results.landing_semi_major == results.landing_semi_minor == 0.0
    assert any("one line" in note for note in results.assumptions)


def test_parachutes_land_where_the_descent_analysis_does(
    disperse: Disperse, generic_rocket: BaseVehicleConfig
) -> None:
    """Both analyses size the same parachutes and fly the same descent."""
    options: dict[str, Any] = {"launch_angle_deg": 83.0, "altitude_m": 0.0, "t_max_s": 600.0}
    descent = ParachuteDescentAnalysis()
    descent.setup(generic_rocket, enable_logging=False, **options)
    results = disperse(n_runs=2, recovery="parachute", **options, **NO_SCATTER)
    assert results.nominal_downrange == pytest.approx(descent.execute().landing_x, abs=1.0)
    np.testing.assert_array_equal(results.samples.downrange_m, results.nominal_downrange)


def test_sampled_inputs_follow_their_distributions(generic_rocket: BaseVehicleConfig) -> None:
    """Means and spreads are the given ones, and added propellant keeps the dry mass."""
    nominal = resolve_booster_params_from_vehicle(generic_rocket)
    spread = DispersionSpread(propellant_mass_kg=0.05, drag_multiplier=0.1, launch_azimuth_deg=2.0)
    params, azimuth = sample_params(nominal, spread, 20000, np.random.default_rng(7))
    drag = np.array([p.cd_body_subsonic / nominal.cd_body_subsonic for p in params])
    propellant = np.array([p.propellant_mass_kg for p in params])
    assert drag.mean() == pytest.approx(1.0, rel=0.01)
    assert drag.std() == pytest.approx(0.1, rel=0.02)
    assert propellant.std() == pytest.approx(0.05, rel=0.02)
    assert azimuth.std() == pytest.approx(2.0, rel=0.02)
    assert abs(np.corrcoef(drag, propellant)[0, 1]) < 0.03
    assert [p.burnout_mass_kg for p in params[:9]] == pytest.approx([nominal.burnout_mass_kg] * 9)
    assert {p.isp_sl_s for p in params} == {nominal.isp_sl_s}


@pytest.mark.parametrize("scatter", ["isp_sigma_percent", "propellant_mass_sigma_percent"])
def test_motor_file_scatters_like_the_same_constant_motor(
    generic_rocket: BaseVehicleConfig, tmp_path: Path, scatter: str
) -> None:
    """Every flight on a flat curve is the flight on the constant thrust of that motor."""
    vehicle = generic_rocket.model_copy(deep=True)
    motor = next(iter(vehicle.propulsion.values()))
    assert isinstance(motor, SolidMotor)
    motor.isp_vacuum = motor.isp_sl
    path = tmp_path / "flat.eng"
    path.write_text(format_eng(curve_from_motor(motor, "flat")), encoding="utf-8")

    def fly(motor_file: str | None) -> LandingDispersionResults:
        analysis = LandingDispersionAnalysis()
        options: dict[str, Any] = {**NO_SCATTER, scatter: 5.0}
        analysis.setup(vehicle, enable_logging=False, n_runs=12, motor_file=motor_file, **options)
        return analysis.execute()

    constant, flat = fly(None), fly(str(path))
    assert constant.apogee_std > 0.01 * constant.apogee_mean
    np.testing.assert_allclose(flat.samples.apogee_m, constant.samples.apogee_m, rtol=2e-3)
    np.testing.assert_allclose(flat.samples.downrange_m, constant.samples.downrange_m, rtol=5e-3)
    assert any("flat" in note for note in flat.assumptions)


def test_impossible_inputs_are_drawn_again(generic_rocket: BaseVehicleConfig) -> None:
    """Even very wide spreads never give a negative mass, Isp or drag."""
    nominal = resolve_booster_params_from_vehicle(generic_rocket)
    spread = DispersionSpread(
        launch_mass_kg=1e3, propellant_mass_kg=1e3, isp_s=1e3, drag_multiplier=10.0
    )
    params, _ = sample_params(nominal, spread, 500, np.random.default_rng(1))
    assert min(p.burnout_mass_kg for p in params) > 0.0
    assert min(p.propellant_mass_kg for p in params) > 0.0
    assert min(p.isp_vacuum_s for p in params) > 0.0
    assert min(p.cd_body_subsonic for p in params) > 0.0


def test_landing_position_follows_the_azimuth() -> None:
    """One nautical mile north is about one minute of latitude; east changes only longitude."""
    site = LaunchSite(latitude_deg=52.0, longitude_deg=19.0, altitude_m=100.0)
    _, _, latitude, longitude = landing_position(site, 1852.0, 0.0)
    assert (float(latitude) - 52.0) * 60.0 == pytest.approx(1.0, rel=2e-3)
    assert float(longitude) == pytest.approx(19.0, abs=1e-12)

    east, north, latitude, longitude = landing_position(site, 1000.0, 90.0)
    assert (float(east), float(north)) == pytest.approx((1000.0, 0.0), abs=1e-9)
    assert float(latitude) == pytest.approx(52.0, abs=1e-12)
    # On a sphere of the equatorial radius; the ellipsoid differs by 0.2% at this latitude.
    on_sphere = math.degrees(1000.0 / (WGS84_A * math.cos(math.radians(52.0))))
    assert float(longitude) - 19.0 == pytest.approx(on_sphere, rel=3e-3)


def test_ellipse_of_a_known_distribution() -> None:
    """Axes and orientation of a rotated normal distribution come back, with 86% inside."""
    rng = np.random.default_rng(123)
    turn = math.radians(35.0)
    along, across = rng.normal(0.0, 250.0, 20000), rng.normal(0.0, 80.0, 20000)
    east = 400.0 + along * math.sin(turn) + across * math.cos(turn)
    north = -150.0 + along * math.cos(turn) - across * math.sin(turn)
    ellipse = landing_ellipse(east, north)
    assert ellipse.semi_major_m == pytest.approx(500.0, rel=0.03)
    assert ellipse.semi_minor_m == pytest.approx(160.0, rel=0.03)
    assert ellipse.orientation_deg == pytest.approx(35.0, abs=1.0)
    inside = (along / ellipse.semi_major_m) ** 2 + (across / ellipse.semi_minor_m) ** 2 < 1.0
    assert inside.mean() == pytest.approx(1.0 - math.exp(-2.0), abs=0.01)


def test_statistics_of_a_real_vehicle(harpoon_dispersion: LandingDispersionResults) -> None:
    """The probability is the share of flights, and the apogee curve gives it at any altitude."""
    results = harpoon_dispersion
    apogee = results.samples.apogee_m
    assert results.n_failed == 0 and len(apogee) == 40
    assert 0.0 < results.apogee_probability < 1.0
    assert results.apogee_probability == np.count_nonzero(apogee >= 4400.0) / 40
    assert results.apogee_p05 < results.apogee_p50 < results.apogee_p95
    curve = results.apogee_curve
    assert curve.share_reaching[0] == 1.0 and curve.share_reaching[-1] == 1 / 40
    first_reaching = int(np.searchsorted(curve.apogee_m, 4400.0))
    assert curve.share_reaching[first_reaching] == results.apogee_probability


def test_flights_that_do_not_land_are_left_out(
    disperse: Disperse, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They are counted and reported, not silently mixed in."""
    fly, calls = landing_dispersion.fly_to_ground, iter(range(100))

    def fly_or_fail(*args: object) -> landing_dispersion.Flight:
        if next(calls) in (2, 3):
            raise RuntimeError("no landing")
        return fly(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(landing_dispersion, "fly_to_ground", fly_or_fail)
    results = disperse(n_runs=5)
    assert results.n_failed == 2 and len(results.samples.apogee_m) == 3
    assert "2 of 5 flights did not land and are left out." in results.assumptions


def test_options_out_of_range_are_refused(disperse: Disperse) -> None:
    """Each message names the option."""
    with pytest.raises(ValueError, match="n_runs"):
        disperse(n_runs=1)
    with pytest.raises(ValueError, match="recovery"):
        disperse(recovery="glider")
    with pytest.raises(ValueError, match="drag_multiplier must not be negative"):
        disperse(drag_sigma_percent=-1.0)
    with pytest.raises(ValueError, match="latitude_deg"):
        disperse(latitude_deg=95.0)


def test_kml_map(harpoon_dispersion: LandingDispersionResults) -> None:
    """The map holds every landing point, the ellipse, and the flight from the site up."""
    results = harpoon_dispersion
    root = ET.fromstring(build_kml(results))

    folder = root.find(".//k:Folder", KML)
    assert folder is not None and folder.findtext("k:name", namespaces=KML) == "Landing points"
    points = folder.findall("k:Placemark/k:Point/k:coordinates", KML)
    assert len(points) == results.n_runs
    longitude, latitude, _ = (float(v) for v in str(points[0].text).split(","))
    assert longitude == pytest.approx(results.samples.longitude_deg[0], abs=1e-6)
    assert latitude == pytest.approx(results.samples.latitude_deg[0], abs=1e-6)
    assert longitude > results.site.longitude_deg and latitude > results.site.latitude_deg

    line = root.find(".//k:LineString", KML)
    assert line is not None and line.findtext("k:altitudeMode", namespaces=KML) == "absolute"
    path = [
        [float(v) for v in point.split(",")]
        for point in line.findtext("k:coordinates", default="", namespaces=KML).split()
    ]
    assert len(path) <= landing_dispersion.MAX_PATH_POINTS
    assert path[0] == pytest.approx([19.0, 52.0, 100.0], abs=1e-6)
    assert path[-1][2] == pytest.approx(100.0, abs=0.1)
    assert max(point[2] for point in path) == pytest.approx(results.nominal_apogee, rel=1e-3)

    ring = root.findtext(".//k:LinearRing/k:coordinates", default="", namespaces=KML).split()
    assert ring[0] == ring[-1]


def test_table_and_figures(harpoon_dispersion: LandingDispersionResults, tmp_path: Path) -> None:
    """The table has one row per flight, and both figures render."""
    header, *rows = format_runs_csv(harpoon_dispersion).splitlines()
    assert header.startswith("apogee_m,downrange_m,azimuth_deg") and len(rows) == 40
    assert float(rows[0].split(",")[0]) == pytest.approx(harpoon_dispersion.samples.apogee_m[0])
    for plot in (plot_apogee_histogram, plot_landing_map):
        path = tmp_path / f"{plot.__name__}.png"
        plot(harpoon_dispersion).savefig(path)
        assert path.stat().st_size > 5000
