"""Small made-up aircraft of eight layouts, so that no solver fits one of them only."""

from __future__ import annotations

from typing import Any

from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig

FUSELAGE = {
    "type": "axisymmetric_body", "length": 1.6, "diameter": 0.2, "nose_type": "hemispherical",
    "nose_length": 0.25, "tail_length": 0.7, "tail_diameter": 0.05,
}
#: The top of this fuselage is level and its underside rises.
RAISED = {**FUSELAGE, "tail_type": "smooth", "tail_rise": 0.075}
POD = {**FUSELAGE, "length": 0.9, "tail_length": 0.2, "tail_diameter": 0.12}
WING = {
    "type": "wing", "aspect_ratio": 8.0, "sweep": 0.0, "taper_ratio": 0.6, "span": 2.4,
    "dihedral": 3.0, "incidence": 2.0, "twist": -2.0, "airfoil_root": "NACA2412",
    "root_le_from_nose": 0.45, "is_reference": True,
}
TAILPLANE = {
    "type": "wing", "aspect_ratio": 4.0, "sweep": 5.0, "taper_ratio": 0.7, "span": 0.8,
    "airfoil_root": "NACA0010", "root_le_from_nose": 1.36,
}
VERTICAL = {
    "type": "wing", "mirrored": False, "dihedral": 90.0, "aspect_ratio": 1.5, "sweep": 15.0,
    "taper_ratio": 0.7, "span": 0.3, "airfoil_root": "NACA0010", "root_le_from_nose": 1.34,
    "root_z": 0.03,
}
BOOM = {
    "type": "axisymmetric_body", "length": 1.3, "diameter": 0.04, "nose_type": "ogive",
    "nose_length": 0.06, "x_from_nose": 0.5, "y": 0.35, "z": 0.02, "mirrored": True,
}
MASS = {"type": "mass", "cg_from_nose": 0.55, "total_mass": 8.0}

LAYOUTS: dict[str, dict[str, dict[str, Any]]] = {
    "conventional": {
        "bodies": {"fuselage": FUSELAGE},
        "aero_surfaces": {"wing": WING, "tailplane": TAILPLANE, "fin": VERTICAL},
    },
    "raised_tail": {
        "bodies": {"fuselage": RAISED},
        "aero_surfaces": {
            "wing": {**WING, "root_z": -0.05},
            "tailplane": {**TAILPLANE, "root_z": 0.07},
            "fin": {**VERTICAL, "root_z": 0.1},
        },
    },
    "t_tail": {
        "bodies": {"fuselage": FUSELAGE},
        "aero_surfaces": {
            "wing": {**WING, "root_z": 0.06},
            "fin": VERTICAL,
            "tailplane": {**TAILPLANE, "root_le_from_nose": 1.4, "root_z": 0.33},
        },
    },
    "v_tail": {
        "bodies": {"fuselage": FUSELAGE},
        "aero_surfaces": {
            "wing": {**WING, "dihedral": 0.0},
            "v_tail": {**TAILPLANE, "dihedral": 40.0, "aspect_ratio": 4.5},
        },
    },
    "twin_boom": {
        "bodies": {"pod": POD, "boom": BOOM},
        "aero_surfaces": {
            "wing": {**WING, "dihedral": 0.0, "root_z": 0.02},
            "fins": {
                **VERTICAL, "mirrored": True, "root_le_from_nose": 1.55, "root_y": 0.35,
                "root_z": 0.04, "aspect_ratio": 4.0, "span": 0.5,
            },
            "tailplane": {**TAILPLANE, "root_le_from_nose": 1.58, "root_z": 0.2, "span": 0.7},
        },
    },
    "canard": {
        "bodies": {"fuselage": {**FUSELAGE, "tail_length": 0.2, "tail_diameter": 0.14}},
        "aero_surfaces": {
            "foreplane": {**TAILPLANE, "root_le_from_nose": 0.3, "incidence": 3.0},
            "wing": {**WING, "root_le_from_nose": 1.0, "sweep": 15.0},
            "tip_fins": {
                **VERTICAL, "mirrored": True, "root_le_from_nose": 1.33, "root_y": 1.17,
                "root_z": 0.05, "aspect_ratio": 3.2, "span": 0.5,
            },
        },
    },
    "cranked": {
        "bodies": {"fuselage": FUSELAGE},
        "aero_surfaces": {
            # A constant chord, a tapered part with more dihedral, and winglets.
            "wing": {
                **WING,
                "taper_ratio": 0.35,
                "breaks": [
                    {"span_fraction": 0.4, "chord_ratio": 1.0, "sweep": 6.0, "dihedral": 6.0,
                     "airfoil": "NACA2410"},
                    {"span_fraction": 0.9, "chord_ratio": 0.6, "sweep": 25.0, "dihedral": 70.0,
                     "twist": -2.0, "airfoil": "NACA0010"},
                ],
                "airfoil_tip": "NACA0010",
            },
            "tailplane": TAILPLANE,
            "fin": VERTICAL,
        },
    },
    "tailless": {
        "bodies": {"fuselage": {**POD, "length": 0.8}},
        "aero_surfaces": {
            "wing": {**WING, "root_le_from_nose": 0.2, "sweep": 25.0, "twist": -4.0},
        },
    },
}


def aircraft(layout: str, **parts: Any) -> BaseVehicleConfig:
    """An aircraft of one layout, with more or other parts by the name of their store."""
    data: dict[str, Any] = {"name": layout, "mass_properties": MASS, **LAYOUTS[layout]}
    return BaseVehicleConfig.model_validate({**data, **parts})
