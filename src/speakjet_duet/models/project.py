"""Project data model, built-in presets, and atomic .sjduet persistence."""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from speakjet_duet import DICTIONARY_VERSION, PROJECT_SCHEMA_VERSION, RENDERER_VERSION
from speakjet_duet.models.pitch import OutOfRangePolicy


class VoiceId(str, Enum):
    A = "A"
    B = "B"


class ArticulationMode(str, Enum):
    AUTOMATIC_LEGATO = "automatic_legato"
    EVERY_NOTE = "every_note"
    REPEAT_SYLLABLE = "repeat_syllable"


class ReleasePolicy(str, Enum):
    HARD_GATE = "hard_gate"
    ARTICULATED_RELEASE = "articulated_release"


class VelocityCurve(str, Enum):
    LINEAR = "linear"
    SOFT = "soft"
    HARD = "hard"
    FLAT = "flat"


@dataclass
class VoicePreset:
    """Timbre/character preset kept independent of requested musical pitch."""

    name: str
    timbre_bend: int = 5  # MSA Bend 0..15 (default 5)
    speed: int = 114  # MSA Speed 0..127 (default 114)
    level: float = 0.85  # Normalized software/MSA preset level 0..1
    formant_shift: float = 1.0  # Approximate preview formant multiplier
    breathiness: float = 0.08  # Aspiration noise amount 0..1
    consonant_emphasis: float = 1.0  # Consonant transient boost
    vibrato_depth_cents: float = 6.0
    vibrato_rate_hz: float = 5.2

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "timbre_bend": self.timbre_bend,
            "speed": self.speed,
            "level": self.level,
            "formant_shift": self.formant_shift,
            "breathiness": self.breathiness,
            "consonant_emphasis": self.consonant_emphasis,
            "vibrato_depth_cents": self.vibrato_depth_cents,
            "vibrato_rate_hz": self.vibrato_rate_hz,
        }

    @classmethod
    def from_dict(cls, data: dict) -> VoicePreset:
        return cls(
            name=str(data.get("name", "Deep Robot")),
            timbre_bend=max(0, min(15, int(data.get("timbre_bend", 5)))),
            speed=max(0, min(127, int(data.get("speed", 114)))),
            level=max(0.0, min(1.0, float(data.get("level", 0.85)))),
            formant_shift=max(0.5, min(1.8, float(data.get("formant_shift", 1.0)))),
            breathiness=max(0.0, min(1.0, float(data.get("breathiness", 0.08)))),
            consonant_emphasis=max(0.3, min(2.0, float(data.get("consonant_emphasis", 1.0)))),
            vibrato_depth_cents=max(0.0, min(50.0, float(data.get("vibrato_depth_cents", 6.0)))),
            vibrato_rate_hz=max(0.0, min(12.0, float(data.get("vibrato_rate_hz", 5.2)))),
        )


BUILTIN_PRESETS: Dict[str, VoicePreset] = {
    "Deep Robot": VoicePreset(
        name="Deep Robot",
        timbre_bend=4,
        speed=108,
        level=0.88,
        formant_shift=0.95,
        breathiness=0.04,
        consonant_emphasis=1.05,
        vibrato_depth_cents=4.0,
        vibrato_rate_hz=4.8,
    ),
    "Bright Robot": VoicePreset(
        name="Bright Robot",
        timbre_bend=7,
        speed=114,
        level=0.85,
        formant_shift=1.06,
        breathiness=0.05,
        consonant_emphasis=1.15,
        vibrato_depth_cents=5.0,
        vibrato_rate_hz=5.4,
    ),
    "Whispery": VoicePreset(
        name="Whispery",
        timbre_bend=6,
        speed=104,
        level=0.82,
        formant_shift=1.02,
        breathiness=0.42,
        consonant_emphasis=0.95,
        vibrato_depth_cents=3.0,
        vibrato_rate_hz=4.5,
    ),
    "Percussive": VoicePreset(
        name="Percussive",
        timbre_bend=5,
        speed=120,
        level=0.92,
        formant_shift=1.00,
        breathiness=0.06,
        consonant_emphasis=1.55,
        vibrato_depth_cents=2.0,
        vibrato_rate_hz=5.8,
    ),
}


TONES = ("normal", "stress", "relax")
CONSONANT_SPEEDS = ("normal", "fast", "slow")


def _choice(value, allowed) -> str:
    v = str(value or "normal").strip().lower()
    return v if v in allowed else "normal"


@dataclass
class SyllableToken:
    """One compiled syllable with editable onset, vowel nucleus, and ending."""

    token_id: str
    word: str
    display_text: str
    source_start: int = 0
    source_end: int = 0
    onset: List[str] = field(default_factory=list)
    nucleus: List[str] = field(default_factory=list)
    ending: List[str] = field(default_factory=list)
    stress: int = 1  # 0=unstressed, 1=primary, 2=secondary
    duration_hint_ms: int = 180
    user_override: bool = False
    unknown_word: bool = False
    phrase_break_after: bool = False
    # SpeakJet per-sound modifiers. tone: "normal" | "stress" | "relax" (vowel);
    # consonant_speed: "normal" | "fast" | "slow" (onset and ending consonants).
    tone: str = "normal"
    consonant_speed: str = "normal"

    @property
    def allophones(self) -> List[str]:
        return list(self.onset) + list(self.nucleus) + list(self.ending)

    def to_dict(self) -> dict:
        return {
            "token_id": self.token_id,
            "word": self.word,
            "display_text": self.display_text,
            "source_start": self.source_start,
            "source_end": self.source_end,
            "onset": list(self.onset),
            "nucleus": list(self.nucleus),
            "ending": list(self.ending),
            "stress": self.stress,
            "duration_hint_ms": self.duration_hint_ms,
            "user_override": self.user_override,
            "unknown_word": self.unknown_word,
            "phrase_break_after": self.phrase_break_after,
            **({"tone": self.tone} if self.tone != "normal" else {}),
            **({"consonant_speed": self.consonant_speed} if self.consonant_speed != "normal" else {}),
        }

    @classmethod
    def from_dict(cls, data: dict) -> SyllableToken:
        return cls(
            token_id=str(data.get("token_id") or uuid.uuid4().hex[:10]),
            word=str(data.get("word", "")),
            display_text=str(data.get("display_text", "")),
            source_start=int(data.get("source_start", 0)),
            source_end=int(data.get("source_end", 0)),
            onset=[str(x) for x in data.get("onset", [])],
            nucleus=[str(x) for x in data.get("nucleus", [])],
            ending=[str(x) for x in data.get("ending", [])],
            stress=int(data.get("stress", 1)),
            duration_hint_ms=max(20, int(data.get("duration_hint_ms", 180))),
            user_override=bool(data.get("user_override", False)),
            unknown_word=bool(data.get("unknown_word", False)),
            phrase_break_after=bool(data.get("phrase_break_after", False)),
            tone=_choice(data.get("tone"), TONES),
            consonant_speed=_choice(data.get("consonant_speed"), CONSONANT_SPEEDS),
        )


@dataclass
class NoteEvent:
    """Single MIDI note on the piano roll with stable ID and integer ticks."""

    note_id: str
    voice: VoiceId
    pitch: int
    start_tick: int
    duration_tick: int
    velocity: int = 100
    order_index: int = 0  # Stable tie-break for same-tick Note Ons
    force_new_syllable: bool = False  # Explicit "New syllable here" override
    lyric_anchor_index: Optional[int] = None  # Manual token index anchor
    # Per-note SpeakJet modifiers for the syllable this note starts ("normal" = none).
    tone: str = "normal"  # "normal" | "stress" | "relax"
    consonant_speed: str = "normal"  # "normal" | "fast" | "slow"

    def __post_init__(self) -> None:
        if isinstance(self.voice, str):
            self.voice = VoiceId(self.voice)
        if not (0 <= self.pitch <= 127):
            raise ValueError(f"Note pitch must be 0..127, got {self.pitch}")
        if self.start_tick < 0:
            raise ValueError(f"Note start_tick must be >= 0, got {self.start_tick}")
        if self.duration_tick <= 0:
            raise ValueError(f"Note duration_tick must be > 0, got {self.duration_tick}")
        if not (1 <= self.velocity <= 127):
            raise ValueError(f"Note velocity must be 1..127, got {self.velocity}")

    @property
    def end_tick(self) -> int:
        return self.start_tick + self.duration_tick

    def to_dict(self) -> dict:
        d = {
            "note_id": self.note_id,
            "voice": self.voice.value,
            "pitch": self.pitch,
            "start_tick": self.start_tick,
            "duration_tick": self.duration_tick,
            "velocity": self.velocity,
            "order_index": self.order_index,
            "force_new_syllable": self.force_new_syllable,
        }
        if self.lyric_anchor_index is not None:
            d["lyric_anchor_index"] = self.lyric_anchor_index
        if self.tone != "normal":
            d["tone"] = self.tone
        if self.consonant_speed != "normal":
            d["consonant_speed"] = self.consonant_speed
        return d

    @classmethod
    def from_dict(cls, data: dict) -> NoteEvent:
        anchor = data.get("lyric_anchor_index")
        return cls(
            note_id=str(data.get("note_id") or uuid.uuid4().hex[:10]),
            voice=VoiceId(data["voice"]),
            pitch=int(data["pitch"]),
            start_tick=int(data["start_tick"]),
            duration_tick=int(data["duration_tick"]),
            velocity=int(data.get("velocity", 100)),
            order_index=int(data.get("order_index", 0)),
            force_new_syllable=bool(data.get("force_new_syllable", False)),
            lyric_anchor_index=int(anchor) if anchor is not None else None,
            tone=_choice(data.get("tone"), TONES),
            consonant_speed=_choice(data.get("consonant_speed"), CONSONANT_SPEEDS),
        )


@dataclass
class ControllerEvent:
    """Supported timeline controller or pitch bend event (CC7, CC11, CC64, CC120/121/123, pitch_bend)."""

    event_id: str
    voice: VoiceId
    tick: int
    kind: str  # "cc" or "pitch_bend"
    control: int = 0  # CC number when kind == "cc"
    value: int = 0  # 0..127 for CC, -8192..8191 for pitch_bend
    order_index: int = 0

    def __post_init__(self) -> None:
        if isinstance(self.voice, str):
            self.voice = VoiceId(self.voice)
        if self.tick < 0:
            raise ValueError(f"Controller tick must be >= 0, got {self.tick}")
        if self.kind not in ("cc", "pitch_bend"):
            raise ValueError(f"Unsupported controller kind: {self.kind}")

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "voice": self.voice.value,
            "tick": self.tick,
            "kind": self.kind,
            "control": self.control,
            "value": self.value,
            "order_index": self.order_index,
        }

    @classmethod
    def from_dict(cls, data: dict) -> ControllerEvent:
        return cls(
            event_id=str(data.get("event_id") or uuid.uuid4().hex[:10]),
            voice=VoiceId(data["voice"]),
            tick=int(data["tick"]),
            kind=str(data["kind"]),
            control=int(data.get("control", 0)),
            value=int(data.get("value", 0)),
            order_index=int(data.get("order_index", 0)),
        )


@dataclass
class VoiceTrack:
    """All project state for one voice (Voice A or Voice B)."""

    voice_id: VoiceId
    midi_channel: int = 1  # 1..16 (display and routing)
    transpose: int = 0
    pitch_bend_range_semitones: float = 2.0
    out_of_range_policy: OutOfRangePolicy = OutOfRangePolicy.REJECT
    articulation_mode: ArticulationMode = ArticulationMode.AUTOMATIC_LEGATO
    release_policy: ReleasePolicy = ReleasePolicy.ARTICULATED_RELEASE
    velocity_curve: VelocityCurve = VelocityCurve.LINEAR
    preset: VoicePreset = field(default_factory=lambda: copy.deepcopy(BUILTIN_PRESETS["Deep Robot"]))
    lyrics_text: str = ""
    compiled_syllables: List[SyllableToken] = field(default_factory=list)
    script_revision: int = 1
    timeline_start_token_index: int = 0
    lyric_loop: bool = False
    muted: bool = False
    solo: bool = False
    timeline_enabled: bool = True
    preview_level: float = 0.85  # 0..1 software preview mix level
    preview_pan: float = 0.0  # -1.0 (L) .. +1.0 (R) preview mix only
    notes: List[NoteEvent] = field(default_factory=list)
    controllers: List[ControllerEvent] = field(default_factory=list)

    role: str = "sing"

    def __post_init__(self):
        if self.role not in ("sing", "beatbox"):
            raise ValueError(f"Invalid voice role: {self.role}")

    def new_note_id(self) -> str:
        return f"{self.voice_id.value}_{uuid.uuid4().hex[:8]}"

    def to_dict(self) -> dict:
        return {
            "voice_id": self.voice_id.value,
            "midi_channel": self.midi_channel,
            "role": self.role,
            "transpose": self.transpose,
            "pitch_bend_range_semitones": self.pitch_bend_range_semitones,
            "out_of_range_policy": self.out_of_range_policy.value,
            "articulation_mode": self.articulation_mode.value,
            "release_policy": self.release_policy.value,
            "velocity_curve": self.velocity_curve.value,
            "preset": self.preset.to_dict(),
            "lyrics_text": self.lyrics_text,
            "compiled_syllables": [s.to_dict() for s in self.compiled_syllables],
            "script_revision": self.script_revision,
            "timeline_start_token_index": self.timeline_start_token_index,
            "lyric_loop": self.lyric_loop,
            "muted": self.muted,
            "solo": self.solo,
            "timeline_enabled": self.timeline_enabled,
            "preview_level": self.preview_level,
            "preview_pan": self.preview_pan,
            "notes": [n.to_dict() for n in self.notes],
            "controllers": [c.to_dict() for c in self.controllers],
        }

    @classmethod
    def from_dict(cls, data: dict) -> VoiceTrack:
        vid = VoiceId(data["voice_id"])
        default_preset = (
            BUILTIN_PRESETS["Deep Robot"] if vid == VoiceId.A else BUILTIN_PRESETS["Bright Robot"]
        )
        return cls(
            voice_id=vid,
            role=data.get("role", "sing"),
            midi_channel=max(1, min(16, int(data.get("midi_channel", 1 if vid == VoiceId.A else 2)))),
            transpose=max(-36, min(36, int(data.get("transpose", 0)))),
            pitch_bend_range_semitones=max(0.0, min(24.0, float(data.get("pitch_bend_range_semitones", 2.0)))),
            out_of_range_policy=OutOfRangePolicy(data.get("out_of_range_policy", "reject")),
            articulation_mode=ArticulationMode(data.get("articulation_mode", "automatic_legato")),
            release_policy=ReleasePolicy(data.get("release_policy", "articulated_release")),
            velocity_curve=VelocityCurve(data.get("velocity_curve", "linear")),
            preset=VoicePreset.from_dict(data["preset"]) if "preset" in data else copy.deepcopy(default_preset),
            lyrics_text=str(data.get("lyrics_text", "")),
            compiled_syllables=[SyllableToken.from_dict(s) for s in data.get("compiled_syllables", [])],
            script_revision=max(1, int(data.get("script_revision", 1))),
            timeline_start_token_index=max(0, int(data.get("timeline_start_token_index", 0))),
            lyric_loop=bool(data.get("lyric_loop", False)),
            muted=bool(data.get("muted", False)),
            solo=bool(data.get("solo", False)),
            timeline_enabled=bool(data.get("timeline_enabled", True)),
            preview_level=max(0.0, min(1.0, float(data.get("preview_level", 0.85)))),
            preview_pan=max(-1.0, min(1.0, float(data.get("preview_pan", -0.25 if vid == VoiceId.A else 0.25)))),
            notes=[NoteEvent.from_dict(n) for n in data.get("notes", [])],
            controllers=[ControllerEvent.from_dict(c) for c in data.get("controllers", [])],
        )


@dataclass
class BeatRow:
    chip: VoiceId
    sound: str
    muted: bool = False
    hits: set[int] = field(default_factory=set)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def to_dict(self):
        return dict(id=self.id, chip=self.chip.value, sound=self.sound, muted=self.muted, hits=sorted(self.hits))


@dataclass
class BeatPattern:
    name: str = "Pattern 1"
    steps: int = 16
    rows: list[BeatRow] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    initialized: set[VoiceId] = field(default_factory=set)

    def seed(self, vid):
        from speakjet_duet.engine.beats import STARTER_BEAT_SOUNDS

        if vid not in self.initialized:
            for _, sound in STARTER_BEAT_SOUNDS:
                self.add_row(vid, sound)

    def add_row(self, vid, sound):
        from speakjet_duet.engine.beats import compile_beat_expression

        compile_beat_expression(sound)
        row = BeatRow(VoiceId(vid), sound)
        self.initialized.add(row.chip)
        self.rows.append(row)
        return row

    def toggle(self, row, step):
        if row not in self.rows or not 0 <= step < self.steps:
            raise ValueError("Invalid beat cell")
        if step in row.hits:
            row.hits.remove(step)
        else:
            for other in self.rows:
                if other.chip == row.chip:
                    other.hits.discard(step)
            row.hits.add(step)

    def reassign(self, row, vid):
        vid = VoiceId(vid)
        conflicts = sorted(step + 1 for other in self.rows if other is not row and other.chip == vid
                           for step in row.hits & other.hits)
        if conflicts:
            raise ValueError(f"Voice {vid.value} already has hits on steps {conflicts}")
        row.chip = vid
        self.initialized.add(vid)

    def remove_row(self, row):
        self.rows.remove(row)

    def resize(self, steps):
        if steps not in (16, 32):
            raise ValueError("Patterns must be 16 or 32 steps")
        self.steps = steps
        for row in self.rows:
            row.hits.intersection_update(range(steps))

    def to_dict(self):
        return dict(id=self.id, name=self.name, steps=self.steps, rows=[r.to_dict() for r in self.rows],
                    initialized=sorted(v.value for v in self.initialized))

    @classmethod
    def from_dict(cls, data):
        pat = cls(id=data["id"], name=data["name"])
        pat.resize(data["steps"])
        pat.initialized = {VoiceId(v) for v in data.get("initialized", [])}
        used, ids = set(), set()
        for raw in data["rows"]:
            row = pat.add_row(raw["chip"], raw["sound"])
            row.id = raw["id"]
            if not row.id or row.id in ids:
                raise ValueError("Invalid beat row ID")
            ids.add(row.id)
            row.muted = bool(raw["muted"])
            for step in raw["hits"]:
                key = (row.chip, step)
                if type(step) is not int or not 0 <= step < pat.steps or key in used:
                    raise ValueError("Invalid or conflicting beat hit")
                used.add(key)
                row.hits.add(step)
        return pat


@dataclass
class LoopRegion:
    enabled: bool = False
    start_tick: int = 0
    end_tick: int = 3840 * 2  # 2 bars at 960 PPQ, 4/4

    def __post_init__(self) -> None:
        if self.start_tick < 0:
            raise ValueError("Loop start_tick must be >= 0")
        if self.end_tick <= self.start_tick:
            raise ValueError("Loop end_tick must be > start_tick")

    def to_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "start_tick": self.start_tick,
            "end_tick": self.end_tick,
        }

    @classmethod
    def from_dict(cls, data: dict) -> LoopRegion:
        start = max(0, int(data.get("start_tick", 0)))
        end = max(start + 1, int(data.get("end_tick", start + 7680)))
        return cls(enabled=bool(data.get("enabled", False)), start_tick=start, end_tick=end)


@dataclass
class Project:
    """Portable SpeakJet Duet song project (.sjduet). Contains no machine-specific paths."""

    schema_version: int = PROJECT_SCHEMA_VERSION
    name: str = "Untitled Duet"
    ppq: int = 960
    tempo_bpm: float = 120.0
    time_sig_numerator: int = 4
    time_sig_denominator: int = 4
    tuning_a4_hz: float = 440.0
    loop: LoopRegion = field(default_factory=LoopRegion)
    dictionary_version: str = DICTIONARY_VERSION
    override_dictionary: Dict[str, List[List[str]]] = field(default_factory=dict)
    renderer_version: str = RENDERER_VERSION
    preview_noise_seed: int = 20261203
    custom_presets: Dict[str, VoicePreset] = field(default_factory=dict)
    voice_a: VoiceTrack = field(
        default_factory=lambda: VoiceTrack(
            voice_id=VoiceId.A,
            midi_channel=1,
            preset=copy.deepcopy(BUILTIN_PRESETS["Deep Robot"]),
            preview_pan=-0.25,
        )
    )
    voice_b: VoiceTrack = field(
        default_factory=lambda: VoiceTrack(
            voice_id=VoiceId.B,
            midi_channel=2,
            preset=copy.deepcopy(BUILTIN_PRESETS["Bright Robot"]),
            preview_pan=0.25,
        )
    )

    patterns: list[BeatPattern] = field(default_factory=lambda: [BeatPattern()])
    active_pattern_id: str = ""
    beat_speeds: dict[VoiceId, int] = field(default_factory=lambda: {v: 114 for v in VoiceId})
    effect_names: dict[int, str] = field(default_factory=dict)
    pattern_only: bool = field(default=False, repr=False)  # transient playback snapshot only

    def __post_init__(self):
        ids = {p.id for p in self.patterns}
        if not ids or "" in ids or len(ids) != len(self.patterns):
            raise ValueError("Missing or duplicate beat pattern")
        if not self.active_pattern_id:
            self.active_pattern_id = self.patterns[0].id
        if self.active_pattern_id not in ids:
            raise ValueError("Unknown active beat pattern")
        if any(not 0 <= speed <= 127 for speed in self.beat_speeds.values()):
            raise ValueError("Invalid beat speed")
        if any(not 200 <= code <= 254 for code in self.effect_names):
            raise ValueError("Invalid effect code")

    @property
    def active_pattern(self) -> BeatPattern:
        return next(p for p in self.patterns if p.id == self.active_pattern_id)

    def set_role(self, vid, role):
        if role not in ("sing", "beatbox"):
            raise ValueError("Unknown voice role")
        self.track(vid).role = role
        if role == "beatbox":
            for pattern in self.patterns:
                pattern.seed(VoiceId(vid))

    def new_pattern(self, duplicate=False):
        pat = copy.deepcopy(self.active_pattern) if duplicate else BeatPattern()
        pat.name = f"Pattern {len(self.patterns) + 1}"
        pat.id = uuid.uuid4().hex
        for row in pat.rows:
            row.id = uuid.uuid4().hex
        for vid in VoiceId:
            if self.track(vid).role == "beatbox":
                pat.seed(vid)
        self.patterns.append(pat)
        self.active_pattern_id = pat.id
        return pat

    def track(self, voice_id: VoiceId | str) -> VoiceTrack:
        vid = VoiceId(voice_id) if isinstance(voice_id, str) else voice_id
        return self.voice_a if vid == VoiceId.A else self.voice_b

    @property
    def ticks_per_bar(self) -> int:
        return int(round(self.ppq * self.time_sig_numerator * (4.0 / self.time_sig_denominator)))

    @property
    def seconds_per_tick(self) -> float:
        return (60.0 / self.tempo_bpm) / self.ppq

    def tick_to_seconds(self, tick: int) -> float:
        return tick * self.seconds_per_tick

    def seconds_to_tick(self, seconds: float) -> int:
        return max(0, int(round(seconds / self.seconds_per_tick)))

    def total_ticks(self) -> int:
        if self.pattern_only:
            return self.active_pattern.steps * self.ppq // 4
        max_end = self.ticks_per_bar * 4
        for tr in (self.voice_a, self.voice_b):
            for n in tr.notes:
                if n.end_tick > max_end:
                    max_end = n.end_tick
            for c in tr.controllers:
                if c.tick > max_end:
                    max_end = c.tick
        if self.loop.enabled and self.loop.end_tick > max_end:
            max_end = self.loop.end_tick
        return max_end

    def clone_snapshot(self) -> Project:
        """Create an immutable-use deep copy snapshot for playback."""
        return copy.deepcopy(self)

    def make_every_note_copy(self) -> Project:
        """Explicitly create a converted copy using Every note for finite hardware."""
        cloned = copy.deepcopy(self)
        cloned.name = f"{self.name} (Every Note Copy)"
        cloned.voice_a.articulation_mode = ArticulationMode.EVERY_NOTE
        cloned.voice_b.articulation_mode = ArticulationMode.EVERY_NOTE
        return cloned

    def to_dict(self) -> dict:
        return {
            "schema_version": PROJECT_SCHEMA_VERSION,
            "patterns": [p.to_dict() for p in self.patterns],
            "active_pattern_id": self.active_pattern_id,
            "beat_speeds": {v.value: self.beat_speeds[v] for v in VoiceId},
            "effect_names": {str(k): v for k, v in self.effect_names.items()},
            "name": self.name,
            "ppq": self.ppq,
            "tempo_bpm": self.tempo_bpm,
            "time_sig_numerator": self.time_sig_numerator,
            "time_sig_denominator": self.time_sig_denominator,
            "tuning_a4_hz": self.tuning_a4_hz,
            "loop": self.loop.to_dict(),
            "dictionary_version": self.dictionary_version,
            "override_dictionary": copy.deepcopy(self.override_dictionary),
            "renderer_version": self.renderer_version,
            "preview_noise_seed": self.preview_noise_seed,
            "custom_presets": {k: v.to_dict() for k, v in self.custom_presets.items()},
            "voice_a": self.voice_a.to_dict(),
            "voice_b": self.voice_b.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> Project:
        if not isinstance(data, dict):
            raise ValueError("Project file root must be a JSON object")
        version = int(data.get("schema_version", 0))
        if version < 1:
            raise ValueError("Missing or invalid schema_version in .sjduet file")
        if version > PROJECT_SCHEMA_VERSION:
            raise ValueError(
                f"Project schema version {version} is newer than supported version {PROJECT_SCHEMA_VERSION}. "
                "Please update SpeakJet Duet before editing this file."
            )

        if version >= 2 and not data.get("active_pattern_id"):
            raise ValueError("Missing active beat pattern")
        ppq = int(data.get("ppq", 960))
        if not (24 <= ppq <= 15360):
            raise ValueError(f"PPQ out of valid range (24..15360): {ppq}")
        tempo = float(data.get("tempo_bpm", 120.0))
        if not (20.0 <= tempo <= 300.0):
            raise ValueError(f"Tempo out of valid range (20..300 BPM): {tempo}")
        num = int(data.get("time_sig_numerator", 4))
        den = int(data.get("time_sig_denominator", 4))
        if num < 1 or num > 32 or den not in (1, 2, 4, 8, 16):
            raise ValueError(f"Unsupported time signature {num}/{den}")

        return cls(
            schema_version=PROJECT_SCHEMA_VERSION,
            patterns=[BeatPattern.from_dict(p) for p in data["patterns"]] if version >= 2 else [BeatPattern()],
            active_pattern_id=data.get("active_pattern_id", ""),
            beat_speeds={v: int(data.get("beat_speeds", {}).get(v.value, 114)) for v in VoiceId},
            effect_names={int(k): str(v) for k, v in data.get("effect_names", {}).items()},
            name=str(data.get("name", "Untitled Duet")),
            ppq=ppq,
            tempo_bpm=tempo,
            time_sig_numerator=num,
            time_sig_denominator=den,
            tuning_a4_hz=max(400.0, min(480.0, float(data.get("tuning_a4_hz", 440.0)))),
            loop=LoopRegion.from_dict(data.get("loop", {})),
            dictionary_version=str(data.get("dictionary_version", DICTIONARY_VERSION)),
            override_dictionary=dict(data.get("override_dictionary", {})),
            renderer_version=str(data.get("renderer_version", RENDERER_VERSION)),
            preview_noise_seed=int(data.get("preview_noise_seed", 20261203)),
            custom_presets={
                str(k): VoicePreset.from_dict(v) for k, v in data.get("custom_presets", {}).items() if isinstance(v, dict)
            },
            voice_a=VoiceTrack.from_dict(data["voice_a"]),
            voice_b=VoiceTrack.from_dict(data["voice_b"]),
        )


def user_presets_path() -> Path:
    return Path.home() / ".speakjet_duet" / "presets.json"


def load_user_presets(path: Optional[Path] = None) -> Dict[str, VoicePreset]:
    p = path or user_presets_path()
    if not p.exists():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        return {str(k): VoicePreset.from_dict(v) for k, v in raw.items() if isinstance(v, dict)}
    except Exception:
        return {}


def save_user_presets(presets: Dict[str, VoicePreset], path: Optional[Path] = None) -> Path:
    p = path or user_presets_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({k: v.to_dict() for k, v in presets.items()}, indent=2, ensure_ascii=False) + "\n"
    p.write_text(payload, encoding="utf-8")
    return p


def all_available_presets(project: Optional[Project] = None) -> Dict[str, VoicePreset]:
    """Merge built-in presets, user library presets, and project-specific custom presets."""
    merged: Dict[str, VoicePreset] = {k: copy.deepcopy(v) for k, v in BUILTIN_PRESETS.items()}
    merged.update(load_user_presets())
    if project is not None:
        for k, v in project.custom_presets.items():
            merged[k] = copy.deepcopy(v)
    return merged


def save_project_atomic(project: Project, path: str | Path) -> Path:
    """Atomically save a .sjduet UTF-8 JSON file and retain a last-good recovery copy."""
    target = Path(path)
    if target.suffix.lower() != ".sjduet":
        target = target.with_suffix(".sjduet")
    target.parent.mkdir(parents=True, exist_ok=True)

    payload = json.dumps(project.to_dict(), indent=2, ensure_ascii=False) + "\n"

    # Retain last-good recovery copy before replacing existing file
    if target.exists():
        backup = target.with_suffix(target.suffix + ".bak")
        shutil.copy2(target, backup)

    fd, tmp_name = tempfile.mkstemp(prefix=".sjduet_", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return target


def load_project(path: str | Path) -> Project:
    """Validate and load a .sjduet JSON file."""
    target = Path(path)
    raw = target.read_text(encoding="utf-8")
    if len(raw) > 25 * 1024 * 1024:
        raise ValueError("Project file exceeds maximum allowed size (25 MB)")
    data = json.loads(raw)
    return Project.from_dict(data)


def create_starter_project() -> Project:
    """Create the specification's first-session duet example ('we make mu-sic' / 'sing with me')."""
    from speakjet_duet.lyrics.compiler import LyricCompiler

    proj = Project(
        name="We Make Music (Starter Duet)",
        ppq=960,
        tempo_bpm=112.0,
        loop=LoopRegion(enabled=True, start_tick=0, end_tick=960 * 8),
    )
    compiler = LyricCompiler()

    proj.voice_a.lyrics_text = "we make mu-sic"
    proj.voice_a.compiled_syllables = compiler.compile_text(proj.voice_a.lyrics_text).syllables
    # C3 (48) overlapped by E3 (52) -> carries "we", then touching/separated notes for "make", "mu", "sic"
    proj.voice_a.notes = [
        NoteEvent("a1", VoiceId.A, 48, 0, 1200, 104, order_index=0),       # C3 ("we")
        NoteEvent("a2", VoiceId.A, 52, 960, 960, 100, order_index=1),      # E3 (overlaps -> continues "we")
        NoteEvent("a3", VoiceId.A, 50, 1920, 960, 108, order_index=2),     # D3 (touching -> "make")
        NoteEvent("a4", VoiceId.A, 55, 2880, 960, 112, order_index=3),     # G3 ("mu")
        NoteEvent("a5", VoiceId.A, 52, 3840, 1920, 100, order_index=4),    # E3 ("sic")
    ]

    proj.voice_b.lyrics_text = "sing with me"
    proj.voice_b.compiled_syllables = compiler.compile_text(proj.voice_b.lyrics_text).syllables
    proj.voice_b.notes = [
        NoteEvent("b1", VoiceId.B, 55, 960, 960, 96, order_index=0),       # G3 ("sing")
        NoteEvent("b2", VoiceId.B, 57, 2880, 960, 102, order_index=1),     # A3 ("with")
        NoteEvent("b3", VoiceId.B, 55, 3840, 1200, 108, order_index=2),    # G3 ("me")
        NoteEvent("b4", VoiceId.B, 58, 4800, 1440, 104, order_index=3),    # A#3 (overlaps -> continues "me")
    ]
    return proj
