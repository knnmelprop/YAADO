"""Links to YAADO's documentation on GitHub, for messages that send users to a README."""

from __future__ import annotations

import re
from pathlib import Path

REPOSITORY_URL = "https://github.com/knnmelprop/YAADO"
_BRANCH = "main"
_REPO_ROOT = Path(__file__).resolve().parents[2]


def github_anchor(heading: str) -> str:
    """Anchor GitHub gives a Markdown heading, e.g. ``installing-xfoil``."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def readme_url(folder: Path, section: str) -> str:
    """URL of a section of a folder's README.md on GitHub.

    Args:
        folder: Folder of the README in this repository, e.g. ``Path(__file__).parent``.
        section: Heading of the section.

    Returns:
        The URL on the main branch.
    """
    readme = (folder.resolve() / "README.md").relative_to(_REPO_ROOT).as_posix()
    return f"{REPOSITORY_URL}/blob/{_BRANCH}/{readme}#{github_anchor(section)}"
