"""Pitch range validation, integer-Hz SpeakJet encoding, and note naming."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

# Recommended singing range in integer Hz per SpeakJet manual & spec
BASELINE_MIN_HZ = 32
BASELINE_MAX_HZ = 240
# C1 (24) through A#3 (58) at A4=440 Hz
BASELINE_MIN_MIDI = 24
BASELINE_MAX_MIDI = 58


class OutOfRangePolicy(str, Enum):
    REJECT = "reject"
    OCTAVE_FOLD = "octave_fold"


@dataclass(frozen=True)
class PitchResolution:
    requested_note: int
    effective_note: int
    frequency_hz: float
    encoded_hz: int | None
    quantization_cents: float | None
    supported: bool
    folded: bool = False
    reason: str = ""


def midi_note_name(note: int) -> str:
    """Return standard MIDI note name with octave (C4 = 60, C1 = 24)."""
    octave = (note // 12) - 1
    return f"{NOTE_NAMES[note % 12]}{octave}"


def note_to_frequency(
    note: int,
    transpose: int = 0,
    bend_semitones: float = 0.0,
    tuning_a4_hz: float = 440.0,
) -> float:
    return tuning_a4_hz * (2.0 ** ((note + transpose + bend_semitones - 69.0) / 12.0))


def resolve_pitch(
    note: int,
    transpose: int = 0,
    bend_semitones: float = 0.0,
    tuning_a4_hz: float = 440.0,
    min_hz: int = BASELINE_MIN_HZ,
    max_hz: int = BASELINE_MAX_HZ,
    out_of_range_policy: OutOfRangePolicy = OutOfRangePolicy.REJECT,
) -> PitchResolution:
    """Validate and quantize a MIDI pitch to SpeakJet integer Hz.

    Never silently wraps into a byte or clamps out-of-range notes to a single pitch.
    """
    if not (0 <= note <= 127):
        return PitchResolution(
            requested_note=note,
            effective_note=note,
            frequency_hz=0.0,
            encoded_hz=None,
            quantization_cents=None,
            supported=False,
            reason=f"MIDI note {note} outside 0..127",
        )

    eff_note = note + transpose
    folded = False
    freq = note_to_frequency(note, transpose, bend_semitones, tuning_a4_hz)

    if out_of_range_policy == OutOfRangePolicy.OCTAVE_FOLD:
        # Fold by octaves until inside [min_hz, max_hz] if possible
        attempts = 0
        while freq < min_hz and attempts < 10:
            eff_note += 12
            freq *= 2.0
            folded = True
            attempts += 1
        while freq > max_hz and attempts < 20:
            eff_note -= 12
            freq /= 2.0
            folded = True
            attempts += 1

    # Validate frequency BEFORE rounding to integer Hz
    if freq < min_hz - 0.5 or freq > max_hz + 0.5:
        return PitchResolution(
            requested_note=note,
            effective_note=eff_note,
            frequency_hz=freq,
            encoded_hz=None,
            quantization_cents=None,
            supported=False,
            folded=folded,
            reason=f"{midi_note_name(eff_note)} ({freq:.2f} Hz) outside target range {min_hz}-{max_hz} Hz",
        )

    encoded = math.floor(freq + 0.5)
    if encoded < min_hz or encoded > max_hz or encoded > 255:
        return PitchResolution(
            requested_note=note,
            effective_note=eff_note,
            frequency_hz=freq,
            encoded_hz=None,
            quantization_cents=None,
            supported=False,
            folded=folded,
            reason=f"Encoded {encoded} Hz outside target range {min_hz}-{max_hz} Hz",
        )

    cents = 1200.0 * math.log2(encoded / freq)
    return PitchResolution(
        requested_note=note,
        effective_note=eff_note,
        frequency_hz=freq,
        encoded_hz=encoded,
        quantization_cents=cents,
        supported=True,
        folded=folded,
    )
