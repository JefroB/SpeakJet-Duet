"""Shared voice articulation, monophonic last-note priority, timeline lyric mapping,
and deterministic seek/loop state reconstruction.

Used identically by live MIDI input, Piano Roll lyric lane, Software Preview,
Protocol Simulation, and Hardware backends.
"""

from __future__ import annotations

import dataclasses

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple

from speakjet_duet.models.pitch import PitchResolution, resolve_pitch
from speakjet_duet.models.project import (
    ArticulationMode,
    ControllerEvent,
    NoteEvent,
    ReleasePolicy,
    SyllableToken,
    VelocityCurve,
    VoiceId,
    VoiceTrack,
)


class VoiceRuntimeState(str, Enum):
    IDLE = "idle"
    ATTACK = "attack"
    SUSTAIN = "sustain"
    RELEASE = "release"
    FAULT = "fault"


@dataclass
class KeyInstance:
    instance_id: int
    source_id: str
    channel: int
    pitch: int
    velocity: int
    arrival_order: int
    note_id: str = ""


@dataclass
class ArticulationPhrase:
    """Immutable syllable snapshot retained through all overlapping legato notes and pitch fallbacks."""

    phrase_generation: int
    token_index: int
    token: SyllableToken
    script_revision: int
    current_pitch_hz: int
    requested_note: int
    level: float
    pedal_only: bool = False  # True once all physical keys are released while sustain holds it


@dataclass(frozen=True)
class EngineAction:
    """Normalized musical command emitted by the articulation engine to any backend."""

    kind: str  # "articulate", "retune", "release", "stop_hard", "cancel_queued", "update_level", "rejected"
    voice: VoiceId
    phrase_generation: int
    pitch_hz: Optional[int] = None
    requested_note: Optional[int] = None
    level: float = 0.85
    token: Optional[SyllableToken] = None
    token_index: Optional[int] = None
    release_policy: ReleasePolicy = ReleasePolicy.ARTICULATED_RELEASE
    reason: str = ""


def apply_velocity_curve(velocity: int, curve: VelocityCurve) -> float:
    x = max(0.0, min(1.0, velocity / 127.0))
    if curve == VelocityCurve.FLAT:
        return 1.0
    if curve == VelocityCurve.SOFT:
        return x ** 0.65
    if curve == VelocityCurve.HARD:
        return x ** 1.65
    return x


class VoiceArticulationEngine:
    """Single-voice monophonic articulation and note state machine."""

    def __init__(self, track: VoiceTrack, tuning_a4_hz: float = 440.0, live: bool = False) -> None:
        self.voice_id = track.voice_id
        self.tuning_a4_hz = tuning_a4_hz
        # Live engines (keys, MIDI) always go back to the first syllable after the
        # last one, so the keys never go dead. The track's "Loop lyrics" option
        # only decides how the timeline maps extra notes.
        self.live = live

        # Script state (committed revision)
        self.syllables: List[SyllableToken] = list(track.compiled_syllables)
        self.script_revision: int = track.script_revision
        self.cursor: int = max(0, track.timeline_start_token_index)
        self.lyric_loop: bool = track.lyric_loop
        self.articulation_mode: ArticulationMode = track.articulation_mode
        self.release_policy: ReleasePolicy = track.release_policy
        self.velocity_curve: VelocityCurve = track.velocity_curve
        self.transpose: int = track.transpose
        self.pitch_bend_range: float = track.pitch_bend_range_semitones
        self.out_of_range_policy = track.out_of_range_policy
        self.preset_level: float = track.preset.level

        # Pending draft revision (never mutates active phrase)
        self._draft_syllables: Optional[List[SyllableToken]] = None
        self._draft_revision: Optional[int] = None

        # Runtime state
        self.state: VoiceRuntimeState = VoiceRuntimeState.IDLE
        self.disarmed: bool = False
        self.muted: bool = track.muted
        self.force_next_new_syllable: bool = False
        self.end_of_script: bool = False
        self.last_admitted_token_index: Optional[int] = None
        self.last_pitch_resolution: Optional[PitchResolution] = None

        # Controllers
        self.cc7_volume: int = 100
        self.cc11_expression: int = 127
        self.sustain_pedal: bool = False
        self.pitch_bend_raw: int = 0  # -8192..8191

        # Key instances (FIFO pairing per pitch, last-note priority by arrival_order)
        self.held_keys: List[KeyInstance] = []
        self._next_instance_id: int = 1
        self._arrival_counter: int = 0

        # Active articulation phrase
        self.active_phrase: Optional[ArticulationPhrase] = None
        self.phrase_generation: int = 0

    def sync_from_track(self, track: VoiceTrack, tuning_a4_hz: float = 440.0) -> None:
        """Update non-disruptive parameters; stage lyric updates as draft if currently singing."""
        self.tuning_a4_hz = tuning_a4_hz
        self.lyric_loop = track.lyric_loop
        self.articulation_mode = track.articulation_mode
        self.release_policy = track.release_policy
        self.velocity_curve = track.velocity_curve
        self.transpose = track.transpose
        self.pitch_bend_range = track.pitch_bend_range_semitones
        self.out_of_range_policy = track.out_of_range_policy
        self.preset_level = track.preset.level
        self.muted = track.muted
        if track.script_revision != self.script_revision or len(track.compiled_syllables) != len(self.syllables):
            if self.active_phrase is not None and not self.active_phrase.pedal_only:
                self._draft_syllables = list(track.compiled_syllables)
                self._draft_revision = track.script_revision
            else:
                self.syllables = list(track.compiled_syllables)
                self.script_revision = track.script_revision
                self._draft_syllables = None
                self._draft_revision = None

    def stage_lyric_draft(self, syllables: List[SyllableToken], revision: int) -> None:
        """Stage a new lyric revision without mutating any active overlapping phrase."""
        if self.active_phrase is None or self.state == VoiceRuntimeState.IDLE:
            self.syllables = list(syllables)
            self.script_revision = revision
            self._draft_syllables = None
            self._draft_revision = None
        else:
            self._draft_syllables = list(syllables)
            self._draft_revision = revision

    def _commit_draft_if_pending(self) -> None:
        if self._draft_syllables is not None and self._draft_revision is not None:
            self.syllables = self._draft_syllables
            self.script_revision = self._draft_revision
            self._draft_syllables = None
            self._draft_revision = None
            if self.cursor > len(self.syllables):
                self.cursor = len(self.syllables)

    @property
    def bend_semitones(self) -> float:
        return (self.pitch_bend_raw / 8192.0) * self.pitch_bend_range

    def compute_level(self, velocity: int) -> float:
        vel_norm = apply_velocity_curve(velocity, self.velocity_curve)
        cc7 = self.cc7_volume / 127.0
        cc11 = self.cc11_expression / 127.0
        return max(0.0, min(1.0, self.preset_level * cc7 * cc11 * vel_norm))

    def _admit_next_token(self, manual_anchor: Optional[int] = None) -> Tuple[Optional[int], Optional[SyllableToken]]:
        self._commit_draft_if_pending()
        if not self.syllables:
            self.end_of_script = True
            return None, None

        if self.articulation_mode == ArticulationMode.REPEAT_SYLLABLE:
            idx = manual_anchor if manual_anchor is not None else self.cursor
            idx = max(0, min(len(self.syllables) - 1, idx))
            self.cursor = idx
            self.last_admitted_token_index = idx
            self.end_of_script = False
            return idx, self.syllables[idx]

        loops = self.lyric_loop or self.live
        idx = manual_anchor if manual_anchor is not None else self.cursor
        if idx >= len(self.syllables):
            if loops:
                idx = idx % len(self.syllables)
            else:
                self.end_of_script = True
                return None, None

        token = self.syllables[idx]
        self.last_admitted_token_index = idx
        next_cursor = idx + 1
        if next_cursor >= len(self.syllables) and loops:
            next_cursor = 0
        self.cursor = next_cursor
        self.end_of_script = False
        return idx, token

    def note_on(
        self,
        pitch: int,
        velocity: int,
        source_id: str = "live",
        channel: int = 1,
        note_id: str = "",
        force_new_syllable: bool = False,
        manual_anchor: Optional[int] = None,
        tone: str = "normal",
        consonant_speed: str = "normal",
    ) -> List[EngineAction]:
        if velocity <= 0:
            return self.note_off(pitch, source_id=source_id, channel=channel)

        if self.disarmed:
            return [EngineAction("rejected", self.voice_id, self.phrase_generation, requested_note=pitch, reason="Voice disarmed")]
        if self.muted:
            return [EngineAction("rejected", self.voice_id, self.phrase_generation, requested_note=pitch, reason="Voice muted")]

        res = resolve_pitch(
            pitch,
            transpose=self.transpose,
            bend_semitones=self.bend_semitones,
            tuning_a4_hz=self.tuning_a4_hz,
            out_of_range_policy=self.out_of_range_policy,
        )
        self.last_pitch_resolution = res
        if not res.supported or res.encoded_hz is None:
            return [
                EngineAction(
                    "rejected",
                    self.voice_id,
                    self.phrase_generation,
                    requested_note=pitch,
                    reason=res.reason,
                )
            ]

        # Inspect physically held keys BEFORE adding the new instance
        had_held_keys = len(self.held_keys) > 0
        use_force_new = force_new_syllable or self.force_next_new_syllable
        self.force_next_new_syllable = False

        # Determine whether to continue existing vowel (Automatic legato overlap) or start a new syllable
        is_legato_continuation = (
            self.articulation_mode == ArticulationMode.AUTOMATIC_LEGATO
            and had_held_keys
            and self.active_phrase is not None
            and not self.active_phrase.pedal_only
            and not use_force_new
        )

        # If starting a new syllable, validate token availability BEFORE mutating key-down state
        admitted_idx: Optional[int] = None
        admitted_tok: Optional[SyllableToken] = None
        if not is_legato_continuation:
            admitted_idx, admitted_tok = self._admit_next_token(manual_anchor=manual_anchor)
            if admitted_tok is None:
                return [
                    EngineAction(
                        "rejected",
                        self.voice_id,
                        self.phrase_generation,
                        requested_note=pitch,
                        reason="End of script",
                    )
                ]
            if tone != "normal" or consonant_speed != "normal":
                # Per-note SpeakJet modifiers ride on a copy of the syllable.
                admitted_tok = dataclasses.replace(
                    admitted_tok,
                    tone=tone if tone != "normal" else admitted_tok.tone,
                    consonant_speed=consonant_speed if consonant_speed != "normal" else admitted_tok.consonant_speed,
                )

        # Admit the key instance
        self._arrival_counter += 1
        inst = KeyInstance(
            instance_id=self._next_instance_id,
            source_id=source_id,
            channel=channel,
            pitch=pitch,
            velocity=velocity,
            arrival_order=self._arrival_counter,
            note_id=note_id,
        )
        self._next_instance_id += 1
        self.held_keys.append(inst)

        level = self.compute_level(velocity)
        actions: List[EngineAction] = []

        if is_legato_continuation and self.active_phrase is not None:
            # Continue current vowel at new pitch & level without consuming next syllable
            self.active_phrase.current_pitch_hz = res.encoded_hz
            self.active_phrase.requested_note = pitch
            self.active_phrase.level = level
            self.state = VoiceRuntimeState.SUSTAIN
            actions.append(
                EngineAction(
                    kind="retune",
                    voice=self.voice_id,
                    phrase_generation=self.active_phrase.phrase_generation,
                    pitch_hz=res.encoded_hz,
                    requested_note=pitch,
                    level=level,
                    token=self.active_phrase.token,
                    token_index=self.active_phrase.token_index,
                )
            )
            return actions

        # New articulation: retire any prior pedal-only or releasing phrase first
        if self.active_phrase is not None:
            actions.append(
                EngineAction(
                    kind="stop_hard",
                    voice=self.voice_id,
                    phrase_generation=self.active_phrase.phrase_generation,
                    reason="Syllable replacement abort barrier",
                )
            )

        self.phrase_generation += 1
        assert admitted_tok is not None and admitted_idx is not None
        self.active_phrase = ArticulationPhrase(
            phrase_generation=self.phrase_generation,
            token_index=admitted_idx,
            token=admitted_tok,
            script_revision=self.script_revision,
            current_pitch_hz=res.encoded_hz,
            requested_note=pitch,
            level=level,
            pedal_only=False,
        )
        self.state = VoiceRuntimeState.ATTACK
        actions.append(
            EngineAction(
                kind="articulate",
                voice=self.voice_id,
                phrase_generation=self.phrase_generation,
                pitch_hz=res.encoded_hz,
                requested_note=pitch,
                level=level,
                token=admitted_tok,
                token_index=admitted_idx,
                release_policy=self.release_policy,
            )
        )
        return actions

    def note_off(self, pitch: int, source_id: str = "live", channel: int = 1) -> List[EngineAction]:
        """Release the oldest matching key instance (FIFO pairing for duplicate same-pitch presses)."""
        match_idx: Optional[int] = None
        for i, k in enumerate(self.held_keys):
            if k.pitch == pitch and (source_id == "*" or k.source_id == source_id):
                match_idx = i
                break
        if match_idx is None:
            return []

        was_selected = (match_idx == len(self.held_keys) - 1)
        self.held_keys.pop(match_idx)

        if self.active_phrase is None:
            return []

        if self.held_keys:
            # Other keys remain held: if we released the selected (most recent) key,
            # fall back to the most recent still-held key while retaining the CURRENT phrase's vowel.
            if was_selected:
                fallback = self.held_keys[-1]
                res = resolve_pitch(
                    fallback.pitch,
                    transpose=self.transpose,
                    bend_semitones=self.bend_semitones,
                    tuning_a4_hz=self.tuning_a4_hz,
                    out_of_range_policy=self.out_of_range_policy,
                )
                if res.supported and res.encoded_hz is not None:
                    self.active_phrase.current_pitch_hz = res.encoded_hz
                    self.active_phrase.requested_note = fallback.pitch
                    self.state = VoiceRuntimeState.SUSTAIN
                    return [
                        EngineAction(
                            kind="retune",
                            voice=self.voice_id,
                            phrase_generation=self.active_phrase.phrase_generation,
                            pitch_hz=res.encoded_hz,
                            requested_note=fallback.pitch,
                            level=self.active_phrase.level,
                            token=self.active_phrase.token,
                            token_index=self.active_phrase.token_index,
                            reason="Last-note-priority fallback",
                        )
                    ]
            return []

        # All physical keys are now released -> key-down group has ended
        if self.sustain_pedal:
            # Sustain holds audio, but phrase is now pedal_only so next Note On starts a new syllable
            self.active_phrase.pedal_only = True
            self.state = VoiceRuntimeState.SUSTAIN
            return []

        # Begin release
        gen = self.active_phrase.phrase_generation
        tok = self.active_phrase.token
        idx = self.active_phrase.token_index
        self.state = VoiceRuntimeState.RELEASE
        self.active_phrase = None
        return [
            EngineAction(
                kind="release",
                voice=self.voice_id,
                phrase_generation=gen,
                token=tok,
                token_index=idx,
                release_policy=self.release_policy,
            )
        ]

    def control_change(self, control: int, value: int) -> List[EngineAction]:
        value = max(0, min(127, int(value)))
        if control == 7:
            self.cc7_volume = value
            return self._emit_level_update()
        if control == 11:
            self.cc11_expression = value
            return self._emit_level_update()
        if control == 64:
            was_down = self.sustain_pedal
            self.sustain_pedal = value >= 64
            if was_down and not self.sustain_pedal:
                # Pedal released: release ONLY if currently in pedal_only state (never interrupt a newly held key)
                if self.active_phrase is not None and self.active_phrase.pedal_only and not self.held_keys:
                    gen = self.active_phrase.phrase_generation
                    tok = self.active_phrase.token
                    idx = self.active_phrase.token_index
                    self.active_phrase = None
                    self.state = VoiceRuntimeState.RELEASE
                    return [
                        EngineAction(
                            kind="release",
                            voice=self.voice_id,
                            phrase_generation=gen,
                            token=tok,
                            token_index=idx,
                            release_policy=self.release_policy,
                            reason="Sustain pedal released",
                        )
                    ]
            return []
        if control == 120:
            # CC120: All Sound Off, ignoring sustain
            self.held_keys.clear()
            gen = self.active_phrase.phrase_generation if self.active_phrase else self.phrase_generation
            self.active_phrase = None
            self.phrase_generation += 1
            self.state = VoiceRuntimeState.IDLE
            return [EngineAction("stop_hard", self.voice_id, gen, reason="CC120 All Sound Off")]
        if control == 123:
            # CC123: All Notes Off, honoring sustain
            if not self.held_keys:
                return []
            self.held_keys.clear()
            if self.active_phrase is None:
                return []
            if self.sustain_pedal:
                self.active_phrase.pedal_only = True
                return []
            gen = self.active_phrase.phrase_generation
            tok = self.active_phrase.token
            idx = self.active_phrase.token_index
            self.active_phrase = None
            self.state = VoiceRuntimeState.RELEASE
            return [
                EngineAction(
                    kind="release",
                    voice=self.voice_id,
                    phrase_generation=gen,
                    token=tok,
                    token_index=idx,
                    release_policy=self.release_policy,
                    reason="CC123 All Notes Off",
                )
            ]
        if control == 121:
            # CC121: Reset All Controllers (preserve script)
            self.cc7_volume = 100
            self.cc11_expression = 127
            self.pitch_bend_raw = 0
            actions = self.control_change(64, 0)
            actions.extend(self._emit_level_update())
            return actions
        return []

    def pitch_bend(self, raw_value: int) -> List[EngineAction]:
        self.pitch_bend_raw = max(-8192, min(8191, int(raw_value)))
        if self.active_phrase is None:
            return []
        res = resolve_pitch(
            self.active_phrase.requested_note,
            transpose=self.transpose,
            bend_semitones=self.bend_semitones,
            tuning_a4_hz=self.tuning_a4_hz,
            out_of_range_policy=self.out_of_range_policy,
        )
        if res.supported and res.encoded_hz is not None and res.encoded_hz != self.active_phrase.current_pitch_hz:
            self.active_phrase.current_pitch_hz = res.encoded_hz
            return [
                EngineAction(
                    kind="retune",
                    voice=self.voice_id,
                    phrase_generation=self.active_phrase.phrase_generation,
                    pitch_hz=res.encoded_hz,
                    requested_note=self.active_phrase.requested_note,
                    level=self.active_phrase.level,
                    token=self.active_phrase.token,
                    token_index=self.active_phrase.token_index,
                    reason="Pitch bend",
                )
            ]
        return []

    def _emit_level_update(self) -> List[EngineAction]:
        if self.active_phrase is None:
            return []
        vel = self.held_keys[-1].velocity if self.held_keys else 100
        lvl = self.compute_level(vel)
        self.active_phrase.level = lvl
        return [
            EngineAction(
                kind="update_level",
                voice=self.voice_id,
                phrase_generation=self.active_phrase.phrase_generation,
                pitch_hz=self.active_phrase.current_pitch_hz,
                level=lvl,
            )
        ]

    def reset_recovery(self, disarm: bool = True) -> EngineAction:
        """Shared reset policy: cancel generation, preserve cursor, clear held/sustained, disarm."""
        gen = self.phrase_generation
        self.phrase_generation += 1
        self.held_keys.clear()
        self.active_phrase = None
        self.sustain_pedal = False
        self.state = VoiceRuntimeState.IDLE
        if disarm:
            self.disarmed = True
        return EngineAction("stop_hard", self.voice_id, gen, reason="Shared reset recovery")

    def rewind(self, token_index: int = 0) -> None:
        self.cursor = max(0, token_index)
        self.end_of_script = False


# ---------------------------------------------------------------------------
# Timeline event ordering, syllable map derivation, and seek/loop state fold
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TimelineScoreEvent:
    """Flattened event on a voice track with strict same-tick ordering:
    priority 0 = CC / Pitch Bend, priority 1 = Note Off, priority 2 = Note On.
    """

    tick: int
    priority: int  # 0=cc/bend, 1=note_off, 2=note_on
    order_index: int
    kind: str  # "cc", "pitch_bend", "note_off", "note_on"
    note: Optional[NoteEvent] = None
    controller: Optional[ControllerEvent] = None


@dataclass
class DerivedNoteAssignment:
    note_id: str
    start_tick: int
    end_tick: int
    pitch: int
    encoded_hz: Optional[int]
    supported: bool
    is_articulation_start: bool
    is_continuation: bool
    phrase_group_id: int
    token_index: Optional[int]
    syllable_label: str
    unassigned: bool = False
    anchor_conflict: bool = False
    reason: str = ""


def build_sorted_timeline_events(track: VoiceTrack) -> List[TimelineScoreEvent]:
    events: List[TimelineScoreEvent] = []
    for c in track.controllers:
        events.append(
            TimelineScoreEvent(
                tick=c.tick,
                priority=0,
                order_index=c.order_index,
                kind=c.kind,
                controller=c,
            )
        )
    for n in track.notes:
        events.append(
            TimelineScoreEvent(
                tick=n.end_tick,
                priority=1,
                order_index=n.order_index,
                kind="note_off",
                note=n,
            )
        )
        events.append(
            TimelineScoreEvent(
                tick=n.start_tick,
                priority=2,
                order_index=n.order_index,
                kind="note_on",
                note=n,
            )
        )
    events.sort(key=lambda e: (e.tick, e.priority, e.order_index))
    return events


def derive_timeline_syllable_map(track: VoiceTrack, tuning_a4_hz: float = 440.0) -> List[DerivedNoteAssignment]:
    """Derive exact piano-roll syllable assignments using the production articulation engine.

    Muting/soloing does not alter the score's displayed lyric map.
    """
    sim_engine = VoiceArticulationEngine(track, tuning_a4_hz=tuning_a4_hz)
    sim_engine.muted = False  # Muting must not make the score's lyric map drift
    sim_engine.disarmed = False
    sim_engine.cursor = max(0, track.timeline_start_token_index)

    events = build_sorted_timeline_events(track)
    assignments: Dict[str, DerivedNoteAssignment] = {}
    group_counter = 0

    for ev in events:
        if ev.kind == "cc" and ev.controller is not None:
            sim_engine.control_change(ev.controller.control, ev.controller.value)
        elif ev.kind == "pitch_bend" and ev.controller is not None:
            sim_engine.pitch_bend(ev.controller.value)
        elif ev.kind == "note_off" and ev.note is not None:
            sim_engine.note_off(ev.note.pitch, source_id="timeline")
        elif ev.kind == "note_on" and ev.note is not None:
            n = ev.note
            had_keys = len(sim_engine.held_keys) > 0
            actions = sim_engine.note_on(
                pitch=n.pitch,
                velocity=n.velocity,
                source_id="timeline",
                channel=track.midi_channel,
                note_id=n.note_id,
                force_new_syllable=n.force_new_syllable,
                tone=n.tone,
                consonant_speed=n.consonant_speed,
                manual_anchor=n.lyric_anchor_index,
            )
            primary = actions[-1] if actions else None
            if primary is None or primary.kind == "rejected":
                reason = primary.reason if primary else "Rejected"
                unassigned = reason == "End of script"
                assignments[n.note_id] = DerivedNoteAssignment(
                    note_id=n.note_id,
                    start_tick=n.start_tick,
                    end_tick=n.end_tick,
                    pitch=n.pitch,
                    encoded_hz=None,
                    supported=(not reason.startswith("MIDI") and "outside target range" not in reason),
                    is_articulation_start=unassigned,
                    is_continuation=False,
                    phrase_group_id=0,
                    token_index=None,
                    syllable_label="[unassigned]" if unassigned else "[out of range]",
                    unassigned=unassigned,
                    reason=reason,
                )
            elif primary.kind == "articulate":
                group_counter += 1
                assignments[n.note_id] = DerivedNoteAssignment(
                    note_id=n.note_id,
                    start_tick=n.start_tick,
                    end_tick=n.end_tick,
                    pitch=n.pitch,
                    encoded_hz=primary.pitch_hz,
                    supported=True,
                    is_articulation_start=True,
                    is_continuation=False,
                    phrase_group_id=group_counter,
                    token_index=primary.token_index,
                    syllable_label=primary.token.display_text if primary.token else "",
                )
            elif primary.kind == "retune":
                # Continuation: if user had a manual anchor on this note, flag anchor conflict!
                conflict = n.lyric_anchor_index is not None and had_keys
                assignments[n.note_id] = DerivedNoteAssignment(
                    note_id=n.note_id,
                    start_tick=n.start_tick,
                    end_tick=n.end_tick,
                    pitch=n.pitch,
                    encoded_hz=primary.pitch_hz,
                    supported=True,
                    is_articulation_start=False,
                    is_continuation=True,
                    phrase_group_id=group_counter,
                    token_index=primary.token_index,
                    syllable_label=primary.token.display_text if primary.token else "",
                    anchor_conflict=conflict,
                    reason="Anchor on continuation note" if conflict else "",
                )

    return [assignments[n.note_id] for n in sorted(track.notes, key=lambda x: (x.start_tick, x.order_index)) if n.note_id in assignments]


def reconstruct_voice_state_at_tick(
    track: VoiceTrack,
    target_tick: int,
    tuning_a4_hz: float = 440.0,
) -> Tuple[VoiceArticulationEngine, List[EngineAction], List[TimelineScoreEvent]]:
    """Silent fold through target_tick T (inclusive), returning:
    - reconstructed VoiceArticulationEngine (preserving held keys separately from pedal-only phrases)
    - initialization actions to restart ONLY the resulting sounding phrase at T (never historical bursts)
    - remaining TimelineScoreEvents strictly AFTER T.
    """
    engine = VoiceArticulationEngine(track, tuning_a4_hz=tuning_a4_hz)
    engine.cursor = max(0, track.timeline_start_token_index)
    engine.disarmed = False

    if track.role == "beatbox" or not track.timeline_enabled:
        return engine, [], []
    events = build_sorted_timeline_events(track)
    remaining: List[TimelineScoreEvent] = []

    for ev in events:
        if ev.tick <= target_tick:
            if ev.kind == "cc" and ev.controller is not None:
                engine.control_change(ev.controller.control, ev.controller.value)
            elif ev.kind == "pitch_bend" and ev.controller is not None:
                engine.pitch_bend(ev.controller.value)
            elif ev.kind == "note_off" and ev.note is not None:
                engine.note_off(ev.note.pitch, source_id="timeline")
            elif ev.kind == "note_on" and ev.note is not None:
                engine.note_on(
                    pitch=ev.note.pitch,
                    velocity=ev.note.velocity,
                    source_id="timeline",
                    channel=track.midi_channel,
                    note_id=ev.note.note_id,
                    force_new_syllable=ev.note.force_new_syllable,
                    tone=ev.note.tone,
                    consonant_speed=ev.note.consonant_speed,
                    manual_anchor=ev.note.lyric_anchor_index,
                )
        else:
            remaining.append(ev)

    # Emit at most one restart-at-position action if a phrase is sounding at target_tick
    init_actions: List[EngineAction] = []
    if engine.active_phrase is not None and not track.muted:
        ph = engine.active_phrase
        init_actions.append(
            EngineAction(
                kind="articulate",
                voice=engine.voice_id,
                phrase_generation=ph.phrase_generation,
                pitch_hz=ph.current_pitch_hz,
                requested_note=ph.requested_note,
                level=ph.level,
                token=ph.token,
                token_index=ph.token_index,
                release_policy=engine.release_policy,
                reason="Restart at position (pedal-only)" if ph.pedal_only else "Restart at position",
            )
        )

    return engine, init_actions, remaining
