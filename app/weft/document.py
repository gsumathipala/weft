"""Open project document: undo/redo via whole-project snapshots."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack

from .model import Project


class SnapshotCommand(QUndoCommand):
    MERGE_ID = 4242

    def __init__(self, doc, before: str, after: str, text: str, merge_key=None):
        super().__init__(text)
        self.doc = doc
        self.before = before
        self.after = after
        self.merge_key = merge_key
        self.stamp = time.monotonic()
        self._first = True

    def id(self):
        return self.MERGE_ID if self.merge_key else -1

    def mergeWith(self, other):
        if not isinstance(other, SnapshotCommand) or other.merge_key != self.merge_key:
            return False
        if other.stamp - self.stamp > 3.0:
            return False
        self.after = other.after
        self.stamp = other.stamp
        return True

    def redo(self):
        if self._first:
            self._first = False
            return
        self.doc._restore(self.after)

    def undo(self):
        self.doc._restore(self.before)


class Document(QObject):
    changed = Signal(object)  # origin widget (or None)
    restored = Signal()
    pathChanged = Signal(str)

    def __init__(self, project: Project | None = None, path: str = ""):
        super().__init__()
        self.project = project or Project.new()
        self.path = path
        self.undo = QUndoStack(self)
        self.undo.setUndoLimit(300)
        self._snapshot = self.project.to_json()

    @property
    def dirty(self):
        return not self.undo.isClean()

    def mutate(self, text: str, fn, origin=None, merge_key=None) -> bool:
        before = self._snapshot
        fn(self.project)
        after = self.project.to_json()
        if after == before:
            return False
        self._snapshot = after
        self.undo.push(SnapshotCommand(self, before, after, text, merge_key))
        self.changed.emit(origin)
        return True

    def _restore(self, text: str):
        self.project = Project.from_json(text)
        self._snapshot = text
        self.restored.emit()
        self.changed.emit(None)

    def replace_project(self, project: Project, path: str = ""):
        self.project = project
        self.path = path
        self._snapshot = project.to_json()
        self.undo.clear()
        self.undo.setClean()
        self.restored.emit()
        self.changed.emit(None)
        self.pathChanged.emit(path)

    def save(self, path: str | None = None):
        path = path or self.path
        if not path:
            raise ValueError("no path")
        if not path.endswith(".weft"):
            path += ".weft"
        self.project.save(path)
        self.path = path
        self.undo.setClean()
        self.pathChanged.emit(path)

    def project_dir(self) -> str:
        return os.path.dirname(os.path.abspath(self.path)) if self.path else os.path.expanduser("~")

    def default_export_dir(self) -> str:
        if self.project.export_dir:
            d = self.project.export_dir
            if not os.path.isabs(d):
                d = os.path.join(self.project_dir(), d)
            return d
        return os.path.join(self.project_dir(), self.project.name.replace("/", "-"))
