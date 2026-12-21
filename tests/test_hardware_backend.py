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


def test_beats_audition_busy_and_stop(board, monkeypatch):
    from speakjet_duet.lyrics.beat_sounds import compile_sound
    player, ports, pin = board
    p = create_starter_project()
    for vid in VoiceId:
        p.set_role(vid, "beatbox")
    for row in p.active_pattern.rows:
        if row.sound == "K":
            row.hits.update((0, 1, 2))
    player.update_mix(p)
    hit = compile_sound("Fast P F")
    for vid in VoiceId:
        assert player.audition_beat(vid, hit)[0]
        assert not player.audition_beat(vid, hit)[0]
    time.sleep(.18)
    for port in ports.values():
        assert len(port.writes) == 1 and port.writes[0][1].endswith(bytes([7, 198, 186]))
    monkeypatch.setattr(player._gpio, "busy", lambda vid: vid == VoiceId.A)
    p.loop.end_tick = 480
    assert player.play_snapshot(p, 0)
    time.sleep(.65)
    assert len(ports["/dev/A"].writes) == 1
    assert len(ports["/dev/B"].writes) >= 5
    player.pause_or_stop()
    count = len(ports["/dev/B"].writes)
    time.sleep(.2)
    assert len(ports["/dev/B"].writes) == count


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


def test_hardware_live_edit_keeps_late_hit_and_original_loop(qapp):
    from speakjet_duet.hardware.player import HardwarePlayer
    from speakjet_duet.models.project import LoopRegion
    clock = [0.]
    player = HardwarePlayer(clock=lambda: clock[0])
    player._ports = {v: FakePort(v.value) for v in VoiceId}
    p = create_starter_project()
    p.tempo_bpm = 120
    p.set_role(VoiceId.B, "beatbox")
    p.voice_a.muted = True
    p.loop = LoopRegion(True, 0, 960)
    p.active_pattern.rows[3].hits.add(0)
    p.active_pattern.rows[2].hits.add(1)
    assert player.play_snapshot(p, 0)
    assert [w.at_s for w in player._writes] == pytest.approx([0, .159])
    clock[0] = .141
    player._idx = 1
    player._chip_free_at[VoiceId.B] = .169
    p.active_pattern.rows[0].hits.add(3)
    player.update_timeline(p)
    assert [player._t0 + w.at_s for w in player._writes] == pytest.approx([.159, .365])
    clock[0] = .495
    player._idx = len(player._writes)
    player.update_timeline(p)
    assert player._t0 + player._end_s == pytest.approx(.5)
    player.disconnect_board()


@pytest.mark.parametrize("audition", [False, True])
def test_stop_keeps_only_in_flight_effect_busy(qapp, audition):
    from speakjet_duet.hardware.player import HardwarePlayer
    from speakjet_duet.lyrics.beat_sounds import compile_sound

    now = [0.]
    player = HardwarePlayer(clock=lambda: now[0])
    vid = VoiceId.B
    port = FakePort("B")
    player._ports = {vid: port}
    song = create_starter_project()
    song.set_role(vid, "beatbox")
    song.active_pattern.add_row(vid, "A7 WOW").hits.add(0)
    player.update_mix(song)
    if audition:
        assert player.audition_beat(vid, compile_sound("A7 WOW"))[0]
    else:
        assert player.play_snapshot(song, 0)
    player._wake.wait = lambda _: setattr(player, "_running", False)
    player._running = True
    player._run()
    now[0] = .05
    player.pause_or_stop()
    assert port.writes[-1][1] == CLEAR_BUFFER_COMMAND
    now[0] = .40  # A7 lasts 600 ms, even though the queued WOW was cleared.
    assert not player.audition_beat(vid, compile_sound("K"))[0]
    now[0] = .62
    assert player.audition_beat(vid, compile_sound("K"))[0]


@pytest.mark.parametrize("busy_until", [.15, 2.0])
def test_busy_singer_never_holds_up_beat_port(qapp, monkeypatch, busy_until):
    from types import SimpleNamespace
    from speakjet_duet.hardware import player as driver

    song = create_starter_project()
    song.tempo_bpm = 120
    song.set_role(VoiceId.B, "beatbox")
    next(r for r in song.active_pattern.rows if r.sound == "K").hits.update([0, 1, 2])
    now = [0.]
    sent = {v: [] for v in VoiceId}
    player = driver.HardwarePlayer(clock=lambda: now[0])
    player._ports = {v: SimpleNamespace(write=lambda data, v=v: sent[v].append((now[0], data)))
                     for v in VoiceId}
    player._gpio = SimpleNamespace(busy=lambda v: v == VoiceId.A and now[0] < busy_until,
                                   set_led=lambda *_: None)
    player._chip_free_at[VoiceId.A] = .9
    assert player.play_snapshot(song, 0)

    def advance(seconds):
        now[0] += seconds + 1e-9
        if now[0] >= .31:
            player._running = False

    monkeypatch.setattr(driver, "time", SimpleNamespace(sleep=advance))
    player._wake.wait = advance
    player._running = True
    player._run()
    assert [t for t, _ in sent[VoiceId.B]] == pytest.approx([0., .115, .240], abs=1e-6)
    if busy_until < .31:
        assert len(sent[VoiceId.A]) == 1
        assert busy_until <= sent[VoiceId.A][0][0] <= busy_until + .021
    else:
        assert not sent[VoiceId.A]
        player.pause_or_stop()
        now[0] = 3.
        player._running = True
        player._run()
        assert [data for _, data in sent[VoiceId.A]] == [CLEAR_BUFFER_COMMAND]


def test_stalled_phrase_survives_loop_seam_until_fifo_frees(qapp):
    from types import SimpleNamespace
    from speakjet_duet.hardware.player import HardwarePlayer
    from speakjet_duet.hardware.planner import HardwarePlan, HardwareWrite

    now = [0.]
    sent = []
    player = HardwarePlayer(clock=lambda: now[0])
    player._ports = {VoiceId.A: SimpleNamespace(write=lambda data: sent.append((now[0], data)))}
    player._gpio = SimpleNamespace(busy=lambda _: now[0] < .55, set_led=lambda *_: None)
    song = create_starter_project()
    song.loop.enabled = True
    song.loop.start_tick = 0
    song.loop.end_tick = 960
    player._project = song
    player._loop_plan = HardwarePlan([], .5)
    player._start_plan_locked(HardwarePlan([
        HardwareWrite(.49, VoiceId.A, b"phrase", .1, "near seam")
    ], .5), 0, 0.)
    player._playing = True

    def advance(seconds):
        now[0] += seconds + 1e-9
        if now[0] >= .65:
            player._running = False

    player._wake.wait = advance
    player._running = True
    player._run()
    assert sent == [(pytest.approx(.55, abs=.021), b"phrase")]
    assert player._pending_phrases == {}


def test_stalled_phrase_timeout_starts_at_dispatch(qapp):
    from types import SimpleNamespace
    from speakjet_duet.hardware.player import HardwarePlayer, PHRASE_TIMEOUT_S
    from speakjet_duet.hardware.planner import HardwarePlan, HardwareWrite

    now = [2.]
    player = HardwarePlayer(clock=lambda: now[0])
    player._gpio = SimpleNamespace(busy=lambda _: True)
    player._start_plan_locked(HardwarePlan([
        HardwareWrite(.49, VoiceId.A, b"phrase", .1, "late dispatch")
    ], .5), 0, 1.)
    player._dispatch_locked(1., now[0])
    assert player._pending_phrases[VoiceId.A][1] == pytest.approx(now[0] + PHRASE_TIMEOUT_S)
    now[0] += PHRASE_TIMEOUT_S + .001
    player._dispatch_locked(1., now[0])
    assert player._pending_phrases == {}


@pytest.mark.parametrize("lead_s", [0.010, 0.025])
def test_overlap_fixture_four_hardware_passes_preserve_chip_time(qapp, lead_s):
    """Drive the actual dispatch loop with a virtual clock, including serial send-ahead."""
    from pathlib import Path
    from speakjet_duet.hardware.player import HardwarePlayer
    from speakjet_duet.models.project import load_project

    song = load_project(Path(__file__).resolve().parents[1] / "docs" / "Beats-Check.sjduet")
    song.active_pattern_id = next(p.id for p in song.patterns if p.name == "Overlap")
    song.loop.end_tick = song.active_pattern.steps * song.ppq // 4
    clock = [0.]
    def read_clock():
        clock[0] += 1e-9  # real clocks advance even on a zero-duration poll
        if clock[0] > 8.01:
            raise AssertionError("hardware worker failed to stop")
        return clock[0]

    player = HardwarePlayer(clock=read_clock)
    player.timing = HardwareTiming(lead_s=lead_s)
    ports = {v: FakePort(v.value) for v in VoiceId}
    player._ports = ports
    assert player.play_snapshot(song, 0)

    def advance(seconds):
        clock[0] += seconds + 1e-8
        if clock[0] >= 8.0:
            player._running = False

    player._wake.wait = advance
    player._running = True
    player._run()
    # First pass CH, K, Pistol. The 250 ms Pistol on step 16 leaves precisely
    # 125 ms on the next pass, skipping CH but allowing K right on step 2.
    assert [data[4:] for _, data in ports[VoiceId.A].writes] == [bytes([182])] + [bytes([194]), bytes([253])] * 4
    assert [data[4:] for _, data in ports[VoiceId.B].writes] == [bytes([198, 186]), bytes([194])] * 4
    player.disconnect_board()
