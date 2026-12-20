"""Undo/Redo manager for project edits (restores both timing and lyric assignments)."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import List, Optional

from speakjet_duet.models.project import Project


@dataclass
class UndoEntry:
    label: str
    snapshot: Project


class ProjectUndoStack:
    def __init__(self, max_depth: int = 100) -> None:
        self.max_depth = max_depth
        self._undo: List[UndoEntry] = []
        self._redo: List[UndoEntry] = []

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    def push(self, label: str, current_project: Project) -> None:
        self._undo.append(UndoEntry(label=label, snapshot=copy.deepcopy(current_project)))
        if len(self._undo) > self.max_depth:
            self._undo.pop(0)
        self._redo.clear()

    @property
    def can_undo(self) -> bool:
        return len(self._undo) > 0

    @property
    def can_redo(self) -> bool:
        return len(self._redo) > 0

    def undo(self, current_project: Project) -> Optional[Project]:
        if not self._undo:
            return None
        entry = self._undo.pop()
        self._redo.append(UndoEntry(label=entry.label, snapshot=copy.deepcopy(current_project)))
        return copy.deepcopy(entry.snapshot)

    def redo(self, current_project: Project) -> Optional[Project]:
        if not self._redo:
            return None
        entry = self._redo.pop()
        self._undo.append(UndoEntry(label=entry.label, snapshot=copy.deepcopy(current_project)))
        return copy.deepcopy(entry.snapshot)
