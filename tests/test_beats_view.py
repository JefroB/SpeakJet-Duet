"""Qt GUI tests for BeatsView covering Sound Builder, audition, and 16/32-step grid.

Covers `.kiro/specs/beats/tasks.md` items 2.3 and 3.2.
"""

from __future__ import annotations

from speakjet_duet.ui.beats_view import BeatsView
from speakjet_duet.models.project import Project, VoiceId


def make_view():
    project = Project()
    project.set_role(VoiceId.B, "beatbox")
    return BeatsView(project, lambda _: None)


def test_builder_audition_fake_ports_and_invalid_zero_writes(qtbot):
    writes = []

    def fake_audition(chip: str, payload: bytes, speed: int):
        writes.append((chip, payload, speed))
        return True, f"Sent {len(payload)} bytes to {chip}"

    from speakjet_duet.lyrics.beat_sounds import compile_sound
    view = make_view()
    view.audition_requested.connect(lambda chip, text: fake_audition(chip, compile_sound(text).payload, 114))
    qtbot.addWidget(view)

    view.edit_expr.setText("Fast P F")
    view.btn_audition_a.click()
    view.btn_audition_b.click()
    assert len(writes) == 2
    assert writes[0] == ("A", bytes((7, 198, 186)), 114)
    assert writes[1] == ("B", bytes((7, 198, 186)), 114)

    # Invalid input must produce zero writes and disable Add as row
    view.edit_expr.setText("Fast")
    assert not view.btn_add_row.isEnabled()
    view.btn_audition_b.click()
    assert len(writes) == 2


def test_add_as_row_and_effect_nickname_rename(qtbot):
    view = make_view()
    qtbot.addWidget(view)
    initial_rows = len(view.active_pattern.rows)

    view.set_effect_nickname(203, "laser")
    assert view.effect_nicknames[203] == "laser"

    view.edit_expr.setText("laser")
    assert view.btn_add_row.isEnabled()
    added = view.add_builder_as_row()
    assert added is not None
    assert len(view.active_pattern.rows) == initial_rows + 1
    assert added.sound == "R3"
    view.set_effect_nickname(203, "zap")
    assert added.sound == "R3"


def test_grid_16_32_steps_monophonic_lock_and_delay_warning(qtbot):
    view = make_view()
    qtbot.addWidget(view)
    view.resize(1280, 720)
    view.show()

    # Switch to 32 steps and back to 16
    view.combo_steps.setCurrentText("32")
    assert view.active_pattern.steps == 32
    view.combo_steps.setCurrentText("16")
    assert view.active_pattern.steps == 16

    # Starter row 3 is "P F" (169 ms) on B; row 2 is "K" on B.
    # Clicking step 0 on row 3, then step 1 on row 2 -> delayed (+44 ms) on step 1
    view._step_buttons[(3, 0)].click()
    view._step_buttons[(2, 1)].click()
    assert view._last_events[("B", 1)].status == "delayed"

    # Clicking step 0 on row 0 ("B") replaces row 3 on chip B step 0 (monophonic)
    view._step_buttons[(0, 0)].click()
    assert view.active_pattern.rows[0].hits == {0} and not view.active_pattern.rows[3].hits

    # Locking chip B (Sing) rejects edits on B's rows
    view.project.set_role("B", "sing")
    view.set_project(view.project)
    assert not view._step_buttons[(0, 0)].isEnabled()
    before_hits = view.active_pattern.to_dict()
    view._on_step_clicked(0, 0)
    assert view.active_pattern.to_dict() == before_hits


def test_resize_cancel_and_reassign(qtbot, monkeypatch):
    from speakjet_duet.qt_compat import QtWidgets
    view = make_view()
    qtbot.addWidget(view)
    view.project.set_role("A", "beatbox")
    view.set_project(view.project)
    view.combo_steps.setCurrentText("32")
    row = view.active_pattern.rows[0]
    view._step_buttons[0, 24].click()
    view._move(row)
    assert row.chip == VoiceId.A and row.hits == {24}
    view._mute(row)
    assert row.muted and not view._last_events
    msg = QtWidgets.QMessageBox
    monkeypatch.setattr(msg, "question", lambda *a, **kw: msg.StandardButton.No)
    view.combo_steps.setCurrentText("16")
    assert view.combo_steps.currentText() == "32" and row.hits == {24}
    view._remove(row)
    assert row in view.active_pattern.rows
    monkeypatch.setattr(msg, "question", lambda *a, **kw: msg.StandardButton.Yes)
    view.combo_steps.setCurrentText("16")
    assert not row.hits
    view._remove(row)
    assert row not in view.active_pattern.rows


def test_builder_prefix_and_grid_timing(qtbot):
    view = make_view()
    qtbot.addWidget(view)
    view.edit_expr.setText("P F")
    view._insert_builder_token("Fast")
    assert view.edit_expr.text() == "Fast P F"
    view._step_buttons[3, 0].click()
    view._step_buttons[2, 1].click()
    button = view._step_buttons[2, 1]
    assert button.text() == "!" and "+44.0 ms" in button.toolTip()
    assert view._step_buttons[3, 1].tail
    view.project.tempo_bpm = 80
    view.refresh_timing()
    assert button.text() != "!" and not view._step_buttons[3, 1].tail
    view.project.tempo_bpm = 120
    view._step_buttons[7, 0].click()
    assert "skipped" in button.toolTip()


def test_song_open_has_visible_starter_choices_and_no_hits(qtbot):
    p = Project()
    view = BeatsView(p, lambda _: None)
    qtbot.addWidget(view)
    assert view.grid.rowCount() >= 9
    assert all(not cell.isEnabled() for cell in view._step_buttons.values())
    assert not view.btn_add_row.isEnabled()
    assert p.active_pattern.rows == [] and not view._last_events
