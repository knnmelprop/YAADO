"""Reference fuel table for ramjet propulsion analyses."""

from __future__ import annotations

from dataclasses import dataclass

from YAADO_Core.Foundation.constants import (
    LHV_ETHANOL,
    LHV_HYDROGEN,
    LHV_JP10,
    LHV_KEROSENE,
    LHV_METHANE,
    LHV_PROPANE,
)


@dataclass(frozen=True)
class Fuel:
    """Fuel specification with lower heating value at 25 C (water as vapor).

    Attributes:
        name: Canonical fuel name.
        lower_heating_value: Lower heating value [J/kg].
        aliases: Alternative designations for the same fuel.
    """

    name: str
    lower_heating_value: float
    aliases: tuple[str, ...] = ()


FUELS: tuple[Fuel, ...] = (
    Fuel("kerosene", LHV_KEROSENE, ("jet-a", "jet-a1", "jp-5", "jp-8", "rp-1")),
    Fuel("jp-10", LHV_JP10),
    Fuel("hydrogen", LHV_HYDROGEN, ("h2",)),
    Fuel("methane", LHV_METHANE, ("ch4", "lng")),
    Fuel("propane", LHV_PROPANE, ("c3h8",)),
    Fuel("ethanol", LHV_ETHANOL),
)


def _normalize(name: str) -> str:
    """Normalize a fuel designation for case- and separator-insensitive lookup."""
    return " ".join(name.replace("-", " ").replace("_", " ").split()).lower()


def find_fuel(name: str) -> Fuel | None:
    """Look up a fuel by canonical name or alias.

    Args:
        name: Fuel designation (case-insensitive; '-', '_', and spaces match).

    Returns:
        The matching :class:`Fuel`, or None if not in :data:`FUELS`.
    """
    key = _normalize(name)
    if not key:
        return None
    for fuel in FUELS:
        if _normalize(fuel.name) == key or any(_normalize(a) == key for a in fuel.aliases):
            return fuel
    return None
