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
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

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

    def play_snapshot(self, project: Project, start_tick: int) -> bool:
        if not self.connected:
            return False
        snap = project.clone_snapshot()
        plan = plan_hardware_performance(snap, start_tick, timing=self.timing)
        loop_plan = None
        if snap.loop.enabled and start_tick < snap.loop.end_tick:
            loop_plan = plan_hardware_performance(snap, snap.loop.start_tick, timing=self.timing)
        with self._lock:
            self._project = snap
            self._live = {VoiceId.A: None, VoiceId.B: None}
            self._loop_plan = loop_plan
            self._start_plan_locked(plan, start_tick, max(self._clock(), self._block_until))
            self._playing = True
        self._wake.set()
        return True

    def _start_plan_locked(self, plan: HardwarePlan, origin_tick: int, t0: float) -> None:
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
            end_tick = snap.loop.end_tick if (snap.loop.enabled and new_origin < snap.loop.end_tick) else None
            plan = plan_hardware_performance(snap, new_origin, end_tick=end_tick, timing=self.timing, include_initial=False)
            shift = snap.tick_to_seconds(new_origin - self._origin_tick)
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
            self._writes = []
            self._idx = 0
            self._live = {VoiceId.A: None, VoiceId.B: None}
            self._pending_live = []
            if was_playing and self.settings.reset_on_stop:
                self._clear_buffers_locked()
            if not retain_position:
                self._playhead_tick = 0
            return self._playhead_tick

    def reset_both_voices(self) -> None:
        """Panic: stop everything and reset both chips."""
        with self._lock:
            self._playing = False
            self._writes = []
            self._live = {VoiceId.A: None, VoiceId.B: None}
            self._pending_live = []
            self._silence_locked(only_if_speaking=False)

    def _clear_buffers_locked(self) -> None:
        """Stop: drop everything queued in both chips without resetting them.

        A reset (line or SCP "W") makes the chips announce "Ready"; SCP Clear
        Buffer does not. The sound a chip is already making finishes first.
        """
        now = self._clock()
        for vid, port in self._ports.items():
            try:
                port.write(CLEAR_BUFFER_COMMAND)  # type: ignore[attr-defined]
            except Exception as exc:
                self.hardware_log.emit(f"Voice {vid.value} clear failed: {exc}")
                continue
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
            self._write_locked(vid, payload, est)
            self._live[vid] = _LiveVoice(act.token, hold, int(preset.speed), act.pitch_hz, act.level, act.phrase_generation)
        elif live is None or act.phrase_generation != live.generation:
            return
        elif act.kind == "retune" and act.pitch_hz is not None:
            live.pitch_hz, live.level = act.pitch_hz, act.level
            payload, est = live_hold_payload(live.hold, live.speed, LIVE_HOLD_CHUNK_S * 1000.0, self.timing,
                                             pitch_hz=act.pitch_hz, level=act.level)
            self._write_locked(vid, payload, est)
        elif act.kind == "update_level":
            live.level = act.level
        elif act.kind == "release":
            payload, est = live_release_payload(
                live.token, live.speed, act.release_policy == ReleasePolicy.ARTICULATED_RELEASE, self.timing
            )
            if payload:
                self._write_locked(vid, payload, est)
            self._live[vid] = None
        elif act.kind == "stop_hard":
            self._live[vid] = None

    # ------------------------------------------------------------------ thread

    def _write_locked(self, vid: VoiceId, payload: bytes, est_s: float) -> None:
        port = self._ports.get(vid)
        if port is None or not payload:
            return
        now = self._clock()
        if now < self._block_until:
            time.sleep(self._block_until - now)
            now = self._clock()
        # The chip's FIFO is 64 bytes. If it already has a backlog, wait for the
        # buffer-half-full line to drop before adding more.
        if self._gpio is not None and self._chip_free_at[vid] - now > 0.3:
            deadline = now + 1.0
            while self._clock() < deadline and self._gpio.busy(vid):
                time.sleep(0.01)
        try:
            port.write(payload)  # type: ignore[attr-defined]
        except Exception as exc:
            self.hardware_log.emit(f"Voice {vid.value} write failed: {exc}")
            return
        start = max(now + 4 * BAUD_SECONDS_PER_BYTE, self._chip_free_at[vid])
        self._chip_free_at[vid] = start + est_s

    def _run(self) -> None:
        while self._running:
            finished = False
            with self._lock:
                if self._pending_live:
                    pending, self._pending_live = self._pending_live, []
                    for act in pending:
                        self._apply_live_locked(act)
                now = self._clock()
                next_due = now + 0.02
                if self._playing:
                    elapsed = now - self._t0
                    while self._idx < len(self._writes) and self._writes[self._idx].at_s <= elapsed:
                        w = self._writes[self._idx]
                        self._idx += 1
                        self._write_locked(w.voice, w.payload, w.est_duration_s)
                    if self._project is not None:
                        self._playhead_tick = self._origin_tick + self._project.seconds_to_tick(max(0.0, elapsed))
                    if elapsed >= self._end_s:
                        if self._loop_plan is not None and self._project is not None:
                            self._start_plan_locked(self._loop_plan, self._project.loop.start_tick, self._t0 + self._end_s)
                        else:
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
                        self._write_locked(vid, payload, est)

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
