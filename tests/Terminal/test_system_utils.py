"""Tests for opening files and folders in the system's default applications."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from Terminal.system_utils import open_folder_in_system, open_path_in_system


def test_a_missing_path_is_reported() -> None:
    """A path that does not exist gives a message instead of starting a program."""
    with patch("subprocess.Popen") as popen:
        success, message = open_path_in_system(Path("/nonexistent/file/path/figure.png"))
    assert not success
    assert "does not exist" in message
    assert not popen.called


def test_the_folder_of_a_file_opens(tmp_path: Path) -> None:
    """Opening the folder of a file starts the file manager in its parent folder."""
    log = tmp_path / "dummy.log"
    log.write_text("log content", encoding="utf-8")

    with patch("subprocess.Popen") as popen, patch("shutil.which", return_value="/usr/bin/xdg-open"):
        success, _ = open_folder_in_system(log)
    assert success
    assert str(tmp_path.resolve()) in popen.call_args[0][0]
