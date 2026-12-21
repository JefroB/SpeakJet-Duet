"""SpeakJet beatbox catalog, token compiler, duration estimator, and pure event planner.

Implements the standalone beat engine described in `.kiro/specs/beats/design.md`:
- Complete SpeakJet Table E sound-effects & DTMF catalog (codes 200-254, 55 codes)
- Direct beatbox token compiler (speech allophones + consonant aliases + modifiers + effects)
- Separate beat duration table (SpeakJet Manual Rev 1.1 Table D) without altering sung phrasing
- Pure event planner shared by the Beats grid tails, hardware planner, Qt preview, and WAV export
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from speakjet_duet.lyrics.allophones import ALLOPHONES_BY_CODE, ALLOPHONES_BY_NAME
from speakjet_duet.protocol.encoder import (
    MSA_FAST,
    MSA_RELAX,
    MSA_SLOW,
    MSA_STRESS,
)

DEFAULT_BEAT_SPEED = 114
MAX_BEAT_PAYLOAD_BYTES = 56  # Leaves headroom inside the 64-byte SpeakJet input buffer for setup bytes

MODIFIER_BYTES: Dict[str, int] = {
    "fast": MSA_FAST,
    "slow": MSA_SLOW,
    "stress": MSA_STRESS,
    "relax": MSA_RELAX,
}

MODIFIER_DURATION_SCALE: Dict[str, float] = {
    "fast": 0.5,
    "slow": 1.5,
    "stress": 1.0,
    "relax": 1.0,
}

# Short consonant aliases for beatbox notation (direct mapping, never word-compiled or vowel-padded).
# Note: 'B' maps to BE (170), distinct from effect 'B0' (220).
# 'T S' compiles to TT (191) + SE (187), distinct from single token 'TS' (193).
BEAT_CONSONANT_ALIASES: Dict[str, str] = {
    "B": "BE",
    "P": "PE",
    "T": "TT",
    "K": "KE",
    "F": "FF",
    "S": "SE",
    "R": "RR",
    "D": "DE",
    "G": "GE",
    "H": "HE",
    "V": "VV",
    "Z": "ZZ",
    "M": "MM",
    "N": "NE",
    "L": "LE",
    "W": "WW",
}

# SpeakJet User Manual Rev 1.1 Table D nominal durations (ms) at Speed 114 for beatbox calculations.
# Kept separate from lyrics/allophones.py so existing sung phrasing is unchanged.
BEAT_ALLOPHONE_DURATION_MS = dict(enumerate((
    70, 70, 70, 70, 70, 70, 70, 70,  # 128-135
    70, 70, 70, 70, 70, 70, 70, 70,  # 136-143
    70, 70, 70, 70, 70, 200, 200, 190,  # 144-151
    200, 185, 165, 200, 225, 185, 170, 140,  # 152-159
    180, 170, 170, 200, 131, 70, 70, 70,  # 160-167
    70, 70, 45, 45, 10, 10, 45, 45,  # 168-175
    10, 10, 55, 55, 55, 55, 70, 70,  # 176-183
    70, 70, 70, 40, 40, 50, 40, 50,  # 184-191
    70, 170, 55, 55, 55, 45, 99, 99,  # 192-199
), 128))


class BeatCompileError(ValueError):
    """Raised when a beatbox sound expression is invalid or exceeds chip buffer limits."""


@dataclass(frozen=True)
class SoundEffectSpec:
    """One built-in SpeakJet sound effect or DTMF tone (Table E, codes 200-254)."""

    code: int
    canonical_id: str
    default_name: str
    group: str  # "robot", "alarm", "beeps", "biological", "phone", "misc"
    duration_ms: float
    is_estimated: bool = True


def _build_effect_catalog() -> Tuple[SoundEffectSpec, ...]:
    # Table E lists a different nominal length for each effect.
    items = []
    for group, prefix, label, times in (
        ("robot", "R", "Robot", (80,) * 10),
        ("alarm", "A", "Alarm", (300, 101, 102, 540, 530, 500, 135, 600, 300, 250)),
        ("beeps", "B", "Beep", (200, 270, 280, 260, 300, 100, 104, 100, 270, 262)),
        ("biological", "C", "Biological", (160, 300, 182, 120, 175, 350, 160, 260, 95, 75)),
    ):
        for index, ms in enumerate(times):
            items.append(SoundEffectSpec(200 + len(items), f"{prefix}{index}", f"{label} {index}", group, ms))
    for i, key in enumerate("0123456789*#"):
        items.append(SoundEffectSpec(240 + i, f"DTMF{key}", f"Phone {key}", "phone", 95))
    # 252-254: Miscellaneous
    items.append(SoundEffectSpec(252, "PING", "Sonar Ping", "misc", 125.0))
    items.append(SoundEffectSpec(253, "PISTOL", "Pistol Shot", "misc", 250.0))
    items.append(SoundEffectSpec(254, "WOW", "WOW", "misc", 530.0))
    return tuple(items)


SOUND_EFFECT_CATALOG: Tuple[SoundEffectSpec, ...] = _build_effect_catalog()
EFFECTS_BY_CODE: Dict[int, SoundEffectSpec] = {e.code: e for e in SOUND_EFFECT_CATALOG}
EFFECTS_BY_ID: Dict[str, SoundEffectSpec] = {e.canonical_id.upper(): e for e in SOUND_EFFECT_CATALOG}

# Extra human-friendly aliases for named misc effects
EFFECT_ALIASES: Dict[str, int] = {
    "SONAR": 252,
    "SONAR_PING": 252,
    "PISTOL_SHOT": 253,
}

# Nine starter beatbox sounds from the design spec
STARTER_BEAT_SOUNDS: Tuple[Tuple[str, str], ...] = (
    ("B", "B"),
    ("T S", "T S"),
    ("K", "K"),
    ("P F", "P F"),
    ("CH", "CH"),
    ("SH", "SH"),
    ("B R", "B R"),
    ("Pistol", "PISTOL"),
    ("Ping", "PING"),
)


@dataclass(frozen=True)
class BeatComponent:
    """One validated SpeakJet sound component with an optional single modifier prefix."""

    code: int
    kind: str  # "speech" | "effect"
    token: str
    modifier: Optional[str] = None  # None | "fast" | "slow" | "stress" | "relax"

    def to_bytes(self) -> bytes:
        if self.modifier is not None:
            return bytes((MODIFIER_BYTES[self.modifier], self.code))
        return bytes((self.code,))

    def to_dict(self) -> dict:
        d = {"code": self.code, "kind": self.kind, "token": self.token}
        if self.modifier is not None:
            d["modifier"] = self.modifier
        return d

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> BeatComponent:
        code = int(data["code"])  # type: ignore[arg-type]
        kind = str(data.get("kind", "effect" if code >= 200 else "speech"))
        token = str(data.get("token", ""))
        mod = data.get("modifier")
        modifier = str(mod).lower() if mod is not None else None
        if modifier is not None and modifier not in MODIFIER_BYTES:
            raise BeatCompileError(f"Unknown modifier: {modifier!r}")
        if kind == "speech" and code not in ALLOPHONES_BY_CODE:
            raise BeatCompileError(f"Unknown speech allophone code: {code}")
        if kind == "effect" and code not in EFFECTS_BY_CODE:
            raise BeatCompileError(f"Unknown sound effect code: {code}")
        return cls(code=code, kind=kind, token=token, modifier=modifier)


@dataclass(frozen=True)
class CompiledBeatSound:
    """Validated, compiled beatbox sound ready for duration estimation and chip encoding."""

    expression: str
    components: Tuple[BeatComponent, ...]
    payload: bytes

    @property
    def sound_count(self) -> int:
        return len(self.components)


def compile_beat_expression(
    expression: str,
    effect_nicknames: Optional[Mapping[int, str]] = None,
    max_payload_bytes: int = MAX_BEAT_PAYLOAD_BYTES,
) -> CompiledBeatSound:
    """Compile a beatbox sound expression into validated BeatComponents and MSA bytes.

    Examples:
        "P F" -> (PE 198, FF 186), bytes(198, 186)
        "Fast P F" -> (Fast+PE, FF), bytes(7, 198, 186)
        "T S" -> (TT 191, SE 187), bytes(191, 187)
        "TS" -> (TS 193), bytes(193)
        "B" -> (BE 170), bytes(170)
        "B0" -> (B0 220), bytes(220)
    """
    raw = (expression or "").strip()
    if not raw:
        raise BeatCompileError("Beat sound expression cannot be empty.")

    nickname_lookup: Dict[str, int] = {}
    if effect_nicknames:
        for code, nick in effect_nicknames.items():
            cleaned = (nick or "").strip().lower()
            if cleaned and int(code) in EFFECTS_BY_CODE:
                nickname_lookup[cleaned] = int(code)

    tokens = raw.split()
    components: List[BeatComponent] = []
    pending_modifier: Optional[str] = None

    for tok in tokens:
        low = tok.lower()
        up = tok.upper()

        if low in MODIFIER_BYTES:
            if pending_modifier is not None:
                raise BeatCompileError(
                    f"Consecutive modifiers '{pending_modifier}' and '{low}' without a sound between them."
                )
            pending_modifier = low
            continue

        # 1. Exact effect canonical ID (e.g. R0, B0, DTMF*, PING, PISTOL, WOW)
        if up in EFFECTS_BY_ID:
            eff = EFFECTS_BY_ID[up]
            components.append(BeatComponent(eff.code, "effect", eff.canonical_id, pending_modifier))
            pending_modifier = None
            continue

        # 2. Extra effect aliases (SONAR_PING, PISTOL_SHOT, SONAR)
        if up in EFFECT_ALIASES:
            eff = EFFECTS_BY_CODE[EFFECT_ALIASES[up]]
            components.append(BeatComponent(eff.code, "effect", eff.canonical_id, pending_modifier))
            pending_modifier = None
            continue

        # 3. User-defined effect nickname (case-insensitive)
        if low in nickname_lookup:
            eff = EFFECTS_BY_CODE[nickname_lookup[low]]
            components.append(BeatComponent(eff.code, "effect", eff.canonical_id, pending_modifier))
            pending_modifier = None
            continue

        # 4. Exact allophone name (e.g. TS, CH, SH, PE, FF, TT, SE)
        if up in ALLOPHONES_BY_NAME:
            allo = ALLOPHONES_BY_NAME[up]
            components.append(BeatComponent(allo.code, "speech", allo.name, pending_modifier))
            pending_modifier = None
            continue

        # 5. Short consonant alias (e.g. B -> BE, P -> PE, T -> TT, S -> SE)
        if up in BEAT_CONSONANT_ALIASES:
            allo = ALLOPHONES_BY_NAME[BEAT_CONSONANT_ALIASES[up]]
            components.append(BeatComponent(allo.code, "speech", allo.name, pending_modifier))
            pending_modifier = None
            continue

        raise BeatCompileError(f"Unknown beat token: {tok!r}")

    if pending_modifier is not None:
        raise BeatCompileError(f"Dangling modifier '{pending_modifier}' at end of expression.")

    if not components:
        raise BeatCompileError("Beat sound expression produced no sound components.")

    payload = b"".join(c.to_bytes() for c in components)
    if len(payload) > max_payload_bytes:
        raise BeatCompileError(
            f"Beat sound payload is {len(payload)} bytes, exceeding the {max_payload_bytes}-byte chip buffer limit."
        )

    return CompiledBeatSound(expression=raw, components=tuple(components), payload=payload)


def estimate_component_duration_ms(component: BeatComponent, speed: int = DEFAULT_BEAT_SPEED) -> float:
    """Estimate a single component's duration in milliseconds.

    Speech components scale with the guarded Speed ratio (114 / speed) and Fast/Slow modifiers.
    Effect durations remain nominal until measured on the physical board.
    """
    if component.kind == "effect":
        eff = EFFECTS_BY_CODE[component.code]
        return eff.duration_ms

    base_ms = BEAT_ALLOPHONE_DURATION_MS.get(
        component.code,
        float(ALLOPHONES_BY_CODE[component.code].duration_ms),
    )
    mod_scale = MODIFIER_DURATION_SCALE.get(component.modifier or "", 1.0)
    clamped_speed = max(20, min(127, int(speed)))
    speed_scale = float(DEFAULT_BEAT_SPEED) / float(clamped_speed)
    return base_ms * mod_scale * speed_scale


def estimate_beat_duration_ms(
    components: Sequence[BeatComponent],
    speed: int = DEFAULT_BEAT_SPEED,
) -> float:
    """Estimate total duration in ms for a sequence of BeatComponents at the given chip Speed."""
    return sum(estimate_component_duration_ms(c, speed=speed) for c in components)


@dataclass(frozen=True)
class BeatEvent:
    """One planned beat hit shared by grid tails, hardware dispatch, Qt preview, and WAV export."""

    chip: str  # "A" or "B"
    row_id: str
    step: int
    pass_index: int
    nominal_tick: int
    nominal_ms: float
    effective_onset_ms: float
    delay_ms: float
    duration_ms: float
    components: Tuple[BeatComponent, ...]
    payload: bytes
    status: str  # "ok" | "delayed" | "skipped"
    is_estimated: bool = True

    @property
    def skipped(self) -> bool:
        return self.status == "skipped"

    @property
    def end_ms(self) -> float:
        return self.effective_onset_ms + self.duration_ms


@dataclass(frozen=True)
class BeatRowSpec:
    """Minimal pure-data row descriptor consumed by the shared beat event planner."""

    row_id: str
    chip: str  # "A" or "B"
    name: str
    components: Tuple[BeatComponent, ...]
    muted: bool = False


def plan_beat_events(
    *,
    rows: Sequence[BeatRowSpec],
    hits: Mapping[Tuple[str, int], str],  # (chip, step_index) -> row_id
    step_count: int,
    tempo_bpm: float,
    ppq: int = 960,
    chip_speeds: Optional[Mapping[str, int]] = None,
    active_chips: Iterable[str] = ("A", "B"),
    start_tick: int = 0,
    end_tick: Optional[int] = None,
    initial_chip_free_ms: Optional[Mapping[str, float]] = None,
) -> List[BeatEvent]:
    """Plan beatbox events over the half-open interval [start_tick, end_tick).

    Rules (from `.kiro/specs/beats/design.md`):
    - 16th-note step positions are derived from `round(abs_step * ppq / 4)`.
    - On each audible chip, `effective_onset_ms = max(nominal_ms, chip_free_ms)`.
    - If `0 < delay_ms < step_ms`: status is `"delayed"` (amber warning), chip busy advances.
    - If `delay_ms >= step_ms`: status is `"skipped"` (overload rule), chip busy stays unchanged.
    - Continuous loops carry `chip_free_ms` across pattern boundaries.
    """
    if step_count <= 0 or tempo_bpm <= 0:
        return []

    speeds = {"A": DEFAULT_BEAT_SPEED, "B": DEFAULT_BEAT_SPEED}
    if chip_speeds:
        for k, v in chip_speeds.items():
            speeds[str(k)] = int(v)

    audible_chips = {str(c) for c in active_chips}
    row_by_id: Dict[str, BeatRowSpec] = {r.row_id: r for r in rows}

    ticks_per_step = ppq / 4.0
    ms_per_tick = 60000.0 / (tempo_bpm * ppq)
    step_ms = ticks_per_step * ms_per_tick

    pattern_ticks = int(round(step_count * ticks_per_step))
    if end_tick is None:
        end_tick = start_tick + pattern_ticks
    if end_tick <= start_tick:
        return []

    chip_free_ms: Dict[str, float] = {
        "A": float(initial_chip_free_ms.get("A", 0.0)) if initial_chip_free_ms else 0.0,
        "B": float(initial_chip_free_ms.get("B", 0.0)) if initial_chip_free_ms else 0.0,
    }

    events: List[BeatEvent] = []
    first_abs_step = max(0, int(start_tick // ticks_per_step))
    abs_step = first_abs_step

    while True:
        nominal_tick = int(round(abs_step * ticks_per_step))
        if nominal_tick >= end_tick:
            break
        if nominal_tick < start_tick:
            abs_step += 1
            continue

        pass_index = abs_step // step_count
        step_in_pattern = abs_step % step_count
        nominal_ms = nominal_tick * ms_per_tick

        for chip in ("A", "B"):
            if chip not in audible_chips:
                continue
            row_id = hits.get((chip, step_in_pattern))
            if not row_id:
                continue
            row = row_by_id.get(row_id)
            if row is None or row.muted or row.chip != chip or not row.components:
                continue

            speed = speeds.get(chip, DEFAULT_BEAT_SPEED)
            duration_ms = estimate_beat_duration_ms(row.components, speed=speed)
            payload = b"".join(c.to_bytes() for c in row.components)

            free_ms = chip_free_ms.get(chip, 0.0)
            effective_onset_ms = max(nominal_ms, free_ms)
            delay_ms = effective_onset_ms - nominal_ms

            if delay_ms <= 1e-6:
                status = "ok"
                delay_ms = 0.0
                chip_free_ms[chip] = effective_onset_ms + duration_ms
            elif delay_ms < step_ms - 1e-6:
                status = "delayed"
                chip_free_ms[chip] = effective_onset_ms + duration_ms
            else:
                status = "skipped"
                # Overload rule: retain cell, mark skipped, leave chip_free_ms unchanged

            events.append(
                BeatEvent(
                    chip=chip,
                    row_id=row.row_id,
                    step=step_in_pattern,
                    pass_index=pass_index,
                    nominal_tick=nominal_tick,
                    nominal_ms=nominal_ms,
                    effective_onset_ms=effective_onset_ms,
                    delay_ms=delay_ms,
                    duration_ms=duration_ms,
                    components=row.components,
                    payload=payload,
                    status=status,
                    is_estimated=True,
                )
            )

        abs_step += 1

    return events


def project_events(project, start_tick, end_tick, busy_ms=None, *, pattern_only=False):
    """Busy times are relative to the segment start. Event times are song-absolute."""
    pattern = project.active_pattern
    if not any(r.hits and not r.muted for r in pattern.rows):
        return []
    solo = project.voice_a.solo or project.voice_b.solo
    active = [tr.voice_id.value for tr in (project.voice_a, project.voice_b)
              if tr.role == "beatbox" and not tr.muted and (not solo or tr.solo)
              and (pattern_only or project.pattern_only or tr.timeline_enabled)]
    if not active:
        return []
    rows, hits = [], {}
    for row in pattern.rows:
        if row.chip.value not in active or not row.hits or row.muted:
            continue
        components = compile_beat_expression(row.sound).components
        rows.append(BeatRowSpec(row.id, row.chip.value, row.sound, components))
        for step in row.hits:
            hits[row.chip.value, step] = row.id
    if not hits:
        return []
    offset = project.tick_to_seconds(start_tick) * 1000
    return plan_beat_events(
        rows=rows, hits=hits, step_count=pattern.steps, ppq=project.ppq, tempo_bpm=project.tempo_bpm,
        active_chips=active, chip_speeds={v.value: speed for v, speed in project.beat_speeds.items()},
        start_tick=start_tick, end_tick=end_tick,
        initial_chip_free_ms={chip: offset + ms for chip, ms in (busy_ms or {}).items()},
    )


def pattern_events(project):
    """Use the more severe warning from the first two passes, including seam carry."""
    end = project.active_pattern.steps * project.ppq // 4
    warnings = {}
    for event in project_events(project, 0, end * 2, pattern_only=True):
        key = event.row_id, event.step
        if key not in warnings or event.delay_ms > warnings[key].delay_ms:
            warnings[key] = event
    return list(warnings.values())
