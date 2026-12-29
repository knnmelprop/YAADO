"""Thrust curves of solid motors: RASP ``.eng`` files, and the ``SolidMotor`` schema.

An ``.eng`` file holds comment lines that start with ``;``, one header line

    name  diameter[mm]  length[mm]  delays  propellant mass[kg]  total mass[kg]  manufacturer

and lines with time [s] and thrust [N], the last one with zero thrust. thrustcurve.org
publishes the measured curves of commercial motors in this format.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import toml

from YAADO_Core.ComponentStore import AnyBoosterComponent, SolidMotor
from YAADO_Core.Foundation.constants import G0
from YAADO_Core.modules.powerplant.containers import ThrustCurve

#: Propellant density of a motor whose file does not give it: the example of the schema.
ASSUMED_PROPELLANT_DENSITY: float = 1750.0
DENSITY_NOTE = (
    f"The propellant density in motor.toml is assumed: {ASSUMED_PROPELLANT_DENSITY:g} kg/m^3. "
    "No flight analysis uses it."
)

_HEADER_FIELDS = 7
#: Length of the drop to zero thrust that the format needs, as a fraction of the burn time.
_CUTOFF_FRACTION = 1e-3


def read_eng(path: str | Path) -> ThrustCurve:
    """Read the motor of a RASP ``.eng`` file.

    Args:
        path: The file.

    Returns:
        The thrust curve and motor data in SI units.

    Raises:
        FileNotFoundError: If there is no such file.
        ValueError: If the file does not follow the format or holds several motors.
    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Motor file not found: {path}")
    try:
        return parse_eng(path.read_text(encoding="utf-8", errors="replace"))
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


def parse_eng(text: str) -> ThrustCurve:
    """Parse the text of a RASP ``.eng`` file. See :func:`read_eng`."""
    lines = [line.split() for line in text.splitlines()]
    lines = [words for words in lines if words and not words[0].startswith(";")]
    if not lines or len(lines[0]) < _HEADER_FIELDS:
        raise ValueError(
            "the first line must be 'name diameter length delays propellant_mass total_mass "
            "manufacturer'"
        )
    header, *points = lines
    if any(len(words) >= _HEADER_FIELDS for words in points):
        raise ValueError("the file holds several motors; keep one")
    try:
        diameter, length = float(header[1]) / 1e3, float(header[2]) / 1e3
        propellant_mass, total_mass = float(header[4]), float(header[5])
        time, thrust = np.array([(float(t), float(f)) for t, f in points]).reshape(-1, 2).T
    except ValueError as exc:
        raise ValueError(f"cannot read a number or a pair of time and thrust ({exc})") from exc
    if len(time) and time[0] > 0.0:
        # The format leaves out the start from rest.
        time, thrust = np.insert(time, 0, 0.0), np.insert(thrust, 0, 0.0)
    return ThrustCurve(
        time=time,
        thrust=thrust,
        propellant_mass=propellant_mass,
        designation=header[0],
        manufacturer=" ".join(header[6:]),
        diameter=diameter or None,
        length=length or None,
        total_mass=total_mass,
    )


def format_eng(curve: ThrustCurve, comment: str = "") -> str:
    """Write a thrust curve as a RASP ``.eng`` file.

    Args:
        curve: The curve. Unknown sizes become 0, and an unknown total mass becomes the
            propellant mass, which the file then says.
        comment: Text of the comment lines at the top.

    Returns:
        The file's text.
    """
    notes = comment.splitlines()
    if curve.total_mass is None:
        notes.append("The total mass is that of the propellant: the casing is not known.")
    total_mass = curve.propellant_mass if curve.total_mass is None else curve.total_mass
    header = (
        "-".join(curve.designation.split()),
        f"{(curve.diameter or 0.0) * 1e3:g}",
        f"{(curve.length or 0.0) * 1e3:g}",
        "P",
        f"{curve.propellant_mass:.6g}",
        f"{total_mass:.6g}",
        curve.manufacturer or "unknown",
    )
    points = list(zip(curve.time, curve.thrust, strict=True))
    if curve.thrust[0] == 0.0:
        points = points[1:]
    if curve.thrust[-1] > 0.0:
        points.append((curve.burn_time * (1.0 + _CUTOFF_FRACTION), 0.0))
    return "\n".join(
        [
            *(f"; {note}" for note in notes),
            " ".join(header),
            *(f"   {t:.6g} {thrust:.6g}" for t, thrust in points),
            "",
        ]
    )


def curve_from_motor(motor: AnyBoosterComponent, name: str) -> ThrustCurve:
    """Constant sea-level thrust ``Isp mdot g0`` of a vehicle's motor over its burn time.

    This is the thrust that the 3-DOF analysis uses at sea level.

    Args:
        motor: The booster of the vehicle.
        name: Name of the booster.
    """
    thrust = motor.isp_sl * motor.mdot * G0
    return ThrustCurve(
        time=np.array([0.0, motor.burn_time]),
        thrust=np.array([thrust, thrust]),
        propellant_mass=motor.propellant_mass,
        designation=name,
        diameter=motor.casing_diameter,
        length=motor.casing_length,
        total_mass=motor.mass.total_mass if motor.mass is not None else None,
    )


def motor_from_curve(curve: ThrustCurve) -> SolidMotor:
    """Build the ``SolidMotor`` of a vehicle file from a thrust curve.

    A curve lacks the vacuum Isp and the propellant density: see :func:`curve_assumptions` and
    ``DENSITY_NOTE``.

    Raises:
        pydantic.ValidationError: If the motor is outside the limits of the schema.
    """
    return SolidMotor(
        isp_vacuum=curve.specific_impulse,
        isp_sl=curve.specific_impulse,
        propellant_mass=curve.propellant_mass,
        burn_time=curve.burn_time,
        thrust_mean=curve.average_thrust,
        thrust_peak=curve.peak_thrust,
        propellant_density=ASSUMED_PROPELLANT_DENSITY,
        casing_length=curve.length,
        casing_diameter=curve.diameter,
    )


def format_toml(curve: ThrustCurve) -> str:
    """Write the ``SolidMotor`` of a thrust curve as a block to paste into a vehicle file.

    Raises:
        pydantic.ValidationError: If the motor is outside the limits of the schema.
    """
    values = motor_from_curve(curve).model_dump(mode="json", exclude_none=True)
    rounded = {k: float(f"{v:.6g}") if isinstance(v, float) else v for k, v in values.items()}
    name = re.sub(r"\W+", "_", curve.designation).strip("_").lower() or "motor"
    notes = (
        f"{curve.designation}: mean thrust and measured Isp of its thrust curve.",
        "The curve has no vacuum Isp, so it equals the measured one.",
        DENSITY_NOTE,
        "Add this motor's mass to total_mass of the vehicle.",
    )
    comment = "".join(f"# {note}\n" for note in notes)
    return comment + toml.dumps({"propulsion": {name: rounded}})


def curve_assumptions(curve: ThrustCurve, launch_mass: float) -> tuple[str, ...]:
    """What a run assumes when it takes the motor from a file.

    Args:
        curve: The motor of the file.
        launch_mass: Launch mass in the vehicle file [kg].
    """
    motor = "" if curve.total_mass is None else f" ({curve.total_mass:g} kg)"
    mass = (
        f"The launch mass stays {launch_mass:g} kg, as in the vehicle file. It must already "
        f"include the motor {curve.designation}{motor}."
    )
    isp = (
        f"The vacuum Isp of {curve.designation} equals the measured one "
        f"({curve.specific_impulse:.0f} s), so its thrust does not grow with altitude."
    )
    return mass, isp
