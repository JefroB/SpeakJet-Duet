"""Physical A0 board access: the two SpeakJet UARTs, DIN MIDI UART, and GPIO.

GPIO goes through the Raspberry Pi OS `pinctrl` command, which works the same
on the Pi 400 (BCM2711) and Pi 500 (RP1) and needs no extra Python packages.
Serial uses pyserial (Raspberry Pi OS package `python3-serial`).

Nothing here is imported at application start-up, so Software Preview keeps
running on Windows and on Pis without the board.
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

from speakjet_duet.models.project import VoiceId

# BCM GPIO numbers from reference/Hardware_Contract_A0.json
GPIO_BUSY = {VoiceId.A: 16, VoiceId.B: 20}
GPIO_LED = {VoiceId.A: 22, VoiceId.B: 23}
GPIO_RESET_REQUEST = 21  # high asserts reset on both chips through Q1
# GPIO26 is the reset monitor and must never be driven; this module never touches it.

# Platform-device address of each UART, to label /dev/ttyAMA* nodes.
# Pi 400 (BCM2711) and Pi 500 (RP1) addresses as they appear in sysfs.
UART_ADDRESSES = {
    "fe201000": ("UART0", "voice A on Pi 400"),
    "fe201600": ("UART3", "DIN MIDI in on Pi 400"),
    "fe201a00": ("UART5", "voice B on Pi 400"),
    "1f00030000": ("UART0", "voice A on Pi 500"),
    "1f00038000": ("UART2", "DIN MIDI in on Pi 500"),
    "1f00040000": ("UART4", "voice B on Pi 500"),
}
ROLE_ADDRESSES = {
    "voice_a": ("fe201000", "1f00030000"),
    "voice_b": ("fe201a00", "1f00040000"),
    "midi": ("fe201600", "1f00038000"),
}


@dataclass
class HardwareSettings:
    voice_a_port: str = "/dev/ttyAMA0"
    voice_b_port: str = ""
    midi_port: str = ""
    use_gpio: bool = True
    reset_on_stop: bool = True
    duration_scale: float = 1.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "HardwareSettings":
        """Tolerant loader (QSettings may hand back strings for bools and floats)."""
        s = cls()
        for key, default in asdict(cls()).items():
            if not data or key not in data or data[key] is None:
                continue
            raw = data[key]
            try:
                if isinstance(default, bool):
                    val = raw if isinstance(raw, bool) else str(raw).strip().lower() in ("1", "true", "yes")
                elif isinstance(default, float):
                    val = float(raw)
                else:
                    val = str(raw)
            except (TypeError, ValueError):
                continue
            setattr(s, key, val)
        return s


@dataclass
class SerialPortInfo:
    device: str
    uart: str = ""
    role_hint: str = ""
    address: str = ""

    @property
    def label(self) -> str:
        if self.uart:
            return f"{self.device}  ({self.uart}: {self.role_hint})"
        return self.device


def list_board_serial_ports(dev_dir: str = "/dev", sys_tty: str = "/sys/class/tty") -> List[SerialPortInfo]:
    """List /dev/ttyAMA* ports, labelled with which UART each one is."""
    out: List[SerialPortInfo] = []
    for dev in sorted(Path(dev_dir).glob("ttyAMA*"), key=lambda p: (len(p.name), p.name)):
        info = SerialPortInfo(device=str(dev))
        try:
            target = os.path.basename(os.path.realpath(os.path.join(sys_tty, dev.name, "device")))
            info.address = target
            for addr, (uart, hint) in UART_ADDRESSES.items():
                if target.startswith(addr):
                    info.uart, info.role_hint = uart, hint
                    break
        except OSError:
            pass
        out.append(info)
    return out


def suggest_settings(ports: Optional[List[SerialPortInfo]] = None) -> HardwareSettings:
    """Pick ports by UART address; fall back to the usual names."""
    ports = list_board_serial_ports() if ports is None else ports
    s = HardwareSettings(voice_a_port="", voice_b_port="", midi_port="")
    for p in ports:
        for role, addrs in ROLE_ADDRESSES.items():
            if any(p.address.startswith(a) for a in addrs):
                setattr(s, f"{role}_port", p.device)
    if not s.voice_a_port:
        s.voice_a_port = "/dev/ttyAMA0"
    return s


# ---------------------------------------------------------------------------
# GPIO via pinctrl
# ---------------------------------------------------------------------------


class PinctrlGpio:
    """LEDs, shared reset and busy inputs through the `pinctrl` CLI.

    LED changes run on a worker thread so they never delay serial timing.
    """

    def __init__(self, runner: Optional[Callable[[List[str]], str]] = None) -> None:
        self._runner = runner or self._run
        self.available = runner is not None or shutil.which("pinctrl") is not None
        self._q: "queue.Queue[Optional[List[str]]]" = queue.Queue()
        self._led_state: Dict[VoiceId, bool] = {VoiceId.A: False, VoiceId.B: False}
        self._worker: Optional[threading.Thread] = None
        self.last_error = ""

    @staticmethod
    def _run(args: List[str]) -> str:
        res = subprocess.run(["pinctrl", *args], capture_output=True, text=True, timeout=2.0)
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout).strip() or f"pinctrl {' '.join(args)} failed")
        return res.stdout

    def setup(self) -> None:
        if not self.available:
            raise RuntimeError("pinctrl command not found (Raspberry Pi OS provides it)")
        self._runner(["set", str(GPIO_RESET_REQUEST), "op", "pn", "dl"])
        self._runner(["set", f"{GPIO_BUSY[VoiceId.A]},{GPIO_BUSY[VoiceId.B]}", "ip", "pn"])
        self._runner(["set", f"{GPIO_LED[VoiceId.A]},{GPIO_LED[VoiceId.B]}", "op", "pn", "dl"])
        if self._worker is None:
            self._worker = threading.Thread(target=self._work, name="sjduet-gpio", daemon=True)
            self._worker.start()

    def _work(self) -> None:
        while True:
            cmd = self._q.get()
            if cmd is None:
                return
            try:
                self._runner(cmd)
            except Exception as exc:  # keep running; report last error
                self.last_error = str(exc)

    def set_led(self, voice: VoiceId, on: bool) -> None:
        if not self.available or self._led_state[voice] == on:
            return
        self._led_state[voice] = on
        self._q.put(["set", str(GPIO_LED[voice]), "op", "dh" if on else "dl"])

    def busy(self, voice: VoiceId) -> Optional[bool]:
        """True if the chip's buffer is at least half full; None if unknown."""
        if not self.available:
            return None
        try:
            out = self._runner(["get", str(GPIO_BUSY[voice])])
        except Exception:
            return None
        if "| hi" in out:
            return True
        if "| lo" in out:
            return False
        return None

    def pulse_reset(self, hold_s: float = 0.02) -> None:
        self._runner(["set", str(GPIO_RESET_REQUEST), "op", "dh"])
        time.sleep(hold_s)
        self._runner(["set", str(GPIO_RESET_REQUEST), "op", "dl"])

    def close(self) -> None:
        if self._worker is not None:
            for v in (VoiceId.A, VoiceId.B):
                self.set_led(v, False)
            self._q.put(None)
            self._worker.join(timeout=2.0)
            self._worker = None


# ---------------------------------------------------------------------------
# Serial
# ---------------------------------------------------------------------------


def open_speakjet_port(device: str):
    import serial  # optional dependency, imported only for hardware mode

    return serial.Serial(
        port=device,
        baudrate=9600,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=0,
        write_timeout=1.0,
        xonxoff=False,
        rtscts=False,
        dsrdtr=False,
        exclusive=True,
    )


def open_midi_port(device: str):
    import serial

    return serial.Serial(
        port=device,
        baudrate=31250,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=0.05,
        xonxoff=False,
        rtscts=False,
        dsrdtr=False,
        exclusive=True,
    )


class DinMidiReader:
    """Reads the board's DIN MIDI input on its own thread and hands decoded messages to a callback."""

    def __init__(self, port, on_message: Callable[[object], None], on_error: Callable[[str], None]) -> None:
        from speakjet_duet.midi.wire_decoder import MidiWireDecoder

        self._port = port
        self._decoder = MidiWireDecoder()
        self._on_message = on_message
        self._on_error = on_error
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="sjduet-din-midi", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                data = self._port.read(64)
            except Exception as exc:
                self._on_error(f"DIN MIDI read failed: {exc}")
                return
            if data:
                for msg in self._decoder.feed(data, timestamp_ms=time.monotonic() * 1000.0):
                    self._on_message(msg)

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=1.0)
        try:
            self._port.close()
        except Exception:
            pass
