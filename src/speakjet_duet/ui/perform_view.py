"""Perform view: two voice strips, live lyric cursors, on-screen keyboard, and computer-keyboard play mode."""

from __future__ import annotations

import copy
from typing import Dict, Optional

from speakjet_duet.engine.controller import PerformanceEngineController
from speakjet_duet.models.pitch import BASELINE_MAX_MIDI, BASELINE_MIN_MIDI, midi_note_name, resolve_pitch
from speakjet_duet.models.project import (
    BUILTIN_PRESETS,
    ArticulationMode,
    Project,
    ReleasePolicy,
    VoiceId,
    all_available_presets,
)
from speakjet_duet.qt_compat import QtCore, QtGui, QtWidgets, Signal


class OnScreenKeyboard(QtWidgets.QWidget):
    """Interactive on-screen keyboard (C1..C4) with unsupported range shading."""

    note_pressed = Signal(int)
    note_released = Signal(int)

    def __init__(self, start_note: int = 24, end_note: int = 60, parent=None) -> None:
        super().__init__(parent)
        self.start_note = start_note
        self.end_note = end_note
        self.transpose = 0
        self.tuning_a4_hz = 440.0
        self._pressed_note: Optional[int] = None
        self.setMinimumHeight(86)
        self.setMaximumHeight(110)

    def _white_notes(self):
        return [n for n in range(self.start_note, self.end_note + 1) if (n % 12) not in (1, 3, 6, 8, 10)]

    def _key_rects(self):
        whites = self._white_notes()
        if not whites:
            return [], []
        w_width = self.width() / float(len(whites))
        white_rects = []
        white_x: Dict[int, float] = {}
        for i, n in enumerate(whites):
            x = i * w_width
            white_x[n] = x
            white_rects.append((n, QtCore.QRectF(x, 0, w_width - 1, self.height() - 1)))

        black_rects = []
        for n in range(self.start_note, self.end_note + 1):
            if (n % 12) in (1, 3, 6, 8, 10):
                prev_w = n - 1
                if prev_w in white_x:
                    bx = white_x[prev_w] + w_width * 0.65
                    black_rects.append((n, QtCore.QRectF(bx, 0, w_width * 0.68, self.height() * 0.60)))
        return white_rects, black_rects

    def _hit_note(self, pos: QtCore.QPointF) -> Optional[int]:
        white_rects, black_rects = self._key_rects()
        for n, r in black_rects:
            if r.contains(pos):
                return n
        for n, r in white_rects:
            if r.contains(pos):
                return n
        return None

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        note = self._hit_note(event.position())
        if note is not None:
            self._pressed_note = note
            self.note_pressed.emit(note)
            self.update()

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._pressed_note is not None:
            n = self._pressed_note
            self._pressed_note = None
            self.note_released.emit(n)
            self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        white_rects, black_rects = self._key_rects()
        for n, r in white_rects:
            res = resolve_pitch(n, transpose=self.transpose, tuning_a4_hz=self.tuning_a4_hz)
            if self._pressed_note == n:
                col = QtGui.QColor("#14b8a6")
            elif not res.supported:
                col = QtGui.QColor("#4b3c40")
            else:
                col = QtGui.QColor("#e2e8f0")
            p.fillRect(r, col)
            p.setPen(QtGui.QColor("#1e293b"))
            p.drawRect(r)
            if (n % 12) == 0:
                p.setPen(QtGui.QColor("#0f172a") if res.supported else QtGui.QColor("#cbd5e1"))
                p.drawText(r.adjusted(2, 0, -2, -4), QtCore.Qt.AlignmentFlag.AlignBottom | QtCore.Qt.AlignmentFlag.AlignHCenter, midi_note_name(n))

        for n, r in black_rects:
            res = resolve_pitch(n, transpose=self.transpose, tuning_a4_hz=self.tuning_a4_hz)
            if self._pressed_note == n:
                col = QtGui.QColor("#0d9488")
            elif not res.supported:
                col = QtGui.QColor("#332327")
            else:
                col = QtGui.QColor("#1e242c")
            p.fillRect(r, col)
            p.setPen(QtGui.QColor("#0b0f14"))
            p.drawRect(r)


class VoiceStripWidget(QtWidgets.QFrame):
    """Performance strip for Voice A or Voice B."""

    settings_changed = Signal()
    edit_preset_requested = Signal(str)

    def __init__(self, voice_id: VoiceId, controller: PerformanceEngineController, parent=None) -> None:
        super().__init__(parent)
        self.voice_id = voice_id
        self.controller = controller
        self._syncing = False
        self.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)

        accent = "#128c7e" if voice_id == VoiceId.A else "#b87424"
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(8)

        # Colored header
        hdr = QtWidgets.QFrame()
        hdr.setStyleSheet(f"background-color: {accent}; border-top-left-radius: 4px; border-top-right-radius: 4px;")
        hl = QtWidgets.QHBoxLayout(hdr)
        hl.setContentsMargins(10, 6, 10, 6)
        title = QtWidgets.QLabel(f"VOICE {voice_id.value}")
        title.setStyleSheet("font-weight: bold; color: #ffffff; font-size: 13px;")
        self.lbl_ch = QtWidgets.QLabel("Channel 1" if voice_id == VoiceId.A else "Channel 2")
        self.lbl_ch.setStyleSheet("color: #f1f5f9;")
        hl.addWidget(title)
        hl.addStretch(1)
        hl.addWidget(self.lbl_ch)
        layout.addWidget(hdr)

        body = QtWidgets.QGridLayout()
        body.setContentsMargins(10, 4, 10, 4)
        body.setSpacing(6)

        # Row 0: Preset + Edit button
        body.addWidget(QtWidgets.QLabel("Preset:"), 0, 0)
        preset_row = QtWidgets.QHBoxLayout()
        self.cmb_preset = QtWidgets.QComboBox()
        self.cmb_preset.addItems(list(all_available_presets(controller.project).keys()))
        self.cmb_preset.currentTextChanged.connect(self._on_preset_changed)
        btn_edit_p = QtWidgets.QPushButton("Edit / Save...")
        btn_edit_p.clicked.connect(lambda: self.edit_preset_requested.emit(self.voice_id.value))
        preset_row.addWidget(self.cmb_preset, 1)
        preset_row.addWidget(btn_edit_p)
        body.addLayout(preset_row, 0, 1, 1, 2)

        # Row 1: MIDI Channel & Transpose
        body.addWidget(QtWidgets.QLabel("MIDI Ch:"), 1, 0)
        self.spin_ch = QtWidgets.QSpinBox()
        self.spin_ch.setRange(1, 16)
        self.spin_ch.valueChanged.connect(self._on_param_changed)
        body.addWidget(self.spin_ch, 1, 1)

        tr_row = QtWidgets.QHBoxLayout()
        tr_row.addWidget(QtWidgets.QLabel("Transp:"))
        self.spin_transpose = QtWidgets.QSpinBox()
        self.spin_transpose.setRange(-24, 24)
        self.spin_transpose.valueChanged.connect(self._on_param_changed)
        tr_row.addWidget(self.spin_transpose)
        body.addLayout(tr_row, 1, 2)

        # Row 2: Articulation mode
        body.addWidget(QtWidgets.QLabel("Articulation:"), 2, 0)
        self.cmb_artic = QtWidgets.QComboBox()
        self.cmb_artic.addItem("Automatic legato", ArticulationMode.AUTOMATIC_LEGATO.value)
        self.cmb_artic.addItem("Every note", ArticulationMode.EVERY_NOTE.value)
        self.cmb_artic.addItem("Repeat syllable", ArticulationMode.REPEAT_SYLLABLE.value)
        self.cmb_artic.currentIndexChanged.connect(self._on_param_changed)
        body.addWidget(self.cmb_artic, 2, 1, 1, 2)

        # Row 3: Release policy
        body.addWidget(QtWidgets.QLabel("Release:"), 3, 0)
        self.cmb_release = QtWidgets.QComboBox()
        self.cmb_release.addItem("Articulated release", ReleasePolicy.ARTICULATED_RELEASE.value)
        self.cmb_release.addItem("Hard gate", ReleasePolicy.HARD_GATE.value)
        self.cmb_release.currentIndexChanged.connect(self._on_param_changed)
        body.addWidget(self.cmb_release, 3, 1, 1, 2)

        # Row 4: Preview Level & Pan
        body.addWidget(QtWidgets.QLabel("Preview Vol:"), 4, 0)
        self.sld_level = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sld_level.setRange(0, 100)
        self.sld_level.valueChanged.connect(self._on_param_changed)
        body.addWidget(self.sld_level, 4, 1, 1, 2)

        body.addWidget(QtWidgets.QLabel("Preview Pan:"), 5, 0)
        self.sld_pan = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sld_pan.setRange(-100, 100)
        self.sld_pan.valueChanged.connect(self._on_param_changed)
        body.addWidget(self.sld_pan, 5, 1, 1, 2)

        # Row 6: Mute / Solo / Lyric Loop / Timeline enable
        btn_row = QtWidgets.QHBoxLayout()
        self.btn_mute = QtWidgets.QPushButton("M")
        self.btn_mute.setCheckable(True)
        self.btn_mute.setFixedWidth(34)
        self.btn_mute.toggled.connect(self._on_param_changed)
        self.btn_solo = QtWidgets.QPushButton("S")
        self.btn_solo.setCheckable(True)
        self.btn_solo.setFixedWidth(34)
        self.btn_solo.toggled.connect(self._on_param_changed)
        self.chk_loop = QtWidgets.QCheckBox("Loop lyrics in song")
        self.chk_loop.setToolTip(
            "Playing live (on-screen keys or MIDI) always starts over at the first syllable after the last one. "
            "This option is for the song: tick it to have notes past the end of the lyrics start the lyrics again."
        )
        self.chk_loop.toggled.connect(self._on_param_changed)
        btn_row.addWidget(self.btn_mute)
        btn_row.addWidget(self.btn_solo)
        btn_row.addWidget(self.chk_loop)
        btn_row.addStretch(1)
        body.addLayout(btn_row, 6, 0, 1, 3)

        # Row 7: Current / Next syllable & cursor actions
        self.lbl_now = QtWidgets.QLabel("Now: —")
        self.lbl_now.setStyleSheet("font-weight: bold; font-size: 13px; color: #f8fafc;")
        self.lbl_next = QtWidgets.QLabel("Next: —")
        self.lbl_next.setStyleSheet("color: #cbd5e1;")
        body.addWidget(self.lbl_now, 7, 0, 1, 2)
        body.addWidget(self.lbl_next, 7, 2)

        act_row = QtWidgets.QHBoxLayout()
        btn_rew = QtWidgets.QPushButton("Rewind")
        btn_rew.clicked.connect(self._on_rewind)
        btn_aud = QtWidgets.QPushButton("Audition Next")
        btn_aud.clicked.connect(self._on_audition)
        btn_stop = QtWidgets.QPushButton("Stop Voice")
        btn_stop.clicked.connect(lambda: self.controller.audio_player.stop_single_voice(self.voice_id))
        act_row.addWidget(btn_rew)
        act_row.addWidget(btn_aud)
        act_row.addWidget(btn_stop)
        body.addLayout(act_row, 8, 0, 1, 3)

        # Preview meter
        self.meter = QtWidgets.QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(10)
        body.addWidget(QtWidgets.QLabel("Preview PCM:"), 9, 0)
        body.addWidget(self.meter, 9, 1, 1, 2)

        layout.addLayout(body)
        self.refresh_from_project()

    def refresh_from_project(self) -> None:
        self._syncing = True
        tr = self.controller.project.track(self.voice_id)
        self.lbl_ch.setText(f"Channel {tr.midi_channel}")
        presets = all_available_presets(self.controller.project)
        self.cmb_preset.clear()
        self.cmb_preset.addItems(list(presets.keys()))
        if tr.preset.name not in presets:
            self.cmb_preset.addItem(tr.preset.name)
        self.cmb_preset.setCurrentText(tr.preset.name)
        self.spin_ch.setValue(tr.midi_channel)
        self.spin_transpose.setValue(tr.transpose)
        idx_a = self.cmb_artic.findData(tr.articulation_mode.value)
        if idx_a >= 0:
            self.cmb_artic.setCurrentIndex(idx_a)
        idx_r = self.cmb_release.findData(tr.release_policy.value)
        if idx_r >= 0:
            self.cmb_release.setCurrentIndex(idx_r)
        self.sld_level.setValue(int(round(tr.preview_level * 100)))
        self.sld_pan.setValue(int(round(tr.preview_pan * 100)))
        self.btn_mute.setChecked(tr.muted)
        self.btn_solo.setChecked(tr.solo)
        self.chk_loop.setChecked(tr.lyric_loop)
        self._syncing = False
        self.refresh_live_status()

    def refresh_live_status(self) -> None:
        eng = self.controller.engine_a if self.voice_id == VoiceId.A else self.controller.engine_b
        tr = self.controller.project.track(self.voice_id)
        now_txt = eng.active_phrase.token.display_text if eng.active_phrase else (
            tr.compiled_syllables[eng.last_admitted_token_index].display_text
            if eng.last_admitted_token_index is not None and eng.last_admitted_token_index < len(tr.compiled_syllables)
            else "—"
        )
        if eng.cursor < len(tr.compiled_syllables):
            next_txt = tr.compiled_syllables[eng.cursor].display_text
        elif (tr.lyric_loop or eng.live) and tr.compiled_syllables:
            next_txt = tr.compiled_syllables[0].display_text
        else:
            next_txt = "End of script"
        self.lbl_now.setText(f"Now: {now_txt}")
        self.lbl_next.setText(f"Next: {next_txt}")

        pa, pb, _ = self.controller.audio_player.peaks
        peak = pa if self.voice_id == VoiceId.A else pb
        self.meter.setValue(min(100, int(round(peak * 100))))

    def _on_preset_changed(self, name: str) -> None:
        presets = all_available_presets(self.controller.project)
        if self._syncing or name not in presets:
            return
        tr = self.controller.project.track(self.voice_id)
        tr.preset = copy.deepcopy(presets[name])
        self.controller.sync_project_settings()
        self.settings_changed.emit()

    def _on_param_changed(self) -> None:
        if self._syncing:
            return
        tr = self.controller.project.track(self.voice_id)
        tr.midi_channel = self.spin_ch.value()
        tr.transpose = self.spin_transpose.value()
        tr.articulation_mode = ArticulationMode(self.cmb_artic.currentData())
        tr.release_policy = ReleasePolicy(self.cmb_release.currentData())
        tr.preview_level = self.sld_level.value() / 100.0
        tr.preview_pan = self.sld_pan.value() / 100.0
        tr.muted = self.btn_mute.isChecked()
        tr.solo = self.btn_solo.isChecked()
        tr.lyric_loop = self.chk_loop.isChecked()
        self.lbl_ch.setText(f"Channel {tr.midi_channel}")
        self.controller.sync_project_settings()
        self.settings_changed.emit()

    def _on_rewind(self) -> None:
        eng = self.controller.engine_a if self.voice_id == VoiceId.A else self.controller.engine_b
        eng.rewind(0)
        self.refresh_live_status()

    def _on_audition(self) -> None:
        eng = self.controller.engine_a if self.voice_id == VoiceId.A else self.controller.engine_b
        tr = self.controller.project.track(self.voice_id)
        if not tr.compiled_syllables:
            return
        idx = eng.cursor if eng.cursor < len(tr.compiled_syllables) else 0
        self.controller.audition_syllable_token(self.voice_id, idx, pitch=48 if self.voice_id == VoiceId.A else 55)


class PerformView(QtWidgets.QWidget):
    """Perform tab with Voice A and Voice B strips plus an on-screen audition keyboard."""

    settings_changed = Signal()
    edit_preset_requested = Signal(str)

    def __init__(self, controller: PerformanceEngineController, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        strips = QtWidgets.QHBoxLayout()
        self.strip_a = VoiceStripWidget(VoiceId.A, controller, self)
        self.strip_b = VoiceStripWidget(VoiceId.B, controller, self)
        self.strip_a.settings_changed.connect(self.settings_changed.emit)
        self.strip_b.settings_changed.connect(self.settings_changed.emit)
        self.strip_a.edit_preset_requested.connect(self.edit_preset_requested.emit)
        self.strip_b.edit_preset_requested.connect(self.edit_preset_requested.emit)
        strips.addWidget(self.strip_a, 1)
        strips.addWidget(self.strip_b, 1)
        layout.addLayout(strips, 1)

        # On-screen keyboard controls
        kb_bar = QtWidgets.QHBoxLayout()
        kb_bar.addWidget(QtWidgets.QLabel("On-Screen Keyboard Target:"))
        self.cmb_kb_voice = QtWidgets.QComboBox()
        self.cmb_kb_voice.addItem("Voice A", "A")
        self.cmb_kb_voice.addItem("Voice B", "B")
        kb_bar.addWidget(self.cmb_kb_voice)

        self.btn_arm = QtWidgets.QPushButton("Arm Both Voices")
        self.btn_arm.clicked.connect(lambda: self.controller.arm_all(True))
        kb_bar.addWidget(self.btn_arm)

        kb_bar.addWidget(QtWidgets.QLabel(f"Target singing range: {midi_note_name(BASELINE_MIN_MIDI)}–{midi_note_name(BASELINE_MAX_MIDI)} (32–240 Hz)"))
        kb_bar.addStretch(1)
        layout.addLayout(kb_bar)

        self.keyboard = OnScreenKeyboard(24, 60, self)
        self.keyboard.note_pressed.connect(self._on_kb_press)
        self.keyboard.note_released.connect(self._on_kb_release)
        layout.addWidget(self.keyboard)

    def refresh_from_project(self) -> None:
        self.strip_a.refresh_from_project()
        self.strip_b.refresh_from_project()

    def refresh_live_status(self) -> None:
        self.strip_a.refresh_live_status()
        self.strip_b.refresh_live_status()

    def _on_kb_press(self, pitch: int) -> None:
        vid = VoiceId(self.cmb_kb_voice.currentData())
        self.controller.live_note_on(vid, pitch, 108, source_id="ui_keyboard")

    def _on_kb_release(self, pitch: int) -> None:
        vid = VoiceId(self.cmb_kb_voice.currentData())
        self.controller.live_note_off(vid, pitch, source_id="ui_keyboard")
