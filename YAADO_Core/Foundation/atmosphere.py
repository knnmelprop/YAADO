"""Standard atmospheric models for the YAADO framework.

Evaluates the International Civil Aviation Organization (ICAO) 1993 Standard
Atmosphere (ISO 2533 compliant) from sea level to 80,000 meters geometric altitude.
All outputs are strictly returned in canonical SI units.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from ambiance import CONST, Atmosphere

import YAADO_Core.Foundation.constants as const


@dataclass(frozen=True)
class AtmosphereState:
    """Atmospheric state evaluated at a specific altitude in canonical SI units.

    Attributes:
        temperature: Static temperature [K].
        pressure: Static atmospheric pressure [Pa].
        density: Atmospheric air density [kg/m^3].
        speed_of_sound: Local speed of sound in air [m/s].
        dynamic_viscosity: Dynamic air viscosity via Sutherland's formula [Pa*s].
    """

    temperature: float
    pressure: float
    density: float
    speed_of_sound: float
    dynamic_viscosity: float


@dataclass(frozen=True)
class AtmosphereArrayState:
    """Vectorized atmospheric state evaluated across multiple altitudes in canonical SI units.

    Attributes:
        temperature: Static temperature array [K].
        pressure: Static atmospheric pressure array [Pa].
        density: Atmospheric air density array [kg/m^3].
        speed_of_sound: Local speed of sound array [m/s].
        dynamic_viscosity: Dynamic air viscosity array [Pa*s].
    """

    temperature: np.ndarray
    pressure: np.ndarray
    density: np.ndarray
    speed_of_sound: np.ndarray
    dynamic_viscosity: np.ndarray


@dataclass(frozen=True)
class _Layer:
    """One layer of the standard atmosphere, from its geopotential base height up."""

    base_height: float
    temperature: float
    lapse_rate: float
    pressure: float


#: The layers of ``ambiance``, highest first.
_LAYERS: tuple[_Layer, ...] = tuple(
    _Layer(layer["H_base"], layer["T"], layer["beta"], layer["p"])
    for _, layer in sorted(CONST.LAYER_DICTS.items(), reverse=True)
)


def isa_atmosphere(altitude: float, delta_t_isa: float = 0.0) -> AtmosphereState:
    """Evaluate standard atmosphere properties at a single geometric altitude.

    Uses the layers and constants of ``ambiance`` (ICAO 1993), but evaluates them for one
    altitude without arrays: trajectory integration calls this at every step. Altitudes below
    :data:`~YAADO_Core.Foundation.constants.H_MIN_ISA` are clamped to it.

    Args:
        altitude: Geometric altitude above mean sea level [m], up to about 81 km.
        delta_t_isa: Temperature offset from standard day [K] (e.g. ``+10.0``
            for an ISA + 10 °C hot day). Defaults to 0.0 (nominal day).

    Returns:
        :class:`AtmosphereState` in canonical SI units.

    Raises:
        ValueError: If the altitude is above the model.
    """
    h = max(float(altitude), const.H_MIN_ISA)
    if h > CONST.h_max:
        raise ValueError(f"Altitude {h:.0f} m is above the standard atmosphere, which ends at {CONST.h_max:.0f} m.")
    height = CONST.r * h / (CONST.r + h)
    layer = next((item for item in _LAYERS if height >= item.base_height), _LAYERS[-1])

    t_nominal = layer.temperature + layer.lapse_rate * (height - layer.base_height)
    if layer.lapse_rate == 0.0:
        p = layer.pressure * math.exp(-CONST.g_0 * (height - layer.base_height) / (CONST.R * t_nominal))
    else:
        p = layer.pressure * (t_nominal / layer.temperature) ** (-CONST.g_0 / (CONST.R * layer.lapse_rate))

    t = t_nominal + delta_t_isa
    return AtmosphereState(
        temperature=t,
        pressure=p,
        density=p / (CONST.R * t),
        speed_of_sound=math.sqrt(CONST.kappa * CONST.R * t),
        dynamic_viscosity=CONST.beta_s * t_nominal**1.5 / (t_nominal + CONST.S),
    )


def isa_atmosphere_array(
    altitudes: np.ndarray | Sequence[float], delta_t_isa: float = 0.0
) -> AtmosphereArrayState:
    """Evaluate standard atmosphere properties for an array or sequence of altitudes.

    Args:
        altitudes: 1D array or sequence of geometric altitudes [m].
        delta_t_isa: Temperature offset from standard day [K]. Defaults to 0.0.

    Returns:
        :class:`AtmosphereArrayState` containing properties as 1D NumPy arrays.
    """
    arr = np.asarray(altitudes, dtype=float)
    h_eval = np.maximum(arr, const.H_MIN_ISA)
    base = Atmosphere(h_eval)

    t_nominal = np.asarray(base.temperature)
    p = np.asarray(base.pressure)
    mu = np.asarray(base.dynamic_viscosity)

    if delta_t_isa != 0.0:
        t = t_nominal + delta_t_isa
        rho = p / (const.R_AIR * t)
        a = (const.GAMMA_AIR * const.R_AIR * t) ** 0.5
    else:
        t = t_nominal
        rho = np.asarray(base.density)
        a = np.asarray(base.speed_of_sound)

    return AtmosphereArrayState(
        temperature=t,
        pressure=p,
        density=rho,
        speed_of_sound=a,
        dynamic_viscosity=mu,
    )
