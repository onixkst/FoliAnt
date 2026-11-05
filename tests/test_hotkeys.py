"""Горячие клавиши: проверка назначений и сохранение в настройках."""
from __future__ import annotations

import pytest

from app.core import hotkeys as hk


def test_defaults_are_valid_and_complete():
    assert hk.validate({}) == hk.DEFAULTS and set(hk.DEFAULTS) == set(hk.ACTIONS)


def test_custom_combos_are_accepted_and_merged_with_defaults():
    out = hk.validate({"nav.palette": "Ctrl+Shift+P", "search.run": "F5", "ui.close": ""})
    assert out == {"nav.palette": "Ctrl+Shift+P", "search.run": "F5", "ui.close": ""}


@pytest.mark.parametrize("bad", [{"nav.palette": "K"}, {"nav.palette": "Ctrl+"}, {"nav.palette": "Ctrl+Ctrl+K"}, {"x": "Ctrl+K"},
                                 {"nav.palette": 5}, {"nav.palette": "Ctrl+Enter"}, "Ctrl+K", {"search.run": "Win+K"}])
def test_invalid_combos_are_rejected(bad):
    with pytest.raises(ValueError):
        hk.validate(bad)


def test_setting_roundtrip_through_api(client):
    r = client.put("/api/settings", json={"values": {"ui.hotkeys": {"nav.palette": "Ctrl+J"}}})
    assert r.status_code == 200
    assert client.get("/api/settings").json()["values"]["ui.hotkeys"]["nav.palette"] == "Ctrl+J"
    assert client.put("/api/settings", json={"values": {"ui.hotkeys": {"nav.palette": "J"}}}).status_code == 422
