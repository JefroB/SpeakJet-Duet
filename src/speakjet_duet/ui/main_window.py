"""Main window for SpeakJet Duet matching the studio dark mockup & specification."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from speakjet_duet import APP_NAME, __version__
from speakjet_duet.audio.wav_export import export_preview_wav
from speakjet_duet.engine.controller import PerformanceEngineController
from speakjet_duet.midi.smf import export_project_midi, inspect_and_import_midi
from speakjet_duet.models.project import Project, VoiceId, create_starter_project, load_project, save_project_atomic
from speakjet_duet.qt_compat import QtCore, QtGui, QtWidgets
from speakjet_duet.ui.beats_view import BeatsView
from speakjet_duet.ui.lyrics_view import LyricsView
from speakjet_duet.ui.perform_view import PerformView
from speakjet_duet.ui.piano_roll import PianoRollView
from speakjet_duet.ui.setup_view import SetupDiagnosticsView
from speakjet_duet.ui.undo import ProjectUndoStack

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #13161b;
    color: #e2e8f0;
    font-family: "Segoe UI", "DejaVu Sans", sans-serif;
    font-size: 12px;
}
QMenuBar { background-color: #0f1217; color: #cbd5e1; border-bottom: 1px solid #222732; }
QMenuBar::item:selected { background-color: #1f2633; }
QMenu { background-color: #181c23; border: 1px solid #334155; }
QMenu::item:selected { background-color: #128c7e; color: #ffffff; }
QPushButton {
    background-color: #212630;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 4px 10px;
    color: #f1f5f9;
}
QPushButton:disabled, QToolButton:disabled, QComboBox:disabled { color: #64748b; }
QPushButton:hover { background-color: #2b3240; border-color: #475569; }
QPushButton:checked { background-color: #128c7e; border-color: #2dd4bf; color: #ffffff; }
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit {
    background-color: #111419;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 3px 6px;
    color: #f1f5f9;
}
QGroupBox {
    border: 1px solid #2b323f;
    border-radius: 6px;
    margin-top: 8px;
    padding-top: 8px;
    font-weight: bold;
    color: #cbd5e1;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
QTabWidget::pane { border: none; }
QTabBar::tab {
    background-color: #1c2028;
    color: #cbd5e1;
    padding: 6px 18px;
    margin-right: 4px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
}
QTabBar::tab:selected {
    background-color: #128c7e;
    color: #ffffff;
    font-weight: bold;
}
QTableWidget {
    background-color: #111419;
    gridline-color: #262c36;
    border: 1px solid #2b323f;
}
QHeaderView::section {
    background-color: #1c212b;
    color: #cbd5e1;
    padding: 4px;
    border: 1px solid #2b323f;
}
"""


class StereoLedMeter(QtWidgets.QWidget):
    """Segmented green/yellow/red L/R LED meter for Software Preview mix."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.level_l: float = 0.0
        self.level_r: float = 0.0
        self.clipped: bool = False
        self.setFixedSize(165, 22)

    def set_levels(self, l_val: float, r_val: float, clipped: bool = False) -> None:
        self.level_l = max(0.0, min(1.0, l_val))
        self.level_r = max(0.0, min(1.0, r_val))
        self.clipped = clipped
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        segs = 20
        seg_w = 6
        gap = 1
        x0 = 14
        f = p.font()
        f.setPointSize(7)
        p.setFont(f)
        for row, (lbl, val) in enumerate((("L", self.level_l), ("R", self.level_r))):
            y = 2 + row * 10
            p.setPen(QtGui.QColor("#94a3b8"))
            p.drawText(2, y + 8, lbl)
            lit = int(round(val * segs))
            for i in range(segs):
                x = x0 + i * (seg_w + gap)
                if i < lit:
                    if i >= 17:
                        col = QtGui.QColor("#ef4444")
                    elif i >= 13:
                        col = QtGui.QColor("#eab308")
                    else:
                        col = QtGui.QColor("#22c55e")
                else:
                    col = QtGui.QColor("#232833")
                p.fillRect(x, y, seg_w, 7, col)


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, initial_project: Optional[Project] = None) -> None:
        super().__init__()
        self.project: Project = initial_project if initial_project is not None else create_starter_project()
        self.project_path: Optional[Path] = None
        self.dirty: bool = False
        self.undo_stack = ProjectUndoStack()

        self.controller = PerformanceEngineController(self.project, parent=self)
        self.controller.backend_blocked.connect(self._on_backend_blocked)

        self.setStyleSheet(DARK_STYLESHEET)
        self.resize(1280, 760)
        self.setMinimumSize(1080, 660)

        self._build_menus()
        self._build_ui()
        self._sync_all_views()
        self._setup_shortcuts()
        self._refresh_window_title()

        # UI refresh timer (display-only; NEVER drives audio clock!)
        self._ui_timer = QtCore.QTimer(self)
        self._ui_timer.setInterval(33)
        self._ui_timer.timeout.connect(self._on_ui_tick)
        self._ui_timer.start()

    def _add_menu_action(self, menu: QtWidgets.QMenu, text: str, slot, shortcut=None) -> QtGui.QAction:
        act = QtGui.QAction(text, self)
        if shortcut is not None:
            act.setShortcut(shortcut)
        act.triggered.connect(slot)
        menu.addAction(act)
        return act

    def _build_menus(self) -> None:
        mb = self.menuBar()
        m_file = mb.addMenu("&File")
        self._add_menu_action(m_file, "New Starter Duet", self._new_project, QtGui.QKeySequence.StandardKey.New)
        self._add_menu_action(m_file, "Open .sjduet...", self._open_project, QtGui.QKeySequence.StandardKey.Open)
        self._add_menu_action(m_file, "Save", self._save_project, QtGui.QKeySequence.StandardKey.Save)
        self._add_menu_action(m_file, "Save As...", self._save_project_as)
        m_file.addSeparator()
        self._add_menu_action(m_file, "Import MIDI File...", self._import_midi)
        self._add_menu_action(m_file, "Export MIDI File...", self._export_midi)
        self._add_menu_action(m_file, "Export Software Preview WAV...", self._export_wav)
        m_file.addSeparator()
        self._add_menu_action(m_file, "Exit", self.close)

        m_edit = mb.addMenu("&Edit")
        self._add_menu_action(m_edit, "Undo", self._undo, QtGui.QKeySequence.StandardKey.Undo)
        self._add_menu_action(m_edit, "Redo", self._redo, QtGui.QKeySequence.StandardKey.Redo)

        m_help = mb.addMenu("&Help")
        self._add_menu_action(m_help, "MIDI Implementation Chart", self._show_midi_chart)
        self._add_menu_action(m_help, "About SpeakJet Duet", self._show_about)

    def _build_ui(self) -> None:
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        main_lay = QtWidgets.QVBoxLayout(central)
        main_lay.setContentsMargins(8, 6, 8, 4)
        main_lay.setSpacing(6)

        # --- Top Header Bar (matching mockup) ---
        hdr = QtWidgets.QHBoxLayout()
        lbl_brand = QtWidgets.QLabel("SpeakJet Duet")
        lbl_brand.setStyleSheet("font-size: 18px; font-weight: bold; color: #f8fafc;")
        hdr.addWidget(lbl_brand)

        lbl_sep1 = QtWidgets.QLabel(" | ")
        lbl_sep1.setStyleSheet("color: #475569;")
        hdr.addWidget(lbl_sep1)

        self.lbl_project = QtWidgets.QLabel(self.project.name)
        self.lbl_project.setStyleSheet("color: #cbd5e1; font-size: 13px;")
        hdr.addWidget(self.lbl_project)

        hdr.addSpacing(16)

        # Mode badge
        mode_box = QtWidgets.QVBoxLayout()
        mode_box.setSpacing(0)
        self.lbl_mode_badge = QtWidgets.QLabel("  Software Preview  ")
        self.lbl_mode_badge.setStyleSheet(
            "background-color: #212630; border: 1px solid #475569; border-radius: 4px; "
            "color: #f8fafc; font-weight: bold; padding: 2px 6px;"
        )
        self.lbl_mode_sub = QtWidgets.QLabel("Approximate SpeakJet sound")
        self.lbl_mode_sub.setStyleSheet("color: #94a3b8; font-size: 10px; font-style: italic;")
        mode_box.addWidget(self.lbl_mode_badge)
        mode_box.addWidget(self.lbl_mode_sub)
        hdr.addLayout(mode_box)

        hdr.addStretch(1)

        self.lbl_pos = QtWidgets.QLabel("Bar 1.1.000")
        self.lbl_pos.setStyleSheet("font-family: Consolas, monospace; font-size: 13px; color: #2dd4bf; padding: 0 10px;")
        hdr.addWidget(self.lbl_pos)

        btn_reset = QtWidgets.QPushButton("Reset Both Voices (Esc)")
        btn_reset.setStyleSheet(
            "QPushButton { background-color: #7f1d1d; border: 1px solid #ef4444; color: #ffffff; font-weight: bold; padding: 5px 12px; }"
            "QPushButton:hover { background-color: #991b1b; }"
        )
        btn_reset.clicked.connect(self._reset_both_voices)
        hdr.addWidget(btn_reset)
        main_lay.addLayout(hdr)

        # --- Transport & Utility Bar (matching mockup) ---
        tbar = QtWidgets.QHBoxLayout()
        tbar.setSpacing(6)

        btn_rtz = QtWidgets.QPushButton("|<")
        btn_rtz.setToolTip("Return to Start")
        btn_rtz.setFixedWidth(36)
        btn_rtz.clicked.connect(self.controller.return_to_start)

        btn_play = QtWidgets.QPushButton("Play")
        btn_play.setFixedWidth(54)
        btn_play.clicked.connect(self.controller.play)

        btn_pause = QtWidgets.QPushButton("Pause")
        btn_pause.setFixedWidth(56)
        btn_pause.clicked.connect(self.controller.pause)

        btn_stop = QtWidgets.QPushButton("Stop")
        btn_stop.setFixedWidth(52)
        btn_stop.clicked.connect(lambda: self.controller.stop(retain_position=True))

        self.btn_loop = QtWidgets.QPushButton("Loop")
        self.btn_loop.setCheckable(True)
        self.btn_loop.setChecked(self.project.loop.enabled)
        self.btn_loop.setToolTip(
            "Loop half-open interval [start, end). Restarts any phrase crossing the seam without advancing lyrics."
        )
        self.btn_loop.toggled.connect(self._on_loop_toggled)

        tbar.addWidget(btn_rtz)
        tbar.addWidget(btn_play)
        tbar.addWidget(btn_pause)
        tbar.addWidget(btn_stop)
        tbar.addWidget(self.btn_loop)

        tbar.addSpacing(10)
        tbar.addWidget(QtWidgets.QLabel("BPM:"))
        self.spin_bpm = QtWidgets.QDoubleSpinBox()
        self.spin_bpm.setRange(20.0, 300.0)
        self.spin_bpm.setDecimals(1)
        self.spin_bpm.setValue(self.project.tempo_bpm)
        self.spin_bpm.valueChanged.connect(self._on_bpm_changed)
        tbar.addWidget(self.spin_bpm)

        self.lbl_timesig = QtWidgets.QLabel(f"{self.project.time_sig_numerator}/{self.project.time_sig_denominator}")
        self.lbl_timesig.setStyleSheet("background-color: #1c212b; border: 1px solid #334155; border-radius: 4px; padding: 3px 8px;")
        tbar.addWidget(self.lbl_timesig)

        tbar.addWidget(QtWidgets.QLabel("Grid:"))
        self.cmb_grid = QtWidgets.QComboBox()
        self.cmb_grid.addItems(["Off", "1/4", "1/8", "1/16", "1/8T"])
        self.cmb_grid.setCurrentText("1/16")
        self.cmb_grid.currentTextChanged.connect(self._on_grid_changed)
        tbar.addWidget(self.cmb_grid)

        tbar.addStretch(1)

        btn_imp_midi = QtWidgets.QPushButton("Import MIDI")
        btn_imp_midi.clicked.connect(self._import_midi)
        btn_exp_wav = QtWidgets.QPushButton("Export WAV")
        btn_exp_wav.clicked.connect(self._export_wav)
        btn_exp_midi = QtWidgets.QPushButton("Export MIDI")
        btn_exp_midi.clicked.connect(self._export_midi)
        tbar.addWidget(btn_imp_midi)
        tbar.addWidget(btn_exp_midi)
        tbar.addWidget(btn_exp_wav)

        main_lay.addLayout(tbar)

        # --- Main Tabs ---
        self.tabs = QtWidgets.QTabWidget()
        self.piano_roll_view = PianoRollView(self.project, on_before_edit=self._push_undo, parent=self)
        self.lyrics_view = LyricsView(self.controller, parent=self)
        self.perform_view = PerformView(self.controller, parent=self)
        self.setup_view = SetupDiagnosticsView(self.controller, parent=self)

        self.tabs.addTab(self.piano_roll_view, "Piano Roll")
        self.beats_view = BeatsView(self.project, self._push_undo)
        self.tabs.addTab(self.beats_view, "Beats")
        self.beats_view.role_changed.connect(self._change_role)
        self.piano_roll_view.role_changed.connect(self._change_role)
        self.beats_view.project_mutated.connect(self._on_project_mutated)
        self.beats_view.play_requested.connect(self.controller.play_pattern)
        self.beats_view.stop_requested.connect(lambda: self.controller.stop())
        self.beats_view.audition_requested.connect(self._audition_beat)
        self.tabs.addTab(self.lyrics_view, "Lyrics")
        self.tabs.addTab(self.perform_view, "Perform")
        self.tabs.addTab(self.setup_view, "Setup")
        main_lay.addWidget(self.tabs, 1)

        # Wire cross-view signals
        self.piano_roll_view.project_mutated.connect(self._on_project_mutated)
        self.piano_roll_view.seek_requested.connect(self.controller.seek)
        self.piano_roll_view.preview_note_requested.connect(self._on_preview_note)
        self.piano_roll_view.edit_pronunciation_requested.connect(lambda _v: self.tabs.setCurrentWidget(self.lyrics_view))
        self.piano_roll_view.syllable_audition_requested.connect(
            lambda v, idx: self.controller.audition_syllable_token(VoiceId(v), idx, pitch=48 if v == "A" else 55)
        )
        self.piano_roll_view.edit_preset_requested.connect(self._open_preset_editor)
        self.lyrics_view.lyrics_committed.connect(self._on_lyrics_committed)
        self.perform_view.settings_changed.connect(self._on_perform_settings_changed)
        self.perform_view.edit_preset_requested.connect(self._open_preset_editor)
        self.setup_view.backend_changed.connect(self._refresh_backend_badge)

        # --- Bottom Status Bar (matching mockup) ---
        sbar = QtWidgets.QHBoxLayout()
        sbar.setContentsMargins(4, 2, 4, 2)
        lbl_hint = QtWidgets.QLabel("Overlap: same vowel  •  Touching or gap: next syllable")
        lbl_hint.setStyleSheet("color: #94a3b8; font-size: 11px;")
        sbar.addWidget(lbl_hint)
        sbar.addStretch(1)

        self.lbl_hw_status = QtWidgets.QLabel("Hardware: Not connected  |  MIDI: None")
        self.lbl_hw_status.setStyleSheet("color: #94a3b8; font-size: 11px;")
        sbar.addWidget(self.lbl_hw_status)
        sbar.addSpacing(16)

        lbl_mix = QtWidgets.QLabel("Preview mix")
        lbl_mix.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        sbar.addWidget(lbl_mix)
        self.stereo_meter = StereoLedMeter(self)
        sbar.addWidget(self.stereo_meter)
        main_lay.addLayout(sbar)

    def _setup_shortcuts(self) -> None:
        esc = QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Escape), self)
        esc.activated.connect(self._reset_both_voices)

        space = QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Space), self)
        space.activated.connect(self._toggle_play_pause_if_not_typing)

    def _toggle_play_pause_if_not_typing(self) -> None:
        fw = QtWidgets.QApplication.focusWidget()
        if isinstance(fw, (QtWidgets.QLineEdit, QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit)):
            return
        if self.controller.is_playing:
            self.controller.pause()
        else:
            self.controller.play()

    def _reset_both_voices(self) -> None:
        self.controller.reset_both_voices()
        self.perform_view.refresh_live_status()

    def _push_undo(self, label: str) -> None:
        self.undo_stack.push(label, self.project)

    def _audition_beat(self, chip, sound):
        _, message = self.controller.audition_beat(VoiceId(chip), sound)
        self.beats_view.lbl_audition_status.setText(message)
        self.controller.log(message)

    def _change_role(self, chip, role):
        vid = VoiceId(chip)
        if self.project.track(vid).role == role:
            return
        self._push_undo(f"Voice {chip} role")
        self.project.set_role(vid, role)
        self.controller.set_project(self.project)
        self.dirty = True
        self._sync_all_views()

    def _restore(self, restored):
        role_changed = any(restored.track(v).role != self.project.track(v).role for v in VoiceId)
        self.project = restored
        if role_changed:
            self.controller.set_project(restored)
        else:
            self.controller.project = restored
            self.controller.sync_project_settings()
        self.dirty = True
        self._sync_all_views()

    def _undo(self) -> None:
        restored = self.undo_stack.undo(self.project)
        if restored is not None:
            self._restore(restored)

    def _redo(self) -> None:
        restored = self.undo_stack.redo(self.project)
        if restored is not None:
            self._restore(restored)

    def _on_project_mutated(self, _reason: str) -> None:
        self.dirty = True
        self.controller.sync_project_settings()
        self.beats_view.refresh_timing()
        self.perform_view.refresh_from_project()
        self._refresh_window_title()

    def _on_lyrics_committed(self, _vid: str) -> None:
        self.dirty = True
        self.controller.sync_project_settings()
        self.piano_roll_view.refresh_views()
        self.perform_view.refresh_from_project()
        self._refresh_window_title()

    def _on_perform_settings_changed(self) -> None:
        self.beats_view.refresh_timing()
        self.dirty = True
        self.piano_roll_view.refresh_views()
        self._refresh_window_title()

    def _open_preset_editor(self, voice_str: str) -> None:
        from speakjet_duet.ui.preset_dialog import VoicePresetDialog

        vid = VoiceId(voice_str)
        tr = self.project.track(vid)
        orig_preset = tr.preset

        def _audition(temp_preset):
            tr.preset = temp_preset
            self.controller.sync_project_settings()
            self.controller.audition_syllable_token(vid, 0, pitch=48 if vid == VoiceId.A else 55)

        dlg = VoicePresetDialog(vid, self.project, on_audition=_audition, parent=self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted and dlg.result_preset is not None:
            self._push_undo(f"Save preset {dlg.result_preset.name}")
            tr.preset = dlg.result_preset
            self.dirty = True
            self.controller.sync_project_settings()
            self.piano_roll_view.refresh_views()
            self.perform_view.refresh_from_project()
            self._refresh_window_title()
            self.controller.log(f"Applied & saved preset '{dlg.result_preset.name}' to Voice {vid.value}.")
        else:
            tr.preset = orig_preset
            self.controller.sync_project_settings()

    def _on_preview_note(self, voice_str: str, pitch: int) -> None:
        vid = VoiceId(voice_str)
        generation = self.controller.generation
        self.controller.live_note_on(vid, pitch, 104, source_id="piano_roll")
        QtCore.QTimer.singleShot(260, lambda: generation == self.controller.generation and
                                 self.controller.live_note_off(vid, pitch, source_id="piano_roll"))

    def _on_loop_toggled(self, checked: bool) -> None:
        self.project.loop.enabled = checked
        self.controller.sync_project_settings()
        self.piano_roll_view.canvas.update()
        self.dirty = True
        self._refresh_window_title()

    def _on_bpm_changed(self, val: float) -> None:
        self.project.tempo_bpm = val
        self.controller.sync_project_settings()
        self.beats_view.refresh_timing()
        self.dirty = True
        self._refresh_window_title()

    def _on_grid_changed(self, text: str) -> None:
        ppq = self.project.ppq
        ticks = {"Off": 0, "1/4": ppq, "1/8": ppq // 2, "1/16": ppq // 4, "1/8T": ppq // 3}.get(text, ppq // 4)
        self.piano_roll_view.set_grid_ticks(ticks)

    def _refresh_backend_badge(self) -> None:
        mode = self.controller.backend_mode
        self.lbl_mode_badge.setText(f"  {mode.value.replace('_', ' ').title()}  ")
        self.lbl_mode_sub.setText(mode.display_label)
        midi_txt = self.controller.midi_input_name or "None"
        if not mode.is_hardware:
            hw_txt = "Not in use"
        else:
            hw_txt = "Board connected" if self.controller.hw_player.connected else "Not connected"
        self.lbl_hw_status.setText(f"Hardware: {hw_txt}  |  MIDI: {midi_txt}")

    def _on_backend_blocked(self, reason: str) -> None:
        box = QtWidgets.QMessageBox(self)
        box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
        box.setWindowTitle("Can't Play")
        box.setText(reason)
        btn_copy = None
        if "Every note" in reason:
            btn_copy = box.addButton("Create Every-Note Copy", QtWidgets.QMessageBox.ButtonRole.ActionRole)
        box.addButton(QtWidgets.QMessageBox.StandardButton.Ok)
        box.exec()
        if btn_copy is not None and box.clickedButton() == btn_copy:
            converted = self.project.make_every_note_copy()
            self._load_project_object(converted, None)

    def _on_ui_tick(self) -> None:
        tick = self.controller.current_playhead_tick
        self.piano_roll_view.canvas.set_playhead_tick(tick)
        self.beats_view.set_playhead_tick(tick if self.controller.is_playing else -1)

        ppq = max(1, self.project.ppq)
        bpb = max(1, self.project.time_sig_numerator)
        total_beats = tick // ppq
        bar = (total_beats // bpb) + 1
        beat = (total_beats % bpb) + 1
        rem = tick % ppq
        self.lbl_pos.setText(f"Bar {bar}.{beat}.{rem:03d}")

        pa, pb, clipped = self.controller.audio_player.peaks
        self.stereo_meter.set_levels(max(pa, pb * 0.7), max(pb, pa * 0.7), clipped)
        self.perform_view.refresh_live_status()

    def _sync_all_views(self) -> None:
        self.spin_bpm.blockSignals(True)
        self.spin_bpm.setValue(self.project.tempo_bpm)
        self.spin_bpm.blockSignals(False)
        self.btn_loop.blockSignals(True)
        self.btn_loop.setChecked(self.project.loop.enabled)
        self.btn_loop.blockSignals(False)
        self.lbl_timesig.setText(f"{self.project.time_sig_numerator}/{self.project.time_sig_denominator}")
        self.piano_roll_view.set_project(self.project)
        self.beats_view.set_project(self.project)
        self.lyrics_view.refresh_from_project()
        self.perform_view.refresh_from_project()
        self._refresh_window_title()

    def _refresh_window_title(self) -> None:
        star = "*" if self.dirty else ""
        fname = self.project_path.name if self.project_path else f"{self.project.name}.sjduet"
        self.lbl_project.setText(f"{fname}{star}")
        self.setWindowTitle(f"{APP_NAME} — {fname}{star}")

    def _load_project_object(self, proj: Project, path: Optional[Path]) -> None:
        self.project = proj
        self.project_path = path
        self.dirty = False
        self.undo_stack.clear()
        self.controller.set_project(proj)
        self._sync_all_views()

    # --- File actions ---

    def _new_project(self) -> None:
        self._load_project_object(create_starter_project(), None)

    def _open_project(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open SpeakJet Duet Project", "", "SpeakJet Duet (*.sjduet)")
        if not path:
            return
        try:
            proj = load_project(path)
            self._load_project_object(proj, Path(path))
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Load Error", f"Could not load project:\n{exc}")

    def _save_project(self) -> None:
        if self.project_path is None:
            self._save_project_as()
            return
        try:
            self.project_path = save_project_atomic(self.project, self.project_path)
            self.dirty = False
            self._refresh_window_title()
            self.controller.log(f"Saved project to {self.project_path}")
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Save Error", f"Could not save project:\n{exc}")

    def _save_project_as(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save SpeakJet Duet Project", f"{self.project.name}.sjduet", "SpeakJet Duet (*.sjduet)"
        )
        if not path:
            return
        self.project_path = Path(path)
        self._save_project()

    def _import_midi(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Import Standard MIDI File", "", "MIDI Files (*.mid *.midi)")
        if not path:
            return
        report, proj = inspect_and_import_midi(path, channel_a=1, channel_b=2, allow_supported_subset=True)
        if not report.ok or proj is None:
            QtWidgets.QMessageBox.warning(self, "MIDI Import Rejected", report.summary_text())
            return
        ans = QtWidgets.QMessageBox.question(
            self,
            "MIDI Import Conversion Report",
            report.summary_text() + "\n\nApply this imported MIDI into a new project?",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
        )
        if ans == QtWidgets.QMessageBox.StandardButton.Yes:
            self._load_project_object(proj, None)

    def _export_midi(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Type-1 MIDI File", f"{self.project.name}.mid", "MIDI Files (*.mid)"
        )
        if not path:
            return
        out = export_project_midi(self.project, path)
        QtWidgets.QMessageBox.information(
            self,
            "MIDI Exported",
            f"Exported Type-1 MIDI to:\n{out}\n\n"
            "Note: SpeakJet pronunciations, lyric anchors, presets, and New Syllable overrides "
            "are stored in .sjduet projects and are not reconstructed from generic MIDI files.",
        )

    def _export_wav(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Software Preview WAV", f"{self.project.name}_preview.wav", "WAV Audio (*.wav)"
        )
        if not path:
            return
        stems = (
            QtWidgets.QMessageBox.question(
                self,
                "Export Mono Stems?",
                "Also export separate mono Voice A and Voice B WAV stem files?",
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            )
            == QtWidgets.QMessageBox.StandardButton.Yes
        )
        rep = export_preview_wav(self.project, path, export_stems=stems)
        QtWidgets.QMessageBox.information(
            self,
            "Software Preview WAV Exported",
            f"Stereo mix: {rep.stereo_path}\n"
            + (f"Voice A stem: {rep.stem_a_path}\nVoice B stem: {rep.stem_b_path}\n" if stems else "")
            + f"Duration: {rep.duration_seconds:.2f}s @ {rep.sample_rate} Hz 16-bit PCM\n"
            + f"Renderer: {rep.renderer_version}\n"
            + f"Clipped: {'Yes' if rep.clipped else 'No'}\n\n"
            + rep.disclaimer,
        )

    def _show_midi_chart(self) -> None:
        QtWidgets.QMessageBox.information(
            self,
            "SpeakJet Duet MIDI Implementation Chart",
            "Channels: Independent per voice (default A=Ch 1, B=Ch 2; 1..16 supported)\n"
            "Note Range (baseline A4=440): C1 (24) to A#3 (58) -> 32..240 Hz integer\n"
            "Articulation: Automatic legato (overlap continues vowel), Every note, Repeat syllable\n"
            "CC7: Channel Volume | CC11: Expression | CC64: Sustain (>=64)\n"
            "CC120: All Sound Off (ignores sustain) | CC123: All Notes Off (honors sustain)\n"
            "CC121: Reset All Controllers (preserves script)\n"
            "Pitch Bend: Configurable semitone range (default +/-2 st)\n"
            "Active Sensing (0xFE): Opt-in 330 ms watchdog after first FE received\n"
            "System Reset (0xFF): Clears parser & held notes, disarms.",
        )

    def _show_about(self) -> None:
        from speakjet_duet.qt_compat import QT_BINDING

        QtWidgets.QMessageBox.about(
            self,
            f"About {APP_NAME}",
            f"<b>{APP_NAME} v{__version__}</b><br>"
            f"Qt Binding: {QT_BINDING}<br>"
            "Two-voice desktop instrument for the SpeakJet Duet A0 board.<br>"
            "Runs on Raspberry Pi 500, Raspberry Pi 400, and Windows (Software Preview).",
        )

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self.controller.shutdown()
        super().closeEvent(event)
