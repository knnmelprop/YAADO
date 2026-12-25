"""The server must answer only the page it opened itself."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from Terminal.gui import server
from Terminal.gui.security import TOKEN_HEADER, cookie_name
from Terminal.gui.server import GuiSettings, create_app

BASE = "http://127.0.0.1:8765"
LIVE = "ws://127.0.0.1:8765/api/run/live"


@pytest.fixture
def stranger(settings: GuiSettings) -> TestClient:
    """Client without the token."""
    return TestClient(create_app(settings), base_url=BASE)


@pytest.mark.parametrize("path", ["/", "/api/solvers", "/api/vehicles", "/openapi.json"])
def test_requests_without_the_token_are_refused(stranger: TestClient, path: str) -> None:
    assert stranger.get(path).status_code == 403
    assert stranger.get(path, headers={TOKEN_HEADER: "guess"}).status_code == 403
    assert stranger.get(path, params={"token": "guess"}).status_code == 403


@pytest.fixture()
def bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A built page of two files."""
    folder = tmp_path / "bundle"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<!doctype html>", encoding="utf-8")
    (folder / "assets" / "index-1.js").write_text("first", encoding="utf-8")
    monkeypatch.setattr(server, "BUNDLE", folder)
    return folder


def test_a_running_server_keeps_its_page_after_an_update(bundle: Path, stranger: TestClient) -> None:
    (bundle / "index.html").write_text("<!doctype html>newer", encoding="utf-8")
    (bundle / "assets" / "index-1.js").rename(bundle / "assets" / "index-2.js")
    assert stranger.get("/", params={"token": "test-token"}).text == "<!doctype html>"
    script = stranger.get("/assets/index-1.js")
    assert script.text == "first"
    assert script.headers["content-type"].startswith("text/javascript")
    assert stranger.get("/assets/index-2.js").status_code == 404


def test_opening_the_link_stores_the_token(bundle: Path, stranger: TestClient) -> None:
    page = stranger.get("/", params={"token": "test-token"})
    cookie = page.headers["set-cookie"]
    assert cookie.startswith(f"{cookie_name(8765)}=test-token")
    assert "HttpOnly" in cookie
    assert "samesite=strict" in cookie.lower()
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert stranger.get("/api/solvers").status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8765", "127.0.0.1", "127.0.0.1:9999", ""])
def test_other_host_names_are_refused(client: TestClient, host: str) -> None:
    assert client.get("/api/solvers", headers={"host": host}).status_code == 400


def test_other_origins_are_refused(client: TestClient) -> None:
    for origin in ("https://evil.example", "http://127.0.0.1:3000", "null"):
        assert client.post("/api/run/cancel", headers={"origin": origin}).status_code == 403
    assert client.get("/api/solvers", headers={"origin": BASE}).status_code == 200


def test_live_updates_need_the_token_and_the_origin(client: TestClient, stranger: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), stranger.websocket_connect(LIVE):
        pass
    refused = client.websocket_connect(LIVE, headers={"origin": "http://evil.example"})
    with pytest.raises(WebSocketDisconnect), refused:
        pass


def test_every_settings_object_gets_its_own_token(settings: GuiSettings) -> None:
    first, second = GuiSettings(settings.workspace), GuiSettings(settings.workspace)
    assert first.token != second.token
    assert len(first.token) >= 32
    assert first.url.startswith("http://127.0.0.1:")
