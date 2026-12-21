"""Performance engine controller uniting articulation, transport, software preview audio,
protocol simulation, and optional live USB/virtual MIDI input.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime
from typing import Deque, List, Optional, Tuple

from speakjet_duet.audio.qt_output import QtAudioPreviewPlayer
from speakjet_duet.engine.articulation import EngineAction, VoiceArticulationEngine
from speakjet_duet.hardware.board import HardwareSettings
from speakjet_duet.hardware.player import HardwarePlayer
from speakjet_duet.models.capabilities import BackendMode, CapabilityRegistry
from speakjet_duet.models.project import Project, VoiceId, LoopRegion
from speakjet_duet.lyrics.beat_sounds import compile_sound
from speakjet_duet.protocol.encoder import encode_finite_syllable
from speakjet_duet.protocol.simulator import SpeakJetProtocolSimulator
from speakjet_duet.qt_compat import QtCore, Signal


def list_midi_inputs() -> List[str]:
    """List available USB/virtual MIDI inputs via mido (optional python-rtmidi)."""
    try:
        import mido

        return list(mido.get_input_names())
    except Exception:
        return []


class PerformanceEngineController(QtCore.QObject):
    """Coordinates the two-voice articulation engines, audio preview, simulator, and MIDI input."""

    state_changed = Signal()
    log_appended = Signal(str)
    backend_blocked = Signal(str)

    def __init__(self, project: Project, parent=None) -> None:
        super().__init__(parent)
        self.project = project
        self.capabilities = CapabilityRegistry()
        self.backend_mode: BackendMode = BackendMode.SOFTWARE_PREVIEW

        self.engine_a = VoiceArticulationEngine(project.voice_a, project.tuning_a4_hz, live=True)
        self.engine_b = VoiceArticulationEngine(project.voice_b, project.tuning_a4_hz, live=True)

        self.sim_a = SpeakJetProtocolSimulator("A")
        self.sim_b = SpeakJetProtocolSimulator("B")

        self.audio_player = QtAudioPreviewPlayer(sample_rate=22050, seed=project.preview_noise_seed, parent=self)
        self.audio_player.transport_finished.connect(self._on_transport_finished)
        self.audio_player.audio_error.connect(self._on_audio_error)

        # Physical A0 board (two SpeakJets). Idle until connected from the Setup page.
        self.hw_player = HardwarePlayer(parent=self)
        self.hw_player.transport_finished.connect(self._on_transport_finished)
        self.hw_player.din_midi_message.connect(self._on_din_midi)
        self.hw_player.hardware_log.connect(self.log)

        self.pattern_loop: Optional[bool] = None
        self.generation = 0
        self.playhead_tick: int = 0
        self.logs: Deque[str] = deque(maxlen=500)
        self._midi_port = None
        self.midi_input_name: str = ""
        self._midi_poll_timer = QtCore.QTimer(self)
        self._midi_poll_timer.setInterval(8)
        self._midi_poll_timer.timeout.connect(self._poll_midi)

        self.log("Engine initialized in Software Preview — approximate SpeakJet sound (no hardware access).")

    def log(self, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        entry = f"[{ts}] {message}"
        self.logs.append(entry)
        self.log_appended.emit(entry)

    def set_project(self, project: Project) -> None:
        """Load a new project cleanly: stops playback and starts disarmed as required."""
        self.stop(retain_position=False)
        self.project = project
        self.engine_a = VoiceArticulationEngine(project.voice_a, project.tuning_a4_hz, live=True)
        self.engine_b = VoiceArticulationEngine(project.voice_b, project.tuning_a4_hz, live=True)
        self.engine_a.disarmed = True
        self.engine_b.disarmed = True
        self.audio_player.update_mix(project)
        self.hw_player.update_mix(project)
        self.log(f"Loaded project '{project.name}' (started disarmed for safety).")
        self.state_changed.emit()

    def sync_project_settings(self) -> None:
        self.engine_a.sync_from_track(self.project.voice_a, self.project.tuning_a4_hz)
        self.engine_b.sync_from_track(self.project.voice_b, self.project.tuning_a4_hz)
        snapshot = self.transport_project()
        self.player.update_mix(snapshot)
        self.player.update_timeline(snapshot)
        self.state_changed.emit()

    @property
    def player(self):
        """The active output: the A0 board in hardware mode, otherwise the software preview."""
        return self.hw_player if self.backend_mode.is_hardware else self.audio_player

    def connect_hardware(self, settings: HardwareSettings) -> bool:
        ok, msg = self.hw_player.connect_board(settings)
        self.log(msg)
        if ok:
            self.hw_player.update_mix(self.project)
        self.state_changed.emit()
        return ok

    def disconnect_hardware(self) -> None:
        if self.hw_player.connected:
            self.hw_player.disconnect_board()
            self.log("Board disconnected.")
            self.state_changed.emit()

    def set_backend_mode(self, mode: BackendMode) -> bool:
        """Change output mode: always stops and disarms first. Preserves project articulation modes."""
        self.stop(retain_position=True)
        self.engine_a.disarmed = True
        self.engine_b.disarmed = True
        if not mode.is_hardware:
            self.disconnect_hardware()
        self.backend_mode = mode
        self.log(f"Switched backend to {mode.display_label}. Voices disarmed.")
        self.state_changed.emit()
        return True

    def check_project_backend_compatibility(self) -> Tuple[bool, str]:
        for vid, tr in ((VoiceId.A, self.project.voice_a), (VoiceId.B, self.project.voice_b)):
            ok, reason = self.capabilities.supports_articulation(self.backend_mode, tr.articulation_mode.value)
            if not ok:
                return False, f"Voice {vid.value}: {reason}"
        return True, ""

    def arm_all(self, armed: bool = True) -> None:
        self.engine_a.disarmed = not armed
        self.engine_b.disarmed = not armed
        self.log("Voices armed." if armed else "Voices disarmed.")
        self.state_changed.emit()

    def transport_project(self):
        if self.pattern_loop is None:
            return self.project
        snap = self.project.clone_snapshot()
        snap.pattern_only = True
        snap.loop = LoopRegion(enabled=self.pattern_loop, start_tick=0, end_tick=snap.total_ticks())
        for voice in (snap.voice_a, snap.voice_b):
            voice.timeline_enabled = voice.role == "beatbox"
        return snap

    def audition_beat(self, vid, expression):
        vid = VoiceId(vid)
        try:
            sound = compile_sound(expression, self.project.beat_speeds[vid], self.project.effect_names)
        except ValueError as exc:
            return False, str(exc)
        engine = self.engine_a if vid == VoiceId.A else self.engine_b
        if self.is_playing or engine.active_phrase is not None:
            return False, f"Voice {vid.value} is busy. Stop playback or release the note."
        self.player.update_mix(self.project)
        return self.player.audition_beat(vid, sound)

    def play_pattern(self, loop):
        self.stop()
        self.pattern_loop = loop
        started = self._start_playback()
        if not started:
            self.pattern_loop = None
        return started

    def play(self) -> bool:
        if self.pattern_loop is not None:
            self.stop()
        return self._start_playback()

    def _start_playback(self) -> bool:
        ok, reason = self.check_project_backend_compatibility()
        if not ok:
            self.log(f"Playback blocked: {reason}")
            self.backend_blocked.emit(reason)
            return False

        if self.backend_mode.is_hardware and not self.hw_player.connected:
            msg = "The SpeakJet board isn't connected. Open the Setup page, pick the voice ports and press Connect."
            self.log(msg)
            self.backend_blocked.emit(msg)
            return False

        self.sync_project_settings()
        started = self.player.play_snapshot(self.transport_project(), self.playhead_tick if self.pattern_loop is None else 0)
        if started:
            self.log(f"Transport Play from tick {self.playhead_tick} ({self.backend_mode.display_label}).")
        self.state_changed.emit()
        return started

    def pause(self) -> None:
        self._halt(True)
        self.log(f"Transport Pause at tick {self.playhead_tick} (active audio aborted).")
        self.state_changed.emit()

    def _halt(self, retain_position):
        self.generation += 1
        pos = self.player.pause_or_stop(retain_position=retain_position)
        if self.pattern_loop is None or not retain_position:
            self.playhead_tick = pos
        self.pattern_loop = None

    def stop(self, retain_position: bool = True) -> None:
        self._halt(retain_position)
        self.log(f"Transport Stop (tick {self.playhead_tick}).")
        self.state_changed.emit()

    def return_to_start(self) -> None:
        was_playing = self.is_playing
        self.player.pause_or_stop(retain_position=False)
        self.playhead_tick = 0
        if was_playing:
            self.play()
        self.state_changed.emit()

    def seek(self, tick: int) -> None:
        tick = max(0, int(tick))
        was_playing = self.is_playing
        self.playhead_tick = tick
        if was_playing:
            self.pattern_loop = None
            self.player.play_snapshot(self.project, tick)
        self.state_changed.emit()

    def reset_both_voices(self) -> None:
        """Escape / Reset both voices: immediate recovery, preserves cursors, disarms."""
        self.generation += 1
        self.pattern_loop = None
        self.audio_player.reset_both_voices()
        if self.hw_player.connected:
            self.hw_player.reset_both_voices()
        self.engine_a.reset_recovery(disarm=True)
        self.engine_b.reset_recovery(disarm=True)
        self.sim_a.hard_reset()
        self.sim_b.hard_reset()
        self.log("Reset both voices: audio cleared, cursors preserved, voices disarmed.")
        self.state_changed.emit()

    def live_note_on(self, voice_id: VoiceId, pitch: int, velocity: int = 100, source_id: str = "ui") -> List[EngineAction]:
        """Handle live audition note on (rejected if voice is reserved by running timeline)."""
        if self.project.track(voice_id).role != "sing":
            return []
        if self.is_playing and self.project.track(voice_id).timeline_enabled:
            self.log(f"Live audition rejected on Voice {voice_id.value}: voice is reserved by timeline.")
            return []

        eng = self.engine_a if voice_id == VoiceId.A else self.engine_b
        if eng.disarmed:
            eng.disarmed = False  # Direct UI audition auto-arms when stopped
        self.sync_project_settings()
        actions = eng.note_on(pitch, velocity, source_id=source_id, channel=self.project.track(voice_id).midi_channel)
        self._dispatch_live_actions(voice_id, actions)
        self.state_changed.emit()
        return actions

    def live_note_off(self, voice_id: VoiceId, pitch: int, source_id: str = "ui") -> List[EngineAction]:
        eng = self.engine_a if voice_id == VoiceId.A else self.engine_b
        if self.project.track(voice_id).role != "sing":
            return []
        actions = eng.note_off(pitch, source_id=source_id, channel=self.project.track(voice_id).midi_channel)
        self._dispatch_live_actions(voice_id, actions)
        self.state_changed.emit()
        return actions

    def audition_syllable_token(self, voice_id: VoiceId, token_index: int, pitch: int = 48) -> None:
        """Audition a single compiled syllable in the Lyrics or Perform view."""
        tr = self.project.track(voice_id)
        if tr.role != "sing" or self.is_playing:
            return
        generation = self.generation
        if 0 <= token_index < len(tr.compiled_syllables):
            tok = tr.compiled_syllables[token_index]
        else:
            # No lyrics yet (e.g. auditioning a preset): sing a plain "ah" so the
            # voice character is still audible instead of silently doing nothing.
            from speakjet_duet.models.project import SyllableToken

            tok = SyllableToken("audition", "ah", "ah", nucleus=["AW"], duration_hint_ms=420)
            token_index = 0
        from speakjet_duet.models.pitch import resolve_pitch

        res = resolve_pitch(pitch, transpose=tr.transpose, tuning_a4_hz=self.project.tuning_a4_hz)
        hz = res.encoded_hz if res.supported and res.encoded_hz else 131
        self.player.update_mix(self.project)
        act = EngineAction(
            kind="articulate",
            voice=voice_id,
            phrase_generation=999999,
            pitch_hz=hz,
            requested_note=pitch,
            level=tr.preset.level,
            token=tok,
            token_index=token_index,
            release_policy=tr.release_policy,
        )
        player = self.player
        player.send_live_actions([act])
        QtCore.QTimer.singleShot(
            max(180, tok.duration_hint_ms + 120),
            lambda: generation == self.generation and player.send_live_actions(
                [EngineAction("release", voice_id, 999999, token=tok, release_policy=tr.release_policy)]
            ),
        )

    def _dispatch_live_actions(self, voice_id: VoiceId, actions: List[EngineAction]) -> None:
        if not actions:
            return
        if self.backend_mode == BackendMode.PROTOCOL_SIMULATION:
            sim = self.sim_a if voice_id == VoiceId.A else self.sim_b
            tr = self.project.track(voice_id)
            for act in actions:
                if act.kind == "articulate" and act.token is not None and act.pitch_hz is not None:
                    vol = int(round(act.level * 127))
                    tx = encode_finite_syllable(
                        act.token,
                        pitch_hz=act.pitch_hz,
                        volume=vol,
                        speed=tr.preset.speed,
                        timbre_bend=tr.preset.timbre_bend,
                    )
                    sim.enqueue(tx)
                    sim.step(10.0)
                elif act.kind == "stop_hard":
                    sim.cancel_pending()
        self.player.send_live_actions(actions)

    # --- Optional live USB/virtual MIDI input (mido + python-rtmidi) ---

    def open_midi_input(self, port_name: str) -> bool:
        self.close_midi_input()
        if not port_name:
            return True
        try:
            import mido

            self._midi_port = mido.open_input(port_name)
            self.midi_input_name = port_name
            self._midi_poll_timer.start()
            self.log(f"Opened MIDI input: {port_name}")
            self.state_changed.emit()
            return True
        except Exception as exc:
            self.log(f"Could not open MIDI input '{port_name}': {exc}")
            return False

    def close_midi_input(self) -> None:
        self._midi_poll_timer.stop()
        if self._midi_port is not None:
            try:
                self._midi_port.close()
            except Exception:
                pass
            self._midi_port = None
        self.midi_input_name = ""

    def _poll_midi(self) -> None:
        if self._midi_port is None:
            return
        try:
            for msg in self._midi_port.iter_pending():
                if not hasattr(msg, "channel"):
                    continue
                if msg.type == "note_on":
                    self._handle_midi(msg.channel + 1, "note_on" if msg.velocity > 0 else "note_off", msg.note, msg.velocity)
                elif msg.type == "note_off":
                    self._handle_midi(msg.channel + 1, "note_off", msg.note, 0)
                elif msg.type == "control_change":
                    self._handle_midi(msg.channel + 1, "control_change", msg.control, msg.value)
                elif msg.type == "pitchwheel":
                    self._handle_midi(msg.channel + 1, "pitch_bend", msg.pitch, 0)
        except Exception as exc:
            self.log(f"MIDI input error: {exc}")
            self.close_midi_input()

    def _on_din_midi(self, msg) -> None:
        """Message decoded from the board's 5-pin DIN input (see hardware.board.DinMidiReader)."""
        if msg.channel is None:
            return
        self._handle_midi(msg.channel, msg.kind, msg.data1, msg.data2)

    def _handle_midi(self, channel: int, kind: str, data1: int, data2: int) -> None:
        targets: List[VoiceId] = []
        if channel == self.project.voice_a.midi_channel:
            targets.append(VoiceId.A)
        if channel == self.project.voice_b.midi_channel:
            targets.append(VoiceId.B)
        for vid in targets:
            if self.project.track(vid).role != "sing":
                continue
            if kind == "note_on":
                self.live_note_on(vid, data1, data2, source_id="midi")
            elif kind == "note_off":
                self.live_note_off(vid, data1, source_id="midi")
            elif kind == "control_change":
                eng = self.engine_a if vid == VoiceId.A else self.engine_b
                self._dispatch_live_actions(vid, eng.control_change(data1, data2))
            elif kind == "pitch_bend":
                eng = self.engine_a if vid == VoiceId.A else self.engine_b
                self._dispatch_live_actions(vid, eng.pitch_bend(data1))

    def _on_transport_finished(self) -> None:
        if self.pattern_loop is None:
            self.playhead_tick = self.player.playhead_tick
        self.pattern_loop = None
        self.state_changed.emit()

    def _on_audio_error(self, msg: str) -> None:
        self.log(f"Audio error: {msg}")
        self.state_changed.emit()

    @property
    def is_playing(self) -> bool:
        return self.player.is_playing

    @property
    def current_playhead_tick(self) -> int:
        if self.player.is_playing:
            return self.player.playhead_tick
        return self.playhead_tick

    def shutdown(self) -> None:
        self.close_midi_input()
        self.hw_player.disconnect_board()
        self.audio_player.close_sink()
