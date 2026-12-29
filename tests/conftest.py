"""Tests never touch the real ~/.observatory."""

from pathlib import Path

import pytest

from observatory.web import workspace as ws


@pytest.fixture(autouse=True)
def observatory_home(tmp_path_factory: pytest.TempPathFactory,
                     monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path_factory.mktemp("home") / ".observatory"
    monkeypatch.setattr(ws, "HOME", home)
    return home
