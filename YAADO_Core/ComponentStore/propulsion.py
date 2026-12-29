'''This module provides the standardized Pydantic components used to 
    represent various propulsion systems, including solid rocket motors and ramjets.
'''

from __future__ import annotations

import math
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .mass import MassProperties


class InletGeometry(BaseModel):
    """External-compression inlet geometry and diffuser pressure ratio.

    Nested inside :class:`RamjetEngine` so inlet and cycle solvers can read the
    capture area, spike dimensions, ramp angles, and subsonic-diffuser loss.

    Attributes:
        capture_area: Freestream capture area in m^2. Defaults to None. (> 0)
        spike_length: External conical spike length in meters. Defaults to None. (> 0)
        spike_base_diameter: Base diameter of the external conical spike in meters. Defaults to None. (> 0)
        ramp_angles: Turning angle of each external ramp in degrees, each in (0, 45), at most 4. Defaults to None.
        diffuser_pressure_ratio: Subsonic-diffuser total-pressure ratio. Defaults to None. (0 to 1]
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "capture_area": "m^2",
        "spike_length": "m",
        "spike_base_diameter": "m",
        "ramp_angles": "deg",
        "diffuser_pressure_ratio": "-",
    }
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("capture_area", "diffuser_pressure_ratio")

    type: Literal["inlet_geometry"] = Field(default="inlet_geometry", frozen=True)

    capture_area: float | None = Field(
        default=None,
        gt=0.0,
        examples=[0.045],
        description="""Freestream capture area in m^2. Defaults to None. (> 0)""",
    )

    spike_length: float | None = Field(
        default=None,
        gt=0.0,
        examples=[0.30],
        description="""External conical spike length in meters. Defaults to None. (> 0)""",
    )

    spike_base_diameter: float | None = Field(
        default=None,
        gt=0.0,
        examples=[0.2303],
        description="""Base diameter of the external conical spike in meters. Defaults to None. (> 0)""",
    )

    ramp_angles: tuple[float, ...] | None = Field(
        default=None,
        examples=[(7.6, 8.5, 9.3)],
        description="""Turning angle of each external ramp in degrees, each in (0, 45), at most 4. Defaults to None.""",
    )

    diffuser_pressure_ratio: float | None = Field(
        default=None,
        gt=0.0,
        le=1.0,
        examples=[0.97],
        description="""Subsonic-diffuser total-pressure ratio. Defaults to None. (0 to 1]""",
    )

    @property
    def spike_half_angle(self) -> float | None:
        """Half-angle of the external conical spike in degrees, if both dimensions are set."""
        if self.spike_length is None or self.spike_base_diameter is None:
            return None
        return math.degrees(math.atan(self.spike_base_diameter / 2.0 / self.spike_length))

    @field_validator("ramp_angles")
    @classmethod
    def _validate_ramp_angles(cls, v: tuple[float, ...] | None) -> tuple[float, ...] | None:
        """Require at most 4 ramp angles, each strictly in (0, 45) deg."""
        if v is None:
            return None
        if len(v) > 4:
            raise ValueError(f"ramp_angles accepts at most 4 ramps, got {len(v)}")
        if any(not 0.0 < angle < 45.0 for angle in v):
            raise ValueError(f"Each ramp angle must be in (0, 45) deg, got {v}")
        return v

    @model_validator(mode="after")
    def _spike_dimensions_paired(self) -> InletGeometry:
        """Require both spike_length and spike_base_diameter, or neither."""
        has_len = self.spike_length is not None
        has_diam = self.spike_base_diameter is not None
        if has_len != has_diam:
            raise ValueError("Set both spike_length and spike_base_diameter, or neither")
        return self


class SolidMotor(BaseModel):
    """Solid rocket motor, defined by its thrust, burn time and propellant.

    The flight solvers launch the vehicle with it.

    Note:
        Example values are taken from the AGM-84 Harpoon.

    Attributes:
        isp_vacuum: Vacuum specific impulse for solid propellants in seconds. (Range: 80 to 320)
        isp_sl: Sea-level specific impulse for solid propellants in seconds. (Range: 80 to 320)
        propellant_mass: Total propellant mass in kilograms. (> 0)
        burn_time: Total motor burn duration in seconds. (> 0)
        thrust_mean: Time-averaged thrust over the burn duration in newtons. (> 0)
        thrust_peak: Peak thrust in newtons. Must not be less than mean thrust. (> 0)
        propellant_density: Propellant density in kg/m^3. (> 0)
        casing_length: Length of the internal metal casing of the motor in meters. Defaults to None. (> 0)
        casing_diameter: Diameter of the internal metal casing of the motor in meters. Defaults to None. (> 0)
        mass: Mass Properties
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "isp_vacuum": "s",
        "isp_sl": "s",
        "propellant_mass": "kg",
        "burn_time": "s",
        "thrust_mean": "N",
        "thrust_peak": "N",
        "propellant_density": "kg/m^3",
        "casing_length": "m",
        "casing_diameter": "m",
    }
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("thrust_mean", "burn_time", "isp_sl")

    type: Literal["solid_motor"] = Field(default="solid_motor", frozen=True)

    isp_vacuum: float = Field(
        ge=80.0, 
        le=320.0,
        examples=[255.0],
        description='''Vacuum specific impulse for solid propellants in seconds. (Range: 80 to 320)'''
    )
    
    isp_sl: float = Field(
        ge=80.0, 
        le=320.0,
        examples=[230.0],
        description='''Sea-level specific impulse for solid propellants in seconds. (Range: 80 to 320)'''
    )
    
    propellant_mass: float = Field(
        gt=0.0,
        examples=[70.0],
        description='''Total propellant mass in kilograms. (> 0)'''
    )
    
    burn_time: float = Field(
        gt=0.0,
        examples=[2.90],
        description='''Total motor burn duration in seconds. (> 0)'''
    )
    
    thrust_mean: float = Field(
        gt=0.0,
        examples=[53000.0],
        description='''Time-averaged thrust over the burn duration in newtons. (> 0)'''
    )
    
    thrust_peak: float = Field(
        gt=0.0,
        examples=[58000.0],
        description='''Peak thrust in newtons. Must not be less than mean thrust. (> 0)'''
    )
    
    propellant_density: float = Field(
        gt=0.0,
        examples=[1750.0],
        description='''Propellant density in kg/m^3. (> 0)'''
    )
    
    casing_length: float | None = Field(
        default=None,
        gt=0.0,
        examples=[0.70],
        description='''Length of the internal metal casing of the motor in meters. Defaults to None. (> 0)'''
    )
    
    casing_diameter: float | None = Field(
        default=None,
        gt=0.0,
        examples=[0.343],
        description='''Diameter of the internal metal casing of the motor in meters. Defaults to None. (> 0)'''
    )
    
    mass: MassProperties | None = Field(
        default=None,
        examples=[
            {
                "type": "mass",
                "cg_from_nose": 4.25,
                "cg_source": "Aerojet booster structural balance sheet",
                "total_mass": 140.0,
            }
        ],
        description='''Mass Properties'''
    )

    @property
    def mdot(self) -> float:
        """Mean mass flow rate [kg/s]."""
        return self.propellant_mass / self.burn_time

    @property
    def total_impulse(self) -> float:
        """Total impulse from measured mean thrust [N*s]."""
        return self.thrust_mean * self.burn_time

    @model_validator(mode="after")
    def _thrust_peak_not_below_mean(self) -> SolidMotor:
        """Peak thrust can never be below the time-average of a non-negative thrust curve."""
        if self.thrust_peak < self.thrust_mean:
            raise ValueError(
                f"thrust_peak={self.thrust_peak:.0f} < thrust_mean={self.thrust_mean:.0f} N"
            )
        return self

    @model_validator(mode="after")
    def _mean_thrust_consistent_with_isp(self) -> SolidMotor:
        """Cross-check: mean thrust vs. impulse-consistent Isp*mdot*g0 within a factor of 3."""
        g0 = 9.80665  # m/s^2
        thrust_ideal_N = self.isp_sl * self.mdot * g0
        if not (thrust_ideal_N / 3.0 <= self.thrust_mean <= thrust_ideal_N * 3.0):
            raise ValueError(
                f"thrust_mean={self.thrust_mean:.0f} inconsistent with "
                f"Isp_sl*mdot*g0={thrust_ideal_N:.0f} N (check units)"
            )
        return self


class RamjetEngine(BaseModel):
    """Ramjet, defined by its design Mach number, fuel, nozzle and losses.

    The ramjet cycle and inlet solvers need it.

    Note:
        Example values are taken from the ALVRJ (Advanced Low-Volume Ramjet).

    Attributes:
        design_mach: Design-point Mach number. Ramjets do not produce net thrust below ~Mach 1.5. (Range: 1.5 to 6.0)
        fuel_type: Fuel designation (e.g. "kerosene"). Defaults to kerosene.
        combustor_temp: Combustor exit total temperature in kelvin. Bounded by material/dissociation limits. (Range: 1200 to 2600)
        nozzle_area_ratio: Nozzle exit/throat area ratio. (>= 1)
        nozzle_throat_diameter: Nozzle throat diameter in meters, if known from a dimensioned drawing. Defaults to None. (> 0)
        nozzle_exit_diameter: Nozzle exit diameter in meters, if known from a dimensioned drawing. Defaults to None. (> 0)
        spike_half_angle: Half-angle of the external conical inlet spike in degrees. Defaults to None. (0 to 60)
        inlet_recovery: Inlet total-pressure recovery pt2/pt0 at design_mach. Defaults to None. (0 to 1]
        combustor_pressure_ratio: Combustor total-pressure ratio pt4/pt2. Defaults to None. (0 to 1]
        nozzle_pressure_ratio: Nozzle total-pressure ratio. Defaults to None. (0 to 1]
        combustion_efficiency: Fraction of the fuel heating value released. Defaults to None. (0 to 1]
        inlet: External-compression inlet geometry and diffuser pressure ratio. Defaults to None.
        mass: Mass Properties
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "design_mach": "-",
        "combustor_temp": "K",
        "nozzle_area_ratio": "-",
        "nozzle_throat_diameter": "m",
        "nozzle_exit_diameter": "m",
        "spike_half_angle": "deg",
        "inlet_recovery": "-",
        "combustor_pressure_ratio": "-",
        "nozzle_pressure_ratio": "-",
        "combustion_efficiency": "-",
    }
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("design_mach", "combustor_temp", "fuel_type")

    type: Literal["ramjet_engine"] = Field(default="ramjet_engine", frozen=True)
    
    design_mach: float = Field(
        ge=1.5, 
        le=6.0,
        examples=[2.60],
        description='''Design-point Mach number. Ramjets do not produce net thrust below ~Mach 1.5. (Range: 1.5 to 6.0)'''
    )
    
    fuel_type: str = Field(
        default="kerosene",
        examples=["kerosene"],
        description='''Fuel designation (e.g. "kerosene", "jp-10", "hydrogen", "methane", "propane", "ethanol"). Defaults to kerosene.'''
    )
    
    combustor_temp: float = Field(
        ge=1200.0, 
        le=2600.0,
        examples=[2150.0],
        description='''Combustor exit total temperature in kelvin. Bounded by material/dissociation limits. (Range: 1200 to 2600)'''
    )
    
    nozzle_area_ratio: float = Field(
        ge=1.0,
        examples=[2.25],
        description='''Nozzle exit/throat area ratio. (>= 1)'''
    )
    
    nozzle_throat_diameter: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[0.250],
        description='''Nozzle throat diameter in meters, if known from a dimensioned drawing. Defaults to None. (> 0)'''
    )
    
    nozzle_exit_diameter: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[0.375],
        description='''Nozzle exit diameter in meters, if known from a dimensioned drawing. Defaults to None. (> 0)'''
    )

    spike_half_angle: float | None = Field(
        default=None,
        gt=0.0,
        lt=60.0,
        examples=[21.0],
        description='''Half-angle of the external conical inlet spike in degrees. Defaults to None. (0 to 60)'''
    )

    inlet_recovery: float | None = Field(
        default=None,
        gt=0.0,
        le=1.0,
        examples=[0.874],
        description='''Inlet total-pressure recovery pt2/pt0 at design_mach. Defaults to None. (0 to 1]'''
    )

    combustor_pressure_ratio: float | None = Field(
        default=None,
        gt=0.0,
        le=1.0,
        examples=[0.8924],
        description='''Combustor total-pressure ratio pt4/pt2. Defaults to None. (0 to 1]'''
    )

    nozzle_pressure_ratio: float | None = Field(
        default=None,
        gt=0.0,
        le=1.0,
        examples=[0.97],
        description='''Nozzle total-pressure ratio. Defaults to None. (0 to 1]'''
    )

    combustion_efficiency: float | None = Field(
        default=None,
        gt=0.0,
        le=1.0,
        examples=[0.95],
        description='''Fraction of the fuel heating value released. Defaults to None. (0 to 1]'''
    )

    inlet: InletGeometry | None = Field(
        default=None,
        examples=[
            {
                "type": "inlet_geometry",
                "capture_area": 0.045,
                "spike_length": 0.30,
                "spike_base_diameter": 0.2303,
                "ramp_angles": (7.6, 8.5, 9.3),
                "diffuser_pressure_ratio": 0.97,
            }
        ],
        description='''External-compression inlet geometry'''
    )

    mass: MassProperties | None = Field(
        default=None,
        examples=[
            {
                "type": "mass",
                "cg_from_nose": 3.40,
                "cg_source": "Ramjet combustor liner and injector assembly",
                "total_mass": 115.0,
            }
        ],
        description='''Mass Properties'''
    )

    @model_validator(mode="after")
    def _nozzle_area_ratio_consistency(self) -> RamjetEngine:
        """If both diameters are given, cross-check against nozzle_area_ratio."""
        if self.nozzle_throat_diameter is not None and self.nozzle_exit_diameter is not None:
            implied_ratio = (self.nozzle_exit_diameter / self.nozzle_throat_diameter) ** 2
            if abs(implied_ratio - self.nozzle_area_ratio) / implied_ratio > 0.02:
                raise ValueError(
                    f"nozzle_area_ratio={self.nozzle_area_ratio} inconsistent with "
                    f"diameters (implies {implied_ratio:.4f}); update one to match"
                )
        return self

    @model_validator(mode="after")
    def _spike_half_angle_consistency(self) -> RamjetEngine:
        """If both spike_half_angle and inlet spike dimensions are given, cross-check within 2%."""
        if self.spike_half_angle is not None and self.inlet is not None:
            inlet_angle = self.inlet.spike_half_angle
            if inlet_angle is not None and abs(inlet_angle - self.spike_half_angle) / inlet_angle > 0.02:
                raise ValueError(
                    f"spike_half_angle={self.spike_half_angle} deg inconsistent with "
                    f"inlet dimensions (implies {inlet_angle:.4f} deg); update one to match"
                )
        return self

class TurbojetEngine(BaseModel):
    """Turbojet, defined by its thrust, fuel consumption and Mach range.

    The aircraft performance solver flies with it. For several equal engines, add one
    component each.

    Note:
        Example values are taken from the AGM-84 Harpoon.

    Attributes:
        name: Engine designation.
        thrust: Static sea-level thrust in newtons. (> 0)
        sfc: Thrust-specific fuel consumption in kg/(N*s). (> 0)
        mach_range: Operational (min, max) Mach numbers, increasing.
        mass_flow: Optional air/mass flow rate in kg/s. Defaults to None. (> 0)
        idle_fuel_flow: Optional fuel flow at idle in kg/s. Defaults to None. (> 0)
        compression_ratio: Optional compressor pressure ratio. Defaults to None. (> 1.0)
        egt: Optional exhaust gas temperature in kelvin. Defaults to None. (> 0)
        diameter: Optional engine diameter in meters. Defaults to None. (> 0)
        length: Optional engine length in meters. Defaults to None. (> 0)
        max_rpm: Optional maximum RPM. Defaults to None. (> 0)
        mass: Mass Properties
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "thrust": "N",
        "sfc": "kg/(N*s)",
        "mass_flow": "kg/s",
        "idle_fuel_flow": "kg/s",
        "compression_ratio": "-",
        "egt": "K",
        "diameter": "m",
        "length": "m",
        "max_rpm": "rpm",
    }
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("thrust", "sfc", "name")

    type: Literal["turbojet_engine"] = Field(default="turbojet_engine", frozen=True)
    
    name: str = Field(
        examples=['Teledyne CAE J402-CA-400'],
        description='''Engine designation.'''
    )
    
    thrust: float = Field(
        gt=0.0,
        examples=[2940.0],
        description='''Static sea-level thrust in newtons. (> 0)'''
    )
    
    sfc: float = Field(
        gt=0.0,
        examples=[3.25e-5],
        description='''Thrust-specific fuel consumption in kg/(N*s). (> 0)'''
    )
    
    mach_range: tuple[float, float] = Field(
        examples=[(0.20, 0.85)],
        description='''Operational (min, max) Mach numbers, increasing.'''
    )
    
    mass_flow: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[4.35],
        description='''Optional air/mass flow rate in kg/s. With it, solvers let the thrust fall with the airspeed. Defaults to None. (> 0)'''
    )
    
    idle_fuel_flow: float | None = Field(
        default=None,
        gt=0.0,
        examples=[None],
        description='''Optional fuel flow at idle in kg/s. With it, solvers let the fuel flow rise in a straight line from idle to full thrust, instead of a constant sfc. Defaults to None. (> 0)'''
    )
    
    compression_ratio: float | None = Field(
        default=None, 
        gt=1.0,
        examples=[5.60],
        description='''Optional compressor pressure ratio. Defaults to None. (> 1.0)'''
    )
    
    egt: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[950.0],
        description='''Optional exhaust gas temperature in kelvin. Defaults to None. (> 0)'''
    )
    
    diameter: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[0.318],
        description='''Optional engine diameter in meters. Defaults to None. (> 0)'''
    )
    
    length: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[0.747],
        description='''Optional engine length in meters. Defaults to None. (> 0)'''
    )
    
    max_rpm: float | None = Field(
        default=None, 
        gt=0.0,
        examples=[41200.0],
        description='''Optional maximum RPM. Defaults to None. (> 0)'''
    )
    
    mass: MassProperties | None = Field(
        default=None,
        examples=[
            {
                "type": "mass",
                "cg_from_nose": 3.10,
                "cg_source": "Teledyne CAE technical datasheet",
                "total_mass": 46.0,
            }
        ],
        description='''Mass Properties'''
    )

    @field_validator("mach_range")
    @classmethod
    def _mach_range_valid(cls, v: tuple[float, float]) -> tuple[float, float]:
        """Require 0 <= mach_min < mach_max."""
        lo, hi = v
        if lo < 0.0:
            raise ValueError("mach_range minimum must be >= 0")
        if hi <= lo:
            raise ValueError("mach_range must be increasing (min < max)")
        return v

    @model_validator(mode="after")
    def _idle_burns_less_than_full_thrust(self) -> TurbojetEngine:
        """Require an idle fuel flow below that at full thrust."""
        full = self.sfc * self.thrust
        if self.idle_fuel_flow is not None and self.idle_fuel_flow >= full:
            raise ValueError(
                f"idle_fuel_flow {self.idle_fuel_flow:g} kg/s must be less than sfc times thrust, {full:.3g} kg/s"
            )
        return self


class ElectricPropeller(BaseModel):
    """Propeller driven by an electric motor, fed by the batteries of the vehicle.

    Without measured tables the propeller is an ideal actuator disk times ``efficiency``,
    and the motor gives its full power at any speed. With ``advance_ratio``,
    ``thrust_coefficient`` and ``power_coefficient`` it is a fixed-pitch propeller limited by
    ``max_rpm`` too. For several equal propellers, add one component each.

    Attributes:
        name: Motor and propeller designation.
        max_power: Largest continuous power on the shaft in watts. (> 0)
        diameter: Propeller diameter in meters. (> 0)
        efficiency: Thrust power over that of an ideal actuator disk. Defaults to 0.8. (0-1]
        motor_efficiency: Shaft power over battery power, with the speed controller and the
            wiring. Defaults to 0.85. (0-1]
        max_rpm: Largest speed of the propeller in revolutions per minute. Needed with the
            tables. Defaults to None. (> 0)
        advance_ratio: Airspeed over revolutions per second times diameter, increasing.
            Defaults to None.
        thrust_coefficient: Thrust over rho n^2 D^4 at each advance ratio. Defaults to None.
        power_coefficient: Shaft power over rho n^3 D^5 at each advance ratio. Defaults to
            None.
        mass: Mass properties of the motor, controller and propeller.
    """

    model_config = ConfigDict(extra="forbid")

    UNITS: ClassVar[dict[str, str]] = {
        "max_power": "W",
        "diameter": "m",
        "efficiency": "-",
        "motor_efficiency": "-",
        "max_rpm": "rpm",
        "advance_ratio": "-",
        "thrust_coefficient": "-",
        "power_coefficient": "-",
    }
    HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("max_power", "diameter", "name")

    type: Literal["electric_propeller"] = Field(default="electric_propeller", frozen=True)

    name: str = Field(
        examples=["500 W motor with a 13x8 propeller"], description="Motor and propeller designation."
    )
    max_power: float = Field(
        gt=0.0,
        examples=[500.0],
        description="Largest continuous power on the shaft in watts. (> 0)",
    )
    diameter: float = Field(
        gt=0.0, examples=[0.33], description="Propeller diameter in meters. (> 0)"
    )
    efficiency: float = Field(
        default=0.8,
        gt=0.0,
        le=1.0,
        examples=[0.8],
        description="Thrust power over that of an ideal actuator disk. Defaults to 0.8. (0-1]",
    )
    motor_efficiency: float = Field(
        default=0.85,
        gt=0.0,
        le=1.0,
        examples=[0.85],
        description="Shaft power over battery power, with the speed controller and the wiring. Defaults to 0.85. (0-1]",
    )
    max_rpm: float | None = Field(
        default=None,
        gt=0.0,
        examples=[None],
        description="Largest speed of the propeller in revolutions per minute. Needed with the tables. Defaults to None. (> 0)",
    )
    advance_ratio: tuple[float, ...] | None = Field(
        default=None,
        examples=[None],
        description="Airspeed over revolutions per second times diameter, increasing. Defaults to None.",
    )
    thrust_coefficient: tuple[float, ...] | None = Field(
        default=None,
        examples=[None],
        description="Thrust over rho n^2 D^4 at each advance ratio. Defaults to None.",
    )
    power_coefficient: tuple[float, ...] | None = Field(
        default=None,
        examples=[None],
        description="Shaft power over rho n^3 D^5 at each advance ratio. Defaults to None.",
    )
    mass: MassProperties | None = Field(
        default=None,
        examples=[{"type": "mass", "cg_from_nose": 0.05, "cg_source": "estimate", "total_mass": 0.25}],
        description="Mass properties of the motor, controller and propeller.",
    )

    @model_validator(mode="after")
    def _tables_are_complete(self) -> ElectricPropeller:
        """Require all three tables or none, of one length, with an increasing advance ratio."""
        tables = (self.advance_ratio, self.thrust_coefficient, self.power_coefficient)
        if all(table is None for table in tables):
            return self
        if self.advance_ratio is None or self.thrust_coefficient is None or self.power_coefficient is None:
            raise ValueError(
                "Give advance_ratio, thrust_coefficient and power_coefficient together, or none of them"
            )
        if self.max_rpm is None:
            raise ValueError("The propeller tables need max_rpm")
        lengths = {len(self.advance_ratio), len(self.thrust_coefficient), len(self.power_coefficient)}
        if len(lengths) != 1 or len(self.advance_ratio) < 2:
            raise ValueError("The propeller tables need the same number of values, at least two")
        steps = zip(self.advance_ratio, self.advance_ratio[1:], strict=False)
        if self.advance_ratio[0] < 0.0 or any(b <= a for a, b in steps):
            raise ValueError("advance_ratio must start at 0 or above and increase")
        if min(self.power_coefficient) <= 0.0:
            raise ValueError("power_coefficient must be positive: leave out the windmilling part")
        return self


AnyPropulsionComponent = Annotated[
    SolidMotor | RamjetEngine | TurbojetEngine | ElectricPropeller,
    Field(discriminator="type")
]

AnyBoosterComponent = SolidMotor

AnyRamjetComponent = RamjetEngine

AnyTurbojetComponent = TurbojetEngine

AnyPropellerComponent = ElectricPropeller
