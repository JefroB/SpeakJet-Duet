"""Shared test setup."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def isolated_app_settings(tmp_path, monkeypatch):
    """Keep tests from reading or writing the real saved app settings."""
    from speakjet_duet.qt_compat import QtCore
    from speakjet_duet.ui import setup_view

    ini = str(tmp_path / "settings.ini")
    monkeypatch.setattr(setup_view, "_qsettings", lambda: QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat))
    return ini
