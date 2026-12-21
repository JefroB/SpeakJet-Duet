"""Real-time driver that sings a project on the A0 board's two SpeakJets.

One background thread owns both voice UARTs. It sends the planned phrase
writes on the beat, keeps live (keyboard) notes sustained by topping up the
held vowel, lights each voice's LED while its chip is speaking, clears both
chips' input buffers on Stop, and pulses the shared reset line on Reset Voices.

The public methods mirror the Software Preview player so the engine controller
can switch between them.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, replace
from typing import Callable, Dict, List, Optional

from speakjet_duet.engine.beats import project_events
from speakjet_duet.engine.articulation import EngineAction
from speakjet_duet.hardware.board import (
    DinMidiReader,
    HardwareSettings,
    PinctrlGpio,
    open_midi_port,
    open_speakjet_port,
)
from speakjet_duet.hardware.planner import (
    HardwarePlan,
    beat_component_seconds,
    beat_payload,
    HardwareTiming,
    HardwareWrite,
    live_attack_payload,
    live_hold_payload,
    live_release_payload,
    plan_hardware_performance,
)
from speakjet_duet.models.project import Project, ReleasePolicy, SyllableToken, VoiceId
from speakjet_duet.protocol.encoder import CLEAR_BUFFER_COMMAND, READY_COMMAND
from speakjet_duet.qt_compat import QtCore, Signal

LIVE_HOLD_CHUNK_S = 0.16  # how much held vowel to queue at a time for live notes
LIVE_TOPUP_MARGIN_S = 0.07  # top up when less than this is left in the chip
RESET_RECOVERY_S = 0.35  # chips ignore serial input while coming out of reset
PHRASE_TIMEOUT_S = 1.0  # upper limit on retries when the singing FIFO stays full
BAUD_SECONDS_PER_BYTE = 10.0 / 9600.0


@dataclass
class _LiveVoice:
    token: SyllableToken
    hold: str
    speed: int
    pitch_hz: int
    level: float
    generation: int


class HardwarePlayer(QtCore.QObject):
    transport_finished = Signal()
    din_midi_message = Signal(object)
    hardware_log = Signal(str)

    def __init__(
        self,
        parent=None,
        port_opener: Callable[[str], object] = open_speakjet_port,
        midi_opener: Callable[[str], object] = open_midi_port,
        gpio: Optional[PinctrlGpio] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(parent)
        self._port_opener = port_opener
        self._midi_opener = midi_opener
        self._gpio_override = gpio
        self._clock = clock

        self.settings = HardwareSettings()
        self.timing = HardwareTiming()
        self._ports: Dict[VoiceId, object] = {}
        self._gpio: Optional[PinctrlGpio] = None
        self._midi: Optional[DinMidiReader] = None
        self.status_message = "Board not connected"

        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._running = False

        # Transport
        self._project: Optional[Project] = None
        self._playing = False
        self._writes: List[HardwareWrite] = []
        self._pending_phrases: Dict[VoiceId, tuple[HardwareWrite, float]] = {}
        self._idx = 0
        self._t0 = 0.0
        self._origin_tick = 0
        self._end_s = 0.0
        self._loop_plan: Optional[HardwarePlan] = None
        self._playhead_tick = 0

        # Chip state
        self._chip_free_at: Dict[VoiceId, float] = {VoiceId.A: 0.0, VoiceId.B: 0.0}
        self._led_on: Dict[VoiceId, bool] = {VoiceId.A: False, VoiceId.B: False}
        self._live: Dict[VoiceId, Optional[_LiveVoice]] = {VoiceId.A: None, VoiceId.B: None}
        self._block_until = 0.0
        self._pending_live: List[EngineAction] = []
        self._auditions = {}
        self._beat_ends: Dict[VoiceId, list[float]] = {}

    # ------------------------------------------------------------------ connection

    @property
    def connected(self) -> bool:
        return bool(self._ports)

    def connect_board(self, settings: HardwareSettings) -> tuple[bool, str]:
        """Open the voice UARTs (and DIN MIDI / GPIO when configured). Returns (ok, message)."""
        self.disconnect_board()
        self.settings = settings
        self.timing = HardwareTiming(duration_scale=max(0.3, min(3.0, float(settings.duration_scale))))
        problems: List[str] = []
        ports: Dict[VoiceId, object] = {}
        for vid, dev in ((VoiceId.A, settings.voice_a_port), (VoiceId.B, settings.voice_b_port)):
            if not dev:
                problems.append(f"voice {vid.value}: no port selected")
                continue
            try:
                ports[vid] = self._port_opener(dev)
            except ImportError:
                self._close_ports(ports)
                msg = "pyserial is not installed. On the Pi run: sudo apt install python3-serial"
                self.status_message = msg
                return False, msg
            except Exception as exc:
                problems.append(f"voice {vid.value} ({dev}): {exc}")
        if not ports:
            msg = "Could not open either voice. " + "; ".join(problems)
            self.status_message = msg
            return False, msg

        gpio_note = "GPIO off"
        if settings.use_gpio:
            gpio = self._gpio_override or PinctrlGpio()
            try:
                gpio.setup()
                self._gpio = gpio
                gpio_note = "LEDs/reset on"
            except Exception as exc:
                problems.append(f"GPIO: {exc}")
                gpio_note = "GPIO unavailable"

        with self._lock:
            self._ports = ports
            self._beat_ends.clear()
            now = self._clock()
            self._chip_free_at = {VoiceId.A: now, VoiceId.B: now}

        midi_note = ""
        if settings.midi_port:
            try:
                port = self._midi_opener(settings.midi_port)
                self._midi = DinMidiReader(port, self.din_midi_message.emit, self.hardware_log.emit)
                self._midi.start()
                midi_note = f", DIN MIDI on {settings.midi_port}"
            except Exception as exc:
                problems.append(f"DIN MIDI ({settings.midi_port}): {exc}")

        self._running = True
        self._thread = threading.Thread(target=self._run, name="sjduet-hardware", daemon=True)
        self._thread.start()

        voices = ", ".join(f"{v.value}={getattr(settings, 'voice_' + v.value.lower() + '_port')}" for v in ports)
        msg = f"Board connected: voice {voices} ({gpio_note}{midi_note})."
        if problems:
            msg += " Problems: " + "; ".join(problems)
        self.status_message = msg
        return True, msg

    def disconnect_board(self) -> None:
        self.pause_or_stop(retain_position=True)
        self._running = False
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._wake.clear()
        if self._midi is not None:
            self._midi.close()
            self._midi = None
        if self._gpio is not None:
            self._gpio.close()
            self._gpio = None
        with self._lock:
            self._close_ports(self._ports)
            self._ports = {}
            self._led_on = {VoiceId.A: False, VoiceId.B: False}
        self.status_message = "Board not connected"

    @staticmethod
    def _close_ports(ports: Dict[VoiceId, object]) -> None:
        for p in ports.values():
            try:
                p.close()  # type: ignore[attr-defined]
            except Exception:
                pass

    def send_ready(self, voice: VoiceId) -> bool:
        with self._lock:
            port = self._ports.get(voice)
            if port is None:
                return False
            port.write(READY_COMMAND)  # type: ignore[attr-defined]
            self._chip_free_at[voice] = max(self._chip_free_at[voice], self._clock()) + 0.6
        return True

    # ------------------------------------------------------------------ transport

    @property
    def is_playing(self) -> bool:
        return self._playing

    @property
    def playhead_tick(self) -> int:
        return self._playhead_tick

    def update_mix(self, project: Project) -> None:
        with self._lock:
            self._project = project

    def audition_beat(self, vid, sound):
        with self._lock:
            if vid not in self._ports or self._project is None:
                return False, f"Voice {vid.value} is not connected. Check Setup."
            if (self._playing or self._live[vid] or vid in self._auditions
                    or any(a.voice == vid for a in self._pending_live)
                    or self._chip_free_at[vid] > self._clock()
                    or (self._gpio and self._gpio.busy(vid))):
                return False, f"Voice {vid.value} is busy."
            payload = beat_payload(self._project, vid, sound.payload)
            self._auditions[vid] = (payload, beat_component_seconds(self._project, vid, sound.components))
        self._wake.set()
        return True, f"Voice {vid.value} - board - estimated {sound.duration_ms:.0f} ms"

    def _busy_ms(self, origin):
        return {vid.value: max(0., (free - origin) * 1000) for vid, free in self._chip_free_at.items()}

    def play_snapshot(self, project: Project, start_tick: int) -> bool:
        if not self.connected:
            return False
        snap = project.clone_snapshot()
        plan = plan_hardware_performance(snap, start_tick, timing=self.timing, busy_ms=self._busy_ms(self._clock()))
        loop_plan = None
        if snap.loop.enabled and start_tick < snap.loop.end_tick:
            loop_plan = plan_hardware_performance(snap, snap.loop.start_tick, timing=self.timing)
        with self._lock:
            self._project = snap
            self._live = {VoiceId.A: None, VoiceId.B: None}
            self._auditions.clear()
            self._pending_live.clear()
            self._loop_plan = loop_plan
            self._start_plan_locked(plan, start_tick, max(self._clock(), self._block_until))
            self._playing = True
        self._wake.set()
        return True

    def _start_plan_locked(self, plan: HardwarePlan, origin_tick: int, t0: float,
                           *, preserve_pending: bool = False) -> None:
        # A loop seam resets the song clock, but a stalled chip may still accept
        # its final phrase before the absolute retry deadline expires.
        if not preserve_pending:
            self._pending_phrases.clear()
        self._writes = plan.writes
        self._idx = 0
        self._end_s = plan.end_s
        self._origin_tick = origin_tick
        self._t0 = t0
        self._playhead_tick = origin_tick

    def update_timeline(self, project: Project) -> None:
        """Re-plan the not-yet-sent part of the song after an edit, without restarting."""
        with self._lock:
            if not self._playing or self._project is None:
                self._project = project
                return
            snap = project.clone_snapshot()
            now = self._clock()
            # Plan from just past anything already sent (writes go out `lead_s` early).
            sent_until_s = max(0.0, now - self._t0) + self.timing.lead_s + 0.003
            new_origin = self._origin_tick + snap.seconds_to_tick(sent_until_s)
            end_tick = snap.loop.end_tick if snap.loop.enabled else snap.total_ticks()
            if new_origin >= end_tick:
                self._pending_phrases.clear()
                # The send-ahead horizon already covers the end. Keep this seam
                # instead of planning the remainder of the song past the loop.
                self._project = snap
                self._loop_plan = (plan_hardware_performance(snap, snap.loop.start_tick, timing=self.timing)
                                   if snap.loop.enabled else None)
                return
            shift = snap.tick_to_seconds(new_origin - self._origin_tick)
            busy = self._busy_ms(self._t0 + shift)
            waiting = []
            for write in self._writes[self._idx:]:
                if not write.beat or write.nominal_tick >= new_origin:
                    continue
                # A delayed, unsent hit belongs to an earlier column. Keep it
                # only while its row is still audible and still owns the step.
                events = project_events(snap, write.nominal_tick, write.nominal_tick + 1)
                for event in events:
                    if event.row_id == write.row_id and event.chip == write.voice.value:
                        at = max(0., write.at_s - shift)
                        onset = max(0., write.beat_onset_s - shift)
                        waiting.append(replace(write, at_s=at, beat_onset_s=onset,
                                               payload=beat_payload(snap, write.voice, event.payload),
                                               component_seconds=beat_component_seconds(snap, write.voice, event.components),
                                               est_duration_s=event.duration_ms / 1000))
                        busy[event.chip] = onset * 1000 + event.duration_ms
            plan = plan_hardware_performance(snap, new_origin, end_tick=end_tick, timing=self.timing,
                                             include_initial=False, busy_ms=busy)
            if waiting:
                plan.writes.extend(waiting)
                plan.writes.sort(key=lambda w: (w.at_s, w.voice.value))
            self._project = snap
            self._start_plan_locked(plan, new_origin, self._t0 + shift)
            self._playhead_tick = self._origin_tick
            if snap.loop.enabled:
                self._loop_plan = plan_hardware_performance(snap, snap.loop.start_tick, timing=self.timing)
            else:
                self._loop_plan = None
        self._wake.set()

    def pause_or_stop(self, retain_position: bool = True) -> int:
        with self._lock:
            was_playing = self._playing
            self._playing = False
            self._pending_phrases.clear()
            self._writes = []
            self._idx = 0
            self._live = {VoiceId.A: None, VoiceId.B: None}
            self._pending_live = []
            self._auditions.clear()
            if self.settings.reset_on_stop:
                self._clear_buffers_locked(beats_only=not was_playing)
            if not retain_position:
                self._playhead_tick = 0
            return self._playhead_tick

    def reset_both_voices(self) -> None:
        """Panic: stop everything and reset both chips."""
        with self._lock:
            self._playing = False
            self._pending_phrases.clear()
            self._writes = []
            self._live = {VoiceId.A: None, VoiceId.B: None}
            self._pending_live = []
            self._auditions.clear()
            self._silence_locked(only_if_speaking=False)

    def _clear_buffers_locked(self, *, beats_only: bool = False) -> None:
        """Stop: drop everything queued in both chips without resetting them.

        A reset (line or SCP "W") makes the chips announce "Ready"; SCP Clear
        Buffer does not. The sound a chip is already making finishes first.
        """
        now = self._clock()
        for vid, port in self._ports.items():
            remaining = next((end for end in self._beat_ends.get(vid, ()) if end > now), None)
            if beats_only and remaining is None:
                continue
            try:
                port.write(CLEAR_BUFFER_COMMAND)  # type: ignore[attr-defined]
            except Exception as exc:
                self.hardware_log.emit(f"Voice {vid.value} clear failed: {exc}")
                continue
            # Clear Buffer discards queued bytes, but a component already
            # playing (e.g. a 600 ms alarm) must finish before the next hit.
            if remaining is not None:
                self._beat_ends[vid] = [remaining]
                self._chip_free_at[vid] = remaining
            else:
                self._chip_free_at[vid] = min(self._chip_free_at[vid], now + 0.2)

    def _silence_locked(self, only_if_speaking: bool) -> None:
        now = self._clock()
        speaking = any(t > now + 0.05 for t in self._chip_free_at.values())
        if only_if_speaking and not speaking:
            return
        if self._gpio is None:
            return  # without GPIO the chips finish what they already have
        try:
            self._gpio.pulse_reset()
        except Exception as exc:
            self.hardware_log.emit(f"Reset line failed: {exc}")
            return
        self._beat_ends.clear()
        self._block_until = self._clock() + RESET_RECOVERY_S
        for v in (VoiceId.A, VoiceId.B):
            self._chip_free_at[v] = now

    # ------------------------------------------------------------------ live notes

    def send_live_actions(self, actions: List[EngineAction]) -> None:
        if not self.connected:
            return
        # Applied on the hardware thread so the GUI never waits on serial or GPIO.
        with self._lock:
            self._pending_live.extend(actions)
        self._wake.set()

    def _apply_live_locked(self, act: EngineAction) -> None:
        vid = act.voice
        project = self._project
        if project is None:
            return
        preset = project.track(vid).preset
        live = self._live[vid]
        if act.kind == "articulate" and act.token is not None and act.pitch_hz is not None:
            payload, est, hold = live_attack_payload(
                act.token, act.pitch_hz, act.level, preset, LIVE_HOLD_CHUNK_S * 1000.0, self.timing
            )
            self._write_live_locked(vid, payload, est)
            self._live[vid] = _LiveVoice(act.token, hold, int(preset.speed), act.pitch_hz, act.level, act.phrase_generation)
        elif live is None or act.phrase_generation != live.generation:
            return
        elif act.kind == "retune" and act.pitch_hz is not None:
            live.pitch_hz, live.level = act.pitch_hz, act.level
            payload, est = live_hold_payload(live.hold, live.speed, LIVE_HOLD_CHUNK_S * 1000.0, self.timing,
                                             pitch_hz=act.pitch_hz, level=act.level)
            self._write_live_locked(vid, payload, est)
        elif act.kind == "update_level":
            live.level = act.level
        elif act.kind == "release":
            payload, est = live_release_payload(
                live.token, live.speed, act.release_policy == ReleasePolicy.ARTICULATED_RELEASE, self.timing
            )
            if payload:
                self._write_live_locked(vid, payload, est)
            self._live[vid] = None
        elif act.kind == "stop_hard":
            self._live[vid] = None

    # ------------------------------------------------------------------ thread

    def _write_live_locked(self, vid: VoiceId, payload: bytes, est_s: float) -> None:
        # Live actions cannot be replayed after a newer key or generation.
        if self._gpio and self._chip_free_at[vid] - self._clock() > 0.3 and self._gpio.busy(vid):
            self.hardware_log.emit(f"Voice {vid.value} busy, skipped live write.")
            return
        self._write_locked(vid, payload, est_s)

    def _write_locked(self, vid: VoiceId, payload: bytes, est_s: float, *, beat=False,
                      planned_onset: Optional[float] = None, component_seconds: tuple[float, ...] = ()) -> None:
        port = self._ports.get(vid)
        if port is None or not payload:
            return
        now = self._clock()
        if now < self._block_until:
            time.sleep(self._block_until - now)
            now = self._clock()
        # Scheduled phrases check FIFO availability in _dispatch_locked.
        if beat:
            if (len(payload) > 64 or self._chip_free_at[vid] - now > self.timing.lead_s + .015
                    or (self._gpio and self._gpio.busy(vid))):
                self.hardware_log.emit(f"Voice {vid.value} busy, skipped beat.")
                return
        try:
            port.write(payload)  # type: ignore[attr-defined]
        except Exception as exc:
            self.hardware_log.emit(f"Voice {vid.value} write failed: {exc}")
            return
        start = max(now + 4 * BAUD_SECONDS_PER_BYTE, self._chip_free_at[vid])
        # Sending setup bytes early must never shorten the estimated acoustic
        # tail. A genuinely late send can still move the chip's free time out.
        if planned_onset is not None:
            start = max(start, planned_onset)
        self._chip_free_at[vid] = start + est_s
        if beat:
            ends = [t for t in self._beat_ends.get(vid, ()) if t > now]
            for duration in component_seconds:
                start += duration
                ends.append(start)
            self._beat_ends[vid] = ends

    def _dispatch_locked(self, elapsed: float, now: float) -> None:
        # Never sleep on a full singing FIFO. Retry once per worker iteration,
        # keeping at most one current phrase per chip, even across long stalls.
        while self._idx < len(self._writes) and self._writes[self._idx].at_s <= elapsed:
            w = self._writes[self._idx]
            self._idx += 1
            if w.beat:
                self._write_locked(w.voice, w.payload, w.est_duration_s, beat=True,
                                   planned_onset=self._t0 + w.beat_onset_s, component_seconds=w.component_seconds)
            else:
                if w.voice in self._pending_phrases:
                    self.hardware_log.emit(f"Voice {w.voice.value} busy, superseded pending phrase.")
                self._pending_phrases[w.voice] = (w, now + PHRASE_TIMEOUT_S)
        for vid, (w, deadline) in list(self._pending_phrases.items()):
            if now >= deadline:
                self.hardware_log.emit(f"Voice {vid.value} busy, skipped expired phrase.")
            elif self._gpio and self._gpio.busy(vid):
                continue
            else:
                self._write_locked(vid, w.payload, w.est_duration_s)
            del self._pending_phrases[vid]

    def _run(self) -> None:
        while self._running:
            finished = False
            with self._lock:
                for vid, (payload, durations) in self._auditions.items():
                    self._write_locked(vid, payload, sum(durations), beat=True, component_seconds=durations)
                self._auditions.clear()
                if self._pending_live:
                    pending, self._pending_live = self._pending_live, []
                    for act in pending:
                        self._apply_live_locked(act)
                now = self._clock()
                next_due = now + 0.02
                if self._playing:
                    elapsed = now - self._t0
                    self._dispatch_locked(elapsed, now)
                    if self._project is not None:
                        self._playhead_tick = self._origin_tick + self._project.seconds_to_tick(max(0.0, elapsed))
                    if elapsed >= self._end_s:
                        if self._loop_plan is not None and self._project is not None:
                            origin = self._t0 + self._end_s
                            start = self._project.loop.start_tick
                            if any(t.role == "beatbox" for t in (self._project.voice_a, self._project.voice_b)):
                                self._loop_plan = plan_hardware_performance(
                                    self._project, start, timing=self.timing, busy_ms=self._busy_ms(origin))
                            self._start_plan_locked(self._loop_plan, start, origin, preserve_pending=True)
                        else:
                            self._pending_phrases.clear()
                            self._playing = False
                            finished = True
                    if self._idx < len(self._writes):
                        next_due = min(next_due, self._t0 + self._writes[self._idx].at_s)
                    else:
                        next_due = min(next_due, self._t0 + self._end_s)

                # Keep live notes sounding.
                for vid, live in self._live.items():
                    if live is not None and self._chip_free_at[vid] - now < LIVE_TOPUP_MARGIN_S:
                        payload, est = live_hold_payload(live.hold, live.speed, LIVE_HOLD_CHUNK_S * 1000.0, self.timing)
                        self._write_live_locked(vid, payload, est)

                # Activity LEDs follow the estimated speaking state.
                if self._gpio is not None:
                    for vid in (VoiceId.A, VoiceId.B):
                        on = self._chip_free_at[vid] > now
                        if on != self._led_on[vid]:
                            self._led_on[vid] = on
                            self._gpio.set_led(vid, on)
            if finished:
                self.transport_finished.emit()
            delay = max(0.0, min(0.02, next_due - self._clock()))
            if delay > 0:
                self._wake.wait(delay)
                self._wake.clear()
