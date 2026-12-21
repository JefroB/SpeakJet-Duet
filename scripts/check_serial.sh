#!/usr/bin/env bash
# Quick health check of the Pi's serial setup for the SpeakJet Duet board.
# Prints one short OK / PROBLEM line per check, so the result is easy to
# read off the screen and retype. Run it with the app closed:
#     bash scripts/check_serial.sh
set -u

PORT="${1:-/dev/ttyAMA0}"
NAME="$(basename "$PORT")"
problems=0

ok()      { printf '  OK       %s\n' "$1"; }
problem() { printf '  PROBLEM  %s\n' "$1"; [ -n "${2:-}" ] && printf '           fix: %s\n' "$2"; problems=$((problems + 1)); }

boot_file() {
    if [ -f "/boot/firmware/$1" ]; then echo "/boot/firmware/$1"; else echo "/boot/$1"; fi
}
CMDLINE="$(boot_file cmdline.txt)"
CONFIG="$(boot_file config.txt)"

echo "Serial check for voice A on $PORT"
echo

# 1. Port exists.
if [ -e "$PORT" ]; then ok "1 port $PORT exists"
else problem "1 port $PORT is missing" "add dtoverlay=disable-bt to $CONFIG and reboot"; fi

# 2. Bluetooth is off, so UART0 is on the board's pins.
if grep -Eq '^[[:space:]]*dtoverlay=disable-bt' "$CONFIG" 2>/dev/null; then ok "2 disable-bt is set"
else problem "2 disable-bt is not set" "add dtoverlay=disable-bt under [all] in $CONFIG, then reboot"; fi

# 3. GPIO14 is driven by UART0 (TXD0).
if command -v pinctrl >/dev/null 2>&1; then
    pin="$(pinctrl get 14 2>/dev/null)"
    if echo "$pin" | grep -q 'TXD0'; then ok "3 GPIO14 is TXD0"
    else problem "3 GPIO14 is not TXD0 (${pin:-no answer})" "check disable-bt and enable_uart=1 in $CONFIG, then reboot"; fi
else
    echo "  SKIP     3 pinctrl not installed"
fi

# 4. No login console on the serial port.
if grep -Eq "console=(serial0|$NAME)" "$CMDLINE" 2>/dev/null; then
    problem "4 serial console is on in cmdline.txt" "sudo raspi-config > Interface Options > Serial Port: login shell No, hardware Yes; reboot"
else ok "4 no serial console"; fi

# 5. No login prompt service on the port.
getty_on=""
for unit in "serial-getty@$NAME.service" "serial-getty@serial0.service"; do
    if systemctl is-active --quiet "$unit" 2>/dev/null; then getty_on="$unit"; fi
done
if [ -n "$getty_on" ]; then problem "5 $getty_on is running" "sudo systemctl disable --now $getty_on"
else ok "5 no login service"; fi

# 6. Nothing else has the port open (the app should be closed for this one).
if [ -e "$PORT" ] && command -v fuser >/dev/null 2>&1; then
    pids="$(fuser "$PORT" 2>/dev/null | tr -s ' ')"
    if [ -n "${pids// /}" ]; then
        names="$(for p in $pids; do ps -o comm= -p "$p" 2>/dev/null; done | sort -u | tr '\n' ' ')"
        problem "6 port is in use by: ${names:-pid $pids}" "close that program (or the app) and run this again"
    else ok "6 port is free"; fi
else
    echo "  SKIP     6 fuser not installed"
fi

echo
if [ "$problems" -eq 0 ]; then echo "Result: ALL OK"
else echo "Result: $problems PROBLEM(S) - the numbers above are all you need to report"; fi
