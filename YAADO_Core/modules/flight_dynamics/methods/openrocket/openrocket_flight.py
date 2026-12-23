"""OpenRocket ascent simulation of a finned solid-motor rocket.

YAADO builds the OpenRocket model from the vehicle TOML, and OpenRocket (an
installed program, GPL-3.0) runs its own 6-DOF simulation and Barrowman CP in a
separate Java process. See the README for the mapping and the limits.
"""

from __future__ import annotations

import csv
import io
import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from matplotlib.figure import Figure

from YAADO_Core.ComponentStore import (
    BODY_COMPONENTS,
    BOOSTER_COMPONENTS,
    FIN_COMPONENTS,
)
from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.processes import run_process
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.containers import (
    FlightSample,
    OpenRocketResults,
)
from YAADO_Core.modules.stability_control.methods.barrowman.barrowman_stability import (
    geometry_assumptions,
    geometry_from_vehicle,
)

JAR_VARIABLE = "OPENROCKET_JAR"
RUNNER = Path(__file__).with_name("OpenRocketRunner.java")
ORK_FILE = "openrocket_model.ork"
NOSE_SHAPES = {"ogive": "OGIVE", "conical": "CONICAL", "hemispherical": "ELLIPSOID"}


class OpenRocketError(RuntimeError):
    """OpenRocket is missing or its simulation failed."""


def openrocket_problem() -> str | None:
    """Why OpenRocket cannot run here, or None if it can."""
    jar = os.environ.get(JAR_VARIABLE)
    if not jar:
        return f"Set {JAR_VARIABLE} to the OpenRocket 24.12 .jar file (see the module README)"
    if not Path(jar).is_file():
        return f"{JAR_VARIABLE} points to a missing file: {jar}"
    if shutil.which("java") is None:
        return "Java 17 or newer (java) is not on PATH"
    return None


@dataclass(frozen=True)
class FlightSettings:
    """Launch and evaluation settings in SI units (angles in degrees)."""

    rail_length: float = 5.0
    rail_elevation_deg: float = 85.0
    launch_altitude: float = 0.0
    wind_speed: float = 0.0
    mach: float = 0.3
    fin_thickness: float = 0.003


def model_input(
    vehicle: BaseVehicleConfig, settings: FlightSettings, body_name: str | None = None
) -> tuple[str, tuple[str, ...]]:
    """Runner input text for a vehicle, and the assumptions it needed.

    The vehicle's ``total_mass`` and ``cg_from_nose`` are taken as the lift-off
    values, propellant included. The motor sits flush with the aft end of the
    body and burns its propellant in proportion to the delivered impulse.

    Raises:
        ValueError: If a component or field the model needs is missing.
    """
    geometry = geometry_from_vehicle(vehicle, body_name=body_name)
    body = vehicle.find_single_component(BODY_COMPONENTS, body_name)
    motor = vehicle.find_single_component(BOOSTER_COMPONENTS, None)
    mass = vehicle.mass_properties
    if mass is None or mass.total_mass is None:
        raise ValueError(f"Vehicle '{vehicle.name}': set total_mass in [mass_properties].")
    if motor.casing_length is None or motor.casing_diameter is None:
        raise ValueError(f"Vehicle '{vehicle.name}': set casing_length and casing_diameter.")
    if motor.casing_diameter > body.diameter or motor.casing_length > body.length:
        raise ValueError(f"Vehicle '{vehicle.name}': the motor casing does not fit in the body.")

    structure_mass = mass.total_mass - motor.propellant_mass
    motor_cg = body.length - motor.casing_length / 2.0
    if structure_mass <= 0.0:
        raise ValueError(f"Vehicle '{vehicle.name}': total_mass is below the propellant mass.")
    structure_cg = (
        mass.total_mass * geometry.cg_from_nose - motor.propellant_mass * motor_cg
    ) / structure_mass
    if not 0.0 < structure_cg < body.length:
        raise ValueError(
            f"Vehicle '{vehicle.name}': the dry CG falls outside the body ({structure_cg:.3f} m); "
            "check total_mass, cg_from_nose and the motor."
        )

    assumptions = list(geometry_assumptions(vehicle, geometry))
    assumptions.append(
        "total_mass and cg_from_nose are lift-off values; the motor is flush with the aft end."
    )
    assumptions.append(
        "Thrust is constant at thrust_mean (thrust_peak unused); no recovery, ascent only."
    )

    # Constant thrust with short ramps, keeping the total impulse.
    ramp = min(0.01, motor.burn_time / 100.0)
    plateau = motor.total_impulse / (motor.burn_time - ramp)
    times = (0.0, ramp, motor.burn_time - ramp, motor.burn_time)
    thrusts = (0.0, plateau, plateau, 0.0)
    delivered = (0.0, ramp / 2.0, motor.burn_time - 1.5 * ramp, motor.burn_time - ramp)
    motor_masses = tuple(
        max(motor.propellant_mass * (1.0 - d / (motor.burn_time - ramp)), 1e-6) for d in delivered
    )

    lines = [
        f"length={body.length}",
        f"diameter={body.diameter}",
        f"nose_shape={NOSE_SHAPES[geometry.nose_type]}",
        f"nose_length={geometry.nose_length}",
        f"nose_diameter={geometry.nose_base_diameter}",
        f"structure_mass={structure_mass}",
        f"structure_cg={structure_cg}",
        f"motor_length={motor.casing_length}",
        f"motor_diameter={motor.casing_diameter}",
        "time=" + ",".join(map(str, times)),
        "thrust=" + ",".join(map(str, thrusts)),
        "motor_mass=" + ",".join(map(str, motor_masses)),
        f"rail_length={settings.rail_length}",
        f"rail_angle_from_vertical_deg={90.0 - settings.rail_elevation_deg}",
        f"launch_altitude={settings.launch_altitude}",
        f"wind_speed={settings.wind_speed}",
        f"mach={settings.mach}",
    ]
    fin_components = vehicle.get_components_by_type(FIN_COMPONENTS)
    defaulted: list[str] = []
    for index, fins in enumerate(geometry.fin_sets):
        ratio = fin_components[fins.name].thickness_ratio
        if ratio is None:
            defaulted.append(fins.name)
        thickness = settings.fin_thickness if ratio is None else ratio * fins.mean_chord
        values = (
            f"fins{index}",
            fins.count,
            fins.root_chord,
            fins.tip_chord,
            fins.sweep_length,
            fins.span,
            thickness,
            fins.root_le_x,
        )
        lines.append("fin=" + ",".join(map(str, values)))
    if defaulted:
        assumptions.append(
            f"No thickness_ratio on {', '.join(defaulted)}: "
            f"{settings.fin_thickness * 1000:g} mm thick fins."
        )
    return "\n".join(lines) + "\n", tuple(assumptions)


def parse_output(text: str) -> tuple[dict[str, float], list[FlightSample], list[str]]:
    """Values, flight samples and warnings from the runner's ``@@key=value`` lines."""
    values: dict[str, float] = {}
    samples: list[FlightSample] = []
    warnings: list[str] = []
    for line in text.splitlines():
        if not line.startswith("@@"):
            continue
        key, _, value = line[2:].partition("=")
        if key == "sample":
            samples.append(FlightSample(*(float(v) for v in value.split(","))))
        elif key == "warning":
            warnings.append(value)
        else:
            values[key] = float(value)
    return values, samples, warnings


def format_samples_csv(results: OpenRocketResults) -> str:
    """CSV text of the ascent."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["time_s", "altitude_m", "velocity_ms", "mach"])
    writer.writerows((s.time, s.altitude, s.velocity, s.mach) for s in results.samples)
    return buffer.getvalue()


def plot_ascent(results: OpenRocketResults) -> Figure:
    """Altitude and Mach number against time."""
    import matplotlib.pyplot as plt

    time = [s.time for s in results.samples]
    fig, (ax_h, ax_m) = plt.subplots(2, 1, figsize=(8.0, 6.0), sharex=True)
    ax_h.plot(time, [s.altitude for s in results.samples], color="tab:blue", lw=2.0)
    ax_h.set_ylabel("Altitude above launch site [m]")
    ax_h.set_title("OpenRocket ascent")
    ax_m.plot(time, [s.mach for s in results.samples], color="tab:green", lw=2.0)
    ax_m.set_xlabel("Time [s]")
    ax_m.set_ylabel("Mach number [-]")
    for ax in (ax_h, ax_m):
        ax.grid(True, alpha=0.3)
    fig.tight_layout()
    return fig


class OpenRocketAnalysis(BaseAnalysis[OpenRocketResults]):
    """Ascent, CP and static margin of a rocket, computed by OpenRocket.

    Example:
        analysis = OpenRocketAnalysis()
        analysis.setup(vehicle, rail_length=5.0)
        apogee = analysis.execute().apogee_altitude
    """

    fidelity = FidelityLevel.LEVEL_1

    #: Above this Mach number the CP is flagged as an estimate [-].
    CP_TRUSTED_MACH: ClassVar[float] = 0.8

    TIMEOUT_S: ClassVar[float] = 180.0

    def __init__(self, name: str = "openrocket_flight") -> None:
        super().__init__(name)
        self._input = ""
        self._settings = FlightSettings()
        self._cg = 0.0
        self._diameter = 0.0
        self._assumptions: tuple[str, ...] = ()

    def _setup(
        self, vehicle: BaseVehicleConfig, *, body_name: str | None = None, **kwargs: Any
    ) -> None:
        """Build the OpenRocket input. ``kwargs`` are the fields of :class:`FlightSettings`."""
        settings = FlightSettings(**kwargs)
        if settings.rail_length <= 0.0 or settings.fin_thickness <= 0.0:
            raise ValueError("rail_length and fin_thickness must be positive")
        if not 0.0 < settings.rail_elevation_deg <= 90.0:
            raise ValueError("rail_elevation_deg must be in (0, 90]")
        if settings.wind_speed < 0.0 or settings.mach < 0.0:
            raise ValueError("wind_speed and mach must be >= 0")
        self._input, self._assumptions = model_input(vehicle, settings, body_name)
        geometry = geometry_from_vehicle(vehicle, body_name=body_name)
        self._settings, self._cg, self._diameter = settings, geometry.cg_from_nose, geometry.d_ref

    def _compute(self, **kwargs: Any) -> OpenRocketResults:
        """Run OpenRocket and collect the ascent."""
        problem = openrocket_problem()
        if problem is not None:
            raise OpenRocketError(problem)
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            out = self.logger.artifacts_dir if self.logger.enabled else work
            (work / "input.txt").write_text(self._input, encoding="utf-8")
            args = [
                "java",
                "-Djava.awt.headless=true",
                "-cp",
                str(Path(os.environ[JAR_VARIABLE]).resolve()),
                str(RUNNER),
                "input.txt",
                str((out / ORK_FILE).resolve()),
            ]
            try:
                done = run_process(
                    args, cwd=work, timeout=self.TIMEOUT_S, cancel_token=self.cancel_token
                )
            except subprocess.TimeoutExpired as exc:
                raise OpenRocketError(f"OpenRocket ran over {self.TIMEOUT_S:g} s") from exc
        if done.returncode != 0:
            tail = "\n".join((done.stderr or done.stdout).splitlines()[-15:])
            raise OpenRocketError(f"OpenRocket failed:\n{tail}")

        values, samples, warnings = parse_output(done.stdout)
        assumptions = list(self._assumptions)
        fastest = max(values["max_mach"], self._settings.mach)
        if fastest > self.CP_TRUSTED_MACH:
            assumptions.append(
                f"Mach {fastest:.2f} is above {self.CP_TRUSTED_MACH:g}: OpenRocket's transonic and "
                "supersonic CP and drag are estimates."
            )
        for note in (*assumptions, *warnings):
            self.logger.warning(note)
        return OpenRocketResults(
            name=self.name,
            fidelity=self.fidelity,
            apogee_altitude=values["apogee_altitude"],
            max_velocity=values["max_velocity"],
            max_mach=values["max_mach"],
            time_to_apogee=values["time_to_apogee"],
            rail_exit_velocity=values["rail_exit_velocity"],
            liftoff_mass=values["liftoff_mass"],
            mach=self._settings.mach,
            cn_alpha=values["cn_alpha"],
            cp=values["cp"],
            cg=self._cg,
            static_margin=(values["cp"] - self._cg) / self._diameter,
            samples=tuple(samples),
            assumptions=tuple(assumptions),
            openrocket_warnings=tuple(warnings),
            ork_file=ORK_FILE if self.logger.enabled else None,
        )

    def validate_results(self, results: OpenRocketResults) -> bool:
        """Check that OpenRocket produced a finite flight that left the ground."""
        finite = all(math.isfinite(v) for v in results.scalars().values())
        return finite and results.apogee_altitude > 0.0 and bool(results.samples)
