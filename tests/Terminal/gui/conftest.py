"""Shared fixtures of the GUI server tests. Everything is written below ``tmp_path``."""

from __future__ import annotations

import shutil
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from Terminal.gui.models import RunStatus
from Terminal.gui.security import TOKEN_HEADER
from Terminal.gui.server import GuiSettings, create_app

REPO = Path(__file__).resolve().parents[3]
ALVRJ = "examples/ALVRJ/ALVRJ.toml"
HARPOON = "examples/AGM-84_HARPOON/AGM-84_HARPOON.toml"


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Working directory with a copy of the reference vehicles."""
    shutil.copytree(REPO / "Hangar" / "examples", tmp_path / "Hangar" / "examples")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def settings(workspace: Path) -> GuiSettings:
    """Settings with a known token."""
    return GuiSettings(workspace=workspace, port=8765, token="test-token")


@pytest.fixture
def client(settings: GuiSettings) -> Iterator[TestClient]:
    """Client that addresses the server by its local name and carries the token."""
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1:8765", headers={TOKEN_HEADER: "test-token"}) as c:
        yield c


def wait_for_run(client: TestClient, timeout: float = 120.0) -> RunStatus:
    """Poll until the run in progress ends."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = RunStatus.model_validate(client.get("/api/run").json())
        if status.state != "running":
            return status
        time.sleep(0.05)
    raise AssertionError("The run did not end in time")
