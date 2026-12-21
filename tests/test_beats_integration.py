import wave

import numpy as np
import pytest

from speakjet_duet.audio.formant_synth import DuetSynthMixer
from speakjet_duet.audio.qt_output import _DuetsPCMStream
from speakjet_duet.audio.wav_export import export_preview_wav
from speakjet_duet.engine import beats
from speakjet_duet.hardware.planner import plan_hardware_performance
from speakjet_duet.models.project import VoiceId, create_starter_project

A, B = VoiceId.A, VoiceId.B


def duet():
    p = create_starter_project()
    p.tempo_bpm = 120
    p.loop.enabled = False
    for vid in (A, B):
        p.set_role(vid, 'beatbox')
    for row in p.active_pattern.rows:
        if row.sound == 'K':
            row.hits.add(1)
        if row.sound == 'P F' and row.chip == B:
            row.hits.add(0)
    return p


def test_manual_duration_samples():
    assert [beats.EFFECTS_BY_CODE[n].duration_ms for n in (200, 217, 228, 239, 250, 254)] == [80, 600, 270, 75, 95, 530]
    assert beats.estimate_beat_duration_ms(beats.compile_beat_expression("T S").components) == 90


def test_pattern_events_and_wrap():
    p = duet()
    events = beats.pattern_events(p)
    assert [(e.chip, e.step, e.delay_ms) for e in events] == [('B', 0, 0), ('A', 1, 0), ('B', 1, 44)]
    p.active_pattern.add_row(B, 'PISTOL').hits.add(15)
    assert beats.pattern_events(p)[0].skipped
    p.voice_a.solo = True
    assert [e.chip for e in beats.pattern_events(p)] == ['A']


def test_hardware_and_seek():
    p = duet()
    plan = plan_hardware_performance(p, 0, 960)
    assert [w.voice for w in plan.writes] == [B, A, B]
    assert [w.at_s for w in plan.writes] == pytest.approx([0, .115, .159])
    assert [w.payload[4:] for w in plan.writes] == [bytes([198,186]), bytes([194]), bytes([194])]
    assert plan.writes[0].payload[:4] == bytes([20,round(p.voice_b.preset.level*127),21,114])
    assert not plan_hardware_performance(p, 241, 960).writes
    assert len(plan_hardware_performance(p, 240, 960).writes) == 2
    p.set_role(A, 'sing')
    assert any(w.voice == A for w in plan_hardware_performance(p, 0, p.total_ticks()).writes)
    p.voice_b.muted = True
    assert all(w.voice == A for w in plan_hardware_performance(p, 0, p.total_ticks()).writes)


def pcm(path):
    with wave.open(str(path), 'rb') as f:
        return np.frombuffer(f.readframes(f.getnframes()), '<i2')


def test_wav_and_preview_frames(tmp_path):
    p = duet()
    def render():
        out = export_preview_wav(p, tmp_path/'beat.wav', 48000, True, end_tick=960)
        return pcm(out.stem_a_path), pcm(out.stem_b_path), pcm(out.stereo_path)
    a,b,mix = render()
    assert 6000 <= np.flatnonzero(a)[0] < 6025
    assert np.any(b[:6000]) and np.any(b[8112:10000])
    assert not np.any(a[9000:]) and not np.any(b[11000:])
    assert np.array_equal(mix, render()[2])
    p.voice_a.solo = True
    assert not np.any(render()[1])
    p.voice_a.solo = False
    stream = _DuetsPCMStream(DuetSynthMixer(48000), 48000)
    stream.start_transport(p, 0)
    assert [x[0] for x in stream.mixer.beats.pending] == [0, 6000, 8112] + [
        frame+96000*i for i in range(1,4) for frame in (0,6000,8112)]
    stream.readData(1024 * stream.bytes_per_frame)
    assert stream.mixer.peak_b > 0 and stream.mixer.peak_a == 0
    p.active_pattern.rows[2].hits.clear()
    stream.update_timeline(p)
    assert not any(e.chip == 'A' for _,e in stream.mixer.beats.pending)
    assert stream.mixer.beats.busy_ms()['B'] > 0
    stream.stop_transport()
    assert not stream.mixer.beats.pending and not stream.mixer.beats.busy_ms()


def test_pattern_snapshot_and_audition(qapp):
    from speakjet_duet.engine.controller import PerformanceEngineController
    from speakjet_duet.models.capabilities import BackendMode
    p = duet()
    p.set_role(A, "sing")
    c = PerformanceEngineController(p)
    original = p.to_dict()
    c.pattern_loop = False
    snap = c.transport_project()
    assert snap.total_ticks() == 3840 and not snap.loop.enabled
    assert all(w.voice == B for w in plan_hardware_performance(snap, 0).writes)
    c.pattern_loop = True
    assert c.transport_project().loop.end_tick == 3840
    assert p.to_dict() == original
    c.backend_mode = BackendMode.HARDWARE_FINITE
    assert not c.audition_beat(B, "K")[0]
    assert not c.audition_beat(B, "Fast")[0]
    c.shutdown()


def test_main_window_roles_undo_live(qtbot):
    from speakjet_duet.ui.main_window import MainWindow
    win = MainWindow()
    qtbot.addWidget(win)
    assert win.tabs.indexOf(win.beats_view) >= 0
    win._change_role("B", "beatbox")
    assert win.piano_roll_view.card_b.cmb_role.currentText() == "Beatbox"
    assert win.controller.live_note_on(B,48) == []
    win.controller.audition_syllable_token(B,0)
    assert not win.controller.audio_player._stream._live_actions
    win._undo()
    assert win.project.voice_b.role == 'sing'
    win._redo()
    assert win.project.voice_b.role == 'beatbox'
    win._change_role("A", "beatbox")
    assert 'Sing' in win.piano_roll_view.lock_hint.text()
    win.close()


def test_switch_while_singing_and_undo(qtbot, monkeypatch):
    from speakjet_duet.ui.main_window import MainWindow
    win = MainWindow()
    qtbot.addWidget(win)
    ctrl = win.controller
    actions = []
    monkeypatch.setattr(ctrl.audio_player, "send_live_actions", actions.extend)
    ctrl.audition_syllable_token(A, 0)
    assert len(actions) == 1
    ctrl.audio_player._stream.start_transport(win.project.clone_snapshot(), 300)
    assert ctrl.is_playing
    before = win.project.voice_a.to_dict()
    card = win.piano_roll_view.card_a
    card.cmb_role.setCurrentIndex(1)
    card.cmb_role.activated.emit(1)
    assert not ctrl.is_playing and win.beats_view.btn_role_a.isChecked()
    ctrl._handle_midi(1, "note_on", 52, 127)
    ctrl._handle_midi(1, "control_change", 7, 0)
    ctrl._handle_midi(1, "pitch_bend", 8000, 0)
    assert not ctrl.engine_a.active_phrase
    assert not [w for w in plan_hardware_performance(win.project, 300).writes if w.voice == A]
    win._undo()
    assert win.project.voice_a.to_dict() == before
    assert [w for w in plan_hardware_performance(win.project, 300).writes if w.voice == A]
    qtbot.wait(900)
    assert len(actions) == 1
    win.close()


def test_pattern_once_loop_and_nonzero_seam(qapp):
    from speakjet_duet.engine.controller import PerformanceEngineController
    p = duet()
    for tr in (p.voice_a, p.voice_b):
        tr.notes.clear()
    c = PerformanceEngineController(p)
    c.pattern_loop = False
    stream = _DuetsPCMStream(DuetSynthMixer(8000), 8000)
    stream.start_transport(c.transport_project(), 0)
    for _ in range(9):
        stream.readData(2000 * stream.bytes_per_frame)
    assert not stream.playing
    c.pattern_loop = True
    stream.start_transport(c.transport_project(), 0)
    for _ in range(9):
        stream.readData(2000 * stream.bytes_per_frame)
    assert stream.playing and stream.playhead_tick == 480
    stream.stop_transport()
    p.loop.enabled = True
    p.loop.start_tick, p.loop.end_tick = 240, 720
    p.active_pattern.add_row(A, 'PISTOL').hits.add(2)
    stream.start_transport(p, 240)
    stream.readData(2000 * stream.bytes_per_frame)
    stream.readData(1 * stream.bytes_per_frame)
    assert stream.playhead_tick == 240
    assert stream.mixer.beats.busy_ms()["A"] == pytest.approx(124.875)
    assert stream.mixer.beats.busy_ms()["B"] == pytest.approx(54.875)
    c.shutdown()


def test_builder_keyboard_cancel_and_restored_rows(qtbot):
    from speakjet_duet.ui.main_window import MainWindow
    from speakjet_duet.qt_compat import QtCore
    win = MainWindow()
    qtbot.addWidget(win)
    b = win.beats_view
    win.tabs.setCurrentWidget(b)
    win.show()
    b.btn_role_b.click()
    b.edit_expr.clear()
    b.edit_expr.setFocus()
    qtbot.keyClicks(b.edit_expr, 'Fast P F')
    assert b.edit_expr.text() == 'Fast P F'
    before = win.project.to_dict()
    b.btn_cancel.click()
    assert win.project.to_dict() == before
    b.edit_expr.setText("Fast P F")
    b.btn_add_row.click()
    assert win.project.active_pattern.rows[-1].sound.lower() == "fast p f"
    b._step_buttons[9, 2].click()
    assert win.project.active_pattern.rows[9].hits == {2}
    win._undo()
    assert not win.project.active_pattern.rows[9].hits
    win._redo()
    assert win.project.active_pattern.rows[9].hits == {2}
    b.btn_role_b.click()
    assert not b._step_buttons[9, 2].isEnabled()
    before = win.project.to_dict()
    qtbot.keyClick(b._step_buttons[9, 2], QtCore.Qt.Key.Key_Space)
    assert win.project.to_dict() == before
    assert not win.piano_roll_view.lock_hint.isVisibleTo(win.piano_roll_view)
    win.close()


def test_live_edit_preserves_pending_delayed_attack():
    p = duet()
    stream = _DuetsPCMStream(DuetSynthMixer(48000), 48000)
    stream.start_transport(p, 0)
    for _ in range(7):
        stream.readData(1000 * stream.bytes_per_frame)
    p.active_pattern.rows[0].hits.add(8)
    stream.update_timeline(p)
    assert any(frame == 8112 and event.chip == "B" for frame, event in stream.mixer.beats.pending)


def test_edit_does_not_retrigger_already_rendered_step():
    p = duet()
    stream = _DuetsPCMStream(DuetSynthMixer(48000), 48000)
    stream.start_transport(p, 0)
    stream.readData(stream.bytes_per_frame)
    stream.update_timeline(p)
    assert all(event.nominal_tick > 0 for _, event in stream.mixer.beats.pending)


def test_preview_clamps_subsample_effect_to_one_frame():
    from speakjet_duet.audio.beat_preview import BeatPreview
    from speakjet_duet.lyrics.beat_sounds import compile_sound

    preview = BeatPreview(1)
    preview.trigger("A", compile_sound("PISTOL").components, 114)
    assert len(preview.active["A"]) == 1


def test_board_fixture_and_loop_availability(tmp_path):
    from pathlib import Path
    from speakjet_duet.models.project import load_project, save_project_atomic
    p = load_project(Path(__file__).resolve().parents[1]/"docs"/"Beats-Check.sjduet")
    assert len(p.patterns) == 3
    for pat in p.patterns:
        p.active_pattern_id = pat.id
        writes = plan_hardware_performance(p, 0, pat.steps*240).writes
        if pat.name == "Timing":
            assert [w.voice for w in writes] == [A]*4 + [B]*4
            assert [list(w.payload[4:]) for w in writes] == [[198,186],[7,198,186],[252],[253]]*2
        if pat.name == "Overlap":
            loop = plan_hardware_performance(p, 0, 3840, busy_ms={"A": 125})
            assert not any(w.voice == A and w.at_s == 0 for w in loop.writes)
            assert [w.at_s for w in loop.writes][:3] == pytest.approx([0, .115, .159])
    for singer, beat in ((A,B), (B,A)):
        p.set_role(singer, "sing")
        p.set_role(beat, "beatbox")
        q = load_project(save_project_atomic(p, tmp_path / f"{singer.value}.sjduet"))
        writes = plan_hardware_performance(q, 0, 3840).writes
        assert {w.voice for w in writes if w.beat} == {beat}
        assert {w.voice for w in writes if not w.beat} == {singer}


def test_bad_id_and_locked_pattern_trim(qtbot):
    from speakjet_duet.models.project import Project
    from speakjet_duet.ui.beats_view import BeatsView
    p = duet()
    raw = p.to_dict()
    raw['active_pattern_id'] = ""
    with pytest.raises(ValueError):
        Project.from_dict(raw)
    p.active_pattern.resize(32)
    p.active_pattern.rows[0].hits.add(25)
    p.set_role(A, "sing")
    view = BeatsView(p, lambda label: None)
    qtbot.addWidget(view)
    assert not view.combo_steps.isEnabled()
    assert p.active_pattern.rows[0].hits == {25}
