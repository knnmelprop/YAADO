from pathlib import Path

import pytest
from pydantic import ValidationError

from YAADO_Core.ComponentStore.mass import InertiaTensor, MassProperties
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig


def test_mass_properties_valid():
    """Test standard mass properties parsing."""
    mass = MassProperties.model_validate({
        "type": "mass",
        "total_mass": 150.0,
        "cg_from_nose": 1.2,
        "cg_source": "CAD estimate"
    })
    assert mass.total_mass == 150.0
    assert mass.cg_from_nose == 1.2
    assert mass.cg_source == "CAD estimate"
    assert MassProperties.UNITS["cg_from_nose"] == "m"
    assert MassProperties.UNITS["total_mass"] == "kg"

def test_mass_properties_negative_cg_fails():
    """Test that CG must be strictly positive (behind the nose tip)."""
    with pytest.raises(ValidationError, match="Input should be greater than 0"):
        MassProperties.model_validate({
            "type": "mass",
            "total_mass": 150.0,
            "cg_from_nose": -0.5  # CG cannot be in front of the nose
        })


def test_position_and_inertia_are_optional_and_round_trip(tmp_path: Path):
    """A part with a lateral position and an inertia survives TOML; one without them stays as it was."""
    plain = MassProperties(cg_from_nose=1.2, total_mass=150.0)
    assert (plain.cg_y, plain.cg_z, plain.inertia) == (None, None, None)
    placed = MassProperties(
        cg_from_nose=1.2, cg_y=0.1, cg_z=-0.2, inertia=InertiaTensor(ixx=1.0, iyy=5.0, izz=5.5, ixz=-0.3)
    )
    path = tmp_path / "placed.toml"
    BaseVehicleConfig(name="placed", mass_properties=placed).to_toml(path)
    assert BaseVehicleConfig.from_toml(path).mass_properties == placed


def test_inertia_must_belong_to_a_real_body():
    """Moments are positive, and the largest principal one is at most the sum of the others."""
    with pytest.raises(ValidationError, match="must not exceed the sum"):
        InertiaTensor(ixx=1.0, iyy=1.0, izz=3.0)
    with pytest.raises(ValidationError, match="positive definite"):
        InertiaTensor(ixx=1.0, iyy=1.0, izz=1.0, ixy=2.0)


def test_rounded_inertia_of_a_flat_plate_is_accepted():
    """A plate in the x-y plane has izz = ixx + iyy, which rounding may push past the limit."""
    assert InertiaTensor(ixx=0.0123, iyy=0.0456, izz=0.058).izz == 0.058


def test_products_of_inertia_have_the_sign_of_the_integral():
    """The tensor holds the negative of the integrals of x*y, x*z and y*z."""
    matrix = InertiaTensor(ixx=3.0, iyy=4.0, izz=5.0, ixy=0.1, ixz=0.2, iyz=0.3).matrix
    assert matrix.tolist() == [[3.0, -0.1, -0.2], [-0.1, 4.0, -0.3], [-0.2, -0.3, 5.0]]
