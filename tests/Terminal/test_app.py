"""Tests for the cockpit application's own actions."""

from __future__ import annotations

import pytest

from Terminal.app import YaadoApp


def test_open_link_opens_only_web_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    app = YaadoApp()
    opened: list[str] = []
    monkeypatch.setattr(app, "open_url", lambda url, **kwargs: opened.append(url))
    app.action_open_link("https://github.com/knnmelprop/YAADO")
    app.action_open_link("file:///etc/passwd")
    assert opened == ["https://github.com/knnmelprop/YAADO"]
