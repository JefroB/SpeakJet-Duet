#!/usr/bin/env bash
# Adds a SpeakJet Duet launcher to the Raspberry Pi desktop and to the
# main menu (Sound & Video). Safe to run again; it just rewrites the launcher.
#     bash scripts/install_desktop_icon.sh            # desktop + menu
#     bash scripts/install_desktop_icon.sh --remove   # take both away
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ICON="${ROOT_DIR}/src/speakjet_duet/resources/speakjet-duet.png"
APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
NAME="speakjet-duet.desktop"

if [ "${1:-}" = "--remove" ]; then
    rm -f "${APPS_DIR}/${NAME}" "${DESKTOP_DIR}/${NAME}"
    echo "Removed the SpeakJet Duet launcher from the desktop and menu."
    exit 0
fi

mkdir -p "${APPS_DIR}" "${DESKTOP_DIR}"

cat > "${APPS_DIR}/${NAME}" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=SpeakJet Duet
GenericName=Two-voice SpeakJet instrument
Comment=Write and play two-voice SpeakJet songs
Exec=/bin/bash "${ROOT_DIR}/scripts/run_pi.sh" %f
Path=${ROOT_DIR}
Icon=${ICON}
Terminal=false
Categories=AudioVideo;Audio;Music;
StartupWMClass=speakjet-duet
StartupNotify=true
EOF
chmod +x "${APPS_DIR}/${NAME}"

cp "${APPS_DIR}/${NAME}" "${DESKTOP_DIR}/${NAME}"
chmod +x "${DESKTOP_DIR}/${NAME}"
# Mark the desktop copy as trusted where the file manager supports it.
gio set "${DESKTOP_DIR}/${NAME}" metadata::trusted true 2>/dev/null || true

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "${APPS_DIR}" 2>/dev/null || true

echo "Added SpeakJet Duet to the desktop (${DESKTOP_DIR}) and to the menu under Sound & Video."
