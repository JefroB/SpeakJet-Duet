"""Setup and Diagnostics view: backend mode, audio/MIDI devices, Pi 500/400 profiles,
capability proof gates, Ready probe dry-run, and diagnostic report export.
"""

from __future__ import annotations

from speakjet_duet.audio.qt_output import list_audio_outputs
from speakjet_duet.engine.controller import PerformanceEngineController, list_midi_inputs
from speakjet_duet.hardware.board import HardwareSettings, list_board_serial_ports, suggest_settings
from speakjet_duet.hardware.profiles import (
    HARDWARE_PROFILES,
    build_config_diff_preview,
    detect_host_platform,
)
from speakjet_duet.hardware.transport import export_diagnostic_report, send_ready_probe
from speakjet_duet.models.capabilities import BackendMode
from speakjet_duet.models.project import VoiceId
from speakjet_duet.qt_compat import QtCore, QtWidgets, Signal

_SETTINGS_GROUP = "hardware"
_SESSION_GROUP = "session"  # output mode, devices and board connection from the last run


def _qsettings() -> "QtCore.QSettings":
    """The app's saved settings (tests swap this for a temporary INI file)."""
    return QtCore.QSettings("SpeakJet Duet", "SpeakJet Duet")


class SetupDiagnosticsView(QtWidgets.QWidget):
    backend_changed = Signal()

    def __init__(self, controller: PerformanceEngineController, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._audio_devices = []
        self._restoring = False

        # Everything sits in a vertical scroll area so small screens (e.g. a Pi on a TV)
        # scroll instead of squashing the groups.
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll_area = QtWidgets.QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        content = QtWidgets.QWidget()
        self.scroll_area.setWidget(content)
        outer.addWidget(self.scroll_area)

        layout = QtWidgets.QHBoxLayout(content)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)

        # Left column: Mode, Audio, MIDI, Pi Hardware Profile
        left = QtWidgets.QVBoxLayout()

        # Backend Mode group
        grp_mode = QtWidgets.QGroupBox("Output Backend Mode")
        ml = QtWidgets.QVBoxLayout(grp_mode)
        self.cmb_backend = QtWidgets.QComboBox()
        for mode in BackendMode:
            if mode == BackendMode.HARDWARE_LIVE:
                continue  # same board driver as HARDWARE_FINITE; one entry is enough
            self.cmb_backend.addItem(mode.display_label, mode.value)
        self.cmb_backend.currentIndexChanged.connect(self._on_backend_selected)
        ml.addWidget(self.cmb_backend)
        lbl_note = QtWidgets.QLabel(
            "Changing output mode stops playback and disarms voices. "
            "Software Preview requires no UART, GPIO, or Bluetooth changes. "
            "Choose Hardware to sing on the SpeakJet Duet board, then connect it below."
        )
        lbl_note.setWordWrap(True)
        lbl_note.setStyleSheet("color: #94a3b8; font-size: 11px;")
        ml.addWidget(lbl_note)
        left.addWidget(grp_mode)

        # Audio & MIDI group
        grp_io = QtWidgets.QGroupBox("Audio Preview && Live MIDI Input")
        iol = QtWidgets.QGridLayout(grp_io)
        iol.addWidget(QtWidgets.QLabel("Audio Output:"), 0, 0)
        self.cmb_audio = QtWidgets.QComboBox()
        self.cmb_audio.currentIndexChanged.connect(self._on_audio_device_changed)
        iol.addWidget(self.cmb_audio, 0, 1)
        btn_test_audio = QtWidgets.QPushButton("Test Preview Audio")
        btn_test_audio.clicked.connect(self._test_preview_audio)
        iol.addWidget(btn_test_audio, 0, 2)

        iol.addWidget(QtWidgets.QLabel("Live MIDI In:"), 1, 0)
        self.cmb_midi = QtWidgets.QComboBox()
        self.cmb_midi.currentIndexChanged.connect(self._on_midi_device_changed)
        iol.addWidget(self.cmb_midi, 1, 1)
        btn_refresh_io = QtWidgets.QPushButton("Refresh")
        btn_refresh_io.clicked.connect(self.refresh_devices)
        iol.addWidget(btn_refresh_io, 1, 2)
        left.addWidget(grp_io)

        # SpeakJet Duet board connection
        grp_board = QtWidgets.QGroupBox("SpeakJet Duet Board")
        bl = QtWidgets.QGridLayout(grp_board)
        self.cmb_port_a = QtWidgets.QComboBox()
        self.cmb_port_b = QtWidgets.QComboBox()
        self.cmb_port_midi = QtWidgets.QComboBox()
        for cmb in (self.cmb_port_a, self.cmb_port_b, self.cmb_port_midi):
            cmb.setEditable(True)
            cmb.setMinimumWidth(220)
        bl.addWidget(QtWidgets.QLabel("Voice A port:"), 0, 0)
        bl.addWidget(self.cmb_port_a, 0, 1)
        self.btn_ready_a = QtWidgets.QPushButton("Say Ready")
        self.btn_ready_a.clicked.connect(lambda: self._say_ready(VoiceId.A))
        bl.addWidget(self.btn_ready_a, 0, 2)
        bl.addWidget(QtWidgets.QLabel("Voice B port:"), 1, 0)
        bl.addWidget(self.cmb_port_b, 1, 1)
        self.btn_ready_b = QtWidgets.QPushButton("Say Ready")
        self.btn_ready_b.clicked.connect(lambda: self._say_ready(VoiceId.B))
        bl.addWidget(self.btn_ready_b, 1, 2)
        bl.addWidget(QtWidgets.QLabel("DIN MIDI in:"), 2, 0)
        bl.addWidget(self.cmb_port_midi, 2, 1)
        btn_detect = QtWidgets.QPushButton("Detect Ports")
        btn_detect.clicked.connect(lambda: self._refresh_board_ports(suggest=True))
        bl.addWidget(btn_detect, 2, 2)

        self.chk_gpio = QtWidgets.QCheckBox("Use LEDs and reset line (GPIO)")
        self.chk_reset_stop = QtWidgets.QCheckBox("Stop clears what the chips have queued")
        bl.addWidget(self.chk_gpio, 3, 0, 1, 2)
        bl.addWidget(self.chk_reset_stop, 4, 0, 1, 2)
        bl.addWidget(QtWidgets.QLabel("Chip timing:"), 5, 0)
        self.spn_timing = QtWidgets.QDoubleSpinBox()
        self.spn_timing.setRange(0.3, 3.0)
        self.spn_timing.setSingleStep(0.05)
        self.spn_timing.setDecimals(2)
        self.spn_timing.setToolTip(
            "How long the chips take to say each sound, relative to the built-in table. "
            "Raise it if the board sings ahead of the beat or clips word endings; lower it if words run late."
        )
        bl.addWidget(self.spn_timing, 5, 1)

        conn_row = QtWidgets.QHBoxLayout()
        self.btn_connect = QtWidgets.QPushButton("Connect")
        self.btn_connect.clicked.connect(self._toggle_connect)
        conn_row.addWidget(self.btn_connect)
        conn_row.addStretch(1)
        bl.addLayout(conn_row, 6, 0, 1, 3)
        self.lbl_board_status = QtWidgets.QLabel("")
        self.lbl_board_status.setWordWrap(True)
        self.lbl_board_status.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        bl.addWidget(self.lbl_board_status, 7, 0, 1, 3)
        left.addWidget(grp_board)

        # Raspberry Pi Hardware Profile group
        grp_pi = QtWidgets.QGroupBox("Raspberry Pi A0 Hardware Profile (Bring-up Reference)")
        pl = QtWidgets.QVBoxLayout(grp_pi)
        prof_row = QtWidgets.QHBoxLayout()
        prof_row.addWidget(QtWidgets.QLabel("Target Pi Profile:"))
        self.cmb_profile = QtWidgets.QComboBox()
        for pid, prof in HARDWARE_PROFILES.items():
            self.cmb_profile.addItem(prof.display_name, pid)
        detected = detect_host_platform(check_hardware_deps=False).detected_profile
        if detected:
            self.cmb_profile.setCurrentIndex(max(0, self.cmb_profile.findData(detected)))
        self.cmb_profile.currentIndexChanged.connect(self._refresh_profile_preview)
        prof_row.addWidget(self.cmb_profile, 1)

        btn_ready_dry = QtWidgets.QPushButton("Ready Probe (Dry Run)")
        btn_ready_dry.clicked.connect(self._run_ready_dry_run)
        prof_row.addWidget(btn_ready_dry)
        pl.addLayout(prof_row)

        self.lbl_host_info = QtWidgets.QLabel("")
        self.lbl_host_info.setWordWrap(True)
        self.lbl_host_info.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        pl.addWidget(self.lbl_host_info)

        self.txt_config_diff = QtWidgets.QPlainTextEdit()
        self.txt_config_diff.setReadOnly(True)
        self.txt_config_diff.setMinimumHeight(100)
        self.txt_config_diff.setMaximumHeight(140)
        pl.addWidget(self.txt_config_diff)
        left.addWidget(grp_pi)

        left.addStretch(1)
        layout.addLayout(left, 1)

        # Right column: Separate Preview vs Hardware Proof Gates + Log & Export
        right = QtWidgets.QVBoxLayout()

        grp_caps = QtWidgets.QGroupBox("Output Status")
        cl = QtWidgets.QVBoxLayout(grp_caps)
        self.txt_caps = QtWidgets.QPlainTextEdit()
        self.txt_caps.setReadOnly(True)
        self.txt_caps.setMinimumHeight(120)
        self.txt_caps.setMaximumHeight(180)
        cl.addWidget(self.txt_caps)
        right.addWidget(grp_caps)

        grp_log = QtWidgets.QGroupBox("Bounded Engine && Diagnostics Log")
        ll = QtWidgets.QVBoxLayout(grp_log)
        self.txt_log = QtWidgets.QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMinimumHeight(220)
        ll.addWidget(self.txt_log, 1)

        exp_row = QtWidgets.QHBoxLayout()
        self.chk_include_lyrics = QtWidgets.QCheckBox("Include lyrics in report")
        btn_export = QtWidgets.QPushButton("Export Diagnostic Report...")
        btn_export.clicked.connect(self._export_diagnostics)
        exp_row.addWidget(self.chk_include_lyrics)
        exp_row.addStretch(1)
        exp_row.addWidget(btn_export)
        ll.addLayout(exp_row)
        right.addWidget(grp_log, 1)

        layout.addLayout(right, 1)

        self.controller.log_appended.connect(self.append_log_line)
        self._load_board_settings()
        self._update_board_status()
        self.refresh_devices()
        self._refresh_profile_preview()
        self.refresh_capabilities()

        # Save board settings as soon as they change (not only on Connect).
        for cmb in (self.cmb_port_a, self.cmb_port_b, self.cmb_port_midi):
            cmb.currentIndexChanged.connect(self._save_board_settings_from_ui)
            cmb.editTextChanged.connect(self._save_board_settings_from_ui)
        self.chk_gpio.toggled.connect(self._save_board_settings_from_ui)
        self.chk_reset_stop.toggled.connect(self._save_board_settings_from_ui)
        self.spn_timing.valueChanged.connect(self._save_board_settings_from_ui)
        # Put back last run's output, devices and board connection once the
        # main window has wired up its signals.
        QtCore.QTimer.singleShot(0, self.restore_session)

    def refresh_devices(self) -> None:
        self.cmb_audio.blockSignals(True)
        self.cmb_audio.clear()
        self._audio_devices = list_audio_outputs()
        default_idx = 0
        for i, dev in enumerate(self._audio_devices):
            label = f"{dev.description} (Default)" if dev.is_default else dev.description
            self.cmb_audio.addItem(label, dev.id_bytes)
            if dev.is_default:
                default_idx = i
        if self._audio_devices:
            self.cmb_audio.setCurrentIndex(default_idx)
        self.cmb_audio.blockSignals(False)

        self.cmb_midi.blockSignals(True)
        self.cmb_midi.clear()
        self.cmb_midi.addItem("None (Timeline / On-Screen Only)", "")
        for name in list_midi_inputs():
            self.cmb_midi.addItem(name, name)
        self.cmb_midi.blockSignals(False)

    # ------------------------------------------------------------ session memory

    @staticmethod
    def _session() -> "QtCore.QSettings":
        qs = _qsettings()
        qs.beginGroup(_SESSION_GROUP)
        return qs

    def _remember(self, key: str, value) -> None:
        if self._restoring:
            return
        qs = self._session()
        qs.setValue(key, value)
        qs.endGroup()
        qs.sync()

    def restore_session(self) -> None:
        """Reselect last run's audio output, MIDI input and output mode, and
        reconnect the board if it was connected when the app last closed."""
        qs = self._session()
        stored = {k: qs.value(k) for k in qs.childKeys()}
        qs.endGroup()
        self._restoring = True
        try:
            audio = str(stored.get("audio_output") or "")
            if audio:
                for i, dev in enumerate(self._audio_devices):
                    if dev.description == audio:
                        self.cmb_audio.setCurrentIndex(i)  # signal selects the device
                        break
            midi = str(stored.get("midi_input") or "")
            if midi:
                idx = self.cmb_midi.findData(midi)
                if idx > 0:
                    self.cmb_midi.setCurrentIndex(idx)
                else:
                    self.controller.log(f"Last MIDI input '{midi}' is not plugged in.")
            board_on = str(stored.get("board_connected", "")).lower() in ("1", "true")
            mode = str(stored.get("backend_mode") or "")
            if board_on and not self.controller.hw_player.connected:
                self.controller.log("Reconnecting the SpeakJet Duet board from last time...")
                self._toggle_connect()
            elif mode and not board_on:
                try:
                    want = BackendMode(mode)
                except ValueError:
                    want = None
                idx = self.cmb_backend.findData(want.value) if want else -1
                if want is not None and not want.is_hardware and idx >= 0:
                    self.cmb_backend.setCurrentIndex(idx)
        finally:
            self._restoring = False

    def _save_board_settings_from_ui(self, *_args) -> None:
        if not self._restoring:
            self._save_board_settings(self._settings_from_ui())

    def _on_backend_selected(self, _idx: int) -> None:
        mode = BackendMode(self.cmb_backend.currentData())
        self._remember("backend_mode", mode.value)
        if not mode.is_hardware:
            self._remember("board_connected", False)  # leaving hardware disconnects the board
        self.controller.set_backend_mode(mode)
        self._update_board_status()
        self.refresh_capabilities()
        self.backend_changed.emit()

    # ------------------------------------------------------------ board

    def _refresh_board_ports(self, suggest: bool = False, settings: HardwareSettings | None = None) -> None:
        ports = list_board_serial_ports()
        current = settings or self._settings_from_ui()
        if suggest:
            found = suggest_settings(ports)
            current.voice_a_port = found.voice_a_port or current.voice_a_port
            current.voice_b_port = found.voice_b_port or current.voice_b_port
            current.midi_port = found.midi_port or current.midi_port
        for cmb, value, allow_none in (
            (self.cmb_port_a, current.voice_a_port, False),
            (self.cmb_port_b, current.voice_b_port, False),
            (self.cmb_port_midi, current.midi_port, True),
        ):
            cmb.blockSignals(True)
            cmb.clear()
            if allow_none:
                cmb.addItem("None", "")
            for p in ports:
                cmb.addItem(p.label, p.device)
            idx = cmb.findData(value)
            if idx >= 0:
                cmb.setCurrentIndex(idx)
            elif value:
                cmb.addItem(value, value)
                cmb.setCurrentIndex(cmb.count() - 1)
            cmb.blockSignals(False)
        if suggest:
            self.controller.log(
                "Detected ports: "
                + (", ".join(p.label for p in ports) if ports else "no /dev/ttyAMA* ports found (enable the UARTs; see README)")
            )

    @staticmethod
    def _combo_port(cmb: QtWidgets.QComboBox) -> str:
        data = cmb.currentData()
        text = cmb.currentText().strip()
        if data is not None and cmb.itemText(cmb.currentIndex()) == text:
            return str(data)
        return "" if text.lower() == "none" else text.split()[0] if text else ""

    def _settings_from_ui(self) -> HardwareSettings:
        return HardwareSettings(
            voice_a_port=self._combo_port(self.cmb_port_a),
            voice_b_port=self._combo_port(self.cmb_port_b),
            midi_port=self._combo_port(self.cmb_port_midi),
            use_gpio=self.chk_gpio.isChecked(),
            reset_on_stop=self.chk_reset_stop.isChecked(),
            duration_scale=float(self.spn_timing.value()),
        )

    def _load_board_settings(self) -> None:
        qs = _qsettings()
        qs.beginGroup(_SETTINGS_GROUP)
        stored = {k: qs.value(k) for k in qs.childKeys()}
        qs.endGroup()
        if stored:
            settings = HardwareSettings.from_dict(stored)
            suggest = False
        else:
            settings = suggest_settings()
            suggest = True
        self.chk_gpio.setChecked(settings.use_gpio)
        self.chk_reset_stop.setChecked(settings.reset_on_stop)
        self.spn_timing.setValue(settings.duration_scale)
        self._refresh_board_ports(suggest=suggest, settings=settings)

    def _save_board_settings(self, settings: HardwareSettings) -> None:
        qs = _qsettings()
        qs.beginGroup(_SETTINGS_GROUP)
        for k, v in settings.to_dict().items():
            qs.setValue(k, v)
        qs.endGroup()

    def _toggle_connect(self) -> None:
        if self.controller.hw_player.connected:
            self.controller.disconnect_hardware()
            self._remember("board_connected", False)
        else:
            settings = self._settings_from_ui()
            self._save_board_settings(settings)
            ok = self.controller.connect_hardware(settings)
            self._remember("board_connected", ok)
            if ok and not self.controller.backend_mode.is_hardware:
                idx = self.cmb_backend.findData(BackendMode.HARDWARE_FINITE.value)
                self.cmb_backend.setCurrentIndex(idx)  # switches the output to the board
                # Switching modes disconnects only when leaving hardware, so the board stays connected.
        self._update_board_status()
        self.refresh_capabilities()
        self.backend_changed.emit()

    def _update_board_status(self) -> None:
        hw = self.controller.hw_player
        self.btn_connect.setText("Disconnect" if hw.connected else "Connect")
        self.lbl_board_status.setText(hw.status_message)

    def _say_ready(self, voice: VoiceId) -> None:
        hw = self.controller.hw_player
        if hw.connected:
            ok = hw.send_ready(voice)
            self.controller.log(f"Voice {voice.value}: sent Ready." if ok else f"Voice {voice.value} is not connected.")
            return
        port = self._combo_port(self.cmb_port_a if voice == VoiceId.A else self.cmb_port_b)
        res = send_ready_probe(port, dry_run=False)
        self.controller.log(res.message)

    def _on_audio_device_changed(self, _idx: int) -> None:
        dev_id = self.cmb_audio.currentData()
        self.controller.audio_player.select_device(dev_id)
        i = self.cmb_audio.currentIndex()
        if 0 <= i < len(self._audio_devices):
            self._remember("audio_output", self._audio_devices[i].description)

    def _on_midi_device_changed(self, _idx: int) -> None:
        port_name = self.cmb_midi.currentData() or ""
        self.controller.open_midi_input(port_name)
        self._remember("midi_input", port_name)

    def _test_preview_audio(self) -> None:
        self.controller.log("Auditioning Voice A and Voice B in Software Preview...")
        self.controller.audition_syllable_token(VoiceId.A, 0, pitch=48)

    def _refresh_profile_preview(self) -> None:
        pid = self.cmb_profile.currentData() or "pi500"
        host = detect_host_platform(check_hardware_deps=False)
        self.lbl_host_info.setText(
            f"Host: {host.os_name} ({host.machine}), Python {host.python_version}"
            + (f" | Model: {host.pi_model}" if host.pi_model else " | Software Preview host (non-Pi)")
        )
        self.txt_config_diff.setPlainText(build_config_diff_preview(pid))

    def _run_ready_dry_run(self) -> None:
        res = send_ready_probe("/dev/ttyAMA0", dry_run=True)
        self.controller.log(res.message)

    def refresh_capabilities(self) -> None:
        caps = self.controller.capabilities
        lines = [
            f"Active Backend: {self.controller.backend_mode.display_label}",
            "",
            "[Software Preview Capabilities — approximate sound only]",
            f"  Two-voice vocal preview:  {'YES' if caps.preview.two_voice_synthesis else 'NO'}",
            f"  Automatic legato:         {'YES' if caps.preview.automatic_legato else 'NO'}",
            f"  Offline WAV + stems:      {'YES' if caps.preview.wav_export else 'NO'}",
            "",
            "[SpeakJet Duet board]",
            f"  Connection:               {'CONNECTED' if self.controller.hw_player.connected else 'not connected'}",
            f"  {self.controller.hw_player.status_message}",
        ]
        self.txt_caps.setPlainText("\n".join(lines))

    def append_log_line(self, line: str) -> None:
        self.txt_log.appendPlainText(line)

    def _export_diagnostics(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Diagnostic Report", "speakjet_duet_diagnostics.json", "JSON Files (*.json)"
        )
        if not path:
            return
        lyrics = {
            "voice_a": self.controller.project.voice_a.lyrics_text,
            "voice_b": self.controller.project.voice_b.lyrics_text,
        }
        out = export_diagnostic_report(
            output_path=path,
            backend_mode=self.controller.backend_mode,
            capabilities=self.controller.capabilities,
            audio_status=self.controller.audio_player.status_message,
            recent_logs=list(self.controller.logs),
            include_lyrics=self.chk_include_lyrics.isChecked(),
            lyrics_snapshot=lyrics,
        )
        self.controller.log(f"Exported diagnostic report to {out}")
