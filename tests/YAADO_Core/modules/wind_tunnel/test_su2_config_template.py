"""Tests for the SU2 configuration decks."""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tests.YAADO_Core.modules.aircraft_layouts import aircraft
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.containers import SU2Case
from YAADO_Core.modules.wind_tunnel.methods.su2 import su2_runner
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_config_template import (
    DECK_OUTPUT_FILES,
    FlowModel,
    References,
    SU2ConfigGeneration,
    build_su2_config,
    resolve_flow_model,
    resolve_references,
    su2_config_filename,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
HARPOON_PATH = REPO_ROOT / "Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml"
EULER = FlowModel("euler")
FLOWS = (EULER, FlowModel("navier_stokes"), FlowModel("rans", "sa"), FlowModel("rans", "sst"))
REFERENCES = References(area=0.0924, length=0.343, moment_origin_x=2.05, flow_length=3.8)


def _one_cell_mesh(half: bool) -> str:
    """Smallest SU2 mesh: one tetrahedron with a marker on each face, and a symmetry plane
    for a half model."""
    faces = {"airframe": ["0 1 2"], "base": ["0 1 3"], "farfield": ["0 2 3"]}
    faces.setdefault("symmetry" if half else "farfield", []).append("1 2 3")
    markers = "".join(
        f"MARKER_TAG= {name}\nMARKER_ELEMS= {len(tags)}\n" + "".join(f"5 {t}\n" for t in tags)
        for name, tags in faces.items()
    )
    points = "0 0 0 0\n1 0 0 1\n0 1 0 2\n0 0 1 3\n"
    return f"NDIME= 3\nNELEM= 1\n10 0 1 2 3 0\nNPOIN= 4\n{points}NMARK= {len(faces)}\n{markers}"


needs_su2 = pytest.mark.skipif(su2_runner.su2_problem() is not None, reason="needs SU2_CFD")


def _deck_values(text: str) -> dict[str, str]:
    """``KEY= value`` pairs of a deck, without comments."""
    pairs = {}
    for line in text.splitlines():
        if line.startswith("%") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        pairs[key.strip()] = value.split("%")[0].strip()
    return pairs


def _deck(flow: FlowModel = EULER, half: bool = False) -> dict[str, str]:
    case = SU2Case(2.0, 4.0, su2_config_filename(2.0, 4.0))
    return _deck_values(
        build_su2_config(
            "Test", case, flow, 10000.0, isa_atmosphere(10000.0), REFERENCES, half_model=half
        )
    )


def test_deck_carries_the_case_and_the_isa_freestream() -> None:
    """ISA at 10 km geometric (US Standard Atmosphere 1976): 223.252 K, 26 499.9 Pa."""
    values = _deck()
    assert float(values["MACH_NUMBER"]) == 2.0
    assert float(values["AOA"]) == 4.0
    assert float(values["FREESTREAM_TEMPERATURE"]) == pytest.approx(223.252, abs=0.01)
    assert float(values["FREESTREAM_PRESSURE"]) == pytest.approx(26499.9, rel=1e-4)
    assert float(values["REF_AREA"]) == pytest.approx(0.0924)
    assert float(values["REF_LENGTH"]) == pytest.approx(0.343)
    assert float(values["REF_ORIGIN_MOMENT_X"]) == pytest.approx(2.05)
    assert values["RESTART_FILENAME"] == "restart_su2_mach2p00_aoa4p00.dat"
    assert values["CONV_FILENAME"] == "history_su2_mach2p00_aoa4p00"
    assert values["SURFACE_FILENAME"] == "surface_su2_mach2p00_aoa4p00"
    # Converged 8 orders below the freestream density of 0.41351 kg/m^3
    assert float(values["CONV_RESIDUAL_MINVAL"]) == pytest.approx(-8.38, abs=0.01)
    assert values["ITER"] == "5000"


def test_a_half_model_halves_the_reference_area_and_adds_the_symmetry_plane() -> None:
    assert _deck(half=True)["MARKER_SYM"] == "( symmetry )"
    assert float(_deck(half=True)["REF_AREA"]) == pytest.approx(0.0462)
    assert "MARKER_SYM" not in _deck()
    assert float(_deck()["REF_AREA"]) == pytest.approx(0.0924)


def test_each_flow_model_has_its_solver_walls_and_convergence() -> None:
    euler, laminar, sa, sst = (_deck(flow) for flow in FLOWS)
    assert [deck["SOLVER"] for deck in (euler, laminar, sa, sst)] == [
        "EULER", "NAVIER_STOKES", "RANS", "RANS",
    ]
    assert euler["MARKER_EULER"] == "( airframe, base )"
    assert euler["CONV_FIELD"] == "RMS_DENSITY"
    assert "MARKER_HEATFLUX" not in euler and "KIND_TURB_MODEL" not in laminar
    assert (sa["KIND_TURB_MODEL"], sst["KIND_TURB_MODEL"]) == ("SA", "SST")
    for deck in (laminar, sa, sst):
        assert "MARKER_EULER" not in deck
        assert deck["MARKER_HEATFLUX"] == "( airframe, 0.0, base, 0.0 )"
        assert deck["CONV_FIELD"] == "DRAG"
        # 200 iterations of 5e-6 each: the drag stays within 0.1%
        assert float(deck["CONV_CAUCHY_ELEMS"]) * float(deck["CONV_CAUCHY_EPS"]) == pytest.approx(1e-3)
        assert deck["BREAKDOWN_FILENAME"] == "forces_su2_mach2p00_aoa4p00.dat"


def test_a_viscous_deck_carries_the_reynolds_number_of_the_isa() -> None:
    """SU2 takes the viscosity from Sutherland's law at the freestream temperature."""
    deck = _deck(FlowModel("rans", "sa"))
    air = isa_atmosphere(10000.0)
    temperature, reference = float(deck["FREESTREAM_TEMPERATURE"]), float(deck["MU_T_REF"])
    constant = float(deck["SUTHERLAND_CONSTANT"])
    viscosity = float(deck["MU_REF"]) * (temperature / reference) ** 1.5
    viscosity *= (reference + constant) / (temperature + constant)
    assert viscosity == pytest.approx(air.dynamic_viscosity, rel=1e-4)
    assert deck["INIT_OPTION"] == "TD_CONDITIONS"
    assert float(deck["REYNOLDS_LENGTH"]) == 3.8


@pytest.mark.parametrize(
    ("flow_model", "turbulence_model", "message"),
    [
        (None, None, "Set flow_model: one of euler, navier_stokes, rans"),
        ("", None, "Set flow_model"),
        ("potential", None, "must be one of euler, navier_stokes, rans, got 'potential'"),
        ("rans", None, "needs turbulence_model: one of sa, sst"),
        ("rans", "k-epsilon", "must be one of sa, sst, got 'k-epsilon'"),
        ("euler", "sa", "rans only, not euler"),
        ("navier_stokes", "sst", "rans only, not navier_stokes"),
    ],
)
def test_the_flow_model_must_be_chosen(
    flow_model: str | None, turbulence_model: str | None, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        resolve_flow_model(flow_model, turbulence_model)


def _dry_run(tmp_path: Path, deck: str, half: bool) -> subprocess.CompletedProcess[str]:
    """Have SU2_CFD read a deck and set up a one-cell mesh without solving."""
    (tmp_path / "cell.su2").write_text(_one_cell_mesh(half), encoding="utf-8")
    (tmp_path / "case.cfg").write_text(deck, encoding="utf-8")
    executable = su2_runner.su2_executable()
    assert executable is not None
    return subprocess.run(
        [executable, "-d", "case.cfg"], cwd=tmp_path, capture_output=True, text=True,
        timeout=120.0, check=False,
    )


def _cell_deck(half: bool, output_files: str = DECK_OUTPUT_FILES, flow: FlowModel = EULER) -> str:
    return build_su2_config(
        "Test", SU2Case(2.0, 4.0, "case.cfg"), flow, 10000.0, isa_atmosphere(10000.0), REFERENCES,
        half_model=half, output_files=output_files, mesh_filename="cell.su2",
    )


@needs_su2
@pytest.mark.parametrize("flow", FLOWS, ids=lambda flow: flow.turbulence or flow.name)
@pytest.mark.parametrize("half", [True, False], ids=["half", "full"])
@pytest.mark.parametrize(
    "output_files", [DECK_OUTPUT_FILES, su2_runner.RUN_OUTPUT_FILES], ids=["decks", "runner"]
)
def test_su2_reads_every_deck_option(
    tmp_path: Path, flow: FlowModel, half: bool, output_files: str
) -> None:
    """SU2_CFD stops on an unknown option, so a dry run checks every key of the decks."""
    done = _dry_run(tmp_path, _cell_deck(half, output_files, flow), half)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]


@needs_su2
def test_the_dry_run_catches_a_wrong_option_name(tmp_path: Path) -> None:
    deck = _cell_deck(True).replace("ITER=", "ITERATIONS_TYPO=")
    done = _dry_run(tmp_path, deck, True)
    assert done.returncode != 0
    assert "ITERATIONS_TYPO: invalid option name" in done.stdout + done.stderr


def test_filenames_encode_mach_and_signed_angle() -> None:
    assert su2_config_filename(2.5, 0.0) == "su2_mach2p50_aoa0p00.cfg"
    assert su2_config_filename(0.8, -2.0) == "su2_mach0p80_aoam2p00.cfg"


def test_analysis_on_the_harpoon_builds_a_mach_alpha_grid() -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    analysis = SU2ConfigGeneration()
    analysis.setup(vehicle, enable_logging=False, flow_model="euler", mach_list=(0.8, 1.5, 2.5),
                   alpha_list_deg=(-2.0, 0.0, 4.0), altitude_m=10000.0)
    results = analysis.execute()

    assert results.n_configs == 9
    assert (results.flow_model, results.turbulence_model) == ("euler", None)
    assert [(c.mach, c.alpha) for c in results.cases[:3]] == [(0.8, -2.0), (0.8, 0.0), (0.8, 4.0)]
    # Harpoon body diameter 0.343 m; CG 2.05 m from mass_properties
    assert results.ref_area == pytest.approx(math.pi / 4.0 * 0.343**2)
    assert results.ref_length == 0.343
    assert vehicle.mass_properties is not None
    assert results.moment_origin_x == pytest.approx(vehicle.mass_properties.cg_from_nose)
    assert results.freestream_density == pytest.approx(0.41351, rel=1e-4)
    assert results.units()["ref_area"] == "m^2"
    assert len(results.assumptions) == 1


def test_overrides_replace_the_body_references_and_cg() -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    analysis = SU2ConfigGeneration()
    analysis.setup(vehicle, enable_logging=False, flow_model="euler", ref_area=0.363, ref_length=0.456,
                   cg_from_nose=1.9, mach_list=(0.5,))
    results = analysis.execute()
    assert (results.ref_area, results.ref_length, results.moment_origin_x) == (0.363, 0.456, 1.9)


def test_a_vehicle_without_body_or_cg_needs_references() -> None:
    bare = BaseVehicleConfig(name="Glider")
    with pytest.raises(ValueError, match="no component matching"):
        SU2ConfigGeneration().setup(bare, enable_logging=False, flow_model="euler")

    analysis = SU2ConfigGeneration()
    analysis.setup(bare, enable_logging=False, flow_model="euler", ref_area=1.2, ref_length=0.3, mach_list=(0.7,))
    results = analysis.execute()
    assert results.moment_origin_x == 0.0
    assert any("nose tip" in note for note in results.assumptions)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"domain": "quarter"}, "domain must be one of"),
        ({"mach_list": ()}, "at least one"),
        ({"mach_list": (0.0,)}, "positive"),
        ({"mach_list": (1.501, 1.504)}, "two decimals"),
        ({"ref_area": -1.0, "ref_length": 1.0}, "positive"),
        ({"bogus": 1}, "Unknown settings"),
    ],
)
def test_setup_rejects_bad_settings(settings: dict[str, Any], message: str) -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    with pytest.raises((ValueError, TypeError), match=message):
        SU2ConfigGeneration().setup(vehicle, enable_logging=False, flow_model="euler", **settings)


def test_logged_run_writes_decks_and_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    monkeypatch.chdir(tmp_path)
    analysis = SU2ConfigGeneration()
    analysis.setup(vehicle, flow_model="euler", mach_list=(1.5, 2.5), alpha_list_deg=(0.0,))
    results = analysis.execute()

    artifacts = tmp_path / analysis.logger.artifacts_dir
    decks = sorted(p.name for p in artifacts.glob("*.cfg"))
    assert decks == ["su2_mach1p50_aoa0p00.cfg", "su2_mach2p50_aoa0p00.cfg"]
    manifest = json.loads((artifacts / "run_manifest.json").read_text())
    assert [entry["filename"] for entry in manifest] == [c.filename for c in results.cases]


def _decks(
    vehicle: BaseVehicleConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **settings: Any
) -> dict[str, str]:
    """Values of the deck of one Mach number, with the domain and the notes of its run."""
    monkeypatch.chdir(tmp_path)
    analysis = SU2ConfigGeneration()
    analysis.setup(vehicle, mach_list=(2.0,), **{"flow_model": "euler", **settings})
    results = analysis.execute()
    deck = (analysis.logger.artifacts_dir / results.cases[0].filename).read_text(encoding="utf-8")
    return {"is_half": str(results.is_half), **_deck_values(deck), "notes": " ".join(results.assumptions)}


def test_auto_domain_follows_the_mesher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Half for a symmetric vehicle, full for cambered fins, as GmshMeshAnalysis decides."""
    harpoon = BaseVehicleConfig.from_toml(HARPOON_PATH)
    assert _decks(harpoon, tmp_path, monkeypatch)["is_half"] == "True"

    data = harpoon.model_dump()
    data["aero_surfaces"]["aft_control_fins"]["airfoil"] = "NACA2410"
    cambered = BaseVehicleConfig.model_validate(data)
    deck = _decks(cambered, tmp_path, monkeypatch)
    assert deck["is_half"] == "False" and "MARKER_SYM" not in deck
    assert float(deck["REF_AREA"]) == pytest.approx(math.pi / 4.0 * 0.343**2, rel=1e-5)
    assert _decks(cambered, tmp_path, monkeypatch, domain="half")["is_half"] == "True"
    assert _decks(harpoon, tmp_path, monkeypatch, domain="full")["is_half"] == "False"


def test_auto_domain_is_full_when_the_shape_is_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bare = BaseVehicleConfig(name="Glider")
    deck = _decks(bare, tmp_path, monkeypatch, ref_area=1.2, ref_length=0.3)
    assert deck["is_half"] == "False"
    assert "domain=half" in deck["notes"]


def test_viscous_decks_say_which_mesh_they_need(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harpoon = BaseVehicleConfig.from_toml(HARPOON_PATH)
    settings = {"flow_model": "rans", "turbulence_model": "sst", "altitude_m": 5000.0}
    deck = _decks(harpoon, tmp_path, monkeypatch, **settings)
    assert deck["KIND_TURB_MODEL"] == "SST"
    assert float(deck["REYNOLDS_LENGTH"]) == harpoon.bodies["fuselage"].length
    assert "boundary_layers=true, mach=2 and altitude_m=5000" in deck["notes"]


def test_a_vehicle_with_two_bodies_needs_the_body_named() -> None:
    data = BaseVehicleConfig.from_toml(HARPOON_PATH).model_dump()
    data["bodies"]["pod"] = {**data["bodies"]["fuselage"], "diameter": 0.2, "length": 1.0, "nose_length": 0.3}
    twin = BaseVehicleConfig.model_validate(data)
    with pytest.raises(ValueError, match="explicit component name"):
        SU2ConfigGeneration().setup(twin, enable_logging=False, flow_model="euler")
    analysis = SU2ConfigGeneration()
    analysis.setup(twin, enable_logging=False, flow_model="euler", body_name="pod", mach_list=(2.0,))
    assert analysis.execute().ref_length == 0.2


def test_a_reference_wing_replaces_the_body_in_the_references() -> None:
    vehicle = aircraft("conventional")
    references = resolve_references(vehicle)
    assert vehicle.reference_wing is not None
    _, wing = vehicle.reference_wing
    assert (references.area, references.length, references.span) == pytest.approx(
        (wing.area, wing.mean_aerodynamic_chord, wing.span)
    )
    assert references.flow_length == pytest.approx(1.6)
    given = resolve_references(vehicle, ref_area=0.5, ref_length=0.3, ref_span=2.0)
    assert (given.area, given.length, given.span) == (0.5, 0.3, 2.0)
    with pytest.raises(ValueError, match="must be positive"):
        resolve_references(vehicle, ref_span=0.0)


def test_without_a_reference_wing_the_body_gives_the_references() -> None:
    references = resolve_references(BaseVehicleConfig.from_toml(HARPOON_PATH))
    assert references.wing is None
    assert references.area == pytest.approx(math.pi * 0.343**2 / 4.0)
    assert references.span == references.length == 0.343
