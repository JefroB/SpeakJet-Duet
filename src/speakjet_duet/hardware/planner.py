"""Turn a project's timeline into timed SpeakJet byte writes for the A0 board.

The SpeakJet has no "hold this vowel until note-off" command: it speaks each
allophone for a fixed time and then goes quiet. So the whole performance is
planned ahead. Each sung phrase (one syllable, possibly carried across several
legato notes) becomes one MSA byte string, sent on the note's beat:

    Volume, Speed, Bend, Pitch, onset consonants,
    held vowel repeated to fill the note (re-pitched at each legato note),
    diphthong tail, ending consonants.

Durations are estimates from the allophone table scaled by the MSA speed and
a per-board ``duration_scale`` that can be tuned on the real chips. When a
note is too short for its syllable, the phrase is sung faster (higher MSA
speed) so the voice keeps time instead of drifting late.

This module is pure Python with no Qt, serial or GPIO imports, so it is unit-tested
on any machine.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from speakjet_duet.engine.beats import estimate_component_duration_ms, project_events
from speakjet_duet.engine.articulation import EngineAction, TimelineScoreEvent, reconstruct_voice_state_at_tick
from speakjet_duet.lyrics.allophones import ALLOPHONES_BY_NAME, AllophoneSpec
from speakjet_duet.models.project import Project, ReleasePolicy, SyllableToken, VoiceId, VoicePreset
from speakjet_duet.protocol.encoder import (
    MSA_FAST,
    MSA_RELAX,
    MSA_SLOW,
    MSA_STRESS,
    encode_pitch,
    encode_speed,
    encode_timbre_bend,
    encode_volume,
)

DEFAULT_SPEED = 114
MAX_SPEED = 127
MSA_REPEAT = 26
MAX_REPEAT_COUNT = 15

# Diphthongs glide, so repeating one would re-glide ("ey-ey-ey"). Hold the
# vowel they start from instead and sing the diphthong once at the end.
_HOLD_PREFIX_OVERRIDES = {"EY": "EH", "OW": "OH"}


@dataclass(frozen=True)
class HardwareTiming:
    """Tunable timing model for the physical chips."""

    duration_scale: float = 1.0  # >1 if the chips speak slower than the table says
    lead_s: float = 0.010  # send this long before the beat (header bytes on the wire)


@dataclass
class PitchPoint:
    t_s: float
    pitch_hz: int
    level: float


@dataclass
class PlannedPhrase:
    voice: VoiceId
    generation: int
    token: SyllableToken
    start_s: float
    end_s: float
    points: List[PitchPoint] = field(default_factory=list)
    include_ending: bool = True


@dataclass(frozen=True)
class HardwareWrite:
    """One timed write to one chip."""

    at_s: float  # seconds after transport start
    voice: VoiceId
    payload: bytes
    est_duration_s: float
    label: str
    beat: bool = False
    nominal_tick: int = -1
    row_id: str = ""
    beat_onset_s: float = 0.0  # musical time, before wire lead is applied
    component_seconds: Tuple[float, ...] = ()


@dataclass
class HardwarePlan:
    writes: List[HardwareWrite]
    end_s: float  # transport length in seconds for this segment


def _spec(name: str) -> Optional[AllophoneSpec]:
    return ALLOPHONES_BY_NAME.get(name.strip().upper())


def allophone_ms(name: str, speed: int, timing: HardwareTiming) -> float:
    spec = _spec(name)
    if spec is None:
        return 0.0
    return spec.duration_ms * (DEFAULT_SPEED / float(max(20, speed))) * timing.duration_scale


def hold_vowel_for(nucleus: List[str]) -> Tuple[str, List[str]]:
    """Return (vowel to repeat while the note is held, allophones sung once after it)."""
    names = [n.strip().upper() for n in nucleus if _spec(n) is not None]
    if not names:
        return "AX", []
    first = names[0]
    spec = _spec(first)
    assert spec is not None
    if spec.category != "diphthong":
        return first, names[1:]
    prefix = first[:2]
    hold = _HOLD_PREFIX_OVERRIDES.get(prefix, prefix)
    hold_spec = _spec(hold)
    if hold_spec is None or hold_spec.category != "vowel":
        return first, names[1:]
    return hold, names


def encode_held(code: int, count: int) -> bytes:
    """Encode `count` repeats of one allophone, using MSA Repeat for runs of 2+."""
    out = bytearray()
    remaining = max(0, int(count))
    while remaining > 0:
        n = min(MAX_REPEAT_COUNT, remaining)
        if n == 1:
            out.append(code)
        else:
            out.extend((MSA_REPEAT, n, code))
        remaining -= n
    return bytes(out)


def _codes(names: List[str]) -> bytes:
    return bytes(_spec(n).code for n in names if _spec(n) is not None)  # type: ignore[union-attr]


# Per-sound SpeakJet modifiers (manual rev 1.1, Table D): Fast plays the next
# sound in 1/2 its time, Slow in 1 1/2; Stress / Relax colour the next sound.
_CONSONANT_PREFIX = {"fast": MSA_FAST, "slow": MSA_SLOW}
_CONSONANT_FACTOR = {"fast": 0.5, "slow": 1.5}
_TONE_PREFIX = {"stress": MSA_STRESS, "relax": MSA_RELAX}


def _consonant_codes(names: List[str], mode: str) -> bytes:
    prefix = _CONSONANT_PREFIX.get(mode)
    out = bytearray()
    for n in names:
        spec = _spec(n)
        if spec is None:
            continue
        if prefix is not None:
            out.append(prefix)
        out.append(spec.code)
    return bytes(out)


def _consonant_ms(names: List[str], speed: int, timing: HardwareTiming, mode: str) -> float:
    return sum(allophone_ms(n, speed, timing) for n in names) * _CONSONANT_FACTOR.get(mode, 1.0)


def _vowel_codes(names: List[str], tone: str) -> bytes:
    prefix = _TONE_PREFIX.get(tone)
    out = bytearray()
    for n in names:
        spec = _spec(n)
        if spec is None:
            continue
        if prefix is not None:
            out.append(prefix)
        out.append(spec.code)
    return bytes(out)


def _held_with_tone(code: int, count: int, tone: str) -> bytes:
    """Held vowel; a Stress/Relax applies to the first sound only (the attack)."""
    prefix = _TONE_PREFIX.get(tone)
    if prefix is None or count <= 0:
        return encode_held(code, count)
    return bytes((prefix, code)) + encode_held(code, count - 1)


def _volume_byte(level: float) -> int:
    return max(0, min(127, int(round(level * 127))))


def build_phrase_payload(
    phrase: PlannedPhrase,
    preset: VoicePreset,
    timing: HardwareTiming,
    earliest_start_s: Optional[float] = None,
) -> Tuple[bytes, float, float]:
    """Encode one phrase. Returns (payload, send_time_s, estimated_duration_s).

    `earliest_start_s` is when the chip is expected to be free; if that is after
    the phrase's beat, the phrase is squeezed to still finish on time.
    """
    start_s = phrase.start_s
    if earliest_start_s is not None and earliest_start_s > start_s:
        start_s = min(earliest_start_s, phrase.end_s)
    window_ms = max(0.0, (phrase.end_s - start_s) * 1000.0)

    tok = phrase.token
    onset = [n for n in tok.onset if _spec(n) is not None]
    ending = [n for n in tok.ending if _spec(n) is not None] if phrase.include_ending else []
    hold, tail = hold_vowel_for(tok.nucleus)
    cmode, tone = tok.consonant_speed, tok.tone

    def fixed_ms(speed: int) -> float:
        return (
            _consonant_ms(onset + ending, speed, timing, cmode)
            + sum(allophone_ms(n, speed, timing) for n in tail)
        )

    speed = max(0, min(MAX_SPEED, int(preset.speed)))
    needed = fixed_ms(speed) + allophone_ms(hold, speed, timing)
    if needed > window_ms and speed < MAX_SPEED:
        # Durations scale with 1/speed, so solve for the speed that fits.
        speed = MAX_SPEED if window_ms <= 0 else min(MAX_SPEED, int(math.ceil(speed * needed / window_ms)))

    hold_ms = max(1.0, allophone_ms(hold, speed, timing))
    onset_ms = _consonant_ms(onset, speed, timing, cmode)
    tail_end_ms = sum(allophone_ms(n, speed, timing) for n in tail) + _consonant_ms(ending, speed, timing, cmode)

    # Hold-vowel window: after the onset, until the tail/ending must begin.
    hold_start = start_s + onset_ms / 1000.0
    hold_end = phrase.end_s - tail_end_ms / 1000.0

    points = sorted(phrase.points, key=lambda p: p.t_s) or [PitchPoint(start_s, 110, preset.level)]
    # Collapse to the points that matter for this hold window.
    segs: List[Tuple[float, float, PitchPoint]] = []
    for i, p in enumerate(points):
        seg_start = max(hold_start, p.t_s)
        seg_end = points[i + 1].t_s if i + 1 < len(points) else hold_end
        seg_end = min(seg_end, hold_end)
        if i == 0:
            seg_start = hold_start
        if seg_end > seg_start or i == 0:
            segs.append((seg_start, max(seg_start, seg_end), p))

    hold_code = _spec(hold).code  # type: ignore[union-attr]
    first = points[0]
    buf = bytearray()
    buf.extend(encode_volume(_volume_byte(first.level)))
    buf.extend(encode_speed(speed))
    buf.extend(encode_timbre_bend(preset.timbre_bend))
    buf.extend(encode_pitch(max(0, min(255, int(first.pitch_hz)))))
    buf.extend(_consonant_codes(onset, cmode))

    total_hold = 0
    cur_pitch = first.pitch_hz
    cur_vol = _volume_byte(first.level)
    for i, (s0, s1, p) in enumerate(segs):
        count = int(round((s1 - s0) * 1000.0 / hold_ms))
        if i == 0:
            count = max(1, count)
        if count <= 0:
            continue
        vol = _volume_byte(p.level)
        if p.pitch_hz != cur_pitch:
            buf.extend(encode_pitch(max(0, min(255, int(p.pitch_hz)))))
            cur_pitch = p.pitch_hz
        if vol != cur_vol:
            buf.extend(encode_volume(vol))
            cur_vol = vol
        buf.extend(_held_with_tone(hold_code, count, tone) if total_hold == 0 else encode_held(hold_code, count))
        total_hold += count

    buf.extend(_vowel_codes(tail, tone))
    buf.extend(_consonant_codes(ending, cmode))
    est_ms = onset_ms + total_hold * hold_ms + tail_end_ms
    return bytes(buf), start_s, est_ms / 1000.0


# ---------------------------------------------------------------------------
# Timeline -> engine actions -> phrases
# ---------------------------------------------------------------------------


def _voice_audible(project: Project, vid: VoiceId) -> bool:
    tr = project.track(vid)
    solo_any = project.voice_a.solo or project.voice_b.solo
    if not tr.timeline_enabled or tr.muted:
        return False
    return not (solo_any and not tr.solo)


def _apply_event(eng, ev: TimelineScoreEvent, project: Project, vid: VoiceId) -> List[EngineAction]:
    if ev.kind == "cc" and ev.controller is not None:
        return eng.control_change(ev.controller.control, ev.controller.value)
    if ev.kind == "pitch_bend" and ev.controller is not None:
        return eng.pitch_bend(ev.controller.value)
    if ev.kind == "note_off" and ev.note is not None:
        return eng.note_off(ev.note.pitch, source_id="timeline")
    if ev.kind == "note_on" and ev.note is not None:
        return eng.note_on(
            pitch=ev.note.pitch,
            velocity=ev.note.velocity,
            source_id="timeline",
            channel=project.track(vid).midi_channel,
            note_id=ev.note.note_id,
            force_new_syllable=ev.note.force_new_syllable,
            tone=ev.note.tone,
            consonant_speed=ev.note.consonant_speed,
            manual_anchor=ev.note.lyric_anchor_index,
        )
    return []


def collect_timeline_actions(
    project: Project,
    start_tick: int,
    end_tick: int,
    include_initial: bool = True,
) -> Dict[VoiceId, List[Tuple[float, EngineAction]]]:
    """Run the shared articulation engine over [start_tick, end_tick) and timestamp its actions."""
    out: Dict[VoiceId, List[Tuple[float, EngineAction]]] = {VoiceId.A: [], VoiceId.B: []}
    for vid in (VoiceId.A, VoiceId.B):
        if not _voice_audible(project, vid):
            continue
        tr = project.track(vid)
        eng, init, remaining = reconstruct_voice_state_at_tick(tr, start_tick, project.tuning_a4_hz)
        acts = out[vid]
        if include_initial:
            acts.extend((0.0, a) for a in init)
        for ev in remaining:
            if ev.tick >= end_tick:
                break
            t = project.tick_to_seconds(ev.tick - start_tick)
            acts.extend((t, a) for a in _apply_event(eng, ev, project, vid))
    return out


def phrases_from_actions(
    vid: VoiceId, actions: List[Tuple[float, EngineAction]], end_s: float
) -> List[PlannedPhrase]:
    phrases: List[PlannedPhrase] = []
    cur: Optional[PlannedPhrase] = None

    def close(t: float, include_ending: bool) -> None:
        nonlocal cur
        if cur is not None:
            cur.end_s = max(cur.start_s, t)
            cur.include_ending = include_ending
            phrases.append(cur)
            cur = None

    for t, act in actions:
        if act.kind == "articulate" and act.token is not None and act.pitch_hz is not None:
            close(t, include_ending=False)
            cur = PlannedPhrase(
                voice=vid,
                generation=act.phrase_generation,
                token=act.token,
                start_s=t,
                end_s=end_s,
                points=[PitchPoint(t, act.pitch_hz, act.level)],
            )
        elif cur is None or act.phrase_generation != cur.generation:
            continue
        elif act.kind == "retune" and act.pitch_hz is not None:
            cur.points.append(PitchPoint(t, act.pitch_hz, act.level))
        elif act.kind == "update_level":
            last = cur.points[-1]
            cur.points.append(PitchPoint(t, act.pitch_hz or last.pitch_hz, act.level))
        elif act.kind == "release":
            close(t, include_ending=act.release_policy == ReleasePolicy.ARTICULATED_RELEASE)
        elif act.kind == "stop_hard":
            close(t, include_ending=False)
    # Anything still sounding at the end of the range is released there.
    close(end_s, include_ending=True)
    return phrases


def beat_component_seconds(project, vid, components):
    return tuple(estimate_component_duration_ms(c, project.beat_speeds[vid]) / 1000
                 for c in components)


def beat_payload(project, vid, body):
    track = project.track(vid)
    return encode_volume(_volume_byte(track.preset.level)) + encode_speed(project.beat_speeds[vid]) + body


def plan_hardware_performance(
    project: Project,
    start_tick: int,
    end_tick: Optional[int] = None,
    timing: HardwareTiming = HardwareTiming(),
    include_initial: bool = True,
    busy_ms=None,
) -> HardwarePlan:
    """Plan every chip write from `start_tick` up to `end_tick` (default: song end or loop end)."""
    if end_tick is None:
        if project.loop.enabled and start_tick < project.loop.end_tick:
            end_tick = project.loop.end_tick
        else:
            end_tick = project.total_ticks()
    end_tick = max(start_tick + 1, end_tick)
    end_s = project.tick_to_seconds(end_tick - start_tick)

    actions = collect_timeline_actions(project, start_tick, end_tick, include_initial=include_initial)
    writes: List[HardwareWrite] = []
    for vid in (VoiceId.A, VoiceId.B):
        preset = project.track(vid).preset
        chip_free_s = 0.0
        for ph in phrases_from_actions(vid, actions[vid], end_s):
            payload, at_s, dur_s = build_phrase_payload(ph, preset, timing, earliest_start_s=chip_free_s)
            if not payload:
                continue
            writes.append(
                HardwareWrite(
                    at_s=max(0.0, at_s - timing.lead_s),
                    voice=vid,
                    payload=payload,
                    est_duration_s=dur_s,
                    label=ph.token.display_text,
                )
            )
            chip_free_s = at_s + dur_s
    for event in project_events(project, start_tick, end_tick, busy_ms):
        if event.skipped:
            continue
        vid = VoiceId(event.chip)
        onset = event.effective_onset_ms / 1000 - project.tick_to_seconds(start_tick)
        if onset < end_s:
            writes.append(HardwareWrite(max(0., onset - timing.lead_s), vid,
                                        beat_payload(project, vid, event.payload), event.duration_ms / 1000,
                                        f"Beat {event.step + 1}", beat=True, nominal_tick=event.nominal_tick,
                                        row_id=event.row_id, beat_onset_s=onset,
                                        component_seconds=beat_component_seconds(project, vid, event.components)))
    writes.sort(key=lambda w: (w.at_s, w.voice.value))
    return HardwarePlan(writes=writes, end_s=end_s)


# ---------------------------------------------------------------------------
# Live (open-ended) singing helpers
# ---------------------------------------------------------------------------


def live_attack_payload(
    token: SyllableToken, pitch_hz: int, level: float, preset: VoicePreset, hold_ms: float, timing: HardwareTiming
) -> Tuple[bytes, float, str]:
    """Header + onset + enough held vowel for `hold_ms`. Returns (payload, est_s, hold_vowel)."""
    hold, _tail = hold_vowel_for(token.nucleus)
    speed = max(0, min(MAX_SPEED, int(preset.speed)))
    buf = bytearray()
    buf.extend(encode_volume(_volume_byte(level)))
    buf.extend(encode_speed(speed))
    buf.extend(encode_timbre_bend(preset.timbre_bend))
    buf.extend(encode_pitch(max(0, min(255, int(pitch_hz)))))
    onset = [n for n in token.onset if _spec(n) is not None]
    buf.extend(_consonant_codes(onset, token.consonant_speed))
    unit = max(1.0, allophone_ms(hold, speed, timing))
    count = max(1, int(round(hold_ms / unit)))
    buf.extend(_held_with_tone(_spec(hold).code, count, token.tone))  # type: ignore[union-attr]
    est = _consonant_ms(onset, speed, timing, token.consonant_speed) + count * unit
    return bytes(buf), est / 1000.0, hold


def live_hold_payload(
    hold: str, speed: int, hold_ms: float, timing: HardwareTiming,
    pitch_hz: Optional[int] = None, level: Optional[float] = None,
) -> Tuple[bytes, float]:
    buf = bytearray()
    if pitch_hz is not None:
        buf.extend(encode_pitch(max(0, min(255, int(pitch_hz)))))
    if level is not None:
        buf.extend(encode_volume(_volume_byte(level)))
    unit = max(1.0, allophone_ms(hold, speed, timing))
    count = max(1, int(round(hold_ms / unit)))
    buf.extend(encode_held(_spec(hold).code, count))  # type: ignore[union-attr]
    return bytes(buf), count * unit / 1000.0


def live_release_payload(token: SyllableToken, speed: int, include_ending: bool, timing: HardwareTiming) -> Tuple[bytes, float]:
    _hold, tail = hold_vowel_for(token.nucleus)
    ending = [n for n in token.ending if _spec(n) is not None] if include_ending else []
    payload = _vowel_codes(tail, token.tone) + _consonant_codes(ending, token.consonant_speed)
    est_ms = sum(allophone_ms(n, speed, timing) for n in tail) + _consonant_ms(ending, speed, timing, token.consonant_speed)
    return payload, est_ms / 1000.0
