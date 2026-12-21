"""Native Qt Multimedia QAudioSink + QIODevice streaming player for Software Preview.

Schedules timeline events by exact audio sample frame position (not GUI timers),
splits rendering blocks at event boundaries, handles loop seams [start, end) cleanly,
and supports interactive live auditioning alongside transport playback.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

import numpy as np

from speakjet_duet.audio.formant_synth import DuetSynthMixer
from speakjet_duet.engine.articulation import (
    EngineAction,
    TimelineScoreEvent,
    VoiceArticulationEngine,
    reconstruct_voice_state_at_tick,
)
from speakjet_duet.models.project import Project, VoiceId
from speakjet_duet.qt_compat import QtCore, QtMultimedia, Signal


@dataclass
class AudioDeviceInfo:
    id_bytes: bytes
    description: str
    is_default: bool


def list_audio_outputs() -> List[AudioDeviceInfo]:
    """Enumerate available Qt Multimedia audio output devices (Windows, Pi HDMI, USB)."""
    default_dev = QtMultimedia.QMediaDevices.defaultAudioOutput()
    out: List[AudioDeviceInfo] = []
    for dev in QtMultimedia.QMediaDevices.audioOutputs():
        out.append(
            AudioDeviceInfo(
                id_bytes=bytes(dev.id()),
                description=dev.description(),
                is_default=(dev.id() == default_dev.id()),
            )
        )
    return out


class _DuetsPCMStream(QtCore.QIODevice):
    """Streaming QIODevice pulling exact-frame-scheduled PCM from DuetSynthMixer.

    Supports Int16, Int32, and Float32 sample formats and arbitrary channel counts (>=1)
    so pro USB interfaces (e.g. MOTU 16A at 48 kHz Float32) and Raspberry Pi HDMI/USB work natively.
    """

    def __init__(
        self,
        mixer: DuetSynthMixer,
        sample_rate: int = 48000,
        channels: int = 2,
        sample_format: QtMultimedia.QAudioFormat.SampleFormat = QtMultimedia.QAudioFormat.SampleFormat.Float,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.mixer = mixer
        self.sample_rate = sample_rate
        self.channels = max(1, channels)
        self.sample_format = sample_format
        self._lock = threading.Lock()

        # Transport state (owned inside lock)
        self.playing: bool = False
        self.snapshot: Optional[Project] = None
        self.playhead_tick: int = 0
        self._origin_tick: int = 0
        self._frames_in_segment: int = 0
        self._end_frame_limit: Optional[int] = None
        self._loop_enabled: bool = False
        self._loop_start_tick: int = 0
        self._loop_end_tick: int = 7680
        self._eng_a: Optional[VoiceArticulationEngine] = None
        self._eng_b: Optional[VoiceArticulationEngine] = None
        self._scheduled: List[Tuple[int, int, VoiceId, TimelineScoreEvent]] = []
        self._ev_idx: int = 0
        self.underrun_count: int = 0

        # Live interactive actions queued from UI / MIDI
        self._live_actions: List[EngineAction] = []
        self.on_transport_finished: Optional[Callable[[], None]] = None

    def isSequential(self) -> bool:
        return True

    @property
    def bytes_per_sample(self) -> int:
        sf = QtMultimedia.QAudioFormat.SampleFormat
        if self.sample_format == sf.Float or self.sample_format == sf.Int32:
            return 4
        if self.sample_format == sf.UInt8:
            return 1
        return 2

    @property
    def bytes_per_frame(self) -> int:
        return self.bytes_per_sample * self.channels

    def _encode_stereo_f32(self, stereo: np.ndarray) -> bytes:
        """Convert stereo float32 [N, 2] to the device's native channel count and sample format."""
        n = stereo.shape[0]
        if self.channels == 1:
            data = ((stereo[:, 0] + stereo[:, 1]) * 0.5).reshape(n, 1)
        elif self.channels == 2:
            data = stereo
        else:
            # Multi-channel pro interface (e.g. MOTU 16A): route mix to channels 1-2, silence others
            data = np.zeros((n, self.channels), dtype=np.float32)
            data[:, 0] = stereo[:, 0]
            data[:, 1] = stereo[:, 1]

        sf = QtMultimedia.QAudioFormat.SampleFormat
        clipped = np.clip(data, -1.0, 1.0)
        if self.sample_format == sf.Float:
            return clipped.astype("<f4").tobytes()
        if self.sample_format == sf.Int32:
            return np.round(clipped * 2147483647.0).astype("<i4").tobytes()
        if self.sample_format == sf.UInt8:
            return np.round((clipped * 0.5 + 0.5) * 255.0).astype(np.uint8).tobytes()
        return np.round(clipped * 32767.0).astype("<i2").tobytes()

    def start_transport(self, snapshot: Project, start_tick: int) -> None:
        with self._lock:
            self.snapshot = snapshot
            self._loop_enabled = snapshot.loop.enabled
            self._loop_start_tick = snapshot.loop.start_tick
            self._loop_end_tick = snapshot.loop.end_tick
            self._sync_mixer_params(snapshot)
            self._init_segment_locked(start_tick)
            self.playing = True

    def stop_transport(self, retain_position: bool = True) -> int:
        with self._lock:
            self.playing = False
            if not retain_position:
                self.playhead_tick = 0
            self.mixer.reset_both()
            self._live_actions.clear()
            self._scheduled.clear()
            self._ev_idx = 0
            return self.playhead_tick

    def queue_live_actions(self, actions: List[EngineAction]) -> None:
        with self._lock:
            self._live_actions.extend(actions)

    def stop_single_voice(self, voice_id: VoiceId) -> None:
        """Stop one virtual voice without resetting the shared stereo QAudioSink."""
        with self._lock:
            self.mixer.voice(voice_id).stop_hard()

    def update_mix(self, project: Project) -> None:
        with self._lock:
            self._sync_mixer_params(project)

    def update_timeline(self, snapshot: Project) -> None:
        """Apply score edits to events not yet rendered, keeping the audio clock running."""
        with self._lock:
            if not self.playing or self.snapshot is None:
                return
            old_engines = (self._eng_a, self._eng_b)
            self.snapshot = snapshot
            self._loop_enabled = snapshot.loop.enabled
            self._loop_start_tick = snapshot.loop.start_tick
            self._loop_end_tick = snapshot.loop.end_tick
            self._sync_mixer_params(snapshot)
            current_tick = self.playhead_tick
            self._eng_a, init_a, rem_a = reconstruct_voice_state_at_tick(
                snapshot.voice_a, current_tick, snapshot.tuning_a4_hz
            )
            self._eng_b, init_b, rem_b = reconstruct_voice_state_at_tick(
                snapshot.voice_b, current_tick, snapshot.tuning_a4_hz
            )
            for vid, old, new, initial in (
                (VoiceId.A, old_engines[0], self._eng_a, init_a),
                (VoiceId.B, old_engines[1], self._eng_b, init_b),
            ):
                old_note = old.active_phrase if old is not None else None
                new_note = new.active_phrase if new is not None else None
                if old_note is not None and new_note is None:
                    self.mixer.voice(vid).stop_hard()
                elif new_note is not None and (
                    old_note is None
                    or old_note.phrase_generation != new_note.phrase_generation
                    or old_note.requested_note != new_note.requested_note
                    or old_note.token_index != new_note.token_index
                ):
                    self._apply_actions_locked(initial)
            if self._loop_enabled and self._origin_tick < self._loop_end_tick:
                end_tick = self._loop_end_tick
                strict_less = True
            else:
                end_tick = snapshot.total_ticks()
                strict_less = False
            self._end_frame_limit = max(1, int(round(
                snapshot.tick_to_seconds(end_tick - self._origin_tick) * self.sample_rate
            )))
            self._schedule_remaining_locked(rem_a, rem_b, end_tick, strict_less,
                                            after_frame=self._frames_in_segment)

    def _sync_mixer_params(self, project: Project) -> None:
        self.mixer.voice_a.set_preset(project.voice_a.preset)
        self.mixer.voice_b.set_preset(project.voice_b.preset)
        self.mixer.level_a = project.voice_a.preview_level
        self.mixer.level_b = project.voice_b.preview_level
        self.mixer.pan_a = project.voice_a.preview_pan
        self.mixer.pan_b = project.voice_b.preview_pan
        solo_any = project.voice_a.solo or project.voice_b.solo
        self.mixer.muted_a = project.voice_a.muted or (solo_any and not project.voice_a.solo)
        self.mixer.muted_b = project.voice_b.muted or (solo_any and not project.voice_b.solo)

    def _init_segment_locked(self, start_tick: int, *, wrap=False) -> None:
        assert self.snapshot is not None
        snap = self.snapshot
        self.mixer.reset_both(preserve_beats=wrap)
        self._origin_tick = max(0, start_tick)
        self.playhead_tick = self._origin_tick
        self._frames_in_segment = 0

        self._eng_a, init_a, rem_a = reconstruct_voice_state_at_tick(snap.voice_a, self._origin_tick, snap.tuning_a4_hz)
        self._eng_b, init_b, rem_b = reconstruct_voice_state_at_tick(snap.voice_b, self._origin_tick, snap.tuning_a4_hz)

        if snap.voice_a.timeline_enabled:
            self._apply_actions_locked(init_a)
        if snap.voice_b.timeline_enabled:
            self._apply_actions_locked(init_b)

        # Determine boundary: if loop is enabled and origin < loop_end, stop at half-open loop_end
        if self._loop_enabled and self._origin_tick < self._loop_end_tick:
            end_tick = self._loop_end_tick
            strict_less = True
        else:
            end_tick = snap.total_ticks()
            strict_less = False

        self._end_frame_limit = max(1, int(round(snap.tick_to_seconds(end_tick - self._origin_tick) * self.sample_rate)))

        self._schedule_remaining_locked(rem_a, rem_b, end_tick, strict_less)

    def _schedule_remaining_locked(
        self, rem_a: List[TimelineScoreEvent], rem_b: List[TimelineScoreEvent],
        end_tick: int, strict_less: bool, after_frame: int = -1,
    ) -> None:
        assert self.snapshot is not None
        snap = self.snapshot
        scheduled: List[Tuple[int, int, VoiceId, TimelineScoreEvent]] = []
        seq = 0
        for vid, rem, enabled in (
            (VoiceId.A, rem_a, snap.voice_a.timeline_enabled),
            (VoiceId.B, rem_b, snap.voice_b.timeline_enabled),
        ):
            if not enabled:
                continue
            for ev in rem:
                if strict_less and ev.tick >= end_tick:
                    continue
                if not strict_less and ev.tick > end_tick:
                    continue
                frame = int(round(snap.tick_to_seconds(ev.tick - self._origin_tick) * self.sample_rate))
                if frame <= after_frame:
                    continue
                scheduled.append((frame, seq, vid, ev))
                seq += 1
        scheduled.sort(key=lambda item: (item[0], item[3].priority, item[1]))
        self.mixer.beats.schedule(snap, self._origin_tick, end_tick, elapsed_frames=self._frames_in_segment)
        self._scheduled = scheduled
        self._ev_idx = 0

    def _apply_actions_locked(
        self, actions: List[EngineAction], expected_duration_samples: Optional[int] = None
    ) -> None:
        for act in actions:
            v = self.mixer.voice(act.voice)
            if act.kind == "articulate" and act.token is not None and act.pitch_hz is not None:
                v.start_phrase(
                    act.token,
                    act.pitch_hz,
                    act.level,
                    act.phrase_generation,
                    expected_duration_samples=expected_duration_samples,
                )
            elif act.kind == "retune" and act.pitch_hz is not None:
                v.retune(act.pitch_hz, level=act.level, generation=act.phrase_generation)
            elif act.kind == "update_level":
                v.update_level(act.level, generation=act.phrase_generation)
            elif act.kind == "release":
                v.release(act.release_policy, generation=act.phrase_generation)
            elif act.kind == "stop_hard":
                v.stop_hard()

    def bytesAvailable(self) -> int:
        # Report a full audio block ready in the device's native frame size
        return (2048 * self.bytes_per_frame) + super().bytesAvailable()

    def readData(self, maxlen: int) -> bytes:
        bpf = self.bytes_per_frame
        frames_req = max(0, maxlen // bpf)
        if frames_req == 0:
            return b""
        # Keep each pull bounded for low latency and smooth GUI responsiveness
        frames_req = min(frames_req, 2048)

        with self._lock:
            if self._live_actions:
                self._apply_actions_locked(self._live_actions)
                self._live_actions.clear()

            if not self.playing or self.snapshot is None:
                stereo, _, _ = self.mixer.render_stereo_and_stems(frames_req)
                return self._encode_stereo_f32(stereo)

            out_chunks: List[np.ndarray] = []
            remaining = frames_req
            finished_now = False

            while remaining > 0 and self.playing:
                # Limit chunk to next scheduled event or segment end
                chunk = remaining
                if self._ev_idx < len(self._scheduled):
                    delta_ev = self._scheduled[self._ev_idx][0] - self._frames_in_segment
                    if delta_ev <= 0:
                        self._dispatch_due_events_locked()
                        continue
                    chunk = min(chunk, delta_ev)

                if self._end_frame_limit is not None:
                    delta_end = self._end_frame_limit - self._frames_in_segment
                    if delta_end <= 0:
                        if self._loop_enabled:
                            # Half-open [start, end) loop seam: stop outgoing, reconstruct at loop_start
                            self._init_segment_locked(self._loop_start_tick, wrap=True)
                            continue
                        else:
                            self.playing = False
                            finished_now = True
                            break
                    chunk = min(chunk, delta_end)

                st, _, _ = self.mixer.render_stereo_and_stems(chunk)
                out_chunks.append(st)
                self._frames_in_segment += chunk
                remaining -= chunk

                # Update playhead tick from processed audio frames
                elapsed_sec = self._frames_in_segment / float(self.sample_rate)
                self.playhead_tick = self._origin_tick + self.snapshot.seconds_to_tick(elapsed_sec)

            if remaining > 0:
                st, _, _ = self.mixer.render_stereo_and_stems(remaining)
                out_chunks.append(st)

        if finished_now and self.on_transport_finished is not None:
            self.on_transport_finished()

        full = np.concatenate(out_chunks, axis=0) if out_chunks else np.zeros((frames_req, 2), dtype=np.float32)
        return self._encode_stereo_f32(full)

    def _dispatch_due_events_locked(self) -> None:
        assert self.snapshot is not None
        while self._ev_idx < len(self._scheduled) and self._scheduled[self._ev_idx][0] <= self._frames_in_segment:
            _, _, vid, ev = self._scheduled[self._ev_idx]
            self._ev_idx += 1
            eng = self._eng_a if vid == VoiceId.A else self._eng_b
            if eng is None:
                continue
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
                    channel=self.snapshot.track(vid).midi_channel,
                    note_id=ev.note.note_id,
                    force_new_syllable=ev.note.force_new_syllable,
                    tone=ev.note.tone,
                    consonant_speed=ev.note.consonant_speed,
                    manual_anchor=ev.note.lyric_anchor_index,
                )
                dur_samples = int(round(self.snapshot.tick_to_seconds(ev.note.duration_tick) * self.sample_rate))
                self._apply_actions_locked(actions, expected_duration_samples=dur_samples)
                continue
            self._apply_actions_locked(actions)

    def writeData(self, data: bytes) -> int:
        return 0


class QtAudioPreviewPlayer(QtCore.QObject):
    """Owns QAudioSink in push mode (io = sink.start(); io.write(...)) for rock-solid
    playback across Windows WASAPI (including pro USB interfaces like MOTU 16A) and
    Raspberry Pi PipeWire/ALSA, keeping all Qt audio calls on the owning Qt thread.
    """

    transport_finished = Signal()
    audio_error = Signal(str)

    def __init__(self, sample_rate: int = 48000, seed: int = 20261203, parent=None) -> None:
        super().__init__(parent)
        self.sample_rate = sample_rate
        self.mixer = DuetSynthMixer(sample_rate=sample_rate, seed=seed)
        self._stream = _DuetsPCMStream(self.mixer, sample_rate=sample_rate, parent=self)
        self._stream.on_transport_finished = self.transport_finished.emit
        self._sink: Optional[QtMultimedia.QAudioSink] = None
        self._io: Optional[QtCore.QIODevice] = None
        self._device_id: Optional[bytes] = None
        self._pending_pcm = b""
        self.status_message: str = "Audio idle"

        self._pump_timer = QtCore.QTimer(self)
        self._pump_timer.setTimerType(QtCore.Qt.TimerType.PreciseTimer)
        self._pump_timer.setInterval(12)
        self._pump_timer.timeout.connect(self._pump_audio)

    def select_device(self, device_id: Optional[bytes]) -> None:
        self._device_id = device_id
        was_running = self._sink is not None
        self.close_sink()
        if was_running:
            self.ensure_sink_started()

    def _resolve_device(self) -> QtMultimedia.QAudioDevice:
        if self._device_id is not None:
            for dev in QtMultimedia.QMediaDevices.audioOutputs():
                if bytes(dev.id()) == self._device_id:
                    return dev
        return QtMultimedia.QMediaDevices.defaultAudioOutput()

    def ensure_sink_started(self) -> bool:
        if self._sink is not None and self._io is not None:
            return True
        dev = self._resolve_device()
        if dev.isNull():
            self.status_message = "No audio output device available"
            self.audio_error.emit(self.status_message)
            return False

        # Use the device's native preferred format (e.g. 48000 Hz, 2ch, Float32 on MOTU 16A / WASAPI,
        # or 44100/48000 Hz Int16/Float32 on Raspberry Pi).
        fmt = dev.preferredFormat()
        if fmt.sampleRate() <= 0 or not dev.isFormatSupported(fmt):
            fmt = QtMultimedia.QAudioFormat()
            fmt.setSampleRate(48000)
            fmt.setChannelCount(2)
            fmt.setSampleFormat(QtMultimedia.QAudioFormat.SampleFormat.Int16)

        self.sample_rate = fmt.sampleRate()
        self.mixer = DuetSynthMixer(sample_rate=self.sample_rate)
        self._stream.mixer = self.mixer
        self._stream.sample_rate = self.sample_rate
        self._stream.channels = fmt.channelCount()
        self._stream.sample_format = fmt.sampleFormat()

        self._sink = QtMultimedia.QAudioSink(dev, fmt, self)
        self._sink.setVolume(1.0)
        # Leave enough queued audio to survive an occasional slow GUI frame.
        self._sink.setBufferSize(max(self._sink.bufferSize(), int(self.sample_rate * self._stream.bytes_per_frame * 0.15)))
        self._io = self._sink.start()
        if self._io is None:
            self.status_message = f"Failed to open audio output: {dev.description()}"
            self.audio_error.emit(self.status_message)
            self._sink.deleteLater()
            self._sink = None
            return False

        self._pump_timer.start()
        self.status_message = (
            f"Audio active: {dev.description()} "
            f"({self.sample_rate} Hz, {fmt.channelCount()}ch, {fmt.sampleFormat().name})"
        )
        return True

    def _pump_audio(self) -> None:
        if self._sink is None or self._io is None:
            return
        bpf = self._stream.bytes_per_frame
        free_bytes = self._sink.bytesFree()
        # Catch up after a delayed timer callback; a single 2048-frame write
        # cannot refill a 150 ms device buffer at common sample rates.
        while free_bytes >= bpf:
            if not self._pending_pcm:
                chunk_bytes = (min(free_bytes, 2048 * bpf) // bpf) * bpf
                self._pending_pcm = self._stream.readData(chunk_bytes)
                if not self._pending_pcm:
                    break
            written = self._io.write(self._pending_pcm[:free_bytes])
            if written <= 0:
                break
            self._pending_pcm = self._pending_pcm[written:]
            free_bytes = self._sink.bytesFree()

    def close_sink(self) -> None:
        self._pump_timer.stop()
        self._pending_pcm = b""
        if self._sink is not None:
            self._sink.stop()
            self._sink.deleteLater()
            self._sink = None
        self._io = None

    def play_snapshot(self, project: Project, start_tick: int) -> bool:
        was_open = self._sink is not None
        if not self.ensure_sink_started():
            return False
        if was_open and self._sink is not None:
            self._sink.reset()
            self._io = self._sink.start()
        self._pending_pcm = b""
        self._stream.start_transport(project.clone_snapshot(), start_tick)
        # Immediately prime the buffer so audio starts without waiting for the first timer tick
        self._pump_audio()
        self._pump_audio()
        return True

    def pause_or_stop(self, retain_position: bool = True) -> int:
        pos = self._stream.stop_transport(retain_position=retain_position)
        if self._sink is not None:
            self._sink.reset()
            self._io = self._sink.start()
        self._pending_pcm = b""
        return pos

    def reset_both_voices(self) -> None:
        self._stream.stop_transport(retain_position=True)
        if self._sink is not None:
            self._sink.reset()
            self._io = self._sink.start()
        self._pending_pcm = b""

    def audition_beat(self, vid, sound):
        if not self.ensure_sink_started():
            return False, self.status_message
        with self._stream._lock:
            if (self.is_playing or vid in self.mixer.beats.active or self.mixer.voice(vid).is_active
                    or any(a.voice == vid for a in self._stream._live_actions)):
                return False, f"Voice {vid.value} is busy."
            self.mixer.beats.trigger(vid.value, sound.components, sound.speed)
        self._pump_audio()
        return True, f"Voice {vid.value} - approximate preview - {sound.duration_ms:.0f} ms"

    def send_live_actions(self, actions: List[EngineAction]) -> None:
        if not actions:
            return
        if not self.ensure_sink_started():
            return
        self._stream.queue_live_actions(actions)
        self._pump_audio()

    def stop_single_voice(self, voice_id: VoiceId) -> None:
        self._stream.stop_single_voice(voice_id)

    def update_mix(self, project: Project) -> None:
        self._stream.update_mix(project)

    def update_timeline(self, project: Project) -> None:
        if self.is_playing:
            self._stream.update_timeline(project.clone_snapshot())

    @property
    def is_playing(self) -> bool:
        return self._stream.playing

    @property
    def playhead_tick(self) -> int:
        return self._stream.playhead_tick

    @property
    def peaks(self) -> Tuple[float, float, bool]:
        return self.mixer.peak_a, self.mixer.peak_b, self.mixer.clipped
