"""Interactive Voice Preset Editor separating real SpeakJet MSA parameters from Preview shaping."""

from __future__ import annotations

import copy
from typing import Callable, Optional

from speakjet_duet.models.project import (
    BUILTIN_PRESETS,
    Project,
    VoiceId,
    VoicePreset,
    load_user_presets,
    save_user_presets,
)
from speakjet_duet.qt_compat import QtCore, QtWidgets


class VoicePresetDialog(QtWidgets.QDialog):
    """Edit and save SpeakJet voice character presets with live audition."""

    def __init__(
        self,
        voice_id: VoiceId,
        project: Project,
        on_audition: Optional[Callable[[VoicePreset], None]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.voice_id = voice_id
        self.project = project
        self.on_audition = on_audition
        self.working = copy.deepcopy(project.track(voice_id).preset)
        self.result_preset: Optional[VoicePreset] = None

        self.setWindowTitle(f"Voice {voice_id.value} Preset Editor")
        self.setMinimumWidth(460)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(10)

        # Preset Name
        name_row = QtWidgets.QHBoxLayout()
        name_row.addWidget(QtWidgets.QLabel("Preset Name:"))
        self.edit_name = QtWidgets.QLineEdit(self.working.name)
        name_row.addWidget(self.edit_name, 1)
        lay.addLayout(name_row)

        # Group 1: Real SpeakJet Chip MSA Parameters
        grp_hw = QtWidgets.QGroupBox("SpeakJet Hardware Parameters (MSA Commands)")
        hw = QtWidgets.QGridLayout(grp_hw)

        hw.addWidget(QtWidgets.QLabel("Timbre Bend (MSA 23, 0–15):"), 0, 0)
        self.sld_bend = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sld_bend.setRange(0, 15)
        self.sld_bend.setValue(self.working.timbre_bend)
        self.lbl_bend = QtWidgets.QLabel(str(self.working.timbre_bend))
        self.lbl_bend.setFixedWidth(36)
        self.sld_bend.valueChanged.connect(lambda v: self.lbl_bend.setText(str(v)))
        hw.addWidget(self.sld_bend, 0, 1)
        hw.addWidget(self.lbl_bend, 0, 2)

        hw.addWidget(QtWidgets.QLabel("Speed (MSA 21, 0–127):"), 1, 0)
        self.sld_speed = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sld_speed.setRange(40, 127)
        self.sld_speed.setValue(self.working.speed)
        self.lbl_speed = QtWidgets.QLabel(str(self.working.speed))
        self.lbl_speed.setFixedWidth(36)
        self.sld_speed.valueChanged.connect(lambda v: self.lbl_speed.setText(str(v)))
        hw.addWidget(self.sld_speed, 1, 1)
        hw.addWidget(self.lbl_speed, 1, 2)

        hw.addWidget(QtWidgets.QLabel("Base Volume (MSA 20, 0–127):"), 2, 0)
        self.sld_vol = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sld_vol.setRange(0, 127)
        self.sld_vol.setValue(int(round(self.working.level * 127)))
        self.lbl_vol = QtWidgets.QLabel(str(self.sld_vol.value()))
        self.lbl_vol.setFixedWidth(36)
        self.sld_vol.valueChanged.connect(lambda v: self.lbl_vol.setText(str(v)))
        hw.addWidget(self.sld_vol, 2, 1)
        hw.addWidget(self.lbl_vol, 2, 2)

        lbl_hw_hint = QtWidgets.QLabel(
            "These three parameters map directly to SpeakJet MSA commands (23 Bend, 21 Speed, 20 Volume). "
            "Pitch (MSA 22) is controlled by your MIDI notes and transpose."
        )
        lbl_hw_hint.setWordWrap(True)
        lbl_hw_hint.setStyleSheet("color: #94a3b8; font-size: 11px;")
        hw.addWidget(lbl_hw_hint, 3, 0, 1, 3)
        lay.addWidget(grp_hw)

        # Group 2: Software Preview Shaping
        grp_pv = QtWidgets.QGroupBox("Software Preview Character (Approximate Preview Only)")
        pv = QtWidgets.QGridLayout(grp_pv)

        pv.addWidget(QtWidgets.QLabel("Formant Shift (0.88–1.14):"), 0, 0)
        self.sld_formant = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sld_formant.setRange(88, 114)
        self.sld_formant.setValue(int(round(self.working.formant_shift * 100)))
        self.lbl_formant = QtWidgets.QLabel(f"{self.working.formant_shift:.2f}x")
        self.lbl_formant.setFixedWidth(44)
        self.sld_formant.valueChanged.connect(lambda v: self.lbl_formant.setText(f"{v/100.0:.2f}x"))
        pv.addWidget(self.sld_formant, 0, 1)
        pv.addWidget(self.lbl_formant, 0, 2)

        pv.addWidget(QtWidgets.QLabel("Breathiness (0–100%):"), 1, 0)
        self.sld_breath = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sld_breath.setRange(0, 100)
        self.sld_breath.setValue(int(round(self.working.breathiness * 100)))
        self.lbl_breath = QtWidgets.QLabel(f"{self.sld_breath.value()}%")
        self.lbl_breath.setFixedWidth(44)
        self.sld_breath.valueChanged.connect(lambda v: self.lbl_breath.setText(f"{v}%"))
        pv.addWidget(self.sld_breath, 1, 1)
        pv.addWidget(self.lbl_breath, 1, 2)

        pv.addWidget(QtWidgets.QLabel("Consonant Emphasis:"), 2, 0)
        self.sld_cons = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sld_cons.setRange(50, 180)
        self.sld_cons.setValue(int(round(self.working.consonant_emphasis * 100)))
        self.lbl_cons = QtWidgets.QLabel(f"{self.working.consonant_emphasis:.2f}x")
        self.lbl_cons.setFixedWidth(44)
        self.sld_cons.valueChanged.connect(lambda v: self.lbl_cons.setText(f"{v/100.0:.2f}x"))
        pv.addWidget(self.sld_cons, 2, 1)
        pv.addWidget(self.lbl_cons, 2, 2)

        pv.addWidget(QtWidgets.QLabel("Vibrato Depth (cents):"), 3, 0)
        self.sld_vib = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sld_vib.setRange(0, 35)
        self.sld_vib.setValue(int(round(self.working.vibrato_depth_cents)))
        self.lbl_vib = QtWidgets.QLabel(f"{self.sld_vib.value()}c")
        self.lbl_vib.setFixedWidth(44)
        self.sld_vib.valueChanged.connect(lambda v: self.lbl_vib.setText(f"{v}c"))
        pv.addWidget(self.sld_vib, 3, 1)
        pv.addWidget(self.lbl_vib, 3, 2)

        lay.addWidget(grp_pv)

        # Save to global library checkbox
        self.chk_save_global = QtWidgets.QCheckBox("Also save to my reusable preset library (~/.speakjet_duet/presets.json)")
        self.chk_save_global.setChecked(True)
        lay.addWidget(self.chk_save_global)

        # Buttons
        btns = QtWidgets.QHBoxLayout()
        btn_aud = QtWidgets.QPushButton("Audition")
        btn_aud.clicked.connect(self._on_audition_clicked)
        btns.addWidget(btn_aud)
        btns.addStretch(1)

        btn_cancel = QtWidgets.QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QtWidgets.QPushButton("Apply & Save Preset")
        btn_save.setStyleSheet("background-color: #128c7e; color: white; font-weight: bold;")
        btn_save.clicked.connect(self._on_save_clicked)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_save)
        lay.addLayout(btns)

    def build_preset(self) -> VoicePreset:
        name = self.edit_name.text().strip() or "Custom Robot"
        return VoicePreset(
            name=name,
            timbre_bend=self.sld_bend.value(),
            speed=self.sld_speed.value(),
            level=self.sld_vol.value() / 127.0,
            formant_shift=self.sld_formant.value() / 100.0,
            breathiness=self.sld_breath.value() / 100.0,
            consonant_emphasis=self.sld_cons.value() / 100.0,
            vibrato_depth_cents=float(self.sld_vib.value()),
            vibrato_rate_hz=self.working.vibrato_rate_hz,
        )

    def _on_audition_clicked(self) -> None:
        if self.on_audition is not None:
            self.on_audition(self.build_preset())

    def _on_save_clicked(self) -> None:
        preset = self.build_preset()
        if preset.name in BUILTIN_PRESETS:
            preset.name = f"{preset.name} (Custom)"
        self.project.custom_presets[preset.name] = copy.deepcopy(preset)
        if self.chk_save_global.isChecked():
            user_lib = load_user_presets()
            user_lib[preset.name] = copy.deepcopy(preset)
            save_user_presets(user_lib)
        self.result_preset = preset
        self.accept()
