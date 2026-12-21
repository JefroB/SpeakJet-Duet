"""Two-chip beatbox editor. All musical changes live on the project."""

from speakjet_duet.engine.beats import (
    DEFAULT_BEAT_SPEED, EFFECTS_BY_ID, EFFECTS_BY_CODE, SOUND_EFFECT_CATALOG, BeatCompileError,
    compile_beat_expression, pattern_events,
)
from speakjet_duet.lyrics.beat_sounds import compile_sound
from speakjet_duet.models.project import BeatPattern, VoiceId
from speakjet_duet.qt_compat import QtCore, QtGui, QtWidgets, Signal

CHIP_COLORS = {"A": "#2dd4bf", "B": "#f6af50"}


class _Step(QtWidgets.QPushButton):
    """Draw the fractional part of a tail across each cell, under the focus ring."""

    tail = None

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.tail:
            left, right, color = self.tail
            p = QtGui.QPainter(self)
            p.fillRect(round(left*self.width()), self.height()-6,
                       max(1, round((right-left)*self.width())), 3, QtGui.QColor(color))
            p.end()


class BeatsView(QtWidgets.QWidget):
    role_changed = Signal(str, str)
    project_mutated = Signal(str)
    audition_requested = Signal(str, str)
    play_requested = Signal(bool)
    stop_requested = Signal()

    def __init__(self, project, on_before_edit, parent=None):
        super().__init__(parent)
        self.project = project
        self.before = on_before_edit
        self._playhead_step = -1
        self._build_ui()
        self.combo_builder_chip.currentTextChanged.connect(self._update_builder_preview)
        self.set_project(project)

    @property
    def active_pattern(self):
        return self.project.active_pattern

    @property
    def effect_nicknames(self):
        return self.project.effect_names

    def is_chip_locked(self, chip):
        return self.project.track(chip).role != "beatbox"

    def set_project(self, project):
        self.project = project
        for v, btn, spin in ((VoiceId.A, self.btn_role_a, self.spin_speed_a),
                             (VoiceId.B, self.btn_role_b, self.spin_speed_b)):
            enabled = not self.is_chip_locked(v)
            btn.setText(f"Voice {v.value} · {project.track(v).role.title()}")
            btn.setChecked(enabled)
            spin.setEnabled(enabled)
            with QtCore.QSignalBlocker(spin):
                spin.setValue(project.beat_speeds[v])
        active = [v.value for v in VoiceId if not self.is_chip_locked(v)]
        if active and self.combo_builder_chip.currentText() not in active:
            self.combo_builder_chip.setCurrentText(active[0])
        for i, v in enumerate(VoiceId):
            self.combo_builder_chip.model().item(i).setEnabled(v.value in active)
        self.btn_play.setEnabled(bool(active))
        with QtCore.QSignalBlocker(self.combo_pattern):
            self.combo_pattern.clear()
            for pat in project.patterns:
                self.combo_pattern.addItem(pat.name, pat.id)
            self.combo_pattern.setCurrentIndex(self.combo_pattern.findData(project.active_pattern_id))
        locked_tail = any(self.is_chip_locked(r.chip) and max(r.hits, default=-1) >= 16
                          for r in self.active_pattern.rows)
        self.combo_steps.setEnabled(not locked_tail)
        self.combo_steps.setToolTip("Switch the locked voice to Beatbox before trimming its hits." if locked_tail else "")
        with QtCore.QSignalBlocker(self.combo_steps):
            self.combo_steps.setCurrentText(str(self.active_pattern.steps))
        self._refresh_effect_list()
        self._update_builder_preview()
        self._rebuild_grid()

    def _commit(self, label, rebuild=True):
        if rebuild:
            self.set_project(self.project)
        else:
            self.refresh_timing()
        self.project_mutated.emit(label)

    def _on_role_button(self, chip, checked):
        self.role_changed.emit(chip, "beatbox" if checked else "sing")

    def _on_pattern_selected(self, index):
        if index >= 0:
            self.before("Select beat pattern")
            self.project.active_pattern_id = self.combo_pattern.itemData(index)
            self._commit("Select beat pattern")

    def _new(self, duplicate):
        self.before("Duplicate pattern" if duplicate else "New pattern")
        self.project.new_pattern(duplicate)
        self._commit("New beat pattern")

    def _on_steps_changed(self, text):
        count = int(text)
        if any(max(r.hits, default=-1) >= count for r in self.active_pattern.rows):
            if QtWidgets.QMessageBox.question(self, "Shorten pattern", "Remove hits after step 16?",
                                               defaultButton=QtWidgets.QMessageBox.StandardButton.No
                                               ) != QtWidgets.QMessageBox.StandardButton.Yes:
                with QtCore.QSignalBlocker(self.combo_steps):
                    self.combo_steps.setCurrentText(str(self.active_pattern.steps))
                return
        self.before("Resize beat pattern")
        self.active_pattern.resize(count)
        self._commit("Resize beat pattern")

    def _on_speed_changed(self, chip, value):
        if self.is_chip_locked(chip):
            return
        self.before("Beat speed")
        self.project.beat_speeds[VoiceId(chip)] = value
        self._update_builder_preview()
        self._commit("Beat speed", False)

    def set_effect_nickname(self, code, nickname):
        name = nickname.strip()
        if name:
            try:
                compile_beat_expression(name, {k: v for k, v in self.effect_nicknames.items() if k != code})
            except BeatCompileError:
                pass
            else:
                self.lbl_audition_status.setText("Choose a nickname that is not already a sound.")
                return
            if len(name.split()) != 1 or name.lower() in ("fast", "slow", "stress", "relax"):
                self.lbl_audition_status.setText("Use one word other than a modifier.")
                return
        self.before("Rename effect")
        if name:
            self.effect_nicknames[code] = name
        else:
            self.effect_nicknames.pop(code, None)
        self._commit("Rename effect")

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # --- Top Bar ---
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)

        self.btn_role_a = QtWidgets.QPushButton("Voice A: Sing")
        self.btn_role_a.setCheckable(True)
        self.btn_role_a.clicked.connect(lambda checked: self._on_role_button("A", checked))
        top.addWidget(self.btn_role_a)

        self.btn_role_b = QtWidgets.QPushButton("Voice B: Beatbox")
        self.btn_role_b.setCheckable(True)
        self.btn_role_b.clicked.connect(lambda checked: self._on_role_button("B", checked))
        top.addWidget(self.btn_role_b)

        top.addSpacing(8)
        top.addWidget(QtWidgets.QLabel("Pattern:"))
        self.combo_pattern = QtWidgets.QComboBox()
        self.combo_pattern.currentIndexChanged.connect(self._on_pattern_selected)
        top.addWidget(self.combo_pattern)

        self.btn_new_pattern = QtWidgets.QPushButton("+")
        self.btn_new_pattern.setToolTip("New empty pattern")
        self.btn_new_pattern.setFixedWidth(28)
        self.btn_new_pattern.clicked.connect(lambda: self._new(False))
        top.addWidget(self.btn_new_pattern)

        self.btn_dup_pattern = QtWidgets.QPushButton("Dup")
        self.btn_dup_pattern.setToolTip("Duplicate current pattern")
        self.btn_dup_pattern.clicked.connect(lambda: self._new(True))
        top.addWidget(self.btn_dup_pattern)

        top.addWidget(QtWidgets.QLabel("Steps:"))
        self.combo_steps = QtWidgets.QComboBox()
        self.combo_steps.addItems(["16", "32"])
        self.combo_steps.currentTextChanged.connect(self._on_steps_changed)
        top.addWidget(self.combo_steps)

        top.addWidget(QtWidgets.QLabel("Spd A:"))
        self.spin_speed_a = QtWidgets.QSpinBox()
        self.spin_speed_a.setRange(0, 127)
        self.spin_speed_a.setKeyboardTracking(False)
        self.spin_speed_a.setValue(DEFAULT_BEAT_SPEED)
        self.spin_speed_a.valueChanged.connect(lambda v: self._on_speed_changed("A", v))
        top.addWidget(self.spin_speed_a)

        top.addWidget(QtWidgets.QLabel("Spd B:"))
        self.spin_speed_b = QtWidgets.QSpinBox()
        self.spin_speed_b.setRange(0, 127)
        self.spin_speed_b.setKeyboardTracking(False)
        self.spin_speed_b.setValue(DEFAULT_BEAT_SPEED)
        self.spin_speed_b.valueChanged.connect(lambda v: self._on_speed_changed("B", v))
        top.addWidget(self.spin_speed_b)

        self.btn_play = QtWidgets.QPushButton("▶ Play")
        self.btn_play.clicked.connect(lambda: self.play_requested.emit(self.btn_loop.isChecked()))
        top.addWidget(self.btn_play)

        self.btn_loop = QtWidgets.QPushButton("⟳ Loop")
        self.btn_loop.setCheckable(True)
        self.btn_loop.setChecked(True)
        top.addWidget(self.btn_loop)

        self.btn_stop = QtWidgets.QPushButton("■")
        self.btn_stop.setToolTip("Stop pattern playback")
        self.btn_stop.setFixedWidth(28)
        self.btn_stop.clicked.connect(lambda: self.stop_requested.emit())
        top.addWidget(self.btn_stop)

        top.addStretch(1)

        self.btn_toggle_builder = QtWidgets.QPushButton("Sound Builder ▸")
        self.btn_toggle_builder.setCheckable(True)
        self.btn_toggle_builder.setChecked(True)
        self.btn_toggle_builder.toggled.connect(self._on_toggle_builder)
        top.addWidget(self.btn_toggle_builder)

        root.addLayout(top)

        # --- Main Splitter: Grid (left) + Sound Builder (right) ---
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)

        # Left: Step Grid inside scroll area
        grid_container = QtWidgets.QWidget()
        grid_vbox = QtWidgets.QVBoxLayout(grid_container)
        grid_vbox.setContentsMargins(0, 0, 0, 0)
        tables = QtWidgets.QHBoxLayout()
        tables.setSpacing(0)
        self.labels = QtWidgets.QTableWidget(0, 1)
        self.grid = QtWidgets.QTableWidget()
        for table in (self.labels, self.grid):
            table.verticalHeader().hide()
            table.verticalHeader().setDefaultSectionSize(36)
            table.horizontalHeader().setFixedHeight(30)
            table.setShowGrid(False)
            table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
            table.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
            table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
            table.setStyleSheet("QHeaderView::section {background:#202936; border:0; color:#cbd5e1;} "
                                "QTableWidget {border:0;background:#111419;}")
            tables.addWidget(table)
        self.labels.setFixedWidth(232)
        self.labels.horizontalHeader().setStretchLastSection(True)
        self.labels.setHorizontalHeaderLabels(["Audition                 Chip   Mute"])
        self.labels.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.labels.verticalScrollBar().valueChanged.connect(self.grid.verticalScrollBar().setValue)
        self.grid.verticalScrollBar().valueChanged.connect(self.labels.verticalScrollBar().setValue)
        self.grid.horizontalHeader().setMinimumSectionSize(27)
        self.grid.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        grid_vbox.addLayout(tables, 1)
        self.lbl_grid_status = QtWidgets.QLabel("Timings are SpeakJet manual estimates until measured on board.")
        self.lbl_grid_status.setWordWrap(True)
        self.lbl_grid_status.setStyleSheet("color: #94a3b8; font-size: 11px;")
        grid_vbox.addWidget(self.lbl_grid_status)
        self.splitter.addWidget(grid_container)

        # Right: Sound Builder panel
        self.builder_panel = QtWidgets.QGroupBox("Sound Builder")
        self.builder_panel.setMinimumWidth(280)
        b_lay = QtWidgets.QVBoxLayout(self.builder_panel)
        b_lay.setSpacing(6)

        expr_row = QtWidgets.QHBoxLayout()
        self.edit_expr = QtWidgets.QLineEdit("P F")
        self.edit_expr.setPlaceholderText("e.g. Fast P F, T S, PISTOL")
        self.edit_expr.textChanged.connect(self._update_builder_preview)
        expr_row.addWidget(self.edit_expr, 1)

        self.btn_audition_a = QtWidgets.QPushButton("▶ A")
        self.btn_audition_a.clicked.connect(lambda: self._audition_builder("A"))
        expr_row.addWidget(self.btn_audition_a)

        self.btn_audition_b = QtWidgets.QPushButton("▶ B")
        self.btn_audition_b.clicked.connect(lambda: self._audition_builder("B"))
        expr_row.addWidget(self.btn_audition_b)
        b_lay.addLayout(expr_row)

        mod_row = QtWidgets.QHBoxLayout()
        for mod in ("Fast", "Slow", "Stress", "Relax"):
            btn = QtWidgets.QPushButton(mod)
            btn.clicked.connect(lambda _=False, m=mod: self._insert_builder_token(m))
            mod_row.addWidget(btn)
        b_lay.addLayout(mod_row)

        self.lbl_builder_info = QtWidgets.QLabel("")
        self.lbl_builder_info.setWordWrap(True)
        b_lay.addWidget(self.lbl_builder_info)

        add_row_bar = QtWidgets.QHBoxLayout()
        add_row_bar.addWidget(QtWidgets.QLabel("Target:"))
        self.combo_builder_chip = QtWidgets.QComboBox()
        self.combo_builder_chip.addItems(["A", "B"])
        self.combo_builder_chip.setCurrentText("B")
        add_row_bar.addWidget(self.combo_builder_chip)

        self.btn_add_row = QtWidgets.QPushButton("Add as row")
        self.btn_add_row.clicked.connect(self.add_builder_as_row)
        self.btn_cancel = QtWidgets.QPushButton("Cancel")
        self.btn_cancel.setToolTip("Discard this expression without editing the pattern")
        self.btn_cancel.clicked.connect(self.edit_expr.clear)
        add_row_bar.addWidget(self.btn_add_row, 1)
        add_row_bar.addWidget(self.btn_cancel)
        b_lay.addLayout(add_row_bar)

        # Effect Browser & Renamer
        grp_row = QtWidgets.QHBoxLayout()
        grp_row.addWidget(QtWidgets.QLabel("Effects:"))
        self.combo_effect_group = QtWidgets.QComboBox()
        self.combo_effect_group.addItems(["all", "misc", "robot", "alarm", "beeps", "biological", "phone"])
        self.combo_effect_group.currentTextChanged.connect(self._refresh_effect_list)
        grp_row.addWidget(self.combo_effect_group, 1)
        b_lay.addLayout(grp_row)

        self.list_effects = QtWidgets.QListWidget()
        self.list_effects.setToolTip("Double-click an effect to append it to the sound above.")
        self.list_effects.itemDoubleClicked.connect(self._on_effect_double_clicked)
        b_lay.addWidget(self.list_effects, 1)

        rename_row = QtWidgets.QHBoxLayout()
        self.edit_nickname = QtWidgets.QLineEdit()
        self.edit_nickname.setPlaceholderText("Nickname selected effect (e.g. laser)")
        rename_row.addWidget(self.edit_nickname, 1)
        self.btn_rename_effect = QtWidgets.QPushButton("Rename")
        self.btn_rename_effect.clicked.connect(self._on_rename_selected_effect)
        rename_row.addWidget(self.btn_rename_effect)
        b_lay.addLayout(rename_row)

        self.lbl_audition_status = QtWidgets.QLabel("")
        self.lbl_audition_status.setStyleSheet("color: #94a3b8; font-size: 11px;")
        self.lbl_audition_status.setWordWrap(True)
        b_lay.addWidget(self.lbl_audition_status)

        self.splitter.addWidget(self.builder_panel)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 1)
        root.addWidget(self.splitter, 1)

        self._step_buttons = {}

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    def _on_toggle_builder(self, visible: bool) -> None:
        self.builder_panel.setVisible(visible)
        self.btn_toggle_builder.setText("Sound Builder ▸" if visible else "Sound Builder ◂")

    def _insert_builder_token(self, token: str) -> None:
        cur = self.edit_expr.text().strip()
        if token.lower() in ("fast", "slow", "stress", "relax"):
            # Apply to the selected component, or the first sound when there is no selection.
            selected = self.edit_expr.selectionStart()
            index = len(self.edit_expr.text()[:selected].split()) if selected >= 0 else 0
            words = cur.split()
            if index and words[index-1].lower() in ("fast", "slow", "stress", "relax"):
                index -= 1
            if index < len(words) and words[index].lower() in ("fast", "slow", "stress", "relax"):
                words.pop(index)
            words.insert(index, token)
            self.edit_expr.setText(" ".join(words))
        else:
            self.edit_expr.setText(f"{cur} {token}".strip())

    def _refresh_effect_list(self) -> None:
        group = self.combo_effect_group.currentText()
        self.list_effects.clear()
        for eff in SOUND_EFFECT_CATALOG:
            if group != "all" and eff.group != group:
                continue
            nick = self.effect_nicknames.get(eff.code)
            label = f"{eff.canonical_id} — {nick} ({eff.default_name}, ~{int(eff.duration_ms)} ms)" if nick else f"{eff.canonical_id} — {eff.default_name} (~{int(eff.duration_ms)} ms)"
            item = QtWidgets.QListWidgetItem(label)
            item.setToolTip(label)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, eff.code)
            self.list_effects.addItem(item)

    def _on_effect_double_clicked(self, item: QtWidgets.QListWidgetItem) -> None:
        code = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if code in EFFECTS_BY_CODE:
            self._insert_builder_token(EFFECTS_BY_CODE[code].canonical_id)

    def _on_rename_selected_effect(self) -> None:
        item = self.list_effects.currentItem()
        if item is None:
            return
        code = item.data(QtCore.Qt.ItemDataRole.UserRole)
        self.set_effect_nickname(int(code), self.edit_nickname.text())
        self.edit_nickname.clear()

    # ------------------------------------------------------------------
    def _update_builder_preview(self):
        chip = self.combo_builder_chip.currentText()
        try:
            sound = compile_sound(self.edit_expr.text(), self.project.beat_speeds[chip], self.effect_nicknames)
            tokens = " · ".join(f"{c.token} ({c.code})" for c in sound.components)
            self.lbl_builder_info.setText(f"{tokens[:85]}\n{sound.sound_count} components · ~{sound.duration_ms:.1f} ms")
            self.lbl_builder_info.setStyleSheet("color:#2dd4bf")
            self.btn_add_row.setEnabled(not self.is_chip_locked(chip))
        except ValueError as exc:
            self.lbl_builder_info.setText(str(exc))
            self.lbl_builder_info.setStyleSheet("color:#f87171")
            self.btn_add_row.setEnabled(False)

    def _audition_builder(self, chip):
        try:
            sound = compile_beat_expression(self.edit_expr.text(), self.effect_nicknames)
        except ValueError as exc:
            self.lbl_audition_status.setText(str(exc))
            return
        self.audition_requested.emit(chip, sound.expression)

    def add_builder_as_row(self):
        chip = self.combo_builder_chip.currentText()
        if not self.btn_add_row.isEnabled() or self.is_chip_locked(chip):
            return
        words = self.edit_expr.text().split()
        components = compile_beat_expression(self.edit_expr.text(), self.effect_nicknames).components
        it = iter(words)
        canonical = []
        for c in components:
            if c.modifier:
                canonical.append(next(it))
            word = next(it)
            canonical.append(c.token if c.kind == "effect" else word.upper())
        self.before("Add beat sound")
        row = self.active_pattern.add_row(chip, " ".join(canonical))
        self._commit("Add beat sound")
        self.grid.scrollToBottom()
        return row

    def _remove(self, row):
        if self.is_chip_locked(row.chip):
            return
        if row.hits and QtWidgets.QMessageBox.question(
                self, "Remove row", f"Remove {row.sound} and its {len(row.hits)} hits?",
                defaultButton=QtWidgets.QMessageBox.StandardButton.No) != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.before("Remove beat row")
        self.active_pattern.remove_row(row)
        self._commit("Remove beat row")

    def _move(self, row):
        target = VoiceId.A if row.chip == VoiceId.B else VoiceId.B
        if self.is_chip_locked(target) or self.is_chip_locked(row.chip):
            return
        collisions = sorted(step+1 for r in self.active_pattern.rows if r.chip == target for step in row.hits & r.hits)
        if collisions:
            self.lbl_grid_status.setText(f"Voice {target.value} already has hits on steps {collisions}")
            return
        self.before("Move beat row")
        self.active_pattern.reassign(row, target)
        self._commit("Move beat row")

    def _mute(self, row):
        if not self.is_chip_locked(row.chip):
            self.before("Mute beat row")
            row.muted = not row.muted
            self._commit("Mute beat row", False)

    def _rebuild_grid(self):
        pat = self.active_pattern
        self._display_rows = pat.rows
        if not pat.rows and not pat.initialized and all(self.is_chip_locked(v) for v in VoiceId):
            # Show the starter vocabulary before the first chip is assigned.
            demo = BeatPattern()
            demo.seed(VoiceId.B)
            self._display_rows = demo.rows
        scroll = self.grid.verticalScrollBar().value()
        for table in (self.labels, self.grid):
            table.setRowCount(0)
            table.setRowCount(len(self._display_rows))
        self.grid.setColumnCount(pat.steps)
        self.grid.setHorizontalHeaderLabels([str(i+1) for i in range(pat.steps)])
        self._step_buttons.clear()
        for index, row in enumerate(self._display_rows):
            locked = self.is_chip_locked(row.chip)
            panel = QtWidgets.QWidget()
            layout = QtWidgets.QHBoxLayout(panel)
            layout.setContentsMargins(1, 2, 3, 2)
            layout.setSpacing(2)
            panel.setStyleSheet("QPushButton {padding:2px} QPushButton:disabled {color:#64748b}")
            panel.setEnabled(not locked)
            name = self.effect_nicknames.get(EFFECTS_BY_ID[row.sound].code, row.sound) if row.sound in EFFECTS_BY_ID else row.sound
            play = QtWidgets.QPushButton("▶ " + name[:13])
            play.setToolTip(f"Audition {row.sound} on {row.chip.value}")
            play.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
            play.clicked.connect(lambda _, r=row: self.audition_requested.emit(r.chip.value, r.sound))
            layout.addWidget(play, 1)
            for title, tip, action in ((row.chip.value, "Move to other beat chip", self._move),
                                        ("M", "Mute row", self._mute), ("×", "Remove row", self._remove)):
                btn = QtWidgets.QPushButton(title)
                btn.setFixedWidth(29)
                btn.setToolTip(tip)
                if title == "M":
                    btn.setCheckable(True)
                    btn.setChecked(row.muted)
                elif title != "×":
                    btn.setStyleSheet(f"color:{CHIP_COLORS[title]};font-weight:bold")
                    btn.setEnabled(all(not self.is_chip_locked(v) for v in VoiceId))
                btn.clicked.connect(lambda _, fn=action, r=row: fn(r))
                layout.addWidget(btn)
            self.labels.setCellWidget(index, 0, panel)
            for step in range(pat.steps):
                btn = _Step()
                btn.setEnabled(not locked)
                btn.setAccessibleName(f"{row.chip.value} {row.sound} step {step+1}")
                btn.clicked.connect(lambda _, i=index, s=step: self._on_step_clicked(i, s))
                self.grid.setCellWidget(index, step, btn)
                self._step_buttons[index, step] = btn
        self.grid.verticalScrollBar().setValue(scroll)
        self.refresh_timing()

    def _on_step_clicked(self, index, step):
        row = self._display_rows[index]
        if self.is_chip_locked(row.chip):
            return
        self.before("Toggle beat")
        self.active_pattern.toggle(row, step)
        self._commit("Toggle beat", False)

    def set_playhead_tick(self, tick):
        step = -1 if tick < 0 else (tick * 4 // self.project.ppq) % self.active_pattern.steps
        if step != self._playhead_step:
            self._playhead_step = step
            self._header()

    def _header(self):
        for step in range(self.active_pattern.steps):
            current = self._playhead_step == step
            self.grid.horizontalHeaderItem(step).setText(("▼" if current else "") + str(step+1))

    def refresh_timing(self):
        pat = self.active_pattern
        self._header()
        self._last_events = {(e.chip, e.step): e for e in pattern_events(self.project)}
        tails = {}
        step_ms = 15000 / self.project.tempo_bpm
        for ev in self._last_events.values():
            if ev.skipped:
                continue
            left = ev.step + ev.delay_ms / step_ms
            right = left + ev.duration_ms / step_ms
            for column in range(int(left), min(int(right)+1, int(left)+pat.steps+1)):
                if column < right:
                    tails[ev.row_id, column % pat.steps] = (max(0., left-column), min(1., right-column),
                                                           "#e2e8f0" if column == ev.step else CHIP_COLORS[ev.chip])
        for (index, step), btn in self._step_buttons.items():
            row = self._display_rows[index]
            hit = step in row.hits
            ev = self._last_events.get((row.chip.value, step)) if hit else None
            btn.tail = tails.get((row.id, step))
            group = max(1, 16 // self.project.time_sig_denominator)
            color = "#273241" if step % group == 0 else "#1c2430"
            text, tip = "", f"{row.sound} · step {step+1}"
            if self.is_chip_locked(row.chip) or row.muted or (hit and ev is None):
                text, color = ("■", "#526071") if hit else ("", "#151b23")
                tip += " · inactive"
            elif ev:
                text, color = "■", CHIP_COLORS[ev.chip]
                tip += f" · ~{ev.duration_ms:.1f} ms"
                if ev.delay_ms:
                    text, color = ("×", "#fa8282") if ev.skipped else ("!", "#fbbf24")
                    tip += f" · {'skipped' if ev.skipped else 'late'} +{ev.delay_ms:.1f} ms"
            btn.setText(text)
            btn.setToolTip(tip)
            btn.setStyleSheet(f"QPushButton {{background:{color};border:2px solid #111419;"
                              "padding:0;color:#111827;font-weight:bold} QPushButton:focus {border:2px solid white}")
            btn.update()
        self.lbl_grid_status.setText(
            "Switch A or B to Beatbox above to edit steps. Vocal notes stay saved."
            if all(self.is_chip_locked(v) for v in VoiceId)
            else "Estimated tails   ·   ! late   ·   × skipped (one step late)   ·   Preview sounds are approximate")
