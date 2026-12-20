"""Lyrics and Pronunciation editor for Voice A and Voice B."""

from __future__ import annotations

from typing import List

from speakjet_duet.engine.controller import PerformanceEngineController
from speakjet_duet.lyrics.allophones import is_valid_allophone
from speakjet_duet.lyrics.compiler import LyricCompiler
from speakjet_duet.models.project import SyllableToken, VoiceId
from speakjet_duet.qt_compat import QtCore, QtWidgets, Signal


class VoiceLyricEditorPanel(QtWidgets.QFrame):
    """Single-voice lyric text box, compiler controls, and editable syllable/allophone table."""

    lyrics_committed = Signal(str)  # voice_id

    def __init__(self, voice_id: VoiceId, controller: PerformanceEngineController, parent=None) -> None:
        super().__init__(parent)
        self.voice_id = voice_id
        self.controller = controller
        self._populating = False
        self.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)

        accent = "#128c7e" if voice_id == VoiceId.A else "#b87424"
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(6)

        hdr = QtWidgets.QFrame()
        hdr.setStyleSheet(f"background-color: {accent}; border-top-left-radius: 4px; border-top-right-radius: 4px;")
        hl = QtWidgets.QHBoxLayout(hdr)
        hl.setContentsMargins(10, 6, 10, 6)
        lbl = QtWidgets.QLabel(f"Voice {voice_id.value} Lyrics & Pronunciation")
        lbl.setStyleSheet("font-weight: bold; color: #ffffff;")
        hl.addWidget(lbl)
        hl.addStretch(1)
        layout.addWidget(hdr)

        inner = QtWidgets.QVBoxLayout()
        inner.setContentsMargins(8, 4, 8, 4)

        self.txt_lyrics = QtWidgets.QPlainTextEdit()
        self.txt_lyrics.setPlaceholderText("Enter English lyrics (use hyphens to hint syllable splits, e.g. mu-sic)")
        self.txt_lyrics.setMaximumHeight(92)
        inner.addWidget(self.txt_lyrics)

        btn_row = QtWidgets.QHBoxLayout()
        btn_compile = QtWidgets.QPushButton("Compile & Commit")
        btn_compile.clicked.connect(self.compile_and_commit)
        btn_audition = QtWidgets.QPushButton("Audition Selected")
        btn_audition.clicked.connect(self._audition_selected)
        btn_join = QtWidgets.QPushButton("Join with Next")
        btn_join.clicked.connect(self._join_selected)
        btn_row.addWidget(btn_compile)
        btn_row.addWidget(btn_audition)
        btn_row.addWidget(btn_join)
        btn_row.addStretch(1)
        inner.addLayout(btn_row)

        self.lbl_warnings = QtWidgets.QLabel("")
        self.lbl_warnings.setStyleSheet("color: #fbbf24; font-size: 11px;")
        self.lbl_warnings.setWordWrap(True)
        inner.addWidget(self.lbl_warnings)

        self.table = QtWidgets.QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["#", "Syllable", "Onset", "Vowel Nucleus", "Ending", "Status"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.itemChanged.connect(self._on_cell_edited)
        inner.addWidget(self.table, 1)

        layout.addLayout(inner, 1)
        self.refresh_from_project()

    def refresh_from_project(self) -> None:
        self._populating = True
        tr = self.controller.project.track(self.voice_id)
        self.txt_lyrics.setPlainText(tr.lyrics_text)
        self._populate_table(tr.compiled_syllables)
        self._populating = False

    def _populate_table(self, syllables: List[SyllableToken]) -> None:
        self._populating = True
        self.table.setRowCount(len(syllables))
        unknown_count = 0
        for r, tok in enumerate(syllables):
            if tok.unknown_word:
                unknown_count += 1
            c0 = QtWidgets.QTableWidgetItem(str(r + 1))
            c0.setFlags(c0.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
            c1 = QtWidgets.QTableWidgetItem(tok.display_text)
            c2 = QtWidgets.QTableWidgetItem(" ".join(tok.onset))
            c3 = QtWidgets.QTableWidgetItem(" ".join(tok.nucleus))
            c4 = QtWidgets.QTableWidgetItem(" ".join(tok.ending))
            status = "Review (unknown)" if tok.unknown_word else ("Override" if tok.user_override else "OK")
            c5 = QtWidgets.QTableWidgetItem(status)
            c5.setFlags(c5.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)

            for col, item in enumerate((c0, c1, c2, c3, c4, c5)):
                self.table.setItem(r, col, item)
        self.table.resizeColumnsToContents()
        if unknown_count:
            self.lbl_warnings.setText(f"{unknown_count} syllable(s) from unknown words — review Onset/Nucleus/Ending.")
        else:
            self.lbl_warnings.setText(f"{len(syllables)} compiled syllable(s) ready.")
        self._populating = False

    def compile_and_commit(self) -> None:
        tr = self.controller.project.track(self.voice_id)
        text = self.txt_lyrics.toPlainText()
        compiler = LyricCompiler(self.controller.project.override_dictionary)
        res = compiler.compile_text(text)
        tr.lyrics_text = text
        tr.compiled_syllables = res.syllables
        tr.script_revision += 1
        self._populate_table(tr.compiled_syllables)
        self.controller.sync_project_settings()
        self.lyrics_committed.emit(self.voice_id.value)

    def _on_cell_edited(self, item: QtWidgets.QTableWidgetItem) -> None:
        if self._populating:
            return
        r = item.row()
        c = item.column()
        tr = self.controller.project.track(self.voice_id)
        if not (0 <= r < len(tr.compiled_syllables)):
            return
        tok = tr.compiled_syllables[r]
        val = item.text().strip()
        if c == 1:
            tok.display_text = val or tok.display_text
        elif c in (2, 3, 4):
            phones = [p.upper() for p in val.split() if p.strip()]
            invalid = [p for p in phones if not is_valid_allophone(p)]
            if invalid:
                self.lbl_warnings.setText(f"Invalid SpeakJet allophone(s): {', '.join(invalid)} (ignored)")
                self._populate_table(tr.compiled_syllables)
                return
            if c == 2:
                tok.onset = phones
            elif c == 3:
                tok.nucleus = phones or ["AX"]
            elif c == 4:
                tok.ending = phones
            tok.user_override = True
            tok.unknown_word = False
        tr.script_revision += 1
        self.controller.sync_project_settings()
        self.lyrics_committed.emit(self.voice_id.value)

    def _audition_selected(self) -> None:
        r = self.table.currentRow()
        if r < 0:
            r = 0
        self.controller.audition_syllable_token(self.voice_id, r, pitch=48 if self.voice_id == VoiceId.A else 55)

    def _join_selected(self) -> None:
        r = self.table.currentRow()
        tr = self.controller.project.track(self.voice_id)
        if not (0 <= r < len(tr.compiled_syllables) - 1):
            return
        a = tr.compiled_syllables[r]
        b = tr.compiled_syllables[r + 1]
        a.display_text = f"{a.display_text}{b.display_text}"
        a.ending = list(a.ending) + list(b.onset) + list(b.nucleus) + list(b.ending)
        a.user_override = True
        tr.compiled_syllables.pop(r + 1)
        tr.script_revision += 1
        self._populate_table(tr.compiled_syllables)
        self.controller.sync_project_settings()
        self.lyrics_committed.emit(self.voice_id.value)


class LyricsView(QtWidgets.QWidget):
    """Side-by-side Voice A and Voice B lyric editors."""

    lyrics_committed = Signal(str)

    def __init__(self, controller: PerformanceEngineController, parent=None) -> None:
        super().__init__(parent)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        self.panel_a = VoiceLyricEditorPanel(VoiceId.A, controller, self)
        self.panel_b = VoiceLyricEditorPanel(VoiceId.B, controller, self)
        self.panel_a.lyrics_committed.connect(self.lyrics_committed.emit)
        self.panel_b.lyrics_committed.connect(self.lyrics_committed.emit)
        layout.addWidget(self.panel_a, 1)
        layout.addWidget(self.panel_b, 1)

    def refresh_from_project(self) -> None:
        self.panel_a.refresh_from_project()
        self.panel_b.refresh_from_project()
