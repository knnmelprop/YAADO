"""Monte Carlo dispersion of the apogee and the landing point of a 3-DOF flight.

Flies the vehicle many times with random scatter in mass, propellant, specific impulse, drag,
launch direction and wind, and reports how high it gets and where it lands, as statistics,
figures, a CSV table and a KML map.
"""

from __future__ import annotations

import csv
import io
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

import YAADO_Core.Foundation.constants as const
from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.containers import (
    ApogeeCurve,
    DispersionSamples,
    DispersionSpread,
    LandingDispersionResults,
    LandingEllipse,
    LaunchSite,
    NominalPath,
    ParachuteConfig,
)
from YAADO_Core.modules.flight_dynamics.methods.parachute_descent import (
    ParachuteDescentAnalysis,
    resolve_parachutes,
    simulate_descent,
)
from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
    BoosterParams,
    PointMass3DOFBoostAnalysis,
    ThrustDirectionMode,
    derive_trajectory_metrics,
    integrate_boost_phase,
    resolve_booster_params_from_vehicle,
)

if TYPE_CHECKING:
    from matplotlib.figure import Figure

RecoveryMode = Literal["ballistic", "parachute"]
RECOVERY_MODES: tuple[RecoveryMode, ...] = ("ballistic", "parachute")

N_RUNS_MIN: int = 2
N_RUNS_MAX: int = 5000
N_SIGMA: float = 2.0
MAX_PATH_POINTS: int = 400
ELLIPSE_POINTS: int = 72

KML_NS: str = "http://www.opengis.net/kml/2.2"
#: KML colors are written alpha, blue, green, red.
KML_PATH_COLOR: str = "ffff00ff"
KML_POINT_ICON: str = "http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png"


@dataclass(frozen=True)
class Flight:
    """One flight from launch to landing."""

    apogee_m: float
    downrange_m: float
    path: NominalPath


def sample_params(
    nominal: BoosterParams, spread: DispersionSpread, n_runs: int, rng: np.random.Generator
) -> tuple[tuple[BoosterParams, ...], np.ndarray]:
    """Draw the inputs of every flight from independent normal distributions.

    More propellant makes the vehicle heavier by the same amount, so that its dry mass stays.
    A thrust curve keeps its shape and burn time, and its thrust follows the propellant and Isp.
    Flights with inputs that cannot exist, such as a negative mass, are drawn again.

    Args:
        nominal: Inputs of the flight without scatter; the means of the distributions.
        spread: Standard deviations.
        n_runs: Number of flights.
        rng: Random generator.

    Returns:
        The inputs of every flight, and the deviations from the nominal azimuth [deg].
    """
    sigmas = (
        spread.launch_mass_kg,
        spread.propellant_mass_kg,
        spread.isp_s,
        spread.drag_multiplier,
        spread.launch_angle_deg,
        spread.launch_azimuth_deg,
        spread.wind_speed_ms,
    )
    deltas = np.empty((n_runs, len(sigmas)))
    redraw = np.full(n_runs, True)
    # Ends: every mean is possible, so at least one draw in 16 is, however wide the spreads.
    while redraw.any():
        deltas[redraw] = rng.standard_normal((int(redraw.sum()), len(sigmas))) * sigmas
        redraw = (
            (nominal.burnout_mass_kg + deltas[:, 0] <= 0.0)
            | (nominal.propellant_mass_kg + deltas[:, 1] <= 0.0)
            | (min(nominal.isp_sl_s, nominal.isp_vacuum_s) + deltas[:, 2] <= 0.0)
            | (1.0 + deltas[:, 3] <= 0.0)
        )

    curve = nominal.thrust_curve
    params = tuple(
        replace(
            nominal,
            launch_mass_kg=nominal.launch_mass_kg + d_mass + d_propellant,
            propellant_mass_kg=nominal.propellant_mass_kg + d_propellant,
            isp_sl_s=nominal.isp_sl_s + d_isp,
            isp_vacuum_s=nominal.isp_vacuum_s + d_isp,
            cd_body_subsonic=nominal.cd_body_subsonic * (1.0 + d_drag),
            cd_body_transonic=nominal.cd_body_transonic * (1.0 + d_drag),
            cd_body_supersonic=nominal.cd_body_supersonic * (1.0 + d_drag),
            cd_fins=nominal.cd_fins * (1.0 + d_drag),
            launch_angle_deg=nominal.launch_angle_deg + d_angle,
            wind_speed_ms=nominal.wind_speed_ms + d_wind,
            thrust_curve=None
            if curve is None
            else curve.scaled(
                nominal.propellant_mass_kg + d_propellant, nominal.isp_sl_s + d_isp
            ),
        )
        for d_mass, d_propellant, d_isp, d_drag, d_angle, _, d_wind in deltas.tolist()
    )
    return params, deltas[:, 5]


def fly_to_ground(params: BoosterParams, parachutes: ParachuteConfig | None = None) -> Flight:
    """Fly from launch to landing.

    Args:
        params: Inputs of the flight.
        parachutes: Drogue and main parachute. Without them the vehicle falls ballistically.

    Returns:
        Apogee, landing point and path of the flight.

    Raises:
        RuntimeError: If the vehicle does not climb, or does not land within ``t_max_s``.
    """
    metrics, _, samples = derive_trajectory_metrics(integrate_boost_phase(params), params)
    if metrics.apogee_altitude <= params.ground_altitude_m:
        raise RuntimeError("The vehicle does not climb: check its thrust and mass.")

    x_m, h_m = samples.x_m, samples.h_m
    if parachutes is not None:
        apogee = samples.apogee_idx
        descent, _ = simulate_descent(
            mass_kg=params.burnout_mass_kg,
            apogee_time_s=metrics.apogee_time,
            apogee_range_m=metrics.apogee_range,
            apogee_altitude_m=metrics.apogee_altitude,
            horizontal_speed_ms=float(samples.v_ms[apogee]),
            ground_altitude_m=params.ground_altitude_m,
            parachutes=parachutes,
        )
        x_m = np.concatenate([x_m[: apogee + 1], descent.x_m[1:]])
        h_m = np.concatenate([h_m[: apogee + 1], descent.h_m[1:]])
    elif not metrics.ground_impact:
        raise RuntimeError(f"The flight does not land within {params.t_max_s:.0f} s.")

    downrange = metrics.final_x if parachutes is None else float(x_m[-1])
    return Flight(metrics.apogee_altitude, downrange, NominalPath(x_m, h_m))


def _wgs84_radii(latitude_deg: float) -> tuple[float, float]:
    """Meridional and prime-vertical radii of curvature [m] on WGS84 at ``latitude_deg``."""
    e2 = const.WGS84_F * (2.0 - const.WGS84_F)
    sin_lat = math.sin(math.radians(latitude_deg))
    w = math.sqrt(1.0 - e2 * sin_lat * sin_lat)
    r_m = const.WGS84_A * (1.0 - e2) / (w**3)
    r_n = const.WGS84_A / w
    return r_m, r_n


def _east_north_to_lat_lon(
    site: LaunchSite,
    east_m: np.ndarray,
    north_m: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Convert local flat-earth east/north offsets [m] to WGS84 latitude/longitude [deg]."""
    r_m, r_n = _wgs84_radii(site.latitude_deg)
    cos_lat = math.cos(math.radians(site.latitude_deg))
    lat_deg = site.latitude_deg + np.degrees(north_m / r_m)
    lon_deg = site.longitude_deg + np.degrees(east_m / (r_n * cos_lat))
    return lat_deg, lon_deg


def landing_position(
    site: LaunchSite,
    downrange_m: float | np.ndarray,
    azimuth_deg: float | np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Map downrange distance and azimuth to local east/north and WGS84 lat/lon.

    Args:
        site: Geodetic launch site.
        downrange_m: Downrange distance from launch site [m].
        azimuth_deg: Flight azimuth clockwise from true north [deg].

    Returns:
        Tuple ``(east_m, north_m, latitude_deg, longitude_deg)``.
    """
    dr = np.asarray(downrange_m, dtype=float)
    az_rad = np.radians(np.asarray(azimuth_deg, dtype=float))
    east_m = dr * np.sin(az_rad)
    north_m = dr * np.cos(az_rad)
    lat_deg, lon_deg = _east_north_to_lat_lon(site, east_m, north_m)
    return east_m, north_m, lat_deg, lon_deg


def landing_ellipse(
    east: np.ndarray,
    north: np.ndarray,
    n_sigma: float = 2.0,
) -> LandingEllipse:
    """Compute a 2-D covariance ellipse in local east/north coordinates.

    Args:
        east: Landing east offsets [m].
        north: Landing north offsets [m].
        n_sigma: Scale factor in standard deviations (default 2.0).

    Returns:
        :class:`LandingEllipse` with center, semi-axes and major-axis orientation
        clockwise from north [deg].
    """
    east_arr = np.asarray(east, dtype=float)
    north_arr = np.asarray(north, dtype=float)
    center_e = float(np.mean(east_arr))
    center_n = float(np.mean(north_arr))

    if len(east_arr) < 2 or (
        np.allclose(east_arr, center_e) and np.allclose(north_arr, center_n)
    ):
        return LandingEllipse(center_e, center_n, 0.0, 0.0, 0.0)

    cov = np.cov(np.vstack([east_arr, north_arr]), ddof=1)
    eigvals, eigvecs = np.linalg.eigh(cov)
    eigvals = np.maximum(eigvals, 0.0)

    semi_major = float(n_sigma * math.sqrt(float(eigvals[1])))
    semi_minor = float(n_sigma * math.sqrt(float(eigvals[0])))
    major_vec = eigvecs[:, 1]
    orientation_deg = float(math.degrees(math.atan2(float(major_vec[0]), float(major_vec[1]))) % 180.0)

    return LandingEllipse(
        center_east_m=center_e,
        center_north_m=center_n,
        semi_major_m=semi_major,
        semi_minor_m=semi_minor,
        orientation_deg=orientation_deg,
    )


def _ellipse_ring(results: LandingDispersionResults) -> tuple[np.ndarray, np.ndarray]:
    """Closed outline of the landing ellipse, as east and north offsets [m]."""
    around = np.linspace(0.0, 2.0 * math.pi, ELLIPSE_POINTS)
    along = results.landing_semi_major * np.cos(around)
    across = results.landing_semi_minor * np.sin(around)
    turn = math.radians(results.landing_orientation)
    return (
        results.landing_mean_east + along * math.sin(turn) + across * math.cos(turn),
        results.landing_mean_north + along * math.cos(turn) - across * math.sin(turn),
    )


def _thinned(path: NominalPath) -> NominalPath:
    """Path with at most ``MAX_PATH_POINTS`` points, both ends included."""
    count = min(len(path.x_m), MAX_PATH_POINTS)
    keep = np.linspace(0, len(path.x_m) - 1, count).astype(int)
    return NominalPath(path.x_m[keep], path.h_m[keep])


def _add(parent: ET.Element, tag: str, text: str | None = None) -> ET.Element:
    """Append a KML element."""
    element = ET.SubElement(parent, f"{{{KML_NS}}}{tag}")
    element.text = text
    return element


def _coordinates(longitude: np.ndarray, latitude: np.ndarray, altitude: np.ndarray) -> str:
    """KML coordinate list: longitude, latitude, altitude."""
    points = zip(longitude.tolist(), latitude.tolist(), altitude.tolist(), strict=True)
    return " ".join(f"{lon:.7f},{lat:.7f},{alt:.2f}" for lon, lat, alt in points)


def build_kml(results: LandingDispersionResults) -> str:
    """Build a KML 2.2 map of the launch site, nominal flight, landing ellipse and points."""
    ET.register_namespace("", KML_NS)
    site, samples, path = results.site, results.samples, results.nominal_path

    kml = ET.Element(f"{{{KML_NS}}}kml")
    document = _add(kml, "Document")
    _add(document, "name", f"Landing dispersion ({results.n_runs} flights)")

    lines = _add(document, "Style")
    lines.set("id", "lines")
    line = _add(lines, "LineStyle")
    _add(line, "color", KML_PATH_COLOR)
    _add(line, "width", "3")
    _add(_add(lines, "PolyStyle"), "fill", "0")
    # Hundreds of name labels would hide the map; the names stay in the sidebar.
    points = _add(document, "Style")
    points.set("id", "points")
    icon_style = _add(points, "IconStyle")
    _add(icon_style, "scale", "0.4")
    _add(_add(icon_style, "Icon"), "href", KML_POINT_ICON)
    _add(_add(points, "LabelStyle"), "scale", "0")

    launch = _add(document, "Placemark")
    _add(launch, "name", "Launch site")
    _add(
        _add(launch, "Point"),
        "coordinates",
        f"{site.longitude_deg:.7f},{site.latitude_deg:.7f},0",
    )

    flight = _add(document, "Placemark")
    _add(flight, "name", "Nominal flight")
    _add(flight, "styleUrl", "#lines")
    line_string = _add(flight, "LineString")
    _add(line_string, "altitudeMode", "absolute")
    _, _, latitude, longitude = landing_position(site, path.x_m, site.azimuth_deg)
    _add(line_string, "coordinates", _coordinates(longitude, latitude, path.h_m))

    ellipse = _add(document, "Placemark")
    _add(ellipse, "name", f"{N_SIGMA:.0f}-sigma landing ellipse")
    _add(ellipse, "styleUrl", "#lines")
    polygon = _add(ellipse, "Polygon")
    _add(polygon, "tessellate", "1")
    _add(polygon, "altitudeMode", "clampToGround")
    ring = _add(_add(polygon, "outerBoundaryIs"), "LinearRing")
    latitude, longitude = _east_north_to_lat_lon(site, *_ellipse_ring(results))
    _add(ring, "coordinates", _coordinates(longitude, latitude, np.zeros_like(latitude)))

    folder = _add(document, "Folder")
    _add(folder, "name", "Landing points")
    for number, (lat, lon, apogee) in enumerate(
        zip(
            samples.latitude_deg.tolist(),
            samples.longitude_deg.tolist(),
            samples.apogee_m.tolist(),
            strict=True,
        ),
        start=1,
    ):
        placemark = _add(folder, "Placemark")
        _add(placemark, "name", f"Flight {number}")
        _add(placemark, "description", f"Apogee {apogee:.0f} m")
        _add(placemark, "styleUrl", "#points")
        _add(_add(placemark, "Point"), "coordinates", f"{lon:.7f},{lat:.7f},0")

    return ET.tostring(kml, encoding="unicode", xml_declaration=True)


def plot_apogee_histogram(results: LandingDispersionResults) -> Figure:
    """Plot the distribution of the apogee with the required one marked."""
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.0, 4.5))
    ax.hist(results.samples.apogee_m, bins="auto", edgecolor="white", linewidth=0.5)
    ax.axvline(
        results.required_apogee,
        color="black",
        linestyle="--",
        label=f"Required: {results.required_apogee:.0f} m, reached by {results.apogee_probability:.1%}",
    )
    ax.set_xlabel("Apogee above sea level [m]")
    ax.set_ylabel("Flights")
    ax.margins(y=0.15)  # room for the legend above the bars
    ax.legend()
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    return fig


def plot_landing_map(results: LandingDispersionResults) -> Figure:
    """Plot the landing points and their ellipse around the launch site."""
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6.5, 6.5))
    ax.scatter(
        results.samples.east_m, results.samples.north_m, s=10, alpha=0.5, label="Landing points"
    )
    ax.plot(*_ellipse_ring(results), color="black", label=f"{N_SIGMA:.0f}-sigma ellipse")
    ax.plot(0.0, 0.0, "k^", markersize=9, label="Launch site")
    ax.set_xlabel("East of the launch site [m]")
    ax.set_ylabel("North of the launch site [m]")
    ax.set_aspect("equal", adjustable="datalim")
    ax.legend()
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    return fig


def format_runs_csv(results: LandingDispersionResults) -> str:
    """Format the landing table: one row per flight that reached the ground."""
    samples = results.samples
    columns = {
        "apogee_m": (samples.apogee_m, ".3f"),
        "downrange_m": (samples.downrange_m, ".3f"),
        "azimuth_deg": (samples.azimuth_deg, ".4f"),
        "east_m": (samples.east_m, ".3f"),
        "north_m": (samples.north_m, ".3f"),
        "latitude_deg": (samples.latitude_deg, ".7f"),
        "longitude_deg": (samples.longitude_deg, ".7f"),
    }
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    formatted = ([format(v, spec) for v in values.tolist()] for values, spec in columns.values())
    writer.writerows(zip(*formatted, strict=True))
    return buffer.getvalue()


class LandingDispersionAnalysis(BaseAnalysis[LandingDispersionResults]):
    """Monte Carlo dispersion of the apogee and the landing point of a 3-DOF flight."""

    fidelity = FidelityLevel.LEVEL_0

    DEFAULT_N_RUNS: int = 500
    DEFAULT_SEED: int = 1
    DEFAULT_LAUNCH_ANGLE_DEG: float = 83.0
    DEFAULT_T_MAX_S: float = 600.0
    DEFAULT_LAUNCH_MASS_SIGMA_PERCENT: float = 1.0
    DEFAULT_PROPELLANT_MASS_SIGMA_PERCENT: float = 1.0
    DEFAULT_ISP_SIGMA_PERCENT: float = 1.0
    DEFAULT_DRAG_SIGMA_PERCENT: float = 10.0
    DEFAULT_LAUNCH_ANGLE_SIGMA_DEG: float = 1.0
    DEFAULT_LAUNCH_AZIMUTH_SIGMA_DEG: float = 2.0
    DEFAULT_WIND_SPEED_SIGMA_MS: float = 0.0
    DEFAULT_REQUIRED_APOGEE_M: float = 3000.0
    # An example in central Poland, not a real launch site.
    DEFAULT_LATITUDE_DEG: float = 52.0
    DEFAULT_LONGITUDE_DEG: float = 19.0
    DEFAULT_LAUNCH_AZIMUTH_DEG: float = 0.0
    DEFAULT_RECOVERY: RecoveryMode = "ballistic"

    def __init__(self, name: str = "landing_dispersion") -> None:
        super().__init__(name)
        self._nominal: BoosterParams | None = None
        self._spread: DispersionSpread | None = None
        self._site: LaunchSite | None = None
        self._parachutes: ParachuteConfig | None = None
        self._n_runs: int = self.DEFAULT_N_RUNS
        self._seed: int = self.DEFAULT_SEED
        self._required_apogee_m: float = self.DEFAULT_REQUIRED_APOGEE_M
        self._recovery: RecoveryMode = self.DEFAULT_RECOVERY

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        n_runs: int = DEFAULT_N_RUNS,
        seed: int = DEFAULT_SEED,
        launch_angle_deg: float = DEFAULT_LAUNCH_ANGLE_DEG,
        altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M,
        t_max_s: float = DEFAULT_T_MAX_S,
        motor_name: str | None = None,
        body_name: str | None = None,
        fins_name: str | None = None,
        wind_speed_ms: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SPEED_MS,
        wind_ref_height_m: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_REF_HEIGHT_M,
        wind_shear_exponent: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SHEAR_EXPONENT,
        rail_length_m: float = PointMass3DOFBoostAnalysis.DEFAULT_RAIL_LENGTH_M,
        thrust_direction: ThrustDirectionMode = PointMass3DOFBoostAnalysis.DEFAULT_THRUST_DIRECTION,
        pitch_over_time_s: float = PointMass3DOFBoostAnalysis.DEFAULT_PITCH_OVER_TIME_S,
        burnout_elevation_deg: float | None = None,
        launch_mass_sigma_percent: float = DEFAULT_LAUNCH_MASS_SIGMA_PERCENT,
        propellant_mass_sigma_percent: float = DEFAULT_PROPELLANT_MASS_SIGMA_PERCENT,
        isp_sigma_percent: float = DEFAULT_ISP_SIGMA_PERCENT,
        drag_sigma_percent: float = DEFAULT_DRAG_SIGMA_PERCENT,
        launch_angle_sigma_deg: float = DEFAULT_LAUNCH_ANGLE_SIGMA_DEG,
        launch_azimuth_sigma_deg: float = DEFAULT_LAUNCH_AZIMUTH_SIGMA_DEG,
        wind_speed_sigma_ms: float = DEFAULT_WIND_SPEED_SIGMA_MS,
        required_apogee_m: float = DEFAULT_REQUIRED_APOGEE_M,
        latitude_deg: float = DEFAULT_LATITUDE_DEG,
        longitude_deg: float = DEFAULT_LONGITUDE_DEG,
        launch_azimuth_deg: float = DEFAULT_LAUNCH_AZIMUTH_DEG,
        recovery: RecoveryMode = DEFAULT_RECOVERY,
        drogue_cd: float = ParachuteDescentAnalysis.DEFAULT_DROGUE_CD,
        drogue_diameter_m: float | None = None,
        drogue_speed_target_ms: float = ParachuteDescentAnalysis.DEFAULT_DROGUE_SPEED_TARGET_MS,
        main_cd: float = ParachuteDescentAnalysis.DEFAULT_MAIN_CD,
        main_diameter_m: float | None = None,
        landing_speed_target_ms: float = ParachuteDescentAnalysis.DEFAULT_LANDING_SPEED_TARGET_MS,
        main_deployment_altitude_m: float = ParachuteDescentAnalysis.DEFAULT_MAIN_DEPLOYMENT_ALTITUDE_M,
        descent_speed_limit_ms: float | None = None,
        motor_file: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Bind the analysis to a vehicle, a launch and the scatter around it.

        The flight and parachute options are those of the 3-DOF and parachute descent analyses.
        Spreads are standard deviations; those in percent refer to the nominal value.

        Args:
            vehicle: Vehicle configuration.
            n_runs: Number of flights.
            seed: Seed of the random numbers; the same seed gives the same flights.
            launch_angle_deg: Launch elevation [deg].
            altitude_m: Altitude of the launch site and the ground above sea level [m].
            t_max_s: Longest flight time [s].
            launch_azimuth_deg: Launch direction, clockwise from north [deg].
            required_apogee_m: Altitude above sea level that the flight must reach [m].
            latitude_deg: Latitude of the launch site [deg].
            longitude_deg: Longitude of the launch site [deg].
            recovery: ``"ballistic"``, or ``"parachute"`` for a drogue and a main parachute.
            motor_file: RASP ``.eng`` file with the motor of the flights, instead of the vehicle's.

        Raises:
            FileNotFoundError: If there is no ``motor_file``.
            ValueError: If an option is out of its range.
        """
        if not N_RUNS_MIN <= n_runs <= N_RUNS_MAX:
            raise ValueError(f"n_runs must be between {N_RUNS_MIN} and {N_RUNS_MAX}, got {n_runs}.")
        if recovery not in RECOVERY_MODES:
            raise ValueError(f"recovery must be one of {', '.join(RECOVERY_MODES)}, got {recovery!r}.")

        nominal = resolve_booster_params_from_vehicle(
            vehicle,
            launch_angle_deg=launch_angle_deg,
            altitude_m=altitude_m,
            ground_altitude_m=altitude_m,
            motor_name=motor_name,
            body_name=body_name,
            fins_name=fins_name,
            stop_at_burnout=False,
            t_max_s=t_max_s,
            wind_speed_ms=wind_speed_ms,
            wind_ref_height_m=wind_ref_height_m,
            wind_shear_exponent=wind_shear_exponent,
            rail_length_m=rail_length_m,
            thrust_direction=thrust_direction,
            pitch_over_time_s=pitch_over_time_s,
            burnout_elevation_deg=burnout_elevation_deg,
            motor_file=motor_file,
        )

        spread = DispersionSpread(
            launch_mass_kg=nominal.launch_mass_kg * launch_mass_sigma_percent / 100.0,
            propellant_mass_kg=nominal.propellant_mass_kg * propellant_mass_sigma_percent / 100.0,
            isp_s=nominal.isp_sl_s * isp_sigma_percent / 100.0,
            drag_multiplier=drag_sigma_percent / 100.0,
            launch_angle_deg=launch_angle_sigma_deg,
            launch_azimuth_deg=launch_azimuth_sigma_deg,
            wind_speed_ms=wind_speed_sigma_ms,
        )
        self._site = LaunchSite(
            latitude_deg=latitude_deg,
            longitude_deg=longitude_deg,
            altitude_m=altitude_m,
            azimuth_deg=launch_azimuth_deg,
        )
        self._parachutes = (
            resolve_parachutes(
                nominal.burnout_mass_kg,
                altitude_m,
                drogue_cd=drogue_cd,
                drogue_diameter_m=drogue_diameter_m,
                drogue_speed_target_ms=drogue_speed_target_ms,
                main_cd=main_cd,
                main_diameter_m=main_diameter_m,
                landing_speed_target_ms=landing_speed_target_ms,
                main_deployment_altitude_m=main_deployment_altitude_m,
                descent_speed_limit_ms=descent_speed_limit_ms,
            )
            if recovery == "parachute"
            else None
        )

        self._nominal = nominal
        self._spread = spread
        self._n_runs = n_runs
        self._seed = seed
        self._required_apogee_m = required_apogee_m
        self._recovery = recovery
        self.logger.info(
            "Configured landing dispersion for '%s': n_runs=%d, seed=%d, recovery=%s",
            vehicle.name,
            self._n_runs,
            self._seed,
            self._recovery,
        )

    def _compute(self, **kwargs: Any) -> LandingDispersionResults:
        """Fly the nominal flight and all scattered ones, and reduce them to statistics."""
        if self._nominal is None or self._spread is None or self._site is None:
            raise RuntimeError(f"Analysis '{self.name}' must be setup before computation.")
        site = self._site
        nominal = fly_to_ground(self._nominal, self._parachutes)

        rng = np.random.default_rng(self._seed)
        params, azimuth_deltas = sample_params(self._nominal, self._spread, self._n_runs, rng)
        flown: list[tuple[float, float, float]] = []
        for run_params, azimuth_delta in zip(params, azimuth_deltas.tolist(), strict=True):
            self.cancel_token.raise_if_cancelled()
            try:
                flight = fly_to_ground(run_params, self._parachutes)
            except (RuntimeError, ValueError) as error:
                self.logger.warning("Left out a flight: %s", error)
                continue
            flown.append((flight.apogee_m, flight.downrange_m, site.azimuth_deg + azimuth_delta))
        if not flown:
            raise RuntimeError("None of the flights reached the ground.")

        apogee, downrange, azimuth = np.array(flown).T
        samples = DispersionSamples(
            apogee, downrange, azimuth, *landing_position(site, downrange, azimuth)
        )
        ellipse = landing_ellipse(samples.east_m, samples.north_m, n_sigma=N_SIGMA)
        n_failed = self._n_runs - len(flown)
        return LandingDispersionResults(
            name=self.name,
            fidelity=self.fidelity,
            n_runs=self._n_runs,
            seed=self._seed,
            apogee_mean=float(np.mean(apogee)),
            apogee_std=float(np.std(apogee, ddof=1)) if len(apogee) > 1 else 0.0,
            apogee_p05=float(np.percentile(apogee, 5.0)),
            apogee_p50=float(np.percentile(apogee, 50.0)),
            apogee_p95=float(np.percentile(apogee, 95.0)),
            required_apogee=self._required_apogee_m,
            apogee_probability=float(np.mean(apogee >= self._required_apogee_m)),
            nominal_apogee=nominal.apogee_m,
            nominal_downrange=nominal.downrange_m,
            landing_mean_east=ellipse.center_east_m,
            landing_mean_north=ellipse.center_north_m,
            landing_semi_major=ellipse.semi_major_m,
            landing_semi_minor=ellipse.semi_minor_m,
            landing_orientation=ellipse.orientation_deg,
            n_failed=n_failed,
            recovery=self._recovery,
            site=site,
            samples=samples,
            apogee_curve=ApogeeCurve(
                apogee_m=np.sort(apogee), share_reaching=np.arange(len(apogee), 0, -1) / len(apogee)
            ),
            nominal_path=_thinned(nominal.path),
            assumptions=self._assumptions(n_failed),
        )

    def _assumptions(self, n_failed: int) -> tuple[str, ...]:
        """What the user must know to read the results."""
        notes = [
            (
                "Every flight stays in one vertical plane: there is no crosswind, and the vehicle "
                "does not turn into the wind."
            )
        ]
        if self._parachutes is not None:
            notes.append("The wind does not carry the vehicle under its parachutes.")
        if self._spread is not None and self._spread.launch_azimuth_deg == 0.0:
            notes.append("Without azimuth spread all landing points lie on one line.")
        if n_failed:
            notes.append(f"{n_failed} of {self._n_runs} flights did not land and are left out.")
        if self._nominal is not None:
            notes.extend(self._nominal.assumptions)
        return tuple(notes)

    def validate_results(self, results: LandingDispersionResults) -> bool:
        """Verify that every flight has a finite apogee and landing point."""
        samples = results.samples
        return bool(
            np.isfinite(samples.apogee_m).all()
            and np.isfinite(samples.latitude_deg).all()
            and np.isfinite(samples.longitude_deg).all()
        )


__all__ = [
    "LandingDispersionAnalysis",
    "build_kml",
    "fly_to_ground",
    "format_runs_csv",
    "landing_ellipse",
    "landing_position",
    "plot_apogee_histogram",
    "plot_landing_map",
    "sample_params",
]
