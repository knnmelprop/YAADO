"""Unit tests for YAADO_Core.ComponentStore.fuels."""

import pytest

from YAADO_Core.ComponentStore.fuels import FUELS, find_fuel
from YAADO_Core.Foundation.constants import LHV_KEROSENE

# Molar masses [g/mol] of the pure fuels.
MOLAR_MASS = {"H2": 2.016, "CH4": 16.043, "C3H8": 44.096, "C2H5OH": 46.069}


def _lhv_from_formation(reaction_enthalpy_kj_mol: float, fuel_molar_mass: float) -> float:
    """Lower heating value [J/kg] from a reaction enthalpy [kJ/mol] and the fuel molar mass [g/mol]."""
    return -reaction_enthalpy_kj_mol * 1.0e3 / (fuel_molar_mass * 1.0e-3)


@pytest.mark.parametrize(
    ("designation", "expected"),
    [
        ("kerosene", "kerosene"),
        ("Kerosene", "kerosene"),
        ("Jet-A", "kerosene"),
        ("jet a1", "kerosene"),
        ("JP_5", "kerosene"),
        ("jp-10", "jp-10"),
        ("JP 10", "jp-10"),
        ("H2", "hydrogen"),
        ("  Hydrogen ", "hydrogen"),
        ("LNG", "methane"),
        ("c3h8", "propane"),
        ("ethanol", "ethanol"),
    ],
)
def test_find_fuel_matches_names_and_aliases(designation: str, expected: str) -> None:
    """Names and aliases match without regard to case or separators."""
    fuel = find_fuel(designation)
    assert fuel is not None
    assert fuel.name == expected


@pytest.mark.parametrize("designation", ["unobtainium", "", "   "])
def test_find_fuel_returns_none_for_unknown(designation: str) -> None:
    """Designations outside the table give None."""
    assert find_fuel(designation) is None


def test_kerosene_uses_the_shared_constant() -> None:
    """The kerosene entry takes its heating value from the constants module."""
    fuel = find_fuel("kerosene")
    assert fuel is not None
    assert fuel.lower_heating_value == LHV_KEROSENE


def test_every_designation_resolves_to_its_own_entry() -> None:
    """Each name and alias finds the entry it belongs to."""
    for fuel in FUELS:
        for key in (fuel.name, *fuel.aliases):
            assert find_fuel(key) is fuel


# Reaction enthalpies [kJ/mol] from standard enthalpies of formation at 298.15 K:
# CO2 -393.51, H2O(g) -241.83, CH4 -74.87, C3H8 -104.7, C2H5OH(l) -277.7.
@pytest.mark.parametrize(
    ("name", "reaction_enthalpy", "molar_mass"),
    [
        # H2 + 1/2 O2 -> H2O(g)
        ("hydrogen", -241.83 - 0.0, MOLAR_MASS["H2"]),
        # CH4 + 2 O2 -> CO2 + 2 H2O(g)
        ("methane", -393.51 + 2 * -241.83 - -74.87, MOLAR_MASS["CH4"]),
        # C3H8 + 5 O2 -> 3 CO2 + 4 H2O(g)
        ("propane", 3 * -393.51 + 4 * -241.83 - -104.7, MOLAR_MASS["C3H8"]),
        # C2H5OH(l) + 3 O2 -> 2 CO2 + 3 H2O(g)
        ("ethanol", 2 * -393.51 + 3 * -241.83 - -277.7, MOLAR_MASS["C2H5OH"]),
    ],
)
def test_heating_values_match_reaction_enthalpy(name: str, reaction_enthalpy: float, molar_mass: float) -> None:
    """Pure-fuel heating values agree with the enthalpy of combustion within 0.5 %."""
    fuel = find_fuel(name)
    assert fuel is not None
    expected = _lhv_from_formation(reaction_enthalpy, molar_mass)
    assert fuel.lower_heating_value == pytest.approx(expected, rel=0.005)
