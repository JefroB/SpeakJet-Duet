"""Offline 16-bit PCM WAV rendering for Software Preview (stereo mix + optional mono A/B stems)."""

from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import numpy as np

from speakjet_duet import RENDERER_VERSION
from speakjet_duet.audio.formant_synth import DuetSynthMixer
from speakjet_duet.engine.articulation import (
    EngineAction,
    TimelineScoreEvent,
    reconstruct_voice_state_at_tick,
)
from speakjet_duet.models.project import Project, VoiceId


@dataclass
class WavExportReport:
    stereo_path: Path
    stem_a_path: Optional[Path]
    stem_b_path: Optional[Path]
    sample_rate: int
    duration_seconds: float
    total_frames: int
    renderer_version: str
    clipped: bool
    has_nonfinite: bool
    disclaimer: str = (
        "Synthetic Software Preview audio rendered offline. "
        "Not recorded from physical SpeakJet chips."
    )


def _write_wav_16bit(path: Path, samples_f32: np.ndarray, sample_rate: int, channels: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples_f32, -1.0, 1.0)
    pcm = np.round(clipped * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


def _apply_actions_to_mixer(mixer: DuetSynthMixer, actions: List[EngineAction]) -> None:
    for act in actions:
        v = mixer.voice(act.voice)
        if act.kind == "articulate" and act.token is not None and act.pitch_hz is not None:
            v.start_phrase(act.token, act.pitch_hz, act.level, act.phrase_generation)
        elif act.kind == "retune" and act.pitch_hz is not None:
            v.retune(act.pitch_hz, level=act.level, generation=act.phrase_generation)
        elif act.kind == "update_level":
            v.update_level(act.level, generation=act.phrase_generation)
        elif act.kind == "release":
            v.release(act.release_policy, generation=act.phrase_generation)
        elif act.kind == "stop_hard":
            v.stop_hard()


def export_preview_wav(
    project: Project,
    output_path: str | Path,
    sample_rate: int = 22050,
    export_stems: bool = False,
    release_tail_seconds: float = 0.6,
    start_tick: int = 0,
    end_tick: Optional[int] = None,
) -> WavExportReport:
    """Render the project's Software Preview offline to 16-bit PCM WAV without needing an audio device."""
    snap = project.clone_snapshot()
    target = Path(output_path)
    if target.suffix.lower() != ".wav":
        target = target.with_suffix(".wav")

    end_t = end_tick if end_tick is not None else snap.total_ticks()
    end_t = max(start_tick + 1, end_t)

    mixer = DuetSynthMixer(sample_rate=sample_rate, seed=snap.preview_noise_seed)
    mixer.beats.schedule(snap, start_tick, end_t)
    mixer.voice_a.set_preset(snap.voice_a.preset)
    mixer.voice_b.set_preset(snap.voice_b.preset)
    mixer.level_a = snap.voice_a.preview_level
    mixer.level_b = snap.voice_b.preview_level
    mixer.pan_a = snap.voice_a.preview_pan
    mixer.pan_b = snap.voice_b.preview_pan

    solo_any = snap.voice_a.solo or snap.voice_b.solo
    mixer.muted_a = snap.voice_a.muted or (solo_any and not snap.voice_a.solo)
    mixer.muted_b = snap.voice_b.muted or (solo_any and not snap.voice_b.solo)

    eng_a, init_a, rem_a = reconstruct_voice_state_at_tick(snap.voice_a, start_tick, snap.tuning_a4_hz)
    eng_b, init_b, rem_b = reconstruct_voice_state_at_tick(snap.voice_b, start_tick, snap.tuning_a4_hz)
    _apply_actions_to_mixer(mixer, init_a)
    _apply_actions_to_mixer(mixer, init_b)

    # Merge remaining events within (start_tick, end_tick] mapped to exact sample frame
    scheduled: List[tuple[int, int, VoiceId, TimelineScoreEvent]] = []
    seq = 0
    for vid, rem in ((VoiceId.A, rem_a), (VoiceId.B, rem_b)):
        for ev in rem:
            if ev.tick > end_t:
                continue
            frame = int(round(snap.tick_to_seconds(ev.tick - start_tick) * sample_rate))
            scheduled.append((frame, seq, vid, ev))
            seq += 1
    scheduled.sort(key=lambda item: (item[0], item[3].priority, item[1]))

    song_frames = int(round(snap.tick_to_seconds(end_t - start_tick) * sample_rate))
    tail_frames = int(round(max(0.1, release_tail_seconds) * sample_rate))
    total_frames = song_frames + tail_frames

    stereo_chunks: List[np.ndarray] = []
    stem_a_chunks: List[np.ndarray] = []
    stem_b_chunks: List[np.ndarray] = []

    cur_frame = 0
    ev_idx = 0
    block_size = 512

    while cur_frame < total_frames:
        next_frame = min(total_frames, cur_frame + block_size)
        if ev_idx < len(scheduled) and scheduled[ev_idx][0] < next_frame:
            next_frame = max(cur_frame, scheduled[ev_idx][0])

        # Render audio up to next_frame
        if next_frame > cur_frame:
            st, ma, mb = mixer.render_stereo_and_stems(next_frame - cur_frame)
            stereo_chunks.append(st)
            if export_stems:
                stem_a_chunks.append(ma)
                stem_b_chunks.append(mb)
            cur_frame = next_frame

        # Dispatch all events at cur_frame
        while ev_idx < len(scheduled) and scheduled[ev_idx][0] <= cur_frame:
            _, _, vid, ev = scheduled[ev_idx]
            ev_idx += 1
            eng = eng_a if vid == VoiceId.A else eng_b
            actions: List[EngineAction] = []
            if ev.kind == "cc" and ev.controller is not None:
                actions = eng.control_change(ev.controller.control, ev.controller.value)
            elif ev.kind == "pitch_bend" and ev.controller is not None:
                actions = eng.pitch_bend(ev.controller.value)
            elif ev.kind == "note_off" and ev.note is not None:
                actions = eng.note_off(ev.note.pitch, source_id="timeline")
            elif ev.kind == "note_on" and ev.note is not None:
                actions = eng.note_on(
                    pitch=ev.note.pitch,
                    velocity=ev.note.velocity,
                    source_id="timeline",
                    channel=snap.track(vid).midi_channel,
                    note_id=ev.note.note_id,
                    force_new_syllable=ev.note.force_new_syllable,
                    tone=ev.note.tone,
                    consonant_speed=ev.note.consonant_speed,
                    manual_anchor=ev.note.lyric_anchor_index,
                )
            _apply_actions_to_mixer(mixer, actions)

        # At song_frames boundary, release any still-held notes so tail is bounded
        if cur_frame == song_frames:
            _apply_actions_to_mixer(mixer, eng_a.control_change(123, 0))
            _apply_actions_to_mixer(mixer, eng_b.control_change(123, 0))

    stereo_full = np.concatenate(stereo_chunks, axis=0) if stereo_chunks else np.zeros((0, 2), dtype=np.float32)
    has_nonfinite = not bool(np.all(np.isfinite(stereo_full)))
    if has_nonfinite:
        stereo_full = np.nan_to_num(stereo_full, nan=0.0, posinf=0.0, neginf=0.0)

    _write_wav_16bit(target, stereo_full, sample_rate, channels=2)

    stem_a_path: Optional[Path] = None
    stem_b_path: Optional[Path] = None
    if export_stems:
        stem_a_path = target.with_name(f"{target.stem}_voiceA.wav")
        stem_b_path = target.with_name(f"{target.stem}_voiceB.wav")
        a_full = np.concatenate(stem_a_chunks) if stem_a_chunks else np.zeros(0, dtype=np.float32)
        b_full = np.concatenate(stem_b_chunks) if stem_b_chunks else np.zeros(0, dtype=np.float32)
        _write_wav_16bit(stem_a_path, a_full, sample_rate, channels=1)
        _write_wav_16bit(stem_b_path, b_full, sample_rate, channels=1)

    return WavExportReport(
        stereo_path=target,
        stem_a_path=stem_a_path,
        stem_b_path=stem_b_path,
        sample_rate=sample_rate,
        duration_seconds=total_frames / float(sample_rate),
        total_frames=total_frames,
        renderer_version=RENDERER_VERSION,
        clipped=mixer.clipped,
        has_nonfinite=has_nonfinite,
    )
