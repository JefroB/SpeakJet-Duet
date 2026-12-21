#!/usr/bin/env bash
set -euo pipefail

# Hardware-free Software Preview installer for 64-bit Raspberry Pi OS Desktop (Pi 500 & Pi 400).
# Does NOT modify /boot/firmware/config.txt, does NOT disable Bluetooth, and needs NO UART/GPIO access.
#
# Qt comes from Raspberry Pi OS (apt) rather than pip: pip's PySide6 wheels for ARM64
# need glibc 2.39, which Raspberry Pi OS Bookworm (glibc 2.36) does not have.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${ROOT_DIR}/.venv"

echo "Checking architecture and Python..."
uname -m
python3 --version

if [ "$(uname -m)" != "aarch64" ]; then
    echo "WARNING: this is not 64-bit Raspberry Pi OS (uname -m is '$(uname -m)')."
    echo "         The 64-bit OS is recommended; numpy/scipy may fail to install on 32-bit."
fi

if command -v apt-get >/dev/null 2>&1; then
    echo ""
    echo "Installing system packages (Qt6 + audio + MIDI). You may be asked for your password..."
    sudo apt-get update
    sudo apt-get install -y \
        python3-venv python3-pip \
        python3-pyqt6 python3-pyqt6.qtmultimedia \
        libasound2-dev
    # Serial access for the SpeakJet Duet board (hardware mode).
    sudo apt-get install -y python3-serial || echo "python3-serial not available; hardware mode will be disabled."
    # Optional live USB MIDI input; skip quietly if the package is unavailable.
    sudo apt-get install -y python3-rtmidi || echo "python3-rtmidi not available; live MIDI input will be disabled."
fi

# --system-site-packages exposes the apt-installed PyQt6 (and rtmidi) to the venv.
if [ ! -d "${VENV_DIR}" ]; then
    python3 -m venv --system-site-packages "${VENV_DIR}"
fi
source "${VENV_DIR}/bin/activate"

pip install --upgrade pip
pip install -e "${ROOT_DIR}"

if ! python3 -c "from PySide6 import QtMultimedia" 2>/dev/null && ! python3 -c "from PyQt6 import QtMultimedia" 2>/dev/null; then
    echo "Qt6 Multimedia not found from apt; trying pip PySide6 (works on Raspberry Pi OS Trixie or newer)..."
    pip install PySide6 || true
fi

echo ""
if python3 -c "from speakjet_duet.qt_compat import QT_BINDING; print('Qt binding:', QT_BINDING)"; then
    echo "Software Preview installation complete!"
    bash "${ROOT_DIR}/scripts/install_desktop_icon.sh" || echo "Could not add the desktop icon; the app still runs from the command below."
    echo "Start it from the SpeakJet Duet icon on the desktop, or run:  ${ROOT_DIR}/scripts/run_pi.sh"
else
    echo "Installed, but Qt6 could not be loaded. See README.md, section 'Troubleshooting'."
    exit 1
fi
echo "To sing on the SpeakJet Duet board, see README.md, section 'Sing on the SpeakJet Duet board'."
