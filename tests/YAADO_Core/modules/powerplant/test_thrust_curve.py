"""Tests of the thrust curve, the RASP .eng reader and writer, and the motor analysis."""

import tomllib
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from YAADO_Core.ComponentStore import SolidMotor
from YAADO_Core.Foundation.constants import G0
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.powerplant.containers import SolidMotorResults, ThrustCurve
from YAADO_Core.modules.powerplant.motor_methods.solid_motor import (
    SolidMotorPerformanceAnalysis,
    impulse_class,
    plot_thrust_curve,
)
from YAADO_Core.modules.powerplant.motor_methods.thrust_curve import (
    ASSUMED_PROPELLANT_DENSITY,
    format_eng,
    format_toml,
    motor_from_curve,
    parse_eng,
    read_eng,
)

MOTORS = Path("Hangar/examples/motors").resolve()
HARPOON_PATH = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml").resolve()
#: Motor file, and the total impulse [N*s] that thrustcurve.org lists for the motor.
REAL_MOTORS = [("Estes_C6.eng", 8.82), ("Cesaroni_O25000.eng", 30794.0)]
TRIANGLE = "; a comment\nT1 20 100 0-5 0.010 0.030 Some Maker\n1.0 10.0\n; between\n2.0 0.0\n"


def make_curve(**changes: object) -> ThrustCurve:
    """Triangle of 10 N at 1 s, over 2 s."""
    curve = ThrustCurve(np.array([0.0, 1.0, 2.0]), np.array([0.0, 10.0, 0.0]), 0.01)
    return replace(curve, **changes)  # type: ignore[arg-type]


def test_scaled_curve_keeps_the_shape() -> None:
    """Another propellant mass and Isp change the thrust level, not the burn time."""
    curve = make_curve(total_mass=0.011)
    scaled = curve.scaled(0.012, 1.1 * curve.specific_impulse)
    assert scaled.propellant_mass == 0.012 and scaled.burn_time == curve.burn_time
    assert scaled.specific_impulse == pytest.approx(1.1 * curve.specific_impulse)
    np.testing.assert_allclose(scaled.thrust, 1.32 * curve.thrust)


@pytest.mark.parametrize(("name", "listed_impulse"), REAL_MOTORS)
def test_real_motors_match_the_listed_impulse(name: str, listed_impulse: float) -> None:
    """The impulse of a real file is within 2 % of the value on thrustcurve.org."""
    curve = read_eng(MOTORS / name)
    assert curve.total_impulse == pytest.approx(listed_impulse, rel=0.02)
    assert curve.average_thrust == pytest.approx(curve.total_impulse / curve.burn_time)
    assert "thrustcurve.org" in (MOTORS / name).read_text(encoding="utf-8").splitlines()[0]


def test_header_is_read_in_si_units() -> None:
    """Millimeters become meters, and the maker may have several words."""
    curve = parse_eng(TRIANGLE)
    assert (curve.designation, curve.manufacturer) == ("T1", "Some Maker")
    assert (curve.diameter, curve.length) == (pytest.approx(0.020), pytest.approx(0.100))
    assert (curve.propellant_mass, curve.total_mass) == (0.010, 0.030)


def test_curve_starts_from_rest() -> None:
    """The format leaves out the point at ignition; a file that has it gets no second one."""
    np.testing.assert_allclose(parse_eng(TRIANGLE).time, [0.0, 1.0, 2.0])
    with_start = parse_eng(TRIANGLE.replace("1.0 10.0", "0.0 4.0\n1.0 10.0"))
    np.testing.assert_allclose(with_start.thrust, [4.0, 10.0, 0.0])


def test_triangle_has_exact_values() -> None:
    """Impulse, Isp and burned propellant of a triangle follow by hand."""
    curve = make_curve()
    assert curve.total_impulse == pytest.approx(10.0)
    assert curve.average_thrust == pytest.approx(5.0)
    assert curve.peak_thrust == 10.0
    assert curve.specific_impulse == pytest.approx(10.0 / (0.01 * G0))
    assert curve.thrust_at(0.5) == pytest.approx(5.0)
    assert curve.thrust_at(2.1) == 0.0
    # Impulse up to 0.5 s is 1.25 N*s of 10, and half of it at the peak.
    np.testing.assert_allclose(
        curve.propellant_left(np.array([0.0, 0.5, 1.0, 2.0, 9.0])),
        [0.01, 0.00875, 0.005, 0.0, 0.0],
        atol=1e-15,
    )
    assert curve.propellant_left_at(0.5) == pytest.approx(0.00875)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"time": np.array([0.0])}, "two or more points"),
        ({"time": np.array([0.1, 1.0, 2.0])}, "start at 0"),
        ({"time": np.array([0.0, 1.0, 1.0])}, "increase"),
        ({"thrust": np.array([0.0, -1.0, 0.0])}, "negative"),
        ({"thrust": np.zeros(3)}, "zero everywhere"),
        ({"thrust": np.array([0.0, np.nan, 0.0])}, "finite"),
        ({"propellant_mass": 0.0}, "propellant mass must be positive"),
        ({"total_mass": 0.005}, "weighs less than its propellant"),
    ],
)
def test_unphysical_curves_are_refused(changes: dict[str, object], message: str) -> None:
    """Each broken curve names what is wrong."""
    with pytest.raises(ValueError, match=message):
        make_curve(**changes)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("; only a comment\n", "first line must be"),
        ("T1 20 100 0-5 0.010 0.030\n1 10\n2 0\n", "first line must be"),
        (TRIANGLE + TRIANGLE, "several motors"),
        (TRIANGLE.replace("0.010", "ten"), "cannot read"),
        (TRIANGLE.replace("1.0 10.0", "1.0 10.0 3.0"), "cannot read"),
        ("T1 20 100 0-5 0.010 0.030 Maker\n", "two or more points"),
    ],
)
def test_broken_files_name_the_file_and_the_fault(tmp_path: Path, text: str, message: str) -> None:
    """A file that is not a RASP file gives a readable error."""
    path = tmp_path / "broken.eng"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=message) as error:
        read_eng(path)
    assert str(error.value).startswith("broken.eng: ")


def test_missing_file_is_named(tmp_path: Path) -> None:
    """A wrong path is not a format error."""
    with pytest.raises(FileNotFoundError, match="nothing.eng"):
        read_eng(tmp_path / "nothing.eng")


@pytest.mark.parametrize("name", [name for name, _ in REAL_MOTORS])
def test_written_files_read_back(name: str) -> None:
    """Writing and reading keeps the curve to the six digits of the file."""
    curve = read_eng(MOTORS / name)
    again = parse_eng(format_eng(curve, "first line\nsecond line"))
    np.testing.assert_allclose(again.time, curve.time, rtol=1e-5)
    np.testing.assert_allclose(again.thrust, curve.thrust, rtol=1e-5)
    assert (again.designation, again.manufacturer) == (curve.designation, curve.manufacturer)
    assert again.total_mass == pytest.approx(curve.total_mass)


def test_curve_that_ends_with_thrust_is_closed() -> None:
    """The format ends at zero thrust, so a computed cutoff gets a short drop."""
    curve = make_curve(thrust=np.array([10.0, 10.0, 10.0]))
    text = format_eng(curve)
    assert "casing is not known" in text
    again = parse_eng(text)
    assert again.thrust[-1] == 0.0
    assert again.total_impulse == pytest.approx(curve.total_impulse, rel=1e-3)


def test_motor_from_curve_keeps_the_impulse() -> None:
    """The schema's motor has the Isp, the impulse and the size of the real one."""
    curve = read_eng(MOTORS / "Estes_C6.eng")
    motor = motor_from_curve(curve)
    assert motor.isp_sl == motor.isp_vacuum == pytest.approx(curve.specific_impulse)
    assert motor.isp_sl * motor.mdot * G0 == pytest.approx(motor.thrust_mean)
    assert motor.propellant_density == ASSUMED_PROPELLANT_DENSITY
    assert (motor.casing_diameter, motor.casing_length) == (curve.diameter, curve.length)


def test_toml_block_fits_the_schema() -> None:
    """The saved block has a plain name and loads as a SolidMotor."""
    block = tomllib.loads(format_toml(read_eng(MOTORS / "Cesaroni_O25000.eng")))
    motor = SolidMotor.model_validate(block["propulsion"]["o25_000_vm_p"])
    assert motor.propellant_mass == pytest.approx(14.705)


@pytest.mark.parametrize(
    ("total_impulse", "letter"),
    [(1.0, "A"), (2.5, "A"), (2.6, "B"), (5.0, "B"), (8.82, "C"), (10.0, "C"), (30794.0, "O"),
     (2.5 * 2**25, "Z"), (2.6 * 2**25, "AA")],
)
def test_impulse_class(total_impulse: float, letter: str) -> None:
    """Each letter doubles the largest impulse, and AA follows Z."""
    assert impulse_class(total_impulse) == letter


def run_motor(vehicle: BaseVehicleConfig, motor_file: Path | None) -> SolidMotorResults:
    """Run the motor analysis without writing files."""
    analysis = SolidMotorPerformanceAnalysis()
    analysis.setup(
        vehicle, motor_file=str(motor_file) if motor_file else None, enable_logging=False
    )
    return analysis.execute()


def test_vehicle_motor_performance() -> None:
    """The motor of a real vehicle file: impulse Isp m g0, and the rocket equation."""
    results = run_motor(BaseVehicleConfig.from_toml(HARPOON_PATH), None)
    assert results.motor == "launch_booster"
    assert results.total_impulse == pytest.approx(230.0 * 70.0 * G0)
    assert results.specific_impulse == pytest.approx(230.0)
    assert results.average_mass_flow == pytest.approx(70.0 / 2.9)
    assert results.thrust_to_weight == pytest.approx(230.0 * 70.0 / 2.9 / 520.0)
    assert results.burnout_mass == pytest.approx(450.0)
    assert results.ideal_velocity == pytest.approx(230.0 * G0 * np.log(520.0 / 450.0))


def test_motor_file_replaces_the_vehicle_motor() -> None:
    """A file needs no motor on the vehicle, and says what it assumes."""
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    vehicle.propulsion.clear()
    results = run_motor(vehicle, MOTORS / "Cesaroni_O25000.eng")
    assert (results.motor, results.impulse_class) == ("O25,000-VM-P", "O")
    assert results.peak_thrust == pytest.approx(26281.513)
    text = " ".join(results.assumptions)
    for part in ("launch mass stays 520 kg", "23.558 kg", "vacuum Isp", "propellant density"):
        assert part in text
    with pytest.raises(ValueError, match="no component matching"):
        run_motor(vehicle, None)


def test_thrust_curve_plot() -> None:
    """The figure shows thrust and propellant over the burn."""
    results = run_motor(BaseVehicleConfig.from_toml(HARPOON_PATH), MOTORS / "Estes_C6.eng")
    thrust, propellant = plot_thrust_curve(results).axes
    assert np.max(np.asarray(thrust.get_lines()[0].get_ydata())) == results.peak_thrust
    assert thrust.get_title() == "C6: class C, total impulse 8.817 N*s"
    assert propellant.get_xlabel() == "Time [s]"
