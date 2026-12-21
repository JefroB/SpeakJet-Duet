"""Interactive two-voice Piano Roll matching the SpeakJet Duet studio layout:
- Left sidebar with Voice A (teal) and Voice B (amber) control cards + Articulation/Range.
- Pinned, horizontally scroll-synced Top Bar (Ruler + Loop bounds + pixel-aligned A & B syllable overview).
- Vertically & horizontally scrollable Piano Grid (keyboard, glowing notes, ghost outlines, playhead).
- Pinned, horizontally scroll-synced Bottom Bar (Lyrics phrase brackets + Velocity lane).
- Inline Voice A & Voice B quick-lyrics boxes with clickable syllable pills and 'Edit pronunciation'.
"""

from __future__ import annotations

import copy
import math
import uuid
from typing import Dict, List, Optional, Set

from speakjet_duet.engine.articulation import DerivedNoteAssignment, derive_timeline_syllable_map
from speakjet_duet.lyrics.compiler import LyricCompiler
from speakjet_duet.models.pitch import BASELINE_MAX_MIDI, BASELINE_MIN_MIDI, midi_note_name, resolve_pitch
from speakjet_duet.models.project import (
    BUILTIN_PRESETS,
    ArticulationMode,
    NoteEvent,
    Project,
    VoiceId,
    all_available_presets,
)
from speakjet_duet.qt_compat import QtCore, QtGui, QtWidgets, Signal

KEY_WIDTH = 56
RULER_HEIGHT = 22
OVERVIEW_ROW_HEIGHT = 24
OVERVIEW_TOTAL_HEIGHT = OVERVIEW_ROW_HEIGHT * 2 + 6
TOP_BAR_HEIGHT = RULER_HEIGHT + OVERVIEW_TOTAL_HEIGHT
SYLLABLE_LANE_HEIGHT = 32
VELOCITY_LANE_HEIGHT = 54
BOTTOM_BAR_HEIGHT = SYLLABLE_LANE_HEIGHT + VELOCITY_LANE_HEIGHT

MIN_PITCH_VIEW = 24  # C1
MAX_PITCH_VIEW = 62  # D4

BLACK_KEY_PCS = {1, 3, 6, 8, 10}


class _TopRulerOverviewBar(QtWidgets.QWidget):
    """Pinned top widget: Bar ruler, loop region, and pixel-aligned Voice A / Voice B overview rows."""

    seek_requested = Signal(int)
    voice_clicked = Signal(str)
    loop_changed = Signal()

    def __init__(self, canvas: "PianoRollCanvas", parent=None) -> None:
        super().__init__(parent)
        self.canvas = canvas
        self.scroll_x: int = 0
        self._drag_mode: Optional[str] = None
        self.setFixedHeight(TOP_BAR_HEIGHT)

    def set_scroll_x(self, x: int) -> None:
        self.scroll_x = x
        self.update()

    def _tick_to_vx(self, tick: int) -> float:
        return KEY_WIDTH + self.canvas._tick_to_x_offset(tick) - self.scroll_x

    def _vx_to_tick(self, vx: float, snap: bool = False) -> int:
        return self.canvas._x_to_tick(vx + self.scroll_x, snap=snap)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = event.position().toPoint()
        if pos.y() < RULER_HEIGHT and pos.x() >= KEY_WIDTH:
            ls_x = self._tick_to_vx(self.canvas.project.loop.start_tick)
            le_x = self._tick_to_vx(self.canvas.project.loop.end_tick)
            if abs(pos.x() - ls_x) <= 7:
                self._drag_mode = "loop_start"
                return
            if abs(pos.x() - le_x) <= 7:
                self._drag_mode = "loop_end"
                return
            tick = self._vx_to_tick(pos.x(), snap=(self.canvas.snap_ticks > 0))
            self.canvas.set_playhead_tick(tick)
            self.seek_requested.emit(tick)
            return

        if pos.y() >= RULER_HEIGHT:
            row_idx = (pos.y() - RULER_HEIGHT - 3) // OVERVIEW_ROW_HEIGHT
            self.voice_clicked.emit("A" if row_idx <= 0 else "B")

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._drag_mode not in ("loop_start", "loop_end"):
            return
        t = self._vx_to_tick(event.position().x(), snap=(self.canvas.snap_ticks > 0))
        if self._drag_mode == "loop_start" and t < self.canvas.project.loop.end_tick - 60:
            self.canvas.project.loop.start_tick = t
            self.update()
        elif self._drag_mode == "loop_end" and t > self.canvas.project.loop.start_tick + 60:
            self.canvas.project.loop.end_tick = t
            self.update()

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._drag_mode in ("loop_start", "loop_end"):
            self.loop_changed.emit()
        self._drag_mode = None

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        w = self.width()
        proj = self.canvas.project

        p.fillRect(0, 0, w, RULER_HEIGHT, QtGui.QColor("#111419"))
        p.fillRect(0, RULER_HEIGHT, w, OVERVIEW_TOTAL_HEIGHT, QtGui.QColor("#171b22"))

        # Loop highlight on ruler
        if proj.loop.enabled:
            lx1 = int(self._tick_to_vx(proj.loop.start_tick))
            lx2 = int(self._tick_to_vx(proj.loop.end_tick))
            p.save()
            p.setClipRect(KEY_WIDTH, 0, w - KEY_WIDTH, RULER_HEIGHT)
            p.fillRect(lx1, 2, max(2, lx2 - lx1), RULER_HEIGHT - 4, QtGui.QColor(20, 184, 166, 65))
            p.setPen(QtGui.QPen(QtGui.QColor("#14b8a6"), 2))
            p.drawLine(lx1, 2, lx1, RULER_HEIGHT - 2)
            p.drawLine(lx2, 2, lx2, RULER_HEIGHT - 2)
            p.restore()

        # Vertical bar lines & bar numbers
        bpb = proj.time_sig_numerator
        total_beats = int((w + self.scroll_x - KEY_WIDTH) / self.canvas.pixels_per_beat) + 2
        p.save()
        p.setClipRect(KEY_WIDTH, 0, w - KEY_WIDTH, self.height())
        for b in range(total_beats):
            x = int(KEY_WIDTH + b * self.canvas.pixels_per_beat - self.scroll_x)
            if x < KEY_WIDTH - 2:
                continue
            is_bar = (b % bpb) == 0
            p.setPen(QtGui.QColor("#475569") if is_bar else QtGui.QColor("#252b36"))
            p.drawLine(x, RULER_HEIGHT, x, self.height())
            if is_bar:
                p.setPen(QtGui.QColor("#cbd5e1"))
                p.drawText(x + 4, 15, str((b // bpb) + 1))

        # Overview pills for A and B (pixel-aligned with piano roll notes!)
        self._paint_row_pills(p, VoiceId.A, RULER_HEIGHT + 3, self.canvas._assignments_a)
        self._paint_row_pills(p, VoiceId.B, RULER_HEIGHT + 3 + OVERVIEW_ROW_HEIGHT, self.canvas._assignments_b)

        # Playhead + top triangle
        px = int(self._tick_to_vx(self.canvas.playhead_tick))
        p.setPen(QtGui.QPen(QtGui.QColor("#2dd4bf"), 2))
        p.drawLine(px, RULER_HEIGHT - 4, px, self.height())
        tri = QtGui.QPolygon([
            QtCore.QPoint(px - 6, RULER_HEIGHT - 9),
            QtCore.QPoint(px + 6, RULER_HEIGHT - 9),
            QtCore.QPoint(px, RULER_HEIGHT - 1),
        ])
        p.setBrush(QtGui.QColor("#2dd4bf"))
        p.drawPolygon(tri)
        p.restore()

        # Left gutter labels ("A" and "B")
        for vid, y in ((VoiceId.A, RULER_HEIGHT + 3), (VoiceId.B, RULER_HEIGHT + 3 + OVERVIEW_ROW_HEIGHT)):
            is_active = vid == self.canvas.active_voice
            accent = QtGui.QColor("#128c7e") if vid == VoiceId.A else QtGui.QColor("#b87424")
            p.fillRect(0, y, KEY_WIDTH - 2, OVERVIEW_ROW_HEIGHT - 3, accent if is_active else QtGui.QColor("#1c212b"))
            p.setPen(QtGui.QColor("#ffffff") if is_active else QtGui.QColor("#94a3b8"))
            p.drawText(QtCore.QRect(0, y, KEY_WIDTH - 2, OVERVIEW_ROW_HEIGHT - 3), QtCore.Qt.AlignmentFlag.AlignCenter, vid.value)

        p.setPen(QtGui.QColor("#2b323f"))
        p.drawLine(0, self.height() - 1, w, self.height() - 1)

    def _paint_row_pills(self, p: QtGui.QPainter, vid: VoiceId, y: int, assignments: Dict[str, DerivedNoteAssignment]) -> None:
        accent = QtGui.QColor("#128c7e") if vid == VoiceId.A else QtGui.QColor("#b87424")
        border = QtGui.QColor("#2dd4bf") if vid == VoiceId.A else QtGui.QColor("#fbbf24")
        if self.canvas.project.track(vid).role == "beatbox":
            accent, border = QtGui.QColor("#343c49"), QtGui.QColor("#586476")
        groups: Dict[int, List[DerivedNoteAssignment]] = {}
        for a in assignments.values():
            if a.phrase_group_id > 0:
                groups.setdefault(a.phrase_group_id, []).append(a)
        for items in groups.values():
            x1 = self._tick_to_vx(min(i.start_tick for i in items))
            x2 = self._tick_to_vx(max(i.end_tick for i in items))
            rect = QtCore.QRectF(x1, y + 1, max(18.0, x2 - x1), OVERVIEW_ROW_HEIGHT - 5)
            p.setBrush(accent)
            p.setPen(QtGui.QPen(border, 1))
            p.drawRoundedRect(rect, 4, 4)
            p.setPen(QtGui.QColor("#ffffff"))
            p.drawText(rect, QtCore.Qt.AlignmentFlag.AlignCenter, items[0].syllable_label)


class _BottomLyricsVelocityBar(QtWidgets.QWidget):
    """Pinned bottom widget: Lyrics phrase brackets + Velocity lane, horizontally aligned with grid."""

    velocity_edited = Signal()

    def __init__(self, canvas: "PianoRollCanvas", parent=None) -> None:
        super().__init__(parent)
        self.canvas = canvas
        self.scroll_x: int = 0
        self._drag_note_id: Optional[str] = None
        self.setFixedHeight(BOTTOM_BAR_HEIGHT)

    def set_scroll_x(self, x: int) -> None:
        self.scroll_x = x
        self.update()

    def _tick_to_vx(self, tick: int) -> float:
        return KEY_WIDTH + self.canvas._tick_to_x_offset(tick) - self.scroll_x

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if self.canvas.locked:
            self._drag_note_id = None
            return
        pos = event.position().toPoint()
        if pos.y() >= SYLLABLE_LANE_HEIGHT and pos.x() >= KEY_WIDTH:
            tr = self.canvas.project.track(self.canvas.active_voice)
            for n in tr.notes:
                if abs(pos.x() - self._tick_to_vx(n.start_tick)) <= 8:
                    self.canvas._begin_undoable("Edit velocity")
                    self._drag_note_id = n.note_id
                    self._apply_vel(n, pos.y())
                    return

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if self.canvas.locked:
            self._drag_note_id = None
            return
        if not self._drag_note_id:
            return
        tr = self.canvas.project.track(self.canvas.active_voice)
        for n in tr.notes:
            if n.note_id == self._drag_note_id:
                self._apply_vel(n, int(event.position().y()))
                break

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self.canvas.locked:
            self._drag_note_id = None
            return
        if self._drag_note_id:
            self._drag_note_id = None
            self.velocity_edited.emit()

    def _apply_vel(self, note: NoteEvent, y: int) -> None:
        top = SYLLABLE_LANE_HEIGHT + 4
        h = VELOCITY_LANE_HEIGHT - 8
        ratio = 1.0 - max(0.0, min(1.0, (y - top) / float(max(1, h))))
        vel = max(1, min(127, int(round(ratio * 126)) + 1))
        if note.note_id in self.canvas.selected_ids:
            # Standard behaviour: editing a selected note's velocity edits the whole selection.
            for n in self.canvas.selected_notes():
                n.velocity = vel
        else:
            note.velocity = vel
        self.canvas.selection_changed.emit()
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        w = self.width()
        proj = self.canvas.project
        vid = self.canvas.active_voice
        tr = proj.track(vid)
        asgn_map = self.canvas._active_assignments()

        p.fillRect(0, 0, w, SYLLABLE_LANE_HEIGHT, QtGui.QColor("#14181f"))
        p.fillRect(0, SYLLABLE_LANE_HEIGHT, w, VELOCITY_LANE_HEIGHT, QtGui.QColor("#111419"))
        p.setPen(QtGui.QColor("#2b323f"))
        p.drawLine(0, 0, w, 0)
        p.drawLine(0, SYLLABLE_LANE_HEIGHT, w, SYLLABLE_LANE_HEIGHT)

        # Bar/beat lines
        bpb = proj.time_sig_numerator
        total_beats = int((w + self.scroll_x - KEY_WIDTH) / self.canvas.pixels_per_beat) + 2
        p.save()
        p.setClipRect(KEY_WIDTH, 0, w - KEY_WIDTH, self.height())
        for b in range(total_beats):
            x = int(KEY_WIDTH + b * self.canvas.pixels_per_beat - self.scroll_x)
            if x < KEY_WIDTH - 2:
                continue
            is_bar = (b % bpb) == 0
            p.setPen(QtGui.QColor("#475569") if is_bar else QtGui.QColor("#222732"))
            p.drawLine(x, 0, x, self.height())

        # Lyrics phrase brackets
        groups: Dict[int, List[DerivedNoteAssignment]] = {}
        for a in asgn_map.values():
            if a.phrase_group_id > 0:
                groups.setdefault(a.phrase_group_id, []).append(a)
        accent = QtGui.QColor("#2dd4bf") if vid == VoiceId.A else QtGui.QColor("#fbbf24")
        by = 9
        for items in groups.values():
            items.sort(key=lambda a: a.start_tick)
            x1 = int(self._tick_to_vx(items[0].start_tick))
            x2 = int(self._tick_to_vx(max(a.end_tick for a in items)))
            p.setPen(QtGui.QPen(accent, 1.5))
            p.drawLine(x1, by, max(x1 + 8, x2), by)
            p.drawLine(x1, by - 4, x1, by)
            p.drawLine(max(x1 + 8, x2), by - 4, max(x1 + 8, x2), by)
            p.setPen(QtGui.QColor("#f1f5f9"))
            p.drawText(QtCore.QRect(x1, by + 2, max(36, x2 - x1), 18), QtCore.Qt.AlignmentFlag.AlignCenter, items[0].syllable_label)

        # Velocity stems
        base_col = QtGui.QColor("#14b8a6") if vid == VoiceId.A else QtGui.QColor("#d97706")
        for n in tr.notes:
            nx = int(self._tick_to_vx(n.start_tick))
            bar_h = int((n.velocity / 127.0) * (VELOCITY_LANE_HEIGHT - 10))
            col = QtGui.QColor("#ffffff") if n.note_id in self.canvas.selected_ids else base_col
            p.fillRect(nx - 2, self.height() - 4 - bar_h, 4, bar_h, col)

        # Playhead
        px = int(self._tick_to_vx(self.canvas.playhead_tick))
        p.setPen(QtGui.QPen(QtGui.QColor("#2dd4bf"), 2))
        p.drawLine(px, 0, px, self.height())
        p.restore()

        # Left gutter labels
        p.setPen(QtGui.QColor("#94a3b8"))
        f = p.font()
        f.setPointSize(8)
        p.setFont(f)
        p.drawText(4, 20, f"Lyrics({vid.value})")
        p.drawText(4, SYLLABLE_LANE_HEIGHT + 16, "Velocity")
        f.setPointSize(7)
        p.setFont(f)
        p.drawText(36, SYLLABLE_LANE_HEIGHT + 12, "127")
        p.drawText(40, SYLLABLE_LANE_HEIGHT + 30, "64")
        p.drawText(44, SYLLABLE_LANE_HEIGHT + 48, "1")


class PianoRollCanvas(QtWidgets.QWidget):
    """Scrollable note grid + piano keyboard."""

    project_mutated = Signal(str)
    selection_changed = Signal()
    preview_note_requested = Signal(str, int)
    active_voice_changed = Signal(str)
    visual_changed = Signal()
    tool_changed = Signal(str)

    def __init__(self, project: Project, on_before_edit=None, parent=None) -> None:
        super().__init__(parent)
        self.project = project
        self.on_before_edit = on_before_edit
        self.active_voice: VoiceId = VoiceId.A
        self.show_ghost_other_voice: bool = True
        self.snap_ticks: int = 240
        self.pixels_per_beat: float = 96.0
        self.row_height: int = 16
        self.playhead_tick: int = 0

        self.selected_ids: Set[str] = set()
        self._clipboard: List[NoteEvent] = []

        self._drag_mode: Optional[str] = None
        self._drag_note_id: Optional[str] = None
        self._drag_start_pos = QtCore.QPoint()
        self._drag_cur_pos = QtCore.QPoint()
        self._drag_orig_notes: Dict[str, tuple[int, int, int]] = {}
        self._undo_pushed_for_drag: bool = False
        self._drag_active: bool = False  # movement passed the click-jitter threshold
        self._drag_changed: bool = False
        self._dup_pending: bool = False  # Alt+drag copies on first real movement
        self._drew_note: bool = False
        self._marquee_base: Set[str] = set()
        self._last_preview_pitch: Optional[int] = None

        self.tool: str = "select"  # "select" (drag = marquee) or "draw" (click = new note)
        self.scroll_area: Optional[QtWidgets.QScrollArea] = None

        self._assignments_a: Dict[str, DerivedNoteAssignment] = {}
        self._assignments_b: Dict[str, DerivedNoteAssignment] = {}

        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self._recompute_size()
        self.refresh_assignments()

    def set_project(self, project: Project) -> None:
        self.project = project
        self._drag_mode = None
        self._drag_active = False
        self.selected_ids.clear()
        self._recompute_size()
        self.refresh_assignments()
        self.selection_changed.emit()

    def set_active_voice(self, voice: VoiceId) -> None:
        if self.active_voice != voice:
            self.active_voice = voice
            self.selected_ids.clear()
            self.selection_changed.emit()
            self.active_voice_changed.emit(voice.value)
        self.refresh_assignments()

    def set_playhead_tick(self, tick: int) -> None:
        if tick != self.playhead_tick:
            self.playhead_tick = max(0, tick)
            self.update()
            self.visual_changed.emit()

    def refresh_assignments(self) -> None:
        da = derive_timeline_syllable_map(self.project.voice_a, self.project.tuning_a4_hz)
        db = derive_timeline_syllable_map(self.project.voice_b, self.project.tuning_a4_hz)
        self._assignments_a = {d.note_id: d for d in da}
        self._assignments_b = {d.note_id: d for d in db}
        self.update()
        self.visual_changed.emit()

    def _active_assignments(self) -> Dict[str, DerivedNoteAssignment]:
        return self._assignments_a if self.active_voice == VoiceId.A else self._assignments_b

    def _recompute_size(self) -> None:
        total_ticks = max(self.project.total_ticks() + self.project.ticks_per_bar * 2, self.project.ticks_per_bar * 6)
        width = KEY_WIDTH + int(self._tick_to_x_offset(total_ticks)) + 120
        height = (MAX_PITCH_VIEW - MIN_PITCH_VIEW + 1) * self.row_height
        self.setMinimumSize(width, height)
        self.resize(width, height)

    def _tick_to_x_offset(self, tick: int) -> float:
        return (tick / float(self.project.ppq)) * self.pixels_per_beat

    def _tick_to_x(self, tick: int) -> float:
        return KEY_WIDTH + self._tick_to_x_offset(tick)

    def _x_to_tick(self, x: float, snap: bool = False) -> int:
        raw = max(0, int(round(((x - KEY_WIDTH) / self.pixels_per_beat) * self.project.ppq)))
        if snap and self.snap_ticks > 0:
            raw = int(round(raw / self.snap_ticks)) * self.snap_ticks
        return max(0, raw)

    def _pitch_to_y(self, pitch: int) -> int:
        return (MAX_PITCH_VIEW - pitch) * self.row_height

    def _y_to_pitch(self, y: float) -> int:
        return max(MIN_PITCH_VIEW, min(MAX_PITCH_VIEW, MAX_PITCH_VIEW - int(y // self.row_height)))

    def _note_rect(self, n: NoteEvent) -> QtCore.QRectF:
        x1 = self._tick_to_x(n.start_tick)
        x2 = self._tick_to_x(n.end_tick)
        y = self._pitch_to_y(n.pitch)
        return QtCore.QRectF(x1, y + 1, max(6.0, x2 - x1), self.row_height - 2)

    def _begin_undoable(self, label: str) -> None:
        if self.on_before_edit is not None:
            self.on_before_edit(label)

    # --- Editing operations ---

    @property
    def locked(self) -> bool:
        return self.project.track(self.active_voice).role == "beatbox"

    def selected_notes(self) -> List[NoteEvent]:
        if self.locked:
            return []
        tr = self.project.track(self.active_voice)
        return [n for n in tr.notes if n.note_id in self.selected_ids]

    def delete_selected(self) -> None:
        if self.locked:
            return
        if not self.selected_ids:
            return
        self._begin_undoable("Delete notes")
        tr = self.project.track(self.active_voice)
        tr.notes = [n for n in tr.notes if n.note_id not in self.selected_ids]
        self.selected_ids.clear()
        self.refresh_assignments()
        self.selection_changed.emit()
        self.project_mutated.emit("Delete notes")

    def duplicate_selected(self) -> None:
        sel = self.selected_notes()
        if not sel:
            return
        self._begin_undoable("Duplicate notes")
        min_start = min(n.start_tick for n in sel)
        max_end = max(n.end_tick for n in sel)
        shift = max(self.snap_ticks or self.project.ppq, max_end - min_start)
        tr = self.project.track(self.active_voice)
        new_ids = set()
        next_ord = max((n.order_index for n in tr.notes), default=0) + 1
        for n in sel:
            nid = f"{self.active_voice.value}_{uuid.uuid4().hex[:8]}"
            tr.notes.append(NoteEvent(nid, self.active_voice, n.pitch, n.start_tick + shift, n.duration_tick, n.velocity, next_ord, tone=n.tone, consonant_speed=n.consonant_speed))
            next_ord += 1
            new_ids.add(nid)
        self.selected_ids = new_ids
        self._recompute_size()
        self.refresh_assignments()
        self.selection_changed.emit()
        self.project_mutated.emit("Duplicate notes")

    def copy_selected(self) -> None:
        sel = self.selected_notes()
        if sel:
            self._clipboard = [copy.deepcopy(n) for n in sel]

    def paste_clipboard(self) -> None:
        if self.locked:
            return
        if not self._clipboard:
            return
        self._begin_undoable("Paste notes")
        min_start = min(n.start_tick for n in self._clipboard)
        base_tick = self.playhead_tick
        tr = self.project.track(self.active_voice)
        next_ord = max((n.order_index for n in tr.notes), default=0) + 1
        new_ids = set()
        for n in self._clipboard:
            nid = f"{self.active_voice.value}_{uuid.uuid4().hex[:8]}"
            tr.notes.append(NoteEvent(nid, self.active_voice, n.pitch, max(0, base_tick + (n.start_tick - min_start)), n.duration_tick, n.velocity, next_ord, tone=n.tone, consonant_speed=n.consonant_speed))
            next_ord += 1
            new_ids.add(nid)
        self.selected_ids = new_ids
        self._recompute_size()
        self.refresh_assignments()
        self.selection_changed.emit()
        self.project_mutated.emit("Paste notes")

    def transpose_selected(self, semitones: int) -> None:
        sel = self.selected_notes()
        if not sel:
            return
        self._begin_undoable(f"Transpose {semitones:+d} st")
        for n in sel:
            n.pitch = max(0, min(127, n.pitch + semitones))
        self.refresh_assignments()
        self.selection_changed.emit()
        self.project_mutated.emit("Transpose")

    def quantize_selected(self, grid_ticks: int, include_end: bool = False) -> None:
        if self.locked:
            return
        if grid_ticks <= 0:
            return
        tr = self.project.track(self.active_voice)
        targets = self.selected_notes() if self.selected_ids else list(tr.notes)
        if not targets:
            return
        self._begin_undoable("Quantize notes")
        for n in targets:
            ns = max(0, int(round(n.start_tick / grid_ticks)) * grid_ticks)
            if include_end:
                ne = max(ns + grid_ticks, int(round(n.end_tick / grid_ticks)) * grid_ticks)
                n.start_tick = ns
                n.duration_tick = max(1, ne - ns)
            else:
                n.start_tick = ns
        self.refresh_assignments()
        self.selection_changed.emit()
        self.project_mutated.emit("Quantize")

    def set_note_modifier(self, attr: str, value: str) -> None:
        """Set a SpeakJet modifier ("tone" or "consonant_speed") on the selected notes."""
        sel = [n for n in self.selected_notes() if getattr(n, attr) != value]
        if not sel:
            return
        label = "Vowel tone" if attr == "tone" else "Consonant speed"
        self._begin_undoable(f"Set {label}")
        for n in sel:
            setattr(n, attr, value)
        self.update()
        self.selection_changed.emit()
        self.project_mutated.emit(f"Set {label}")

    def toggle_force_new_syllable(self) -> None:
        sel = self.selected_notes()
        if not sel:
            return
        self._begin_undoable("Toggle New Syllable Here")
        for n in sel:
            n.force_new_syllable = not n.force_new_syllable
        self.refresh_assignments()
        self.project_mutated.emit("Toggle New Syllable")

    # --- Mouse & Keyboard ---
    #
    # Standard piano-roll interactions:
    #   Select tool (default)          Draw tool (B toggles)
    #   drag empty   -> marquee        click/drag empty -> draw note (drag sets length)
    #   click empty  -> deselect       Shift/Ctrl+drag empty -> marquee
    #   dbl-click empty -> new note
    #   Both tools: click note selects (Shift/Ctrl toggles), drag moves the selection,
    #   drag left/right edge resizes, Alt+drag copies, right-click/right-drag erases,
    #   arrows transpose/nudge, Ctrl+A/C/X/V/D, Delete, Ctrl+wheel zoom, Shift+wheel scroll.

    def set_tool(self, tool: str) -> None:
        tool = "draw" if tool == "draw" else "select"
        if tool != self.tool:
            self.tool = tool
            self._update_hover_cursor(self.mapFromGlobal(QtGui.QCursor.pos()))
            self.tool_changed.emit(tool)

    def select_all(self) -> None:
        if self.locked:
            return
        tr = self.project.track(self.active_voice)
        self.selected_ids = {n.note_id for n in tr.notes}
        self.selection_changed.emit()
        self.update()

    def clear_selection(self) -> None:
        if self.selected_ids:
            self.selected_ids.clear()
            self.selection_changed.emit()
            self.update()

    def cut_selected(self) -> None:
        if self.selected_ids:
            self.copy_selected()
            self.delete_selected()

    def nudge_selected(self, dticks: int) -> None:
        sel = self.selected_notes()
        if not sel or dticks == 0:
            return
        dticks = max(dticks, -min(n.start_tick for n in sel))
        if dticks == 0:
            return
        self._begin_undoable("Nudge notes")
        for n in sel:
            n.start_tick += dticks
        self._recompute_size()
        self.refresh_assignments()
        self.selection_changed.emit()
        self.project_mutated.emit("Nudge notes")

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if self.locked:
            return
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & QtCore.Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & QtCore.Qt.KeyboardModifier.ShiftModifier)
        if key in (QtCore.Qt.Key.Key_Delete, QtCore.Qt.Key.Key_Backspace):
            self.delete_selected()
            return
        if ctrl:
            if key == QtCore.Qt.Key.Key_C:
                self.copy_selected()
                return
            if key == QtCore.Qt.Key.Key_X:
                self.cut_selected()
                return
            if key == QtCore.Qt.Key.Key_V:
                self.paste_clipboard()
                return
            if key == QtCore.Qt.Key.Key_D:
                self.duplicate_selected()
                return
            if key == QtCore.Qt.Key.Key_A:
                if shift:
                    self.clear_selection()
                else:
                    self.select_all()
                return
        elif key == QtCore.Qt.Key.Key_B:
            self.set_tool("select" if self.tool == "draw" else "draw")
            return
        if key == QtCore.Qt.Key.Key_Up:
            self.transpose_selected(12 if shift else 1)
            return
        if key == QtCore.Qt.Key.Key_Down:
            self.transpose_selected(-12 if shift else -1)
            return
        if key in (QtCore.Qt.Key.Key_Left, QtCore.Qt.Key.Key_Right) and self.selected_ids:
            step = self.project.ticks_per_bar if shift else (self.snap_ticks or self.project.ppq // 4)
            self.nudge_selected(-step if key == QtCore.Qt.Key.Key_Left else step)
            return
        super().keyPressEvent(event)

    def _hit_test(self, pos: QtCore.QPoint):
        """Return (note, zone) under pos, zone in {"left", "right", "body"}; topmost note wins."""
        tr = self.project.track(self.active_voice)
        pf = QtCore.QPointF(pos)
        for n in reversed(tr.notes):
            if not (MIN_PITCH_VIEW <= n.pitch <= MAX_PITCH_VIEW):
                continue
            r = self._note_rect(n)
            if r.contains(pf):
                edge = min(7.0, r.width() / 3.0)
                if pos.x() >= r.right() - edge:
                    return n, "right"
                if pos.x() <= r.left() + edge and r.width() >= 14:
                    return n, "left"
                return n, "body"
        return None, None

    def _update_hover_cursor(self, pos: QtCore.QPoint) -> None:
        if self._drag_mode is not None:
            return
        if pos.x() < KEY_WIDTH:
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            return
        note, zone = self._hit_test(pos)
        if note is not None:
            shape = QtCore.Qt.CursorShape.SizeHorCursor if zone in ("left", "right") else QtCore.Qt.CursorShape.SizeAllCursor
        elif self.tool == "draw":
            shape = QtCore.Qt.CursorShape.CrossCursor
        else:
            shape = QtCore.Qt.CursorShape.ArrowCursor
        self.setCursor(shape)

    def _auto_scroll(self, pos: QtCore.QPoint) -> None:
        if self.scroll_area is not None:
            self.scroll_area.ensureVisible(pos.x(), pos.y(), 24, 24)

    def _erase_at(self, pos: QtCore.QPoint) -> None:
        note, _zone = self._hit_test(pos)
        if note is None:
            return
        if not self._undo_pushed_for_drag:
            self._begin_undoable("Delete notes")
            self._undo_pushed_for_drag = True
        tr = self.project.track(self.active_voice)
        tr.notes = [x for x in tr.notes if x.note_id != note.note_id]
        self.selected_ids.discard(note.note_id)
        self._drag_changed = True
        self.refresh_assignments()
        self.selection_changed.emit()

    def _start_marquee(self, additive: bool) -> None:
        self._drag_mode = "marquee"
        self._marquee_base = set(self.selected_ids) if additive else set()
        if not additive and self.selected_ids:
            self.selected_ids = set()
            self.selection_changed.emit()
        self.update()

    def _draw_note_at(self, pos: QtCore.QPoint) -> None:
        tr = self.project.track(self.active_voice)
        self._begin_undoable("Draw note")
        self._undo_pushed_for_drag = True
        start_tick = self._x_to_tick(pos.x(), snap=(self.snap_ticks > 0))
        if self.snap_ticks > 0 and self._tick_to_x(start_tick) > pos.x():
            # Snap to the grid cell the user clicked in, not the nearest line.
            start_tick = max(0, start_tick - self.snap_ticks)
        pitch = self._y_to_pitch(pos.y())
        default_dur = self.snap_ticks if self.snap_ticks > 0 else self.project.ppq // 2
        next_ord = max((n.order_index for n in tr.notes), default=0) + 1
        nid = f"{self.active_voice.value}_{uuid.uuid4().hex[:8]}"
        new_note = NoteEvent(nid, self.active_voice, pitch, start_tick, max(60, default_dur), 100, next_ord)
        tr.notes.append(new_note)
        self.selected_ids = {nid}
        self._drag_note_id = nid
        self._drag_orig_notes = {nid: (new_note.start_tick, new_note.duration_tick, new_note.pitch)}
        self._drag_mode = "resize"
        self._drag_active = True  # drawing resizes immediately, no threshold
        self._drag_changed = True
        self._drew_note = True
        self.preview_note_requested.emit(self.active_voice.value, pitch)
        self._recompute_size()
        self.refresh_assignments()
        self.selection_changed.emit()

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if self.locked:
            return
        pos = event.position().toPoint()
        mods = event.modifiers()
        shift = bool(mods & QtCore.Qt.KeyboardModifier.ShiftModifier)
        ctrl = bool(mods & QtCore.Qt.KeyboardModifier.ControlModifier)
        alt = bool(mods & QtCore.Qt.KeyboardModifier.AltModifier)
        self.setFocus(QtCore.Qt.FocusReason.MouseFocusReason)
        self._drag_start_pos = pos
        self._drag_cur_pos = pos
        self._undo_pushed_for_drag = False
        self._drag_active = False
        self._drag_changed = False
        self._dup_pending = False
        self._drew_note = False
        self._last_preview_pitch = None

        if pos.x() < KEY_WIDTH:
            self.preview_note_requested.emit(self.active_voice.value, self._y_to_pitch(pos.y()))
            return

        hit_note, zone = self._hit_test(pos)

        if event.button() == QtCore.Qt.MouseButton.RightButton:
            # Right-click deletes; keep holding and sweep to erase more notes.
            self._drag_mode = "erase"
            self._erase_at(pos)
            return
        if event.button() != QtCore.Qt.MouseButton.LeftButton:
            return

        if hit_note is not None:
            if shift or ctrl:
                if hit_note.note_id in self.selected_ids:
                    self.selected_ids.discard(hit_note.note_id)
                    self.selection_changed.emit()
                    self.update()
                    return
                self.selected_ids.add(hit_note.note_id)
            elif hit_note.note_id not in self.selected_ids:
                self.selected_ids = {hit_note.note_id}
            self.selection_changed.emit()

            self._drag_note_id = hit_note.note_id
            self._drag_orig_notes = {n.note_id: (n.start_tick, n.duration_tick, n.pitch) for n in self.selected_notes()}
            if zone == "right":
                self._drag_mode = "resize"
            elif zone == "left":
                self._drag_mode = "resize_start"
            else:
                self._drag_mode = "move"
                self._dup_pending = alt
            self.update()
            return

        if self.tool == "select" or shift or ctrl:
            self._start_marquee(additive=shift or ctrl)
            return

        self._draw_note_at(pos)

    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        if self.locked:
            return
        pos = event.position().toPoint()
        if event.button() != QtCore.Qt.MouseButton.LeftButton or pos.x() < KEY_WIDTH:
            return super().mouseDoubleClickEvent(event)
        hit_note, _zone = self._hit_test(pos)
        if hit_note is not None or self.tool == "draw":
            return
        # Select tool: double-click empty grid creates a note (keep dragging to set its length).
        self._drag_start_pos = pos
        self._drag_cur_pos = pos
        self._last_preview_pitch = None
        self._draw_note_at(pos)

    def _duplicate_drag_sources(self) -> None:
        """Alt+drag: leave originals in place and drag fresh copies."""
        tr = self.project.track(self.active_voice)
        next_ord = max((n.order_index for n in tr.notes), default=0) + 1
        id_map: Dict[str, str] = {}
        for n in self.selected_notes():
            nid = f"{self.active_voice.value}_{uuid.uuid4().hex[:8]}"
            tr.notes.append(NoteEvent(nid, self.active_voice, n.pitch, n.start_tick, n.duration_tick, n.velocity, next_ord, tone=n.tone, consonant_speed=n.consonant_speed))
            next_ord += 1
            id_map[n.note_id] = nid
        self._drag_orig_notes = {id_map[k]: v for k, v in self._drag_orig_notes.items() if k in id_map}
        if self._drag_note_id in id_map:
            self._drag_note_id = id_map[self._drag_note_id]
        self.selected_ids = set(id_map.values())

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if self.locked:
            return
        pos = event.position().toPoint()
        self._drag_cur_pos = pos
        if self._drag_mode is None:
            self._update_hover_cursor(pos)
            return
        self._auto_scroll(pos)
        tr = self.project.track(self.active_voice)
        if self._drag_mode == "erase":
            self._erase_at(pos)
            return
        if self._drag_mode == "marquee":
            rect = QtCore.QRectF(QtCore.QPointF(self._drag_start_pos), QtCore.QPointF(pos)).normalized()
            hits = {
                n.note_id
                for n in tr.notes
                if MIN_PITCH_VIEW <= n.pitch <= MAX_PITCH_VIEW and self._note_rect(n).intersects(rect)
            }
            new_sel = self._marquee_base | hits
            if new_sel != self.selected_ids:
                self.selected_ids = new_sel
                self.selection_changed.emit()
            self.update()
            return
        if self._drag_mode not in ("move", "resize", "resize_start"):
            return

        dx = pos.x() - self._drag_start_pos.x()
        dy = pos.y() - self._drag_start_pos.y()
        if not self._drag_active:
            # Small jitter on a click must not move or snap notes.
            if abs(dx) < 4 and abs(dy) < 4:
                return
            self._drag_active = True
        if not self._undo_pushed_for_drag:
            label = {"move": "Copy notes" if self._dup_pending else "Move notes"}.get(self._drag_mode, "Resize notes")
            self._begin_undoable(label)
            self._undo_pushed_for_drag = True
        if self._dup_pending:
            self._duplicate_drag_sources()
            self._dup_pending = False

        dticks = int(round((dx / self.pixels_per_beat) * self.project.ppq))
        anchor = self._drag_orig_notes.get(self._drag_note_id or "")
        if anchor is None and self._drag_orig_notes:
            anchor = next(iter(self._drag_orig_notes.values()))
        if anchor is None:
            return
        a_start, a_dur, a_pitch = anchor
        snap = self.snap_ticks
        min_dur = snap if snap > 0 else 30
        origs = self._drag_orig_notes.values()

        if self._drag_mode == "move":
            # Snap the grabbed note, then move the whole selection by the same delta so
            # relative timing (including off-grid notes) is preserved.
            if snap > 0:
                dticks = int(round((a_start + dticks) / snap)) * snap - a_start
            dticks = max(dticks, -min(o[0] for o in origs))
            dpitch = -int(round(dy / float(self.row_height)))
            dpitch = max(MIN_PITCH_VIEW - min(o[2] for o in origs), min(MAX_PITCH_VIEW - max(o[2] for o in origs), dpitch))
            for n in tr.notes:
                o = self._drag_orig_notes.get(n.note_id)
                if o is not None:
                    n.start_tick = o[0] + dticks
                    n.pitch = o[2] + dpitch
            new_pitch = a_pitch + dpitch
            if new_pitch != self._last_preview_pitch and dpitch != 0:
                self.preview_note_requested.emit(self.active_voice.value, new_pitch)
            self._last_preview_pitch = new_pitch
        elif self._drag_mode == "resize":
            if snap > 0:
                dticks = int(round((a_start + a_dur + dticks) / snap)) * snap - (a_start + a_dur)
            for n in tr.notes:
                o = self._drag_orig_notes.get(n.note_id)
                if o is not None:
                    n.duration_tick = max(max(1, min_dur), o[1] + dticks)
        else:  # resize_start: move the left edge, keep the note end fixed
            if snap > 0:
                dticks = int(round((a_start + dticks) / snap)) * snap - a_start
            dticks = max(dticks, -min(o[0] for o in origs))
            for n in tr.notes:
                o = self._drag_orig_notes.get(n.note_id)
                if o is not None:
                    end = o[0] + o[1]
                    ns = min(o[0] + dticks, end - max(1, min_dur))
                    ns = max(0, ns)
                    n.start_tick = ns
                    n.duration_tick = max(1, end - ns)
        self._drag_changed = True
        self.refresh_assignments()
        self.selection_changed.emit()

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if self.locked:
            return
        mode = self._drag_mode
        if mode in ("move", "resize", "resize_start", "erase") and self._drag_changed:
            self._recompute_size()
            labels = {"move": "Move notes", "resize": "Resize notes", "resize_start": "Resize notes", "erase": "Delete notes"}
            label = "Draw note" if self._drew_note else labels[mode]
            self.project_mutated.emit(label)
        self._drag_mode = None
        self._drag_note_id = None
        self._drag_orig_notes.clear()
        self._marquee_base = set()
        self._update_hover_cursor(event.position().toPoint())
        self.update()

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        mods = event.modifiers()
        delta = event.angleDelta().y() or event.angleDelta().x()
        if mods & QtCore.Qt.KeyboardModifier.ControlModifier and delta:
            # Ctrl+wheel: horizontal zoom anchored under the cursor.
            pos = event.position()
            tick_at = (pos.x() - KEY_WIDTH) / self.pixels_per_beat
            factor = 1.15 if delta > 0 else 1 / 1.15
            self.set_zoom(self.pixels_per_beat * factor)
            if self.scroll_area is not None:
                bar = self.scroll_area.horizontalScrollBar()
                view_x = pos.x() - bar.value()
                bar.setValue(int(KEY_WIDTH + tick_at * self.pixels_per_beat - view_x))
            event.accept()
            return
        if mods & QtCore.Qt.KeyboardModifier.ShiftModifier and delta and self.scroll_area is not None:
            bar = self.scroll_area.horizontalScrollBar()
            bar.setValue(bar.value() - delta)
            event.accept()
            return
        super().wheelEvent(event)

    def set_zoom(self, pixels_per_beat: float) -> None:
        self.pixels_per_beat = max(24.0, min(480.0, float(pixels_per_beat)))
        self._recompute_size()
        self.update()
        self.visual_changed.emit()

    # --- Painting ---

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        w = self.width()
        tr = self.project.track(self.active_voice)

        for pitch in range(MIN_PITCH_VIEW, MAX_PITCH_VIEW + 1):
            y = self._pitch_to_y(pitch)
            pc = pitch % 12
            is_black = pc in BLACK_KEY_PCS
            res = resolve_pitch(pitch, transpose=tr.transpose, tuning_a4_hz=self.project.tuning_a4_hz)
            in_range = res.supported

            if not in_range:
                row_col = QtGui.QColor("#20191c")
            elif is_black:
                row_col = QtGui.QColor("#181c23")
            else:
                row_col = QtGui.QColor("#1e232c")
            p.fillRect(KEY_WIDTH, y, w - KEY_WIDTH, self.row_height, row_col)
            p.setPen(QtGui.QColor("#262c36"))
            p.drawLine(KEY_WIDTH, y, w, y)

            if not in_range:
                key_col = QtGui.QColor("#382b2f") if not is_black else QtGui.QColor("#231b1e")
            else:
                key_col = QtGui.QColor("#1c2028") if is_black else QtGui.QColor("#e2e8f0")
            p.fillRect(0, y, KEY_WIDTH - 1, self.row_height - 1, key_col)
            if pitch in (24, 36, 48, 52, 55, 57, 58, 60):
                p.setPen(QtGui.QColor("#0f172a") if not is_black and in_range else QtGui.QColor("#cbd5e1"))
                f = p.font()
                f.setPointSize(8)
                p.setFont(f)
                p.drawText(6, y + self.row_height - 3, midi_note_name(pitch))

        bpb = self.project.time_sig_numerator
        total_beats = int((w - KEY_WIDTH) / self.pixels_per_beat) + 2
        for b in range(total_beats):
            x = int(KEY_WIDTH + b * self.pixels_per_beat)
            is_bar = (b % bpb) == 0
            p.setPen(QtGui.QColor("#475569") if is_bar else QtGui.QColor("#252b36"))
            p.drawLine(x, 0, x, self.height())

        if self.show_ghost_other_voice:
            other_vid = VoiceId.B if self.active_voice == VoiceId.A else VoiceId.A
            other_tr = self.project.track(other_vid)
            ghost_pen = QtGui.QColor("#d97706") if other_vid == VoiceId.B else QtGui.QColor("#14b8a6")
            ghost_fill = QtGui.QColor(217, 119, 6, 26) if other_vid == VoiceId.B else QtGui.QColor(20, 184, 166, 26)
            if other_tr.role == "beatbox":
                ghost_pen = QtGui.QColor("#484f5a")
                ghost_fill = QtGui.QColor(120, 130, 140, 20)
            for gn in other_tr.notes:
                if MIN_PITCH_VIEW <= gn.pitch <= MAX_PITCH_VIEW:
                    p.setBrush(ghost_fill)
                    p.setPen(QtGui.QPen(ghost_pen, 1))
                    p.drawRoundedRect(self._note_rect(gn), 3, 3)

        asgn_map = self._active_assignments()
        base_col = QtGui.QColor("#14b8a6") if self.active_voice == VoiceId.A else QtGui.QColor("#d97706")
        cont_col = QtGui.QColor("#0d9488") if self.active_voice == VoiceId.A else QtGui.QColor("#b45309")
        for n in tr.notes:
            if not (MIN_PITCH_VIEW <= n.pitch <= MAX_PITCH_VIEW):
                continue
            r = self._note_rect(n)
            asgn = asgn_map.get(n.note_id)
            if self.locked:
                fill = QtGui.QColor("#414854")
            elif asgn and not asgn.supported:
                fill = QtGui.QColor("#ef4444")
            elif asgn and asgn.unassigned:
                fill = QtGui.QColor("#64748b")
            elif asgn and asgn.is_continuation:
                fill = cont_col
            else:
                fill = base_col
            p.setBrush(fill)
            border = QtGui.QColor("#ffffff") if n.note_id in self.selected_ids else QtGui.QColor("#2dd4bf" if self.active_voice == VoiceId.A else "#fbbf24")
            if self.locked:
                border = QtGui.QColor("#707a89")
            p.setPen(QtGui.QPen(border, 2 if n.note_id in self.selected_ids else 1))
            p.drawRoundedRect(r, 3, 3)
            mark = _modifier_mark(n)
            if mark and r.width() >= 14 and r.height() >= 8:
                p.setPen(QtGui.QColor("#0f172a"))
                f = p.font()
                f.setPixelSize(max(8, min(11, r.height() - 2)))
                f.setBold(True)
                p.setFont(f)
                p.drawText(r.adjusted(2, 0, -2, 0), int(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter), mark)

        if self._drag_mode == "marquee":
            rect = QtCore.QRect(self._drag_start_pos, self._drag_cur_pos).normalized()
            # Translucent fill; the outline must not reuse the last note's opaque brush.
            p.fillRect(rect, QtGui.QColor(45, 212, 191, 45))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.setPen(QtGui.QColor("#2dd4bf"))
            p.drawRect(rect)

        px = int(self._tick_to_x(self.playhead_tick))
        p.setPen(QtGui.QPen(QtGui.QColor("#2dd4bf"), 2))
        p.drawLine(px, 0, px, self.height())


def _modifier_mark(n: NoteEvent) -> str:
    """Short on-note marker: + stress, - relax, > fast consonants, < slow consonants."""
    return {"stress": "+", "relax": "-"}.get(n.tone, "") + {"fast": ">", "slow": "<"}.get(n.consonant_speed, "")


class _SidebarVoiceCard(QtWidgets.QFrame):
    """Compact left-sidebar card for Voice A or Voice B matching the mockup."""

    changed = Signal()
    role_changed = Signal(str, str)
    selected_for_edit = Signal(str)
    edit_preset_requested = Signal(str)

    def __init__(self, voice_id: VoiceId, project: Project, parent=None) -> None:
        super().__init__(parent)
        self.voice_id = voice_id
        self.project = project
        self._syncing = False
        self.setObjectName("voiceCard")
        self.setStyleSheet("QFrame#voiceCard { background-color: #191d24; border: 1px solid #2b323f; border-radius: 6px; }")

        accent = "#128c7e" if voice_id == VoiceId.A else "#b87424"
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 8)
        lay.setSpacing(6)

        hdr = QtWidgets.QPushButton(f"VOICE {voice_id.value}      Channel {project.track(voice_id).midi_channel}")
        hdr.setStyleSheet(
            f"QPushButton {{ background-color: {accent}; color: #ffffff; font-weight: bold; "
            f"text-align: left; padding: 6px 10px; border: none; border-top-left-radius: 5px; border-top-right-radius: 5px; }}"
        )
        hdr.clicked.connect(lambda: self.selected_for_edit.emit(self.voice_id.value))
        self.btn_header = hdr
        lay.addWidget(hdr)

        body = QtWidgets.QVBoxLayout()
        body.setContentsMargins(8, 2, 8, 2)
        body.setSpacing(5)
        self.cmb_role = QtWidgets.QComboBox()
        self.cmb_role.addItems(["Sing", "Beatbox"])
        self.cmb_role.setAccessibleName(f"Voice {voice_id.value} role")
        self.cmb_role.activated.connect(
            lambda _: self.role_changed.emit(voice_id.value, self.cmb_role.currentText().lower()))
        body.addWidget(self.cmb_role)

        r1 = QtWidgets.QHBoxLayout()
        r1.addWidget(QtWidgets.QLabel("Preset:"))
        self.cmb_preset = QtWidgets.QComboBox()
        self.cmb_preset.addItems(list(all_available_presets(project).keys()))
        self.cmb_preset.currentTextChanged.connect(self._on_preset)
        btn_edit_p = QtWidgets.QPushButton("...")
        btn_edit_p.setToolTip("Edit / Save Voice Preset (MSA Bend, Speed, Volume & Preview character)")
        btn_edit_p.setFixedWidth(26)
        btn_edit_p.clicked.connect(lambda: self.edit_preset_requested.emit(self.voice_id.value))
        r1.addWidget(self.cmb_preset, 1)
        r1.addWidget(btn_edit_p)
        body.addLayout(r1)

        r2 = QtWidgets.QHBoxLayout()
        r2.addWidget(QtWidgets.QLabel("Source:"))
        lbl_src = QtWidgets.QLabel("Timeline")
        lbl_src.setStyleSheet("color: #cbd5e1;")
        r2.addWidget(lbl_src)
        r2.addStretch(1)
        body.addLayout(r2)

        r3 = QtWidgets.QHBoxLayout()
        self.btn_m = QtWidgets.QPushButton("M")
        self.btn_m.setCheckable(True)
        self.btn_m.setFixedWidth(30)
        self.btn_m.toggled.connect(self._on_changed)
        self.btn_s = QtWidgets.QPushButton("S")
        self.btn_s.setCheckable(True)
        self.btn_s.setFixedWidth(30)
        self.btn_s.toggled.connect(self._on_changed)
        r3.addWidget(self.btn_m)
        r3.addWidget(self.btn_s)
        r3.addStretch(1)
        body.addLayout(r3)

        r4 = QtWidgets.QHBoxLayout()
        r4.addWidget(QtWidgets.QLabel("Level:"))
        self.sld_lvl = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sld_lvl.setRange(0, 100)
        self.sld_lvl.valueChanged.connect(self._on_changed)
        self.lbl_db = QtWidgets.QLabel("0.0 dB")
        self.lbl_db.setFixedWidth(44)
        self.lbl_db.setStyleSheet("color: #94a3b8; font-size: 11px;")
        r4.addWidget(self.sld_lvl, 1)
        r4.addWidget(self.lbl_db)
        body.addLayout(r4)

        self.lbl_now = QtWidgets.QLabel("Now:  —")
        self.lbl_now.setStyleSheet("color: #f8fafc; font-weight: bold;")
        self.lbl_next = QtWidgets.QLabel("Next: —")
        self.lbl_next.setStyleSheet("color: #cbd5e1;")
        body.addWidget(self.lbl_now)
        body.addWidget(self.lbl_next)

        lay.addLayout(body)
        self.refresh_from_project(project)

    def refresh_from_project(self, project: Project) -> None:
        self.project = project
        self._syncing = True
        tr = project.track(self.voice_id)
        self.cmb_role.setCurrentText(tr.role.title())
        self.btn_header.setText(f"VOICE {self.voice_id.value}      Channel {tr.midi_channel}")
        presets = all_available_presets(project)
        self.cmb_preset.clear()
        self.cmb_preset.addItems(list(presets.keys()))
        if tr.preset.name not in presets:
            self.cmb_preset.addItem(tr.preset.name)
        self.cmb_preset.setCurrentText(tr.preset.name)
        self.btn_m.setChecked(tr.muted)
        self.btn_s.setChecked(tr.solo)
        self.sld_lvl.setValue(int(round(tr.preview_level * 100)))
        self._update_db_label(tr.preview_level)
        now_s = tr.compiled_syllables[0].display_text if len(tr.compiled_syllables) > 0 else "—"
        nxt_s = tr.compiled_syllables[1].display_text if len(tr.compiled_syllables) > 1 else "—"
        self.lbl_now.setText("Beatbox" if tr.role == "beatbox" else f"Now:  {now_s}")
        self.lbl_next.setText("Vocal notes saved" if tr.role == "beatbox" else f"Next: {nxt_s}")
        self._syncing = False

    def _update_db_label(self, lvl: float) -> None:
        if lvl <= 0.001:
            self.lbl_db.setText("-inf dB")
        else:
            db = 20.0 * math.log10(lvl / 0.85)
            self.lbl_db.setText(f"{db:+.1f} dB")

    def _on_preset(self, name: str) -> None:
        presets = all_available_presets(self.project)
        if self._syncing or name not in presets:
            return
        self.project.track(self.voice_id).preset = copy.deepcopy(presets[name])
        self.changed.emit()

    def _on_changed(self) -> None:
        if self._syncing:
            return
        tr = self.project.track(self.voice_id)
        tr.muted = self.btn_m.isChecked()
        tr.solo = self.btn_s.isChecked()
        tr.preview_level = self.sld_lvl.value() / 100.0
        self._update_db_label(tr.preview_level)
        self.changed.emit()


class _QuickLyricsBox(QtWidgets.QFrame):
    """Bottom inline lyrics box matching the mockup ('Voice A lyrics' / 'Voice B lyrics')."""

    lyrics_changed = Signal(str)
    edit_pronunciation_clicked = Signal(str)
    syllable_pill_clicked = Signal(str, int)

    def __init__(self, voice_id: VoiceId, project: Project, parent=None) -> None:
        super().__init__(parent)
        self.voice_id = voice_id
        self.project = project
        self._syncing = False
        self.setObjectName("quickLyricsBox")
        self.setStyleSheet("QFrame#quickLyricsBox { background-color: #191d24; border: 1px solid #2b323f; border-radius: 6px; }")

        accent = "#128c7e" if voice_id == VoiceId.A else "#b87424"
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 6)
        lay.setSpacing(6)

        hdr = QtWidgets.QLabel(f"  Voice {voice_id.value} lyrics")
        hdr.setStyleSheet(
            f"background-color: {accent}; color: #ffffff; font-weight: bold; padding: 4px 6px; "
            f"border-top-left-radius: 5px; border-top-right-radius: 5px;"
        )
        lay.addWidget(hdr)

        row1 = QtWidgets.QHBoxLayout()
        row1.setContentsMargins(8, 0, 8, 0)
        self.edit = QtWidgets.QLineEdit()
        self.edit.setPlaceholderText("Enter lyrics (e.g. we make mu-sic)")
        self.edit.editingFinished.connect(self._commit_text)
        btn_pron = QtWidgets.QPushButton("Edit pronunciation")
        btn_pron.clicked.connect(lambda: self.edit_pronunciation_clicked.emit(self.voice_id.value))
        row1.addWidget(self.edit, 1)
        row1.addWidget(btn_pron)
        lay.addLayout(row1)

        self.pills_layout = QtWidgets.QHBoxLayout()
        self.pills_layout.setContentsMargins(8, 0, 8, 0)
        self.pills_layout.setSpacing(5)
        lay.addLayout(self.pills_layout)
        self.refresh_from_project(project)

    def refresh_from_project(self, project: Project) -> None:
        self.project = project
        self._syncing = True
        tr = project.track(self.voice_id)
        self.edit.setText(tr.lyrics_text.replace("\n", " "))
        self._rebuild_pills()
        self._syncing = False

    def _rebuild_pills(self) -> None:
        while self.pills_layout.count():
            item = self.pills_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        tr = self.project.track(self.voice_id)
        accent = "#128c7e" if self.voice_id == VoiceId.A else "#b87424"
        for idx, tok in enumerate(tr.compiled_syllables[:12]):
            btn = QtWidgets.QPushButton(tok.display_text)
            btn.setFixedHeight(22)
            bg = accent if idx == 0 else "#252b36"
            btn.setStyleSheet(f"QPushButton {{ background-color: {bg}; color: #f8fafc; border-radius: 4px; padding: 2px 10px; }}")
            btn.clicked.connect(lambda _checked=False, i=idx: self.syllable_pill_clicked.emit(self.voice_id.value, i))
            self.pills_layout.addWidget(btn)
        self.pills_layout.addStretch(1)

    def _commit_text(self) -> None:
        if self._syncing:
            return
        tr = self.project.track(self.voice_id)
        new_txt = self.edit.text().strip()
        if new_txt == tr.lyrics_text.replace("\n", " ").strip():
            return
        compiler = LyricCompiler(self.project.override_dictionary)
        res = compiler.compile_text(new_txt)
        tr.lyrics_text = new_txt
        tr.compiled_syllables = res.syllables
        tr.script_revision += 1
        self._rebuild_pills()
        self.lyrics_changed.emit(self.voice_id.value)


class PianoRollView(QtWidgets.QWidget):
    """Full Piano Roll workspace with left voice sidebar, pinned top/bottom lanes, and quick-lyrics bar."""

    role_changed = Signal(str, str)
    project_mutated = Signal(str)
    seek_requested = Signal(int)
    preview_note_requested = Signal(str, int)
    edit_pronunciation_requested = Signal(str)
    syllable_audition_requested = Signal(str, int)
    edit_preset_requested = Signal(str)

    def __init__(self, project: Project, on_before_edit=None, parent=None) -> None:
        super().__init__(parent)
        self.project = project
        self._updating = False

        root = QtWidgets.QHBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(8)

        # --- Left Sidebar ---
        sidebar = QtWidgets.QVBoxLayout()
        sidebar.setSpacing(8)
        self.card_a = _SidebarVoiceCard(VoiceId.A, project, self)
        self.card_b = _SidebarVoiceCard(VoiceId.B, project, self)
        self.card_a.changed.connect(lambda: self.project_mutated.emit("Voice A strip edit"))
        self.card_b.changed.connect(lambda: self.project_mutated.emit("Voice B strip edit"))
        self.card_a.selected_for_edit.connect(lambda _v: self.select_voice(VoiceId.A))
        self.card_b.selected_for_edit.connect(lambda _v: self.select_voice(VoiceId.B))
        self.card_a.edit_preset_requested.connect(self.edit_preset_requested.emit)
        self.card_b.edit_preset_requested.connect(self.edit_preset_requested.emit)
        for card in (self.card_a, self.card_b):
            card.role_changed.connect(self.role_changed.emit)
        sidebar.addWidget(self.card_a)
        sidebar.addWidget(self.card_b)

        artic_box = QtWidgets.QFrame()
        artic_box.setObjectName("articCard")
        artic_box.setStyleSheet("QFrame#articCard { background-color: #191d24; border: 1px solid #2b323f; border-radius: 6px; }")
        al = QtWidgets.QVBoxLayout(artic_box)
        al.setContentsMargins(8, 8, 8, 8)
        al.setSpacing(5)
        al.addWidget(QtWidgets.QLabel("Articulation:"))
        self.cmb_artic = QtWidgets.QComboBox()
        self.cmb_artic.addItem("Automatic legato", ArticulationMode.AUTOMATIC_LEGATO.value)
        self.cmb_artic.addItem("Every note", ArticulationMode.EVERY_NOTE.value)
        self.cmb_artic.addItem("Repeat syllable", ArticulationMode.REPEAT_SYLLABLE.value)
        self.cmb_artic.currentIndexChanged.connect(self._on_artic_changed)
        al.addWidget(self.cmb_artic)
        lbl_rng = QtWidgets.QLabel(f"Target range: {midi_note_name(BASELINE_MIN_MIDI)}–{midi_note_name(BASELINE_MAX_MIDI)}")
        lbl_rng.setStyleSheet("color: #94a3b8; font-size: 11px;")
        al.addWidget(lbl_rng)
        sidebar.addWidget(artic_box)
        sidebar.addStretch(1)

        sidebar_wrap = QtWidgets.QWidget()
        sidebar_wrap.setLayout(sidebar)
        sidebar_wrap.setFixedWidth(215)
        root.addWidget(sidebar_wrap)

        # --- Right Main Area ---
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(4)

        tools = QtWidgets.QHBoxLayout()
        self.lbl_active_badge = QtWidgets.QLabel(" Voice A ")
        self.lbl_active_badge.setStyleSheet("background-color: #128c7e; color: white; font-weight: bold; border-radius: 4px; padding: 2px 8px;")
        tools.addWidget(self.lbl_active_badge)

        # Edit tool: Select (drag = marquee, double-click = new note) or Draw (click = new note)
        self.btn_tool_select = QtWidgets.QToolButton()
        self.btn_tool_select.setText("Select")
        self.btn_tool_select.setToolTip("Select tool (B toggles): drag empty grid to marquee-select, double-click to add a note")
        self.btn_tool_draw = QtWidgets.QToolButton()
        self.btn_tool_draw.setText("Draw")
        self.btn_tool_draw.setToolTip("Draw tool (B toggles): click/drag empty grid to draw notes; Shift/Ctrl+drag still marquee-selects")
        self._tool_group = QtWidgets.QButtonGroup(self)
        self._tool_group.setExclusive(True)
        for b in (self.btn_tool_select, self.btn_tool_draw):
            b.setCheckable(True)
            self._tool_group.addButton(b)
            tools.addWidget(b)
        self.btn_tool_select.setChecked(True)
        self.btn_tool_select.clicked.connect(lambda: self.canvas.set_tool("select"))
        self.btn_tool_draw.clicked.connect(lambda: self.canvas.set_tool("draw"))

        self.chk_ghost = QtWidgets.QCheckBox("Ghost other voice")
        self.chk_ghost.setChecked(True)
        self.chk_ghost.toggled.connect(self._on_ghost_toggled)
        tools.addWidget(self.chk_ghost)

        btn_q1 = QtWidgets.QPushButton("Quantize Start")
        btn_q1.clicked.connect(lambda: self.canvas.quantize_selected(self.canvas.snap_ticks or self.project.ppq // 4, False))
        btn_q2 = QtWidgets.QPushButton("Quantize End")
        btn_q2.clicked.connect(lambda: self.canvas.quantize_selected(self.canvas.snap_ticks or self.project.ppq // 4, True))
        btn_dup = QtWidgets.QPushButton("Duplicate")
        btn_dup.clicked.connect(lambda: self.canvas.duplicate_selected())
        btn_ns = QtWidgets.QPushButton("New Syllable Here")
        btn_ns.clicked.connect(lambda: self.canvas.toggle_force_new_syllable())
        tools.addWidget(btn_q1)
        tools.addWidget(btn_q2)
        tools.addWidget(btn_dup)
        tools.addWidget(btn_ns)

        # SpeakJet per-sound modifiers for the selected notes' syllables.
        self.cmb_tone = QtWidgets.QComboBox()
        for label, value in (("Vowel", "normal"), ("Stress +", "stress"), ("Relax -", "relax")):
            self.cmb_tone.addItem(label, value)
        self.cmb_tone.setToolTip(
            "SpeakJet Stress / Relax for the vowel of the selected notes. Stress sounds a little tenser and "
            "brighter, Relax a little looser and duller. Marked + or - on the note."
        )
        self.cmb_cons = QtWidgets.QComboBox()
        for label, value in (("Consonants", "normal"), ("Fast >", "fast"), ("Slow <", "slow")):
            self.cmb_cons.addItem(label, value)
        self.cmb_cons.setToolTip(
            "SpeakJet Fast / Slow for the consonants of the selected notes: Fast plays them in half the time, "
            "Slow in 1 1/2 times (a longer 's' or 'n'). Marked > or < on the note."
        )
        for cmb in (self.cmb_tone, self.cmb_cons):
            cmb.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.cmb_tone.activated.connect(lambda _i: self.canvas.set_note_modifier("tone", self.cmb_tone.currentData()))
        self.cmb_cons.activated.connect(lambda _i: self.canvas.set_note_modifier("consonant_speed", self.cmb_cons.currentData()))
        tools.addWidget(self.cmb_tone)
        tools.addWidget(self.cmb_cons)
        self.note_tools = (self.btn_tool_select, self.btn_tool_draw, btn_q1, btn_q2, btn_dup,
                           btn_ns, self.cmb_tone, self.cmb_cons)
        tools.addStretch(1)

        self.lbl_sel_info = QtWidgets.QLabel("")
        self.lbl_sel_info.setStyleSheet("color: #94a3b8; font-size: 11px;")
        tools.addWidget(self.lbl_sel_info)
        right.addLayout(tools)

        # Piano roll stack: Pinned Top (Ruler + A/B Overview) | Scrollable Note Grid | Pinned Bottom (Lyrics + Velocity)
        self.canvas = PianoRollCanvas(project, on_before_edit=on_before_edit, parent=self)
        self.top_bar = _TopRulerOverviewBar(self.canvas, self)
        self.bottom_bar = _BottomLyricsVelocityBar(self.canvas, self)

        self.lock_hint = QtWidgets.QLabel()
        self.lock_hint.setStyleSheet("background:#343c49; padding:5px; color:#e2e8f0")
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidget(self.canvas)
        self.scroll.setWidgetResizable(False)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.canvas.scroll_area = self.scroll
        self.scroll.horizontalScrollBar().valueChanged.connect(self.top_bar.set_scroll_x)
        self.scroll.horizontalScrollBar().valueChanged.connect(self.bottom_bar.set_scroll_x)
        # Center vertically on C3..A#3 singing range
        self.scroll.verticalScrollBar().setValue(max(0, self.canvas._pitch_to_y(60) - 10))

        self.canvas.visual_changed.connect(self.top_bar.update)
        self.canvas.visual_changed.connect(self.bottom_bar.update)
        self.canvas.project_mutated.connect(self.project_mutated.emit)
        self.canvas.preview_note_requested.connect(self.preview_note_requested.emit)
        self.canvas.active_voice_changed.connect(self._on_active_voice_changed)
        self.canvas.selection_changed.connect(self._refresh_selection_label)
        self.canvas.tool_changed.connect(self._on_tool_changed)
        self._refresh_selection_label()

        self.top_bar.seek_requested.connect(self.seek_requested.emit)
        self.top_bar.voice_clicked.connect(lambda v: self.select_voice(VoiceId(v)))
        self.top_bar.loop_changed.connect(lambda: self.project_mutated.emit("Loop bounds"))
        self.bottom_bar.velocity_edited.connect(lambda: self.project_mutated.emit("Edit velocity"))

        pr_frame = QtWidgets.QFrame()
        pr_frame.setObjectName("prFrame")
        pr_frame.setStyleSheet("QFrame#prFrame { border: 1px solid #2b323f; border-radius: 5px; background-color: #14171c; }")
        pr_lay = QtWidgets.QVBoxLayout(pr_frame)
        pr_lay.setContentsMargins(0, 0, 0, 0)
        pr_lay.setSpacing(0)
        pr_lay.addWidget(self.lock_hint)
        pr_lay.addWidget(self.top_bar)
        pr_lay.addWidget(self.scroll, 1)
        pr_lay.addWidget(self.bottom_bar)
        right.addWidget(pr_frame, 1)

        # Inline Quick Lyrics Boxes
        lyr_row = QtWidgets.QHBoxLayout()
        lyr_row.setSpacing(8)
        self.quick_lyr_a = _QuickLyricsBox(VoiceId.A, project, self)
        self.quick_lyr_b = _QuickLyricsBox(VoiceId.B, project, self)
        self.quick_lyr_a.lyrics_changed.connect(self._on_quick_lyrics_changed)
        self.quick_lyr_b.lyrics_changed.connect(self._on_quick_lyrics_changed)
        self.quick_lyr_a.edit_pronunciation_clicked.connect(self.edit_pronunciation_requested.emit)
        self.quick_lyr_b.edit_pronunciation_clicked.connect(self.edit_pronunciation_requested.emit)
        self.quick_lyr_a.syllable_pill_clicked.connect(self.syllable_audition_requested.emit)
        self.quick_lyr_b.syllable_pill_clicked.connect(self.syllable_audition_requested.emit)
        lyr_row.addWidget(self.quick_lyr_a, 1)
        lyr_row.addWidget(self.quick_lyr_b, 1)
        right.addLayout(lyr_row)

        root.addLayout(right, 1)
        self._on_active_voice_changed(self.canvas.active_voice.value)

    def set_project(self, project: Project) -> None:
        self.project = project
        self._updating = True
        self.card_a.refresh_from_project(project)
        self.card_b.refresh_from_project(project)
        self.quick_lyr_a.refresh_from_project(project)
        self.quick_lyr_b.refresh_from_project(project)
        idx = self.cmb_artic.findData(project.track(self.canvas.active_voice).articulation_mode.value)
        if idx >= 0:
            self.cmb_artic.setCurrentIndex(idx)
        self._updating = False
        self.bottom_bar._drag_note_id = None
        self.canvas.set_project(project)
        self._on_active_voice_changed(self.canvas.active_voice.value)

    def refresh_views(self) -> None:
        self.card_a.refresh_from_project(self.project)
        self.card_b.refresh_from_project(self.project)
        self.quick_lyr_a.refresh_from_project(self.project)
        self.quick_lyr_b.refresh_from_project(self.project)
        self.canvas.refresh_assignments()

    def select_voice(self, vid: VoiceId) -> None:
        self.canvas.set_active_voice(vid)
        self._on_active_voice_changed(vid.value)

    def set_grid_ticks(self, ticks: int) -> None:
        self.canvas.snap_ticks = ticks

    def _on_active_voice_changed(self, vid_str: str) -> None:
        vid = VoiceId(vid_str)
        locked = self.canvas.locked
        self.lock_hint.setText(f"Voice {vid.value} is beatboxing. Select Sing on its voice card to edit notes.")
        self.lock_hint.setVisible(locked)
        self.cmb_artic.setEnabled(not locked)
        self.bottom_bar.setEnabled(not locked)
        for widget in self.note_tools:
            widget.setEnabled(not locked)
        bg = "#64748b" if locked else "#128c7e" if vid == VoiceId.A else "#b87424"
        self.lbl_active_badge.setText(f" Voice {vid.value} ")
        self.lbl_active_badge.setStyleSheet(f"background-color: {bg}; color: white; font-weight: bold; border-radius: 4px; padding: 2px 8px;")
        self._updating = True
        idx = self.cmb_artic.findData(self.project.track(vid).articulation_mode.value)
        if idx >= 0:
            self.cmb_artic.setCurrentIndex(idx)
        self._updating = False
        self.top_bar.update()
        self.bottom_bar.update()

    def _on_artic_changed(self, _idx: int) -> None:
        if self._updating:
            return
        mode = ArticulationMode(self.cmb_artic.currentData())
        self.project.track(self.canvas.active_voice).articulation_mode = mode
        self.canvas.refresh_assignments()
        self.project_mutated.emit("Articulation mode")

    def _on_ghost_toggled(self, checked: bool) -> None:
        self.canvas.show_ghost_other_voice = checked
        self.canvas.update()

    def _on_quick_lyrics_changed(self, _vid: str) -> None:
        self.card_a.refresh_from_project(self.project)
        self.card_b.refresh_from_project(self.project)
        self.canvas.refresh_assignments()
        self.project_mutated.emit("Edit lyrics")

    def _refresh_selection_label(self) -> None:
        sel = self.canvas.selected_notes()
        for cmb, attr in ((self.cmb_tone, "tone"), (self.cmb_cons, "consonant_speed")):
            values = {getattr(n, attr) for n in sel}
            cmb.setEnabled(bool(sel))
            cmb.blockSignals(True)
            cmb.setCurrentIndex(max(0, cmb.findData(values.pop())) if len(values) == 1 else 0)
            cmb.blockSignals(False)
        if len(sel) == 1:
            n = sel[0]
            res = resolve_pitch(n.pitch, transpose=self.project.track(self.canvas.active_voice).transpose)
            hz = f"{res.encoded_hz} Hz ({res.quantization_cents:+.1f}c)" if res.supported else "OUT OF RANGE"
            self.lbl_sel_info.setText(f"{midi_note_name(n.pitch)} [{hz}] • tick {n.start_tick} • dur {n.duration_tick} • vel {n.velocity}")
        elif len(sel) > 1:
            self.lbl_sel_info.setText(f"{len(sel)} notes selected")
        elif self.canvas.tool == "draw":
            self.lbl_sel_info.setText("Click to draw • Shift/Ctrl+drag to select • Right-drag to erase • B: Select tool")
        else:
            self.lbl_sel_info.setText("Drag to select • Double-click to add • Alt+drag copies • Right-drag to erase • B: Draw tool")

    def _on_tool_changed(self, tool: str) -> None:
        btn = self.btn_tool_draw if tool == "draw" else self.btn_tool_select
        if not btn.isChecked():
            btn.setChecked(True)
        self._refresh_selection_label()
