"""Standard piano-roll mouse/keyboard interactions (marquee, double-click add, drag, copy, erase)."""

from __future__ import annotations

import pytest

pytest.importorskip("pytestqt")

from speakjet_duet.models.project import NoteEvent, VoiceId, create_starter_project  # noqa: E402
from speakjet_duet.qt_compat import QtCore  # noqa: E402
from speakjet_duet.ui.piano_roll import PianoRollView  # noqa: E402

Qt = QtCore.Qt
PPQ = create_starter_project().ppq


def T(ticks_at_480: int) -> int:
    """Tick values below are written for 480 PPQ; scale to the project's PPQ."""
    return ticks_at_480 * PPQ // 480


def _view(qtbot):
    project = create_starter_project()
    tr = project.track(VoiceId.A)
    tr.notes = [
        NoteEvent("A_1", VoiceId.A, 48, 0, T(480), 100, 1),
        NoteEvent("A_2", VoiceId.A, 50, T(480), T(480), 100, 2),
        NoteEvent("A_3", VoiceId.A, 52, T(1920), T(480), 100, 3),
    ]
    undo_labels = []
    view = PianoRollView(project, on_before_edit=undo_labels.append)
    qtbot.addWidget(view)
    view.resize(1200, 700)
    view.show()
    view.canvas.snap_ticks = T(240)
    view.canvas.refresh_assignments()
    return view, view.canvas, tr, undo_labels


def _center(canvas, note_id):
    n = next(n for n in canvas.project.track(canvas.active_voice).notes if n.note_id == note_id)
    return canvas._note_rect(n).center().toPoint()


def _drag(qtbot, canvas, start, end, mods=Qt.KeyboardModifier.NoModifier, button=Qt.MouseButton.LeftButton):
    qtbot.mousePress(canvas, button, mods, start)
    # Intermediate move so the jitter threshold is crossed like a real drag.
    mid = QtCore.QPoint((start.x() + end.x()) // 2, (start.y() + end.y()) // 2)
    for p in (mid, end):
        qtbot.mouseMove(canvas, p)
    qtbot.mouseRelease(canvas, button, mods, end)


def _grid_pt(canvas, tick, pitch):
    return QtCore.QPoint(int(canvas._tick_to_x(tick)) + 3, canvas._pitch_to_y(pitch) + canvas.row_height // 2)


def test_default_tool_is_select_and_drag_marquees(qtbot):
    view, canvas, tr, undo = _view(qtbot)
    assert canvas.tool == "select"
    start = _grid_pt(canvas, 0, 53)
    end = _grid_pt(canvas, T(900), 47)
    _drag(qtbot, canvas, start, end)
    assert canvas.selected_ids == {"A_1", "A_2"}
    assert len(tr.notes) == 3  # marquee never draws
    assert undo == []


def test_click_empty_clears_and_shift_marquee_adds(qtbot):
    view, canvas, tr, undo = _view(qtbot)
    canvas.selected_ids = {"A_3"}
    _drag(qtbot, canvas, _grid_pt(canvas, 0, 53), _grid_pt(canvas, T(300), 47), mods=Qt.KeyboardModifier.ShiftModifier)
    assert canvas.selected_ids == {"A_1", "A_3"}
    qtbot.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=_grid_pt(canvas, T(3000), 40))
    assert canvas.selected_ids == set()


def test_double_click_empty_adds_note(qtbot):
    view, canvas, tr, undo = _view(qtbot)
    qtbot.mouseDClick(canvas, Qt.MouseButton.LeftButton, pos=_grid_pt(canvas, T(2880), 45))
    qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=_grid_pt(canvas, T(2880), 45))
    assert len(tr.notes) == 4
    new = [n for n in tr.notes if n.note_id not in ("A_1", "A_2", "A_3")][0]
    assert new.pitch == 45 and new.start_tick == T(2880)


def test_draw_tool_click_draws(qtbot):
    view, canvas, tr, undo = _view(qtbot)
    canvas.set_tool("draw")
    assert view.btn_tool_draw.isChecked()
    qtbot.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=_grid_pt(canvas, T(2880), 45))
    assert len(tr.notes) == 4


def test_drag_moves_selection_preserving_offsets(qtbot):
    view, canvas, tr, undo = _view(qtbot)
    tr.notes[1].start_tick = T(480) + 20  # off-grid note must keep its offset
    canvas.selected_ids = {"A_1", "A_2"}
    start = _center(canvas, "A_1")
    end = QtCore.QPoint(start.x() + int(canvas.pixels_per_beat), start.y() - 2 * canvas.row_height)
    _drag(qtbot, canvas, start, end)
    by_id = {n.note_id: n for n in tr.notes}
    assert by_id["A_1"].start_tick == T(480) and by_id["A_1"].pitch == 50
    assert by_id["A_2"].start_tick == T(960) + 20 and by_id["A_2"].pitch == 52
    assert undo == ["Move notes"]


def test_click_on_note_without_drag_does_not_move_it(qtbot):
    view, canvas, tr, undo = _view(qtbot)
    tr.notes[1].start_tick = T(480) + 20
    p = _center(canvas, "A_2")
    qtbot.mousePress(canvas, Qt.MouseButton.LeftButton, pos=p)
    qtbot.mouseMove(canvas, QtCore.QPoint(p.x() + 1, p.y()))
    qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QtCore.QPoint(p.x() + 1, p.y()))
    assert tr.notes[1].start_tick == T(480) + 20
    assert canvas.selected_ids == {"A_2"}
    assert undo == []


def test_alt_drag_copies(qtbot):
    view, canvas, tr, undo = _view(qtbot)
    start = _center(canvas, "A_3")
    end = QtCore.QPoint(start.x() + int(canvas.pixels_per_beat * 2), start.y())
    _drag(qtbot, canvas, start, end, mods=Qt.KeyboardModifier.AltModifier)
    assert len(tr.notes) == 4
    assert next(n for n in tr.notes if n.note_id == "A_3").start_tick == T(1920)
    copy = [n for n in tr.notes if n.note_id not in ("A_1", "A_2", "A_3")][0]
    assert copy.start_tick == T(2880) and canvas.selected_ids == {copy.note_id}


def test_right_drag_erases(qtbot):
    view, canvas, tr, undo = _view(qtbot)
    _drag(qtbot, canvas, _center(canvas, "A_1"), _center(canvas, "A_2"), button=Qt.MouseButton.RightButton)
    assert [n.note_id for n in tr.notes] == ["A_3"]
    assert undo == ["Delete notes"]


def test_left_edge_resize_keeps_end(qtbot):
    view, canvas, tr, undo = _view(qtbot)
    r = canvas._note_rect(tr.notes[2])
    start = QtCore.QPoint(int(r.left()) + 2, int(r.center().y()))
    end = QtCore.QPoint(start.x() + int(canvas.pixels_per_beat / 2), start.y())
    _drag(qtbot, canvas, start, end)
    n = tr.notes[2]
    assert n.start_tick == T(2160) and n.end_tick == T(2400)


def test_keyboard_nudge_cut_paste(qtbot):
    view, canvas, tr, undo = _view(qtbot)
    canvas.setFocus()
    canvas.selected_ids = {"A_1"}
    qtbot.keyClick(canvas, Qt.Key.Key_Right)
    assert tr.notes[0].start_tick == T(240)
    qtbot.keyClick(canvas, Qt.Key.Key_X, Qt.KeyboardModifier.ControlModifier)
    assert "A_1" not in {n.note_id for n in tr.notes}
    qtbot.keyClick(canvas, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert len(tr.notes) == 3
    qtbot.keyClick(canvas, Qt.Key.Key_B)
    assert canvas.tool == "draw"


def test_marquee_box_is_translucent(qtbot):
    """The selection box must show the grid through it, not the last note's solid colour."""
    view, canvas, tr, undo = _view(qtbot)
    start = _grid_pt(canvas, T(2880), 44)
    end = _grid_pt(canvas, T(3840), 40)
    probe = QtCore.QPoint((start.x() + end.x()) // 2, (start.y() + end.y()) // 2)
    before = canvas.grab().toImage().pixelColor(probe)

    qtbot.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    qtbot.mouseMove(canvas, probe)
    qtbot.mouseMove(canvas, end)
    assert canvas._drag_mode == "marquee"
    during = canvas.grab().toImage().pixelColor(probe)
    qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)

    # A light teal tint over the grid: each channel moves only a little.
    for a, b in ((before.red(), during.red()), (before.green(), during.green()), (before.blue(), during.blue())):
        assert abs(a - b) < 60, (before.name(), during.name())
    assert during.green() > before.green()  # but it is visibly tinted
