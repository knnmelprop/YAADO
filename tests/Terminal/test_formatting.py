"""Tests for message formatting in the cockpit."""

from __future__ import annotations

from textual.content import Content

from Terminal.formatting import LINK_LABEL, link_markup

URL = "https://github.com/knnmelprop/YAADO/blob/main/YAADO_Core/modules/wind_tunnel/methods/su2/README.md#installing-su2"


def test_a_url_becomes_a_link_with_a_click_action() -> None:
    content = Content.from_markup(link_markup(f"SU2_CFD not found [PATH]. Installing SU2: {URL}."))
    assert content.plain == f"SU2_CFD not found [PATH]. Installing SU2: {LINK_LABEL}."
    styles = " ".join(str(span.style) for span in content.spans)
    assert f'link="{URL}"' in styles
    assert f"@click=app.open_link('{URL}')" in styles


def test_every_bracket_stays_text() -> None:
    text = "Gmsh does not load: [Errno 2] no file; use [bold] or [PATH]"
    assert Content.from_markup(link_markup(text)).plain == text
