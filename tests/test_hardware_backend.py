"""Hardware backend: phrase planning, the real-time board driver (with fake ports), and DIN MIDI routing."""

from __future__ import annotations

import threading
import time
from typing import List, Tuple

import pytest

from speakjet_duet.engine.articulation import EngineAction
from speakjet_duet.hardware.board import HardwareSettings, PinctrlGpio, list_board_serial_ports, suggest_settings
from speakjet_duet.hardware.planner import (
    HardwareTiming,
    PitchPoint,
    PlannedPhrase,
    build_phrase_payload,
    encode_held,
    hold_vowel_for,
    plan_hardware_performance,
)
from speakjet_duet.lyrics.allophones import ALLOPHONES_BY_NAME
from speakjet_duet.midi.wire_decoder import DecodedMidiMessage
from speakjet_duet.models.project import ArticulationMode, SyllableToken, VoiceId, VoicePreset, create_starter_project
from speakjet_duet.protocol.encoder import (
    CLEAR_BUFFER_COMMAND,
    MSA_PITCH,
    MSA_REPEAT,
    MSA_SPEED,
    TWO_BYTE_MSA_COMMANDS,
)


def _parse(payload: bytes) -> List[Tuple[str, int, int]]:
    """Split an MSA payload into (kind, a, b) units, failing on anything unexpected."""
    out = []
    i = 0
    while i < len(payload):
        b = payload[i]
        if b == MSA_REPEAT:
            out.append(("repeat", payload[i + 1], payload[i + 2]))
            i += 3
        elif b in TWO_BYTE_MSA_COMMANDS:
            out.append(("cmd", b, payload[i + 1]))
            i += 2
        else:
            assert 128 <= b <= 199, f"unexpected byte {b} in {payload.hex(' ')}"
            out.append(("allophone", b, 0))
            i += 1
    return out


def test_starter_song_plans_valid_timed_writes():
    proj = create_starter_project()
    plan = plan_hardware_performance(proj, 0)
    assert {w.voice for w in plan.writes} == {VoiceId.A, VoiceId.B}
    for w in plan.writes:
        units = _parse(w.payload)
        assert units[0][0] == "cmd"  # every phrase starts with its own header
        assert len(w.payload) <= 64  # fits the chip FIFO
    for vid in (VoiceId.A, VoiceId.B):
        ws = [w for w in plan.writes if w.voice == vid]
        for a, b in zip(ws, ws[1:]):
            assert a.at_s + a.est_duration_s <= b.at_s + 0.02, "phrases must not pile up in the chip"


def test_long_note_holds_vowel_with_repeat_and_short_note_speeds_up():
    tok = SyllableToken("t", "cat", "cat", onset=["KE"], nucleus=["AY"], ending=["TT"])
    preset = VoicePreset("p", speed=114)
    timing = HardwareTiming()
    long_ph = PlannedPhrase(VoiceId.A, 1, tok, 0.0, 2.0, [PitchPoint(0.0, 120, 0.8)])
    payload, _, est = build_phrase_payload(long_ph, preset, timing)
    held = sum(u[1] for u in _parse(payload) if u[0] == "repeat")
    assert held >= 20 and abs(est - 2.0) < 0.1

    short_ph = PlannedPhrase(VoiceId.A, 2, tok, 0.0, 0.12, [PitchPoint(0.0, 120, 0.8)])
    payload, _, est = build_phrase_payload(short_ph, preset, timing)
    speeds = [u[2] for u in _parse(payload) if u[0] == "cmd" and u[1] == MSA_SPEED]
    assert speeds and speeds[0] > 114


def test_legato_note_repitches_the_held_vowel():
    tok = SyllableToken("t", "oh", "oh", nucleus=["OW"])
    ph = PlannedPhrase(VoiceId.B, 1, tok, 0.0, 1.0, [PitchPoint(0.0, 110, 0.8), PitchPoint(0.5, 147, 0.8)])
    payload, _, _ = build_phrase_payload(ph, VoicePreset("p"), HardwareTiming())
    units = _parse(payload)
    pitches = [u[2] for u in units if u[0] == "cmd" and u[1] == MSA_PITCH]
    assert pitches == [110, 147]
    # Diphthong OW is held on OH and glides once at the very end.
    assert units[-1] == ("allophone", ALLOPHONES_BY_NAME["OW"].code, 0)


def test_hold_vowel_and_repeat_encoding():
    assert hold_vowel_for(["EY"]) == ("EH", ["EY"])
    assert hold_vowel_for(["IY"]) == ("IY", [])
    assert encode_held(128, 1) == bytes([128])
    assert encode_held(128, 17) == bytes([MSA_REPEAT, 15, 128, MSA_REPEAT, 2, 128])


def test_muted_voice_sends_nothing():
    proj = create_starter_project()
    proj.voice_b.muted = True
    plan = plan_hardware_performance(proj, 0)
    assert plan.writes and all(w.voice == VoiceId.A for w in plan.writes)


def test_port_detection_labels_pi400_uarts(tmp_path):
    dev = tmp_path / "dev"
    sys_tty = tmp_path / "sys"
    dev.mkdir()
    for name, addr in (("ttyAMA0", "fe201000.serial"), ("ttyAMA3", "fe201600.serial"), ("ttyAMA5", "fe201a00.serial")):
        (dev / name).touch()
        target = tmp_path / "devices" / addr
        target.mkdir(parents=True)
        (sys_tty / name).mkdir(parents=True)
        (sys_tty / name / "device").symlink_to(target)
    ports = list_board_serial_ports(str(dev), str(sys_tty))
    s = suggest_settings(ports)
    assert (s.voice_a_port, s.voice_b_port, s.midi_port) == (
        str(dev / "ttyAMA0"), str(dev / "ttyAMA5"), str(dev / "ttyAMA3"))
    assert "voice B" in ports[-1].label


def test_settings_round_trip_from_qsettings_strings():
    s = HardwareSettings.from_dict({"voice_b_port": "/dev/ttyAMA5", "use_gpio": "false", "duration_scale": "1.25"})
    assert s.voice_b_port == "/dev/ttyAMA5" and s.use_gpio is False and s.duration_scale == 1.25


# --------------------------------------------------------------------------- real-time driver


class FakePort:
    def __init__(self, device: str) -> None:
        self.device = device
        self.writes: List[Tuple[float, bytes]] = []
        self.lock = threading.Lock()

    def write(self, data: bytes) -> int:
        with self.lock:
            self.writes.append((time.monotonic(), bytes(data)))
        return len(data)

    def close(self) -> None:
        pass


class FakePinctrl:
    def __init__(self) -> None:
        self.calls: List[List[str]] = []

    def __call__(self, args: List[str]) -> str:
        self.calls.append(list(args))
        return f" {args[1]}: ip    pn | lo // GPIO"


@pytest.fixture
def board(qapp):
    from speakjet_duet.hardware.player import HardwarePlayer

    ports = {}

    def opener(dev):
        ports[dev] = FakePort(dev)
        return ports[dev]

    pin = FakePinctrl()
    player = HardwarePlayer(port_opener=opener, gpio=PinctrlGpio(runner=pin))
    ok, msg = player.connect_board(HardwareSettings(voice_a_port="/dev/A", voice_b_port="/dev/B"))
    assert ok, msg
    yield player, ports, pin
    player.disconnect_board()


def _all_bytes(port: FakePort) -> bytes:
    return b"".join(d for _, d in port.writes)


def test_player_sings_song_on_the_beat_and_lights_leds(board):
    player, ports, pin = board
    proj = create_starter_project()
    plan = plan_hardware_performance(proj, 0)
    t0 = time.monotonic()
    assert player.play_snapshot(proj, 0)
    time.sleep(0.9)
    a_writes = list(ports["/dev/A"].writes)
    b_writes = list(ports["/dev/B"].writes)
    assert a_writes and a_writes[0][1] == next(w.payload for w in plan.writes if w.voice == VoiceId.A)
    assert a_writes[0][0] - t0 < 0.08
    first_b = next(w for w in plan.writes if w.voice == VoiceId.B)
    assert b_writes and abs((b_writes[0][0] - t0) - first_b.at_s) < 0.08
    assert ["set", "22", "op", "dh"] in pin.calls  # voice A LED came on
    assert player.is_playing and player.playhead_tick > 0

    resets_before = sum(1 for c in pin.calls if c[:2] == ["set", "21"])
    player.pause_or_stop()
    assert not player.is_playing
    # Stop clears both chips' buffers over serial; the reset line (which makes
    # the chips announce "Ready") is left alone.
    assert ports["/dev/A"].writes[-1][1] == CLEAR_BUFFER_COMMAND
    assert ports["/dev/B"].writes[-1][1] == CLEAR_BUFFER_COMMAND
    assert sum(1 for c in pin.calls if c[:2] == ["set", "21"]) == resets_before

    player.reset_both_voices()  # Reset Voices / Esc still pulses the reset line
    assert ["set", "21", "op", "dh"] in pin.calls


def test_live_note_sustains_until_release(board):
    player, ports, _pin = board
    proj = create_starter_project()
    player.update_mix(proj)
    tok = SyllableToken("t", "la", "la", onset=["LE"], nucleus=["AW"], ending=["SE"])
    player.send_live_actions([EngineAction("articulate", VoiceId.A, 7, pitch_hz=130, level=0.8, token=tok)])
    time.sleep(0.7)
    n_writes = len(ports["/dev/A"].writes)
    assert n_writes >= 3, "held vowel must be topped up while the key is down"
    player.send_live_actions([EngineAction("release", VoiceId.A, 7, token=tok)])
    time.sleep(0.15)
    assert ports["/dev/A"].writes[-1][1] == bytes([ALLOPHONES_BY_NAME["SE"].code])
    count = len(ports["/dev/A"].writes)
    time.sleep(0.3)
    assert len(ports["/dev/A"].writes) == count, "no more top-ups after release"


def test_controller_routes_din_midi_to_the_board(qapp):
    from speakjet_duet.engine.controller import PerformanceEngineController
    from speakjet_duet.models.capabilities import BackendMode

    proj = create_starter_project()
    proj.voice_a.articulation_mode = ArticulationMode.EVERY_NOTE
    ctl = PerformanceEngineController(proj)
    ports = {}

    def opener(dev):
        ports[dev] = FakePort(dev)
        return ports[dev]

    ctl.hw_player._port_opener = opener
    ctl.set_backend_mode(BackendMode.HARDWARE_FINITE)
    assert ctl.connect_hardware(HardwareSettings(voice_a_port="/dev/A", voice_b_port="/dev/B", use_gpio=False))
    ctl.arm_all(True)
    ctl._on_din_midi(DecodedMidiMessage("note_on", channel=proj.voice_a.midi_channel, data1=48, data2=100))
    time.sleep(0.25)
    first = _all_bytes(ports["/dev/A"])
    assert first and _parse(first)
    ctl._on_din_midi(DecodedMidiMessage("note_off", channel=proj.voice_a.midi_channel, data1=48, data2=0))
    ctl.shutdown()


def test_note_stress_and_slow_consonants_reach_the_chip():
    from speakjet_duet.models.project import NoteEvent, Project

    proj = create_starter_project()
    first = proj.voice_a.notes[0]  # "we"
    first.tone, first.consonant_speed = "stress", "slow"
    # Modifiers survive save/load.
    again = NoteEvent.from_dict(first.to_dict())
    assert (again.tone, again.consonant_speed) == ("stress", "slow")
    assert "tone" not in proj.voice_a.notes[1].to_dict()  # defaults stay out of the file

    plan = plan_hardware_performance(proj, 0)
    payload = next(w.payload for w in plan.writes if w.voice == VoiceId.A)
    ww, iy = ALLOPHONES_BY_NAME["WW"].code, ALLOPHONES_BY_NAME["IY"].code
    assert bytes((8, ww)) in payload  # Slow before the onset consonant
    assert bytes((14, iy)) in payload  # Stress on the vowel's attack
    # Other notes are untouched (_parse rejects modifier bytes).
    for p in [w.payload for w in plan.writes if w.voice == VoiceId.A][1:]:
        _parse(p)

    first.consonant_speed = "fast"
    fast = next(w for w in plan_hardware_performance(proj, 0).writes if w.voice == VoiceId.A)
    assert bytes((7, ww)) in fast.payload
