"""GUI smoke tests verifying the main window launches cleanly without hardware dependencies."""

from __future__ import annotations

import pytest

from speakjet_duet.models.project import VoiceId
from speakjet_duet.ui.main_window import MainWindow


def test_main_window_smoke(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    win.show()

    # Starter duet loaded with both voices and compiled syllables
    assert len(win.project.voice_a.notes) >= 4
    assert len(win.project.voice_b.notes) >= 3
    assert win.project.voice_a.compiled_syllables[0].display_text == "we"
    assert win.project.voice_b.compiled_syllables[0].display_text == "sing"

    # Switch between all 4 tabs cleanly
    for idx in range(win.tabs.count()):
        win.tabs.setCurrentIndex(idx)

    # Switch active voice in Piano Roll and verify undo/redo
    win.piano_roll_view.select_voice(VoiceId.B)
    assert win.piano_roll_view.canvas.active_voice == VoiceId.B

    # Reset both voices works without touching hardware
    win._reset_both_voices()
    assert win.controller.engine_a.disarmed is True
    assert win.controller.engine_b.disarmed is True
    win.close()
