"""Application entry point for SpeakJet Duet (Windows, Raspberry Pi 400, Raspberry Pi 500)."""

from __future__ import annotations

import sys
from pathlib import Path

from speakjet_duet.models.project import load_project
from speakjet_duet.qt_compat import QtGui, QtWidgets
from speakjet_duet.resources import ICON_PNG
from speakjet_duet.ui.main_window import MainWindow


def main(argv: list[str] | None = None) -> int:
    args = sys.argv if argv is None else argv
    app = QtWidgets.QApplication(args)
    app.setApplicationName("SpeakJet Duet")
    # Lets the Pi's taskbar match the window to the speakjet-duet.desktop launcher.
    app.setDesktopFileName("speakjet-duet")
    if ICON_PNG.exists():
        app.setWindowIcon(QtGui.QIcon(str(ICON_PNG)))

    initial_proj = None
    if len(args) > 1:
        p = Path(args[1])
        if p.exists() and p.suffix.lower() == ".sjduet":
            initial_proj = load_project(p)

    win = MainWindow(initial_project=initial_proj)
    win.show()
    win.raise_()
    win.activateWindow()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
