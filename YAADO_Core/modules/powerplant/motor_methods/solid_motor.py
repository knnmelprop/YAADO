"""Performance of a solid motor, from the vehicle file or a measured thrust curve."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np

from YAADO_Core.ComponentStore import BOOSTER_COMPONENTS
from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.constants import G0
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.powerplant.containers import SolidMotorResults, ThrustCurve
from YAADO_Core.modules.powerplant.motor_methods.thrust_curve import (
    DENSITY_NOTE,
    curve_assumptions,
    curve_from_motor,
    read_eng,
)

if TYPE_CHECKING:
    from matplotlib.figure import Figure

#: Largest total impulse of an A motor [N*s]; each further letter doubles it.
_CLASS_A_IMPULSE = 2.5


def impulse_class(total_impulse: float) -> str:
    """Letter of a motor's total impulse [N*s]: A up to 2.5, B up to 5, C up to 10, and so on."""
    index = max(math.ceil(math.log2(total_impulse / _CLASS_A_IMPULSE) - 1e-9), 0)
    letters = ""
    while index >= 0:
        letters = chr(ord("A") + index % 26) + letters
        index = index // 26 - 1
    return letters


class SolidMotorPerformanceAnalysis(BaseAnalysis[SolidMotorResults]):
    """Impulse, thrust and propellant use of a solid motor, and what it does for the vehicle.

    Example:
        analysis = SolidMotorPerformanceAnalysis()
        analysis.setup(vehicle, motor_file="Hangar/examples/motors/Estes_C6.eng")
        results = analysis.execute()
    """

    fidelity = FidelityLevel.LEVEL_0

    def __init__(self, name: str = "solid_motor") -> None:
        super().__init__(name)
        self._curve: ThrustCurve | None = None
        self._launch_mass: float = 0.0
        self._assumptions: tuple[str, ...] = ()

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        motor_file: str | None = None,
        motor_name: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Read the motor and the launch mass.

        Args:
            vehicle: Vehicle with ``mass_properties.total_mass``.
            motor_file: RASP ``.eng`` file. ``None`` takes the vehicle's booster, with the
                constant thrust of the 3-DOF analysis.
            motor_name: Booster to use if the vehicle has more than one.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            ValueError: If the file is not readable, or the vehicle has no booster or mass.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        if vehicle.total_mass is None:
            raise ValueError("vehicle.mass_properties.total_mass is required")
        if motor_file:
            self._curve = read_eng(motor_file)
            self._assumptions = (*curve_assumptions(self._curve, vehicle.total_mass), DENSITY_NOTE)
        else:
            boosters = vehicle.get_components_by_type(BOOSTER_COMPONENTS)
            booster = vehicle.find_single_component(BOOSTER_COMPONENTS, motor_name)
            name = motor_name or next(iter(boosters))
            self._curve = curve_from_motor(booster, name)
            self._assumptions = ("The thrust is constant: Isp x mass flow x g0 at sea level.",)
        if self._curve.propellant_mass >= vehicle.total_mass:
            raise ValueError(
                f"The propellant ({self._curve.propellant_mass:g} kg) weighs as much as the "
                f"vehicle at launch ({vehicle.total_mass:g} kg)."
            )
        self._launch_mass = vehicle.total_mass
        for assumption in self._assumptions:
            self.logger.info(assumption)

    def _compute(self, **kwargs: Any) -> SolidMotorResults:
        """Derive the performance from the thrust curve."""
        curve = self._curve
        if curve is None:
            raise RuntimeError(f"Analysis '{self.name}' must be setup before computation.")
        burnout_mass = self._launch_mass - curve.propellant_mass
        return SolidMotorResults(
            name=self.name,
            fidelity=self.fidelity,
            motor=curve.designation,
            impulse_class=impulse_class(curve.total_impulse),
            total_impulse=curve.total_impulse,
            burn_time=curve.burn_time,
            average_thrust=curve.average_thrust,
            peak_thrust=curve.peak_thrust,
            specific_impulse=curve.specific_impulse,
            propellant_mass=curve.propellant_mass,
            average_mass_flow=curve.propellant_mass / curve.burn_time,
            thrust_to_weight=curve.average_thrust / (self._launch_mass * G0),
            burnout_mass=burnout_mass,
            ideal_velocity=curve.specific_impulse * G0 * math.log(self._launch_mass / burnout_mass),
            curve=curve,
            assumptions=self._assumptions,
        )


def plot_thrust_curve(results: SolidMotorResults) -> Figure:
    """Plot the thrust and the propellant left against time."""
    from matplotlib.figure import Figure

    curve = results.curve
    fig = Figure(figsize=(8.0, 6.0), layout="constrained")
    ax_thrust, ax_mass = fig.subplots(2, 1, sharex=True, height_ratios=(2, 1))
    ax_thrust.plot(curve.time, curve.thrust, marker=".", markersize=5)
    ax_thrust.axhline(
        curve.average_thrust,
        color="0.4",
        linestyle="--",
        label=f"Average {curve.average_thrust:.4g} N",
    )
    ax_thrust.set_ylim(bottom=0.0)
    ax_thrust.set_ylabel("Thrust [N]")
    ax_thrust.legend(loc="upper right")
    ax_thrust.set_title(
        f"{results.motor}: class {results.impulse_class}, "
        f"total impulse {results.total_impulse:.4g} N*s"
    )
    times = np.linspace(0.0, curve.burn_time, 200)
    ax_mass.plot(times, curve.propellant_left(times))
    ax_mass.set_ylim(bottom=0.0)
    ax_mass.set_ylabel("Propellant [kg]")
    ax_mass.set_xlabel("Time [s]")
    for ax in (ax_thrust, ax_mass):
        ax.grid(True, alpha=0.3)
    return fig
