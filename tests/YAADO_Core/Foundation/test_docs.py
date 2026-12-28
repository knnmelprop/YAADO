"""Tests for the links to YAADO's documentation on GitHub."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from YAADO_Core.Foundation.docs import REPOSITORY_URL, github_anchor, readme_url
from YAADO_Core.modules.airframe import gmsh_process
from YAADO_Core.modules.wind_tunnel.methods.su2 import su2_runner
from YAADO_Core.modules.wind_tunnel.methods.xfoil import xfoil_runner

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_anchors_follow_github() -> None:
    assert github_anchor("Installing XFOIL") == "installing-xfoil"
    assert github_anchor("Running SU2 (`su2_decks`)") == "running-su2-su2_decks"


def test_a_readme_url_names_the_file_on_main() -> None:
    folder = REPO_ROOT / "YAADO_Core" / "modules" / "wind_tunnel" / "methods" / "xfoil"
    assert readme_url(folder, "Installing XFOIL") == (
        f"{REPOSITORY_URL}/blob/main/YAADO_Core/modules/wind_tunnel/methods/xfoil/README.md"
        "#installing-xfoil"
    )


@pytest.mark.parametrize(
    "url",
    [xfoil_runner.INSTALL_URL, gmsh_process.INSTALL_URL, su2_runner.INSTALL_URL],
    ids=["xfoil", "gmsh", "su2"],
)
def test_installation_links_reach_a_heading_of_a_readme(url: str) -> None:
    """Each link names a README of this repository and one of its headings."""
    path, anchor = url.removeprefix(f"{REPOSITORY_URL}/blob/main/").split("#")
    readme = REPO_ROOT / path
    assert readme.is_file()
    headings = re.findall(r"^#+ (.+)$", readme.read_text(encoding="utf-8"), re.MULTILINE)
    assert anchor in {github_anchor(heading) for heading in headings}


def test_missing_software_messages_carry_the_link() -> None:
    assert xfoil_runner.MISSING_MESSAGE.endswith(xfoil_runner.INSTALL_URL)
    assert xfoil_runner.FPE_MESSAGE.endswith(xfoil_runner.INSTALL_URL)
    assert su2_runner.MISSING_MESSAGE.endswith(su2_runner.INSTALL_URL)
