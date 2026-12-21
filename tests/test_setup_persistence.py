"""Setup page choices survive a restart."""

from __future__ import annotations

from speakjet_duet.engine.controller import PerformanceEngineController
from speakjet_duet.models.capabilities import BackendMode
from speakjet_duet.models.project import create_starter_project
from speakjet_duet.ui import setup_view
from speakjet_duet.ui.setup_view import SetupDiagnosticsView


class _FakePort:
    def write(self, data: bytes) -> int:
        return len(data)

    def close(self) -> None:
        pass


def _make_view(qtbot):
    ctl = PerformanceEngineController(create_starter_project())
    ctl.hw_player._port_opener = lambda dev: _FakePort()
    view = SetupDiagnosticsView(ctl)
    qtbot.addWidget(view)
    view.restore_session()  # what the startup timer does
    return ctl, view


def _set_port(cmb, dev: str) -> None:
    cmb.setEditText(dev)


def test_board_settings_and_connection_come_back_after_restart(qtbot):
    ctl, view = _make_view(qtbot)
    view.chk_gpio.setChecked(False)
    _set_port(view.cmb_port_a, "/dev/ttyFAKEA")
    _set_port(view.cmb_port_b, "/dev/ttyFAKEB")
    view.spn_timing.setValue(1.15)
    view._toggle_connect()
    assert ctl.hw_player.connected
    assert ctl.backend_mode == BackendMode.HARDWARE_FINITE
    ctl.shutdown()  # app closes while connected

    ctl2, view2 = _make_view(qtbot)
    assert view2.spn_timing.value() == 1.15
    assert not view2.chk_gpio.isChecked()
    assert view2._settings_from_ui().voice_a_port == "/dev/ttyFAKEA"
    assert ctl2.hw_player.connected  # reconnected on its own
    assert ctl2.backend_mode == BackendMode.HARDWARE_FINITE
    ctl2.shutdown()


def test_disconnecting_means_no_auto_connect_next_time(qtbot):
    ctl, view = _make_view(qtbot)
    view.chk_gpio.setChecked(False)
    _set_port(view.cmb_port_a, "/dev/ttyFAKEA")
    _set_port(view.cmb_port_b, "/dev/ttyFAKEB")
    view._toggle_connect()
    view._toggle_connect()  # user presses Disconnect
    assert not ctl.hw_player.connected
    ctl.shutdown()

    ctl2, _view2 = _make_view(qtbot)
    assert not ctl2.hw_player.connected
    ctl2.shutdown()


def test_settings_go_to_the_isolated_file(isolated_app_settings):
    from pathlib import Path

    assert Path(setup_view._qsettings().fileName()) == Path(isolated_app_settings)
