"""Names and units of the quantities that solvers write to FlightLogs.

Results carry the units of their scalars, but the columns of sampled data only hint at
theirs through a suffix, such as ``q_pa``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Quantity:
    """Label and SI unit of a column. The unit is empty for a plain number."""

    label: str
    unit: str = ""


#: Columns whose name does not explain itself.
_KNOWN: dict[str, Quantity] = {
    "t": Quantity("Time", "s"),
    "t_s": Quantity("Time", "s"),
    "time": Quantity("Time", "s"),
    "x_m": Quantity("Distance", "m"),
    "h_m": Quantity("Altitude", "m"),
    "v_ms": Quantity("Speed", "m/s"),
    "vx_ms": Quantity("Horizontal speed", "m/s"),
    "vh_ms": Quantity("Vertical speed", "m/s"),
    "q_pa": Quantity("Dynamic pressure", "Pa"),
    "mach": Quantity("Mach"),
    "reynolds": Quantity("Reynolds number"),
    "alpha": Quantity("Angle of attack", "deg"),
    "alpha_deg": Quantity("Angle of attack", "deg"),
    "cl": Quantity("Lift coefficient"),
    "cd": Quantity("Drag coefficient"),
    "cdp": Quantity("Pressure drag coefficient"),
    "cd_induced": Quantity("Induced drag coefficient"),
    "cm": Quantity("Pitching moment coefficient"),
    "cl_over_cd": Quantity("Lift to drag ratio"),
    "xtr_top": Quantity("Transition on top, x/c"),
    "xtr_bottom": Quantity("Transition below, x/c"),
    "x_cp_m": Quantity("Center of pressure", "m"),
    "x_cp": Quantity("Center of pressure", "m"),
    "cp": Quantity("Center of pressure", "m"),
    "cg": Quantity("Center of gravity", "m"),
    "cg_x": Quantity("CG x", "m"),
    "cn_alpha": Quantity("Normal force slope", "1/rad"),
    "cn_alpha_total_per_rad": Quantity("Normal force slope", "1/rad"),
    "q_max": Quantity("Peak dynamic pressure", "Pa"),
    "n_oblique_shocks": Quantity("Oblique shocks"),
    "web_burned": Quantity("Web burned", "m"),
    "burn_area": Quantity("Burn area", "m^2"),
    "chamber_pressure": Quantity("Chamber pressure", "Pa"),
    "thrust": Quantity("Thrust", "N"),
    "thrust_n": Quantity("Thrust", "N"),
    "mass_kg": Quantity("Mass", "kg"),
    "mass": Quantity("Mass", "kg"),
    "propellant_mass": Quantity("Propellant mass", "kg"),
    "mdot_air": Quantity("Air mass flow", "kg/s"),
    "mdot_exit": Quantity("Exit mass flow", "kg/s"),
    "thrust_real": Quantity("Thrust", "N"),
    "thrust_ideal": Quantity("Ideal thrust", "N"),
    "p_exit_over_p0": Quantity("Exit to ambient pressure"),
    "burnout_range": Quantity("Burnout range", "m"),
    "optimum_recovery": Quantity("Best pressure recovery"),
    "x": Quantity("x"),
    "y": Quantity("y"),
    "area": Quantity("Area", "m^2"),
    "outline_area": Quantity("Outline area", "m^2"),
    "max_radius": Quantity("Largest radius", "m"),
    "span": Quantity("Span", "m"),
    "root_chord": Quantity("Root chord", "m"),
    "tip_chord": Quantity("Tip chord", "m"),
    "sweep": Quantity("Sweep", "deg"),
    "root_le_x": Quantity("Root leading edge", "m"),
    "velocity": Quantity("Airspeed", "m/s"),
    "drag": Quantity("Drag", "N"),
    "max_thrust": Quantity("Largest thrust", "N"),
    "fuel_flow": Quantity("Fuel flow", "kg/s"),
    "battery_power": Quantity("Battery power", "W"),
    "altitude": Quantity("Altitude", "m"),
    "stall_speed": Quantity("Stall speed", "m/s"),
    "min_speed": Quantity("Lowest speed", "m/s"),
    "max_speed": Quantity("Highest speed", "m/s"),
    "climb_rate": Quantity("Climb rate", "m/s"),
    "climb_speed": Quantity("Speed of the best climb", "m/s"),
    "wetted_area": Quantity("Wetted area", "m^2"),
    "drag_area": Quantity("Drag area", "m^2"),
    "base_drag_area": Quantity("Drag area of the base", "m^2"),
    "transition_drag_area": Quantity("Drag area of the change of diameter", "m^2"),
    "upsweep_drag_area": Quantity("Drag area of the rising tail", "m^2"),
    "cd0": Quantity("Zero-lift drag coefficient"),
    "cg_from_nose": Quantity("CG from nose", "m"),
    "cg_chord_fraction": Quantity("CG on the mean chord"),
    "tsfc": Quantity("Thrust-specific fuel consumption", "kg/(N*s)"),
}
#: Spelling of abbreviations inside a name that is not listed above.
_WORDS = {
    "alpha": "α", "cd": "CD", "cg": "CG", "cl": "CL", "cm": "Cm", "cn": "CN", "cp": "CP",
    "mach": "Mach", "reynolds": "Reynolds", "ackeret": "Ackeret", "barrowman": "Barrowman",
}
#: Units of the quantities that a name ends with; these words stay in the label.
_ENDINGS: tuple[tuple[str, str], ...] = (("static_margin", "cal"), ("cn_alpha", "1/rad"))
#: Unit suffixes of column names, longest first.
_SUFFIXES: tuple[tuple[str, str], ...] = (
    ("_per_rad", "1/rad"),
    ("_deg", "deg"),
    ("_cal", "cal"),
    ("_m2", "m^2"),
    ("_ms", "m/s"),
    ("_pa", "Pa"),
    ("_kg", "kg"),
    ("_s", "s"),
    ("_m", "m"),
    ("_n", "N"),
)


def describe(name: str, units: Mapping[str, str]) -> Quantity:
    """Label and unit of a result or column.

    Args:
        name: Field or column name.
        units: Units recorded with the run's scalars, which win over the name's suffix.

    Returns:
        The quantity. An unknown name becomes its own label.
    """
    recorded = units.get(name, "").removesuffix("-")
    known = _KNOWN.get(name)
    if known is not None:
        return Quantity(known.label, recorded or known.unit)
    stem, unit = name, ""
    if not recorded:
        for suffix, suffix_unit in _SUFFIXES:
            if name.endswith(suffix) and len(name) > len(suffix):
                stem, unit = name.removesuffix(suffix), suffix_unit
                break
        else:
            # A recorded "-" says that the value has no unit: a margin over the mean chord, for example.
            if name not in units:
                unit = next((u for ending, u in _ENDINGS if name.endswith(ending)), "")
    words = " ".join(_WORDS.get(word, word) for word in stem.split("_") if word)
    return Quantity(words[:1].upper() + words[1:] if words[:1] != "α" else words, recorded or unit)
