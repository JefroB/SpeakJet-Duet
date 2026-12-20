"""Setup and Diagnostics view: backend mode, audio/MIDI devices, Pi 500/400 profiles,
capability proof gates, Ready probe dry-run, and diagnostic report export.
"""

from __future__ import annotations

from speakjet_duet.audio.qt_output import list_audio_outputs
from speakjet_duet.engine.controller import PerformanceEngineController, list_midi_inputs
from speakjet_duet.hardware.profiles import (
    HARDWARE_PROFILES,
    build_config_diff_preview,
    detect_host_platform,
)
from speakjet_duet.hardware.transport import export_diagnostic_report, send_ready_probe
from speakjet_duet.models.capabilities import BackendMode
from speakjet_duet.models.project import VoiceId
from speakjet_duet.qt_compat import QtWidgets, Signal


class SetupDiagnosticsView(QtWidgets.QWidget):
    backend_changed = Signal()

    def __init__(self, controller: PerformanceEngineController, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._audio_devices = []

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)

        # Left column: Mode, Audio, MIDI, Pi Hardware Profile
        left = QtWidgets.QVBoxLayout()

        # Backend Mode group
        grp_mode = QtWidgets.QGroupBox("Output Backend Mode")
        ml = QtWidgets.QVBoxLayout(grp_mode)
        self.cmb_backend = QtWidgets.QComboBox()
        for mode in BackendMode:
            self.cmb_backend.addItem(mode.display_label, mode.value)
        self.cmb_backend.currentIndexChanged.connect(self._on_backend_selected)
        ml.addWidget(self.cmb_backend)
        lbl_note = QtWidgets.QLabel(
            "Changing output mode stops playback and disarms voices. "
            "Software Preview requires no UART, GPIO, or Bluetooth changes."
        )
        lbl_note.setWordWrap(True)
        lbl_note.setStyleSheet("color: #94a3b8; font-size: 11px;")
        ml.addWidget(lbl_note)
        left.addWidget(grp_mode)

        # Audio & MIDI group
        grp_io = QtWidgets.QGroupBox("Audio Preview & Live MIDI Input")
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

        # Raspberry Pi Hardware Profile group
        grp_pi = QtWidgets.QGroupBox("Raspberry Pi A0 Hardware Profile (Bring-up Reference)")
        pl = QtWidgets.QVBoxLayout(grp_pi)
        prof_row = QtWidgets.QHBoxLayout()
        prof_row.addWidget(QtWidgets.QLabel("Target Pi Profile:"))
        self.cmb_profile = QtWidgets.QComboBox()
        for pid, prof in HARDWARE_PROFILES.items():
            self.cmb_profile.addItem(prof.display_name, pid)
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
        self.txt_config_diff.setMaximumHeight(140)
        pl.addWidget(self.txt_config_diff)
        left.addWidget(grp_pi)

        left.addStretch(1)
        layout.addLayout(left, 1)

        # Right column: Separate Preview vs Hardware Proof Gates + Log & Export
        right = QtWidgets.QVBoxLayout()

        grp_caps = QtWidgets.QGroupBox("Capability & Proof-Gate Status (Preview ≠ Hardware)")
        cl = QtWidgets.QVBoxLayout(grp_caps)
        self.txt_caps = QtWidgets.QPlainTextEdit()
        self.txt_caps.setReadOnly(True)
        self.txt_caps.setMaximumHeight(180)
        cl.addWidget(self.txt_caps)
        right.addWidget(grp_caps)

        grp_log = QtWidgets.QGroupBox("Bounded Engine & Diagnostics Log")
        ll = QtWidgets.QVBoxLayout(grp_log)
        self.txt_log = QtWidgets.QPlainTextEdit()
        self.txt_log.setReadOnly(True)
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
        self.refresh_devices()
        self._refresh_profile_preview()
        self.refresh_capabilities()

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

    def _on_backend_selected(self, _idx: int) -> None:
        mode = BackendMode(self.cmb_backend.currentData())
        self.controller.set_backend_mode(mode)
        self.refresh_capabilities()
        self.backend_changed.emit()

    def _on_audio_device_changed(self, _idx: int) -> None:
        dev_id = self.cmb_audio.currentData()
        self.controller.audio_player.select_device(dev_id)

    def _on_midi_device_changed(self, _idx: int) -> None:
        port_name = self.cmb_midi.currentData() or ""
        self.controller.open_midi_input(port_name)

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
        hw = caps.hardware
        lines = [
            f"Active Backend: {self.controller.backend_mode.display_label}",
            "",
            "[Software Preview Capabilities — approximate sound only]",
            f"  Two-voice vocal preview:  {'YES' if caps.preview.two_voice_synthesis else 'NO'}",
            f"  Automatic legato:         {'YES' if caps.preview.automatic_legato else 'NO'}",
            f"  Offline WAV + stems:      {'YES' if caps.preview.wav_export else 'NO'}",
            "",
            "[Physical Hardware Proof Gates — require bench evidence on A0]",
            f"  Basic connection & Ready: {'PASS' if hw.basic_connection_verified else 'UNVERIFIED'}",
            f"  Finite syllables:         {'PASS' if hw.finite_syllable_ready else 'UNVERIFIED'}",
            f"  Live 30s sustain/legato:  {'PASS' if hw.live_singing_ready else 'UNVERIFIED'}",
            f"  Pi 500 / Pi 400 verified: {'PASS' if hw.pi500_profile_verified else 'NO'} / {'PASS' if hw.pi400_profile_verified else 'NO'}",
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
