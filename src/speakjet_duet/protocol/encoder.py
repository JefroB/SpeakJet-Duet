"""SpeakJet MSA & SCP protocol encoder.

Follows Magnevation SpeakJet User Manual Rev 1.1:
  20 = Volume (0..127)
  21 = Speed (0..127)
  22 = Pitch (0..255 integer Hz)
  23 = Timbre Bend (0..15)
  24 = PortCtr (7 selects internal status outputs)
  26 = Repeat (finite count for next code)
  31 = Parameter Reset (no argument; not an acoustic stop)
  Ready probe = literal ASCII '\\0V\\A' -> bytes 5C 30 56 5C 41 (NO NUL byte)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Sequence

from speakjet_duet.lyrics.allophones import ALLOPHONES_BY_NAME
from speakjet_duet.models.project import SyllableToken

# MSA control bytes
MSA_PAUSE_0 = 0
MSA_PAUSE_1 = 1
MSA_PAUSE_2 = 2
MSA_PAUSE_3 = 3
MSA_PAUSE_4 = 4
MSA_PAUSE_5 = 5
MSA_PAUSE_6 = 6
MSA_FAST = 7
MSA_SLOW = 8
MSA_STRESS = 14
MSA_RELAX = 15
MSA_WAIT = 16
MSA_SOFT = 17
MSA_VOLUME = 20
MSA_SPEED = 21
MSA_PITCH = 22
MSA_BEND = 23
MSA_PORTCTR = 24
MSA_PORT = 25
MSA_REPEAT = 26
MSA_CALL_PHRASE = 28
MSA_GOTO_PHRASE = 29
MSA_DELAY = 30
MSA_RESET_PARAMS = 31

# SCP escape and Ready probe (literal backslash, '0', 'V', backslash, 'A')
SCP_ESCAPE = 0x5C
READY_COMMAND = bytes((0x5C, 0x30, 0x56, 0x5C, 0x41))
# SCP "\0" (enter control mode), "R" (Clear Buffer: empties the 64-byte input
# buffer), "X" (exit). Unlike the reset line or SCP "W", it does not trigger the
# chip's power-up/reset announcement ("Ready"). SpeakJet User Manual rev 1.1, p. 7-8.
CLEAR_BUFFER_COMMAND = bytes((0x5C, 0x30, 0x52, 0x58))

# Two-byte MSA commands (command byte + 1 parameter byte)
TWO_BYTE_MSA_COMMANDS = frozenset(
    {MSA_VOLUME, MSA_SPEED, MSA_PITCH, MSA_BEND, MSA_PORTCTR, MSA_PORT, MSA_REPEAT, MSA_CALL_PHRASE, MSA_GOTO_PHRASE, MSA_DELAY}
)


@dataclass(frozen=True)
class ProtocolTransaction:
    """Atomic byte sequence that must not be split across interleaved producers."""

    kind: str  # "msa", "scp", "ready"
    payload: bytes
    description: str = ""
    generation: int = 0


def encode_volume(volume: int) -> bytes:
    v = max(0, min(127, int(volume)))
    return bytes((MSA_VOLUME, v))


def encode_speed(speed: int) -> bytes:
    s = max(0, min(127, int(speed)))
    return bytes((MSA_SPEED, s))


def encode_pitch(pitch_hz: int) -> bytes:
    if not (0 <= pitch_hz <= 255):
        raise ValueError(f"MSA Pitch byte must be 0..255 Hz, got {pitch_hz}")
    return bytes((MSA_PITCH, int(pitch_hz)))


def encode_timbre_bend(bend: int) -> bytes:
    b = max(0, min(15, int(bend)))
    return bytes((MSA_BEND, b))


def encode_port_control(mode: int = 7) -> bytes:
    if not (0 <= mode <= 7):
        raise ValueError(f"PortCtr mode must be 0..7, got {mode}")
    return bytes((MSA_PORTCTR, int(mode)))


def encode_repeat(count: int, allophone_code: int) -> bytes:
    c = max(1, min(15, int(count)))
    if not (128 <= allophone_code <= 254):
        raise ValueError(f"Invalid allophone code for repeat: {allophone_code}")
    return bytes((MSA_REPEAT, c, allophone_code))


def encode_parameter_reset() -> bytes:
    return bytes((MSA_RESET_PARAMS,))


def encode_allophones(names: Sequence[str]) -> bytes:
    """Encode validated allophone names to SpeakJet bytes (128-199). Rejects control injection."""
    out = bytearray()
    for name in names:
        key = name.strip().upper()
        spec = ALLOPHONES_BY_NAME.get(key)
        if spec is None:
            raise ValueError(f"Unknown or disallowed allophone '{name}'; control injection blocked")
        out.append(spec.code)
    return bytes(out)


def encode_finite_syllable(
    token: SyllableToken,
    pitch_hz: int,
    volume: int,
    speed: int = 114,
    timbre_bend: int = 5,
    nucleus_repeat: int = 1,
) -> ProtocolTransaction:
    """Encode a complete finite syllable as an atomic MSA transaction."""
    buf = bytearray()
    buf.extend(encode_volume(volume))
    buf.extend(encode_speed(speed))
    buf.extend(encode_timbre_bend(timbre_bend))
    buf.extend(encode_pitch(pitch_hz))
    buf.extend(encode_allophones(token.onset))
    if nucleus_repeat > 1 and token.nucleus:
        for ph in token.nucleus:
            spec = ALLOPHONES_BY_NAME[ph.upper()]
            buf.extend(encode_repeat(nucleus_repeat, spec.code))
    else:
        buf.extend(encode_allophones(token.nucleus))
    buf.extend(encode_allophones(token.ending))
    return ProtocolTransaction(
        kind="msa",
        payload=bytes(buf),
        description=f"Syllable '{token.display_text}' @ {pitch_hz}Hz vol={volume}",
    )


def chunk_msa_payload(payload: bytes, max_chunk: int = 8) -> List[bytes]:
    """Split an MSA payload into chunks of at most max_chunk bytes without splitting 2-byte pairs."""
    if max_chunk < 2:
        raise ValueError("max_chunk must be >= 2 to preserve command/argument pairs")
    chunks: List[bytes] = []
    cur = bytearray()
    i = 0
    n = len(payload)
    while i < n:
        b = payload[i]
        if b == MSA_REPEAT:
            unit_len = min(3, n - i)
        elif b in TWO_BYTE_MSA_COMMANDS:
            unit_len = min(2, n - i)
        else:
            unit_len = 1

        if cur and len(cur) + unit_len > max_chunk:
            chunks.append(bytes(cur))
            cur.clear()
        cur.extend(payload[i : i + unit_len])
        i += unit_len
    if cur:
        chunks.append(bytes(cur))
    return chunks
