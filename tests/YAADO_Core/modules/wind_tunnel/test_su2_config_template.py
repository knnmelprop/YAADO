"""Tests for the SU2 Euler configuration decks."""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

import pytest

from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.methods.su2 import su2_euler
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_config_template import (
    DECK_OUTPUT_FILES,
    SOLVER_SETTINGS,
    SU2ConfigGeneration,
    build_su2_config,
    su2_config_filename,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
HARPOON_PATH = REPO_ROOT / "Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml"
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


needs_su2 = pytest.mark.skipif(su2_euler.su2_problem() is not None, reason="needs SU2_CFD")


def _deck_values(text: str) -> dict[str, str]:
    """``KEY= value`` pairs of a deck, without comments."""
    pairs = {}
    for line in text.splitlines():
        if line.startswith("%") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        pairs[key.strip()] = value.split("%")[0].strip()
    return pairs


def _deck(mach: float = 2.0, alpha: float = 4.0, altitude: float = 10000.0) -> str:
    return build_su2_config(
        "Test", mach, alpha, altitude, isa_atmosphere(altitude),
        ref_area=0.0924, ref_length=0.343, moment_origin_x=2.05,
        filename=su2_config_filename(mach, alpha),
    )


def test_deck_carries_the_case_and_the_isa_freestream() -> None:
    """ISA at 10 km geometric (US Standard Atmosphere 1976): 223.252 K, 26 499.9 Pa."""
    values = _deck_values(_deck())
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
    def deck(half: bool) -> dict[str, str]:
        return _deck_values(
            build_su2_config(
                "Test", 2.0, 0.0, 0.0, isa_atmosphere(0.0), ref_area=0.1, ref_length=0.3,
                moment_origin_x=1.0, filename="case.cfg", half_model=half,
            )
        )

    assert deck(True)["MARKER_SYM"] == "( symmetry )"
    assert float(deck(True)["REF_AREA"]) == pytest.approx(0.05)
    assert "MARKER_SYM" not in deck(False)
    assert float(deck(False)["REF_AREA"]) == pytest.approx(0.1)


def _dry_run(tmp_path: Path, deck: str, half: bool) -> subprocess.CompletedProcess[str]:
    """Have SU2_CFD read a deck and set up a one-cell mesh without solving."""
    (tmp_path / "cell.su2").write_text(_one_cell_mesh(half), encoding="utf-8")
    (tmp_path / "case.cfg").write_text(deck, encoding="utf-8")
    executable = su2_euler.su2_executable()
    assert executable is not None
    return subprocess.run(
        [executable, "-d", "case.cfg"], cwd=tmp_path, capture_output=True, text=True,
        timeout=120.0, check=False,
    )


def _cell_deck(half: bool, output_files: str) -> str:
    return build_su2_config(
        "Test", 2.0, 4.0, 10000.0, isa_atmosphere(10000.0), ref_area=0.0924, ref_length=0.343,
        moment_origin_x=2.05, filename="case.cfg", half_model=half, output_files=output_files,
        mesh_filename="cell.su2",
    )


@needs_su2
@pytest.mark.parametrize("half", [True, False], ids=["half", "full"])
@pytest.mark.parametrize(
    "output_files", [DECK_OUTPUT_FILES, su2_euler.RUN_OUTPUT_FILES], ids=["decks", "runner"]
)
def test_su2_reads_every_deck_option(tmp_path: Path, half: bool, output_files: str) -> None:
    """SU2_CFD stops on an unknown option, so a dry run checks every key of the decks."""
    done = _dry_run(tmp_path, _cell_deck(half, output_files), half)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]


@needs_su2
def test_the_dry_run_catches_a_wrong_option_name(tmp_path: Path) -> None:
    deck = _cell_deck(True, DECK_OUTPUT_FILES).replace("ITER=", "ITERATIONS_TYPO=")
    done = _dry_run(tmp_path, deck, True)
    assert done.returncode != 0
    assert "ITERATIONS_TYPO: invalid option name" in done.stdout + done.stderr


def test_filenames_encode_mach_and_signed_angle() -> None:
    assert su2_config_filename(2.5, 0.0) == "su2_mach2p50_aoa0p00.cfg"
    assert su2_config_filename(0.8, -2.0) == "su2_mach0p80_aoam2p00.cfg"


def test_solver_settings_are_an_euler_case() -> None:
    settings = dict(SOLVER_SETTINGS)
    assert settings["SOLVER"] == "EULER"
    assert settings["MARKER_EULER"] == "( airframe, base )"
    assert settings["MARKER_FAR"] == "( farfield )"


def test_analysis_on_the_harpoon_builds_a_mach_alpha_grid() -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    analysis = SU2ConfigGeneration()
    analysis.setup(vehicle, enable_logging=False, mach_list=(0.8, 1.5, 2.5),
                   alpha_list_deg=(-2.0, 0.0, 4.0), altitude_m=10000.0)
    results = analysis.execute()

    assert results.n_configs == 9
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
    analysis.setup(vehicle, enable_logging=False, ref_area=0.363, ref_length=0.456,
                   cg_from_nose=1.9, mach_list=(0.5,))
    results = analysis.execute()
    assert (results.ref_area, results.ref_length, results.moment_origin_x) == (0.363, 0.456, 1.9)


def test_a_vehicle_without_body_or_cg_needs_references() -> None:
    bare = BaseVehicleConfig(name="Glider")
    with pytest.raises(ValueError, match="no component matching"):
        SU2ConfigGeneration().setup(bare, enable_logging=False)

    analysis = SU2ConfigGeneration()
    analysis.setup(bare, enable_logging=False, ref_area=1.2, ref_length=0.3, mach_list=(0.7,))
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
        SU2ConfigGeneration().setup(vehicle, enable_logging=False, **settings)


def test_logged_run_writes_decks_and_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_PATH)
    monkeypatch.chdir(tmp_path)
    analysis = SU2ConfigGeneration()
    analysis.setup(vehicle, mach_list=(1.5, 2.5), alpha_list_deg=(0.0,))
    results = analysis.execute()

    artifacts = tmp_path / analysis.logger.artifacts_dir
    decks = sorted(p.name for p in artifacts.glob("*.cfg"))
    assert decks == ["su2_mach1p50_aoa0p00.cfg", "su2_mach2p50_aoa0p00.cfg"]
    manifest = json.loads((artifacts / "run_manifest.json").read_text())
    assert [entry["filename"] for entry in manifest] == [c.filename for c in results.cases]


def _decks(vehicle: BaseVehicleConfig, **settings: Any) -> dict[str, str]:
    analysis = SU2ConfigGeneration()
    analysis.setup(vehicle, enable_logging=False, mach_list=(2.0,), **settings)
    results = analysis.execute()
    deck = build_su2_config(
        "Test", 2.0, 0.0, 0.0, isa_atmosphere(0.0), results.ref_area, results.ref_length,
        results.moment_origin_x, "case.cfg", half_model=results.is_half,
    )
    return {"is_half": str(results.is_half), **_deck_values(deck), "notes": " ".join(results.assumptions)}


def test_auto_domain_follows_the_mesher() -> None:
    """Half for a symmetric vehicle, full for cambered fins, as GmshMeshAnalysis decides."""
    harpoon = BaseVehicleConfig.from_toml(HARPOON_PATH)
    assert _decks(harpoon)["is_half"] == "True"

    data = harpoon.model_dump()
    data["aero_surfaces"]["aft_control_fins"]["airfoil"] = "NACA2410"
    cambered = BaseVehicleConfig.model_validate(data)
    deck = _decks(cambered)
    assert deck["is_half"] == "False" and "MARKER_SYM" not in deck
    assert float(deck["REF_AREA"]) == pytest.approx(math.pi / 4.0 * 0.343**2, rel=1e-5)
    assert _decks(cambered, domain="half")["is_half"] == "True"
    assert _decks(harpoon, domain="full")["is_half"] == "False"


def test_auto_domain_is_full_when_the_shape_is_unknown() -> None:
    deck = _decks(BaseVehicleConfig(name="Glider"), ref_area=1.2, ref_length=0.3)
    assert deck["is_half"] == "False"
    assert "domain=half" in deck["notes"]


def test_a_vehicle_with_two_bodies_needs_the_body_named() -> None:
    data = BaseVehicleConfig.from_toml(HARPOON_PATH).model_dump()
    data["bodies"]["pod"] = {**data["bodies"]["fuselage"], "diameter": 0.2, "length": 1.0, "nose_length": 0.3}
    twin = BaseVehicleConfig.model_validate(data)
    with pytest.raises(ValueError, match="explicit component name"):
        SU2ConfigGeneration().setup(twin, enable_logging=False)
    analysis = SU2ConfigGeneration()
    analysis.setup(twin, enable_logging=False, body_name="pod", mach_list=(2.0,))
    assert analysis.execute().ref_length == 0.2
