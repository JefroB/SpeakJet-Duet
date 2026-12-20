#!/usr/bin/env python3
"""Ask one SpeakJet to say Ready over an explicitly selected Linux UART.

Uses only Python's standard library. Sends exactly five ASCII bytes at 9600,
8N1, with flow control disabled. No EEPROM-write command is sent. See
docs/Pi500_Bringup.md before connecting the board or choosing a device.

Protocol source: Magnevation SpeakJet User Manual Rev 1.1, SCP examples,
https://people.ece.cornell.edu/land/courses/ece4760/Speech/speakjetusermanual.pdf
"""
import argparse
import fcntl
import os
import stat
import sys
import termios


# Literal backslash, ASCII zero, V, literal backslash, A. There is NO NUL byte.
READY_COMMAND = bytes((0x5C, 0x30, 0x56, 0x5C, 0x41))


def send_ready(device):
    if not stat.S_ISCHR(os.stat(device).st_mode):
        raise ValueError(f"Not a character device: {device}")
    fd = os.open(device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    original = None
    try:
        original = termios.tcgetattr(fd)
        # Do not permit another ordinary process to open this UART during the test.
        fcntl.ioctl(fd, termios.TIOCEXCL)
        config = list(original)
        config[6] = list(original[6])
        config[0] = 0                    # no input processing or XON/XOFF
        config[1] = 0                    # no output translation
        config[2] &= ~(termios.CSIZE | termios.PARENB | termios.PARODD |
                       termios.CSTOPB | termios.CRTSCTS | termios.HUPCL)
        config[2] |= termios.CS8 | termios.CREAD | termios.CLOCAL
        config[3] = 0                    # raw, no echo or canonical processing
        config[4] = termios.B9600
        config[5] = termios.B9600
        config[6][termios.VMIN] = 0
        config[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, config)
        os.set_blocking(fd, True)
        pending = memoryview(READY_COMMAND)
        while pending:
            sent = os.write(fd, pending)
            if not sent:
                raise OSError("UART write returned zero bytes")
            pending = pending[sent:]
        termios.tcdrain(fd)
    finally:
        try:
            if original is not None:
                termios.tcsetattr(fd, termios.TCSANOW, original)
        finally:
            os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", help="verified UART for one SpeakJet, e.g. /dev/ttyAMA0")
    parser.add_argument("--dry-run", action="store_true", help="show bytes without opening the device")
    args = parser.parse_args()
    if args.dry_run:
        print(f"Would send {READY_COMMAND.hex(' ')} to {args.device} at 9600 8N1; no device opened.")
        return
    try:
        send_ready(args.device)
    except (OSError, ValueError, termios.error) as exc:
        parser.exit(1, f"Could not send Ready command: {exc}\n")
    print(f"Sent {READY_COMMAND.hex(' ')} to {args.device} at 9600 8N1.")
    print("Listen for Ready on that voice's output. This is an audible test; there is no serial reply.")


if __name__ == "__main__":
    main()
