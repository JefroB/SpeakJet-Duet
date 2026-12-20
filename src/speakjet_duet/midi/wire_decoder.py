"""Dedicated MIDI 1.0 wire byte-stream decoder with running status, real-time interleaving,
bounded SysEx, System Reset, and opt-in 330 ms Active Sensing watchdog.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional


@dataclass(frozen=True)
class DecodedMidiMessage:
    kind: str  # "note_on", "note_off", "control_change", "program_change", "pitch_bend",
    #            "poly_pressure", "channel_pressure", "clock", "start", "continue",
    #            "stop", "active_sensing", "system_reset", "sysex_ignored", "unsupported"
    channel: Optional[int] = None  # 1..16 for channel messages
    data1: int = 0
    data2: int = 0
    raw: bytes = b""
    timestamp_ms: float = 0.0


def _expected_data_len(status: int) -> int:
    hi = status & 0xF0
    if hi in (0x80, 0x90, 0xA0, 0xB0, 0xE0):
        return 2
    if hi in (0xC0, 0xD0):
        return 1
    if status in (0xF1, 0xF3):
        return 1
    if status == 0xF2:
        return 2
    return 0


class MidiWireDecoder:
    """Byte-by-byte MIDI 1.0 parser safe across arbitrary serial read chunk boundaries."""

    ACTIVE_SENSING_TIMEOUT_MS = 330.0

    def __init__(self, max_sysex_bytes: int = 4096, support_system_reset: bool = True) -> None:
        self.max_sysex_bytes = max_sysex_bytes
        self.support_system_reset = support_system_reset
        self._running_status: Optional[int] = None
        self._active_status: Optional[int] = None
        self._expected_len: int = 0
        self._data_buf: List[int] = []
        self._in_sysex: bool = False
        self._sysex_count: int = 0

        # Active Sensing watchdog (opt-in after first 0xFE received)
        self.active_sensing_enabled: bool = False
        self.last_rx_timestamp_ms: Optional[float] = None
        self.active_sensing_timed_out: bool = False

    def reset_parser(self) -> None:
        self._running_status = None
        self._active_status = None
        self._expected_len = 0
        self._data_buf.clear()
        self._in_sysex = False
        self._sysex_count = 0

    def check_active_sensing_timeout(self, now_ms: float) -> bool:
        """Return True on transition to Active Sensing timeout (>330 ms after any traffic once armed)."""
        if not self.active_sensing_enabled or self.last_rx_timestamp_ms is None:
            return False
        if not self.active_sensing_timed_out and (now_ms - self.last_rx_timestamp_ms) > self.ACTIVE_SENSING_TIMEOUT_MS:
            self.active_sensing_timed_out = True
            return True
        return False

    def feed(self, data: bytes | Iterable[int], timestamp_ms: float = 0.0) -> List[DecodedMidiMessage]:
        out: List[DecodedMidiMessage] = []
        for b in data:
            b &= 0xFF
            # Any incoming MIDI byte refreshes the Active Sensing timer once enabled
            if self.active_sensing_enabled:
                self.last_rx_timestamp_ms = timestamp_ms
                self.active_sensing_timed_out = False

            # 1. System Real-Time messages (0xF8..0xFF) can interleave anywhere without disturbing state
            if b >= 0xF8:
                if b == 0xF8:
                    out.append(DecodedMidiMessage("clock", raw=bytes((b,)), timestamp_ms=timestamp_ms))
                elif b == 0xFA:
                    out.append(DecodedMidiMessage("start", raw=bytes((b,)), timestamp_ms=timestamp_ms))
                elif b == 0xFB:
                    out.append(DecodedMidiMessage("continue", raw=bytes((b,)), timestamp_ms=timestamp_ms))
                elif b == 0xFC:
                    out.append(DecodedMidiMessage("stop", raw=bytes((b,)), timestamp_ms=timestamp_ms))
                elif b == 0xFE:
                    self.active_sensing_enabled = True
                    self.last_rx_timestamp_ms = timestamp_ms
                    self.active_sensing_timed_out = False
                    out.append(DecodedMidiMessage("active_sensing", raw=bytes((b,)), timestamp_ms=timestamp_ms))
                elif b == 0xFF:
                    if self.support_system_reset:
                        self.reset_parser()
                        out.append(DecodedMidiMessage("system_reset", raw=bytes((b,)), timestamp_ms=timestamp_ms))
                # 0xF9, 0xFD undefined real-time: ignore safely
                continue

            # 2. Other status bytes (0x80..0xF7)
            if b >= 0x80:
                if b == 0xF0:
                    # Start SysEx: clears running status
                    self._running_status = None
                    self._active_status = None
                    self._expected_len = 0
                    self._data_buf.clear()
                    self._in_sysex = True
                    self._sysex_count = 0
                    continue
                if b == 0xF7:
                    # End SysEx
                    if self._in_sysex:
                        self._in_sysex = False
                        self._sysex_count = 0
                        out.append(DecodedMidiMessage("sysex_ignored", raw=b"\xf0\xf7", timestamp_ms=timestamp_ms))
                    self._running_status = None
                    self._active_status = None
                    self._expected_len = 0
                    self._data_buf.clear()
                    continue

                # Any non-realtime status byte terminates an unterminated SysEx
                if self._in_sysex:
                    self._in_sysex = False
                    self._sysex_count = 0

                if 0xF1 <= b <= 0xF6:
                    # System Common: clears running status!
                    self._running_status = None
                    self._active_status = b
                    self._expected_len = _expected_data_len(b)
                    self._data_buf.clear()
                    if self._expected_len == 0:
                        self._active_status = None
                    continue

                # Channel Voice status (0x80..0xEF)
                self._running_status = b
                self._active_status = b
                self._expected_len = _expected_data_len(b)
                self._data_buf.clear()
                continue

            # 3. Data byte (0x00..0x7F)
            if self._in_sysex:
                if self._sysex_count < self.max_sysex_bytes:
                    self._sysex_count += 1
                continue

            if self._active_status is None:
                # Apply running status if present
                if self._running_status is None:
                    continue
                self._active_status = self._running_status
                self._expected_len = _expected_data_len(self._running_status)
                self._data_buf.clear()

            self._data_buf.append(b)
            if len(self._data_buf) >= self._expected_len:
                msg = self._finalize_message(self._active_status, self._data_buf, timestamp_ms)
                if msg is not None:
                    out.append(msg)
                self._data_buf.clear()
                # System Common does not retain running status
                if self._active_status >= 0xF0:
                    self._active_status = None
                    self._expected_len = 0
                else:
                    # Keep active_status=None so next data byte pulls _running_status
                    self._active_status = None
                    self._expected_len = 0

        return out

    @staticmethod
    def _finalize_message(status: int, data: List[int], timestamp_ms: float) -> Optional[DecodedMidiMessage]:
        if status >= 0xF0:
            # System Common (F1..F6) ignored cleanly after consuming data bytes
            return None
        hi = status & 0xF0
        ch = (status & 0x0F) + 1
        d1 = data[0] if len(data) > 0 else 0
        d2 = data[1] if len(data) > 1 else 0
        raw = bytes([status, *data])
        if hi == 0x80:
            return DecodedMidiMessage("note_off", channel=ch, data1=d1, data2=d2, raw=raw, timestamp_ms=timestamp_ms)
        if hi == 0x90:
            if d2 == 0:
                return DecodedMidiMessage("note_off", channel=ch, data1=d1, data2=0, raw=raw, timestamp_ms=timestamp_ms)
            return DecodedMidiMessage("note_on", channel=ch, data1=d1, data2=d2, raw=raw, timestamp_ms=timestamp_ms)
        if hi == 0xA0:
            return DecodedMidiMessage("poly_pressure", channel=ch, data1=d1, data2=d2, raw=raw, timestamp_ms=timestamp_ms)
        if hi == 0xB0:
            return DecodedMidiMessage("control_change", channel=ch, data1=d1, data2=d2, raw=raw, timestamp_ms=timestamp_ms)
        if hi == 0xC0:
            return DecodedMidiMessage("program_change", channel=ch, data1=d1, data2=0, raw=raw, timestamp_ms=timestamp_ms)
        if hi == 0xD0:
            return DecodedMidiMessage("channel_pressure", channel=ch, data1=d1, data2=0, raw=raw, timestamp_ms=timestamp_ms)
        if hi == 0xE0:
            bend_14 = ((d2 << 7) | d1) - 8192
            return DecodedMidiMessage("pitch_bend", channel=ch, data1=bend_14, data2=0, raw=raw, timestamp_ms=timestamp_ms)
        return None
