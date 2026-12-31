"""Tests for building the AVL model and deck of a vehicle."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.outer_shape import outer_shape_from_vehicle
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_model import (
    CONTROL_NAME_LENGTH,
    MAX_AIRFOIL_POINTS,
    AvlModel,
    avl_model_from_shape,
    format_avl_deck,
    format_body_file,
    write_avl_files,
)
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_config_template import (
    resolve_references,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
HARPOON = REPO_ROOT / "Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml"

BODY = {"type": "axisymmetric_body", "length": 2.0, "diameter": 0.2, "nose_type": "ogive",
        "nose_length": 0.5}
ELEVATOR = {"name": "pitch_and_roll_actuator", "function": "elevator", "span_fraction_start": 0.2,
            "span_fraction_end": 0.8, "chord_fraction": 0.3, "max_deflection": 20.0}
FINS = {"type": "fins", "count": 4, "span": 0.15, "sweep": 30.0, "chord_root": 0.25,
        "chord_tip": 0.1, "control_surfaces": [ELEVATOR]}
WING = {"type": "wing", "aspect_ratio": 8.0, "sweep": 0.0, "taper_ratio": 1.0, "span": 1.6,
        "airfoil_root": "NACA2412", "root_le_from_nose": 0.6,
        "control_surfaces": [{**ELEVATOR, "name": "aileron", "function": "aileron"}]}


def _vehicle(body: dict | None = None, **surfaces: dict) -> BaseVehicleConfig:
    return BaseVehicleConfig.model_validate(
        {"name": "Test Rocket", "mass_properties": {"type": "mass", "cg_from_nose": 1.1, "total_mass": 5.0},
         "bodies": {"tube": body or BODY}, "aero_surfaces": surfaces}
    )


def _model(vehicle: BaseVehicleConfig, *, fin_roll: float | None = None, **settings: object) -> AvlModel:
    options: dict = {"mach": 0.3, "include_body": True, "carry_through": True,
                     "chordwise_vortices": 8, "spanwise_vortices": 12, **settings}
    shape = outer_shape_from_vehicle(vehicle, fin_roll=fin_roll)
    return avl_model_from_shape(shape, vehicle, resolve_references(vehicle), **options)


def test_every_fin_is_a_surface_and_the_references_come_from_the_body() -> None:
    model = _model(_vehicle(tail=FINS))
    assert model.surface_names == ("tail_1", "tail_2", "tail_3", "tail_4")
    assert model.ref_area == pytest.approx(math.pi * 0.1**2)
    assert model.ref_length == 0.2
    assert model.moment_origin_x == 1.1
    assert model.deck_file == "Test_Rocket.avl"


def test_carried_through_fins_start_on_the_axis_with_their_root_chord() -> None:
    sections = _model(_vehicle(tail=FINS)).surfaces[0].sections
    assert sections[0].leading_edge == (pytest.approx(1.75), 0.0, 0.0)
    assert sections[0].chord == 0.25
    # Then the body junction, the two control-surface ends and the tip.
    radii = [math.hypot(s.leading_edge[1], s.leading_edge[2]) for s in sections]
    assert radii == pytest.approx([0.0, 0.1, 0.13, 0.22, 0.25])

    gap = _model(_vehicle(tail=FINS), carry_through=False).surfaces[0].sections
    assert math.hypot(*gap[0].leading_edge[1:]) == pytest.approx(0.1)


def test_spanwise_vortices_are_shared_out_by_length() -> None:
    surface = _model(_vehicle(tail=FINS)).surfaces[0]
    counts = [section.n_span for section in surface.sections]
    assert counts[-1] == 0
    assert all(count >= 1 for count in counts[:-1])
    assert counts[0] > counts[1]  # 0.1 m inside the body, 0.03 m to the control surface
    assert surface.n_span == sum(counts)


def test_an_elevator_on_a_cross_deflects_each_fin_by_the_sine_of_its_angle() -> None:
    model = _model(_vehicle(tail=FINS))
    gains = [s.sections[2].controls[0].gain for s in model.surfaces]
    assert gains == pytest.approx([math.sqrt(0.5), math.sqrt(0.5), -math.sqrt(0.5), -math.sqrt(0.5)])

    plus = _model(_vehicle(tail=FINS), fin_roll=0.0)
    # Fins pointing up and down do not pitch, so they carry no elevator.
    assert [len(s.sections[2].controls) for s in plus.surfaces] == [0, 1, 0, 1]


def test_long_control_names_are_shortened_for_avl_and_kept_apart() -> None:
    second = {**ELEVATOR, "name": "pitch_and_roll_actuator_2", "span_fraction_start": 0.85,
              "span_fraction_end": 1.0}
    model = _model(_vehicle(tail={**FINS, "control_surfaces": [ELEVATOR, second]}))
    names = dict(model.control_names)
    assert all(len(name) <= CONTROL_NAME_LENGTH for name in names)
    assert sorted(names.values()) == ["pitch_and_roll_actuator", "pitch_and_roll_actuator_2"]
    assert len(names) == 2
    assert any("is 'pitch_and_roll_' in the AVL deck" in note for note in model.assumptions)


def test_a_wing_is_one_mirrored_surface_with_its_camber_file(tmp_path: Path) -> None:
    model = _model(_vehicle(main=WING))
    assert model.surface_names == ("main", "main (YDUP)")
    wing = model.surfaces[0]
    assert wing.mirrored
    assert wing.sections[0].leading_edge == (0.6, 0.0, 0.0)
    assert wing.sections[-1].leading_edge[1] == pytest.approx(0.8)
    assert wing.sections[1].controls[0].mirror_sign == -1.0  # aileron
    assert wing.sections[1].controls[0].gain == 1.0

    deck = format_avl_deck(model)
    assert "YDUPLICATE\n0.0" in deck
    assert "AFILE\nnaca_2412.dat" in deck

    write_avl_files(model, tmp_path)
    rows = (tmp_path / "naca_2412.dat").read_text().splitlines()
    assert rows[0] == "NACA 2412"
    assert len(rows) - 1 <= MAX_AIRFOIL_POINTS
    assert rows[1].split() == ["1.000000", "0.000000"]


def test_symmetric_sections_are_flat_plates_without_a_file() -> None:
    model = _model(_vehicle(tail={**FINS, "airfoil": "NACA0010"}))
    assert model.airfoils == ()
    assert "AFILE" not in format_avl_deck(model)


def test_the_body_profile_runs_round_from_the_base(tmp_path: Path) -> None:
    model = _model(_vehicle(tail=FINS))
    (body,) = model.bodies
    rows = [tuple(map(float, row.split())) for row in format_body_file(body).splitlines()[1:]]
    assert rows[0] == (2.0, 0.1)
    assert rows[-1] == (2.0, -0.1)
    assert min(rows) == (0.0, 0.0)
    deck = write_avl_files(model, tmp_path)
    assert deck.read_text().endswith("BFILE\ntube_body.dat\n")
    assert (tmp_path / "tube_body.dat").is_file()

    no_body = _model(_vehicle(tail=FINS), include_body=False)
    assert no_body.bodies == ()
    assert "BODY" not in format_avl_deck(no_body)


def test_the_body_file_follows_a_raised_tail() -> None:
    cone = {**BODY, "tail_length": 0.8, "tail_diameter": 0.1}
    straight, raised, lowered = (
        _model(_vehicle({**cone, "tail_rise": rise}, tail=FINS)) for rise in (0.0, 0.05, -0.05)
    )
    (body,) = raised.bodies
    rows = [tuple(map(float, row.split())) for row in format_body_file(body).splitlines()[1:]]
    assert (rows[0], rows[-1]) == ((2.0, 0.1), (2.0, 0.0))
    assert not any("bends up" in note for note in straight.assumptions)
    assert any("bends up, so the vehicle is too nose-down" in note for note in raised.assumptions)
    assert any("bends down, so the vehicle is too nose-up" in note for note in lowered.assumptions)


def test_a_body_alone_is_refused() -> None:
    with pytest.raises(ValueError, match="cannot solve a body alone"):
        _model(_vehicle())


def test_too_many_vortices_are_refused() -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON)
    with pytest.raises(ValueError, match="at most 5000"):
        _model(vehicle, chordwise_vortices=30, spanwise_vortices=60)


def test_the_harpoon_deck_has_both_fin_sets_and_the_body() -> None:
    model = _model(BaseVehicleConfig.from_toml(HARPOON))
    assert len(model.surface_names) == 8
    assert {surface.component for surface in model.surfaces} == {"mid_body_wings", "aft_control_fins"}
    assert [body.name for body in model.bodies] == ["fuselage"]
    assert model.n_vortices < 1000
