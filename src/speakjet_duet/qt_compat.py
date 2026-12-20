"""Qt6 compatibility layer supporting PySide6 (Raspberry Pi default) and PyQt6 (Windows fallback)."""

from __future__ import annotations

import os

QT_BINDING = ""

_preferred = os.environ.get("SPEAKJET_QT_BINDING", "").strip().lower()


def _load_pyside6():
    global QT_BINDING
    from PySide6 import QtCore, QtGui, QtMultimedia, QtWidgets

    QT_BINDING = "PySide6"
    return (
        QtCore,
        QtGui,
        QtWidgets,
        QtMultimedia,
        QtCore.Signal,
        QtCore.Slot,
        QtCore.Property,
    )


def _load_pyqt6():
    global QT_BINDING
    from PyQt6 import QtCore, QtGui, QtMultimedia, QtWidgets

    QT_BINDING = "PyQt6"
    return (
        QtCore,
        QtGui,
        QtWidgets,
        QtMultimedia,
        QtCore.pyqtSignal,
        QtCore.pyqtSlot,
        QtCore.pyqtProperty,
    )


if _preferred == "pyqt6":
    QtCore, QtGui, QtWidgets, QtMultimedia, Signal, Slot, Property = _load_pyqt6()
elif _preferred == "pyside6":
    QtCore, QtGui, QtWidgets, QtMultimedia, Signal, Slot, Property = _load_pyside6()
else:
    try:
        QtCore, QtGui, QtWidgets, QtMultimedia, Signal, Slot, Property = _load_pyside6()
    except ImportError:
        QtCore, QtGui, QtWidgets, QtMultimedia, Signal, Slot, Property = _load_pyqt6()

__all__ = [
    "QT_BINDING",
    "QtCore",
    "QtGui",
    "QtWidgets",
    "QtMultimedia",
    "Signal",
    "Slot",
    "Property",
]
