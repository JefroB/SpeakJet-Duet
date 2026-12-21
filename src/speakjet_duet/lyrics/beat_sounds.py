"""SpeakJet beatbox sound catalog and compiler (`compile_sound(text, speed=114)`).

Re-exports the 55-code SpeakJet Table E effects catalog, starter beatbox sounds, and
Table D duration estimator from `speakjet_duet.engine.beats`, and provides the
`compile_sound(text, speed=114)` entrypoint returning `.payload` bytes and `.duration_ms`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional, Tuple

from speakjet_duet.engine.beats import (
    BEAT_ALLOPHONE_DURATION_MS,
    BEAT_CONSONANT_ALIASES,
    DEFAULT_BEAT_SPEED,
    EFFECT_ALIASES,
    EFFECTS_BY_CODE,
    EFFECTS_BY_ID,
    MAX_BEAT_PAYLOAD_BYTES,
    MODIFIER_BYTES,
    MODIFIER_DURATION_SCALE,
    SOUND_EFFECT_CATALOG,
    STARTER_BEAT_SOUNDS,
    BeatCompileError,
    BeatComponent,
    SoundEffectSpec,
    compile_beat_expression,
    estimate_beat_duration_ms,
    estimate_component_duration_ms,
)


@dataclass(frozen=True)
class CompiledSound:
    """Compiled beatbox sound with MSA payload bytes and estimated duration in ms."""

    expression: str
    components: Tuple[BeatComponent, ...]
    payload: bytes
    duration_ms: float
    speed: int = DEFAULT_BEAT_SPEED
    is_estimated: bool = True

    @property
    def sound_count(self) -> int:
        return len(self.components)


def compile_sound(
    text: str,
    speed: int = DEFAULT_BEAT_SPEED,
    effect_nicknames: Optional[Mapping[int, str]] = None,
    max_payload_bytes: int = MAX_BEAT_PAYLOAD_BYTES,
) -> CompiledSound:
    """Compile a beatbox sound expression into `.payload` bytes and `.duration_ms`.

    Raises `BeatCompileError` (a `ValueError` subclass) on empty/invalid input,
    dangling/consecutive modifiers, unknown tokens, or oversized payloads.
    """
    compiled = compile_beat_expression(
        text,
        effect_nicknames=effect_nicknames,
        max_payload_bytes=max_payload_bytes,
    )
    dur_ms = estimate_beat_duration_ms(compiled.components, speed=speed)
    return CompiledSound(
        expression=compiled.expression,
        components=compiled.components,
        payload=compiled.payload,
        duration_ms=dur_ms,
        speed=int(speed),
        is_estimated=True,
    )


__all__ = [
    "BEAT_ALLOPHONE_DURATION_MS",
    "BEAT_CONSONANT_ALIASES",
    "BeatCompileError",
    "BeatComponent",
    "CompiledSound",
    "DEFAULT_BEAT_SPEED",
    "EFFECT_ALIASES",
    "EFFECTS_BY_CODE",
    "EFFECTS_BY_ID",
    "MAX_BEAT_PAYLOAD_BYTES",
    "MODIFIER_BYTES",
    "MODIFIER_DURATION_SCALE",
    "SOUND_EFFECT_CATALOG",
    "STARTER_BEAT_SOUNDS",
    "SoundEffectSpec",
    "compile_sound",
    "estimate_beat_duration_ms",
    "estimate_component_duration_ms",
]
