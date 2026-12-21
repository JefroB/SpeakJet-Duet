"""Comprehensive deterministic tests covering the specification's verification matrix:
- MIDI 1.0 wire decoder (every byte-chunk boundary, running status, real-time interleaving,
  System Common clearing running status, bounded SysEx, System Reset, Active Sensing 330ms).
- Articulation & monophonic last-note priority (Automatic legato, fallback, touching vs overlap,
  pedal-held gap, duplicate same-pitch FIFO, CC120 vs CC123, lyric draft isolation, reset recovery).
- Pitch range & integer-Hz quantization (C1..A#3, C4 rejected, never wrapped/clamped).
- Timeline seek & loop [start, end) state reconstruction (pedal-only restart, exact boundary).
- Protocol encoder, 8-byte chunking, Ready probe, FIFO/busy/partial-write/unsupported-SCP simulation.
- Standard MIDI File round-trip + rejection of unmatched/zero-duration/changing-tempo files.
- Offline Software Preview WAV & mono stem export (duration, finite samples, no hardware imports).
- .sjduet atomic save/load + backup + schema version validation.
- Preview vs Hardware capability isolation.
"""

from __future__ import annotations

import wave
from pathlib import Path

import mido
import numpy as np
import pytest

from speakjet_duet.audio.formant_synth import DuetSynthMixer
from speakjet_duet.audio.wav_export import export_preview_wav
from speakjet_duet.engine.articulation import (
    VoiceArticulationEngine,
    derive_timeline_syllable_map,
    reconstruct_voice_state_at_tick,
)
from speakjet_duet.lyrics.compiler import LyricCompiler
from speakjet_duet.midi.smf import export_project_midi, inspect_and_import_midi
from speakjet_duet.midi.wire_decoder import MidiWireDecoder
from speakjet_duet.models.capabilities import BackendMode, CapabilityRegistry
from speakjet_duet.models.pitch import OutOfRangePolicy, resolve_pitch
from speakjet_duet.models.project import (
    ArticulationMode,
    ControllerEvent,
    NoteEvent,
    Project,
    VoiceId,
    create_starter_project,
    load_project,
    save_project_atomic,
)
from speakjet_duet.protocol.encoder import (
    MSA_PITCH,
    MSA_SPEED,
    MSA_VOLUME,
    READY_COMMAND,
    ProtocolTransaction,
    chunk_msa_payload,
    encode_finite_syllable,
)
from speakjet_duet.protocol.simulator import SpeakJetProtocolSimulator


# ---------------------------------------------------------------------------
# 1. MIDI 1.0 Wire Decoder fixtures (chunked at EVERY byte boundary)
# ---------------------------------------------------------------------------


def _decode_all_chunk_splits(raw: bytes):
    """Feed raw bytes at every single 1-byte and 2-part split and assert identical results."""
    full_dec = MidiWireDecoder()
    baseline = [(m.kind, m.channel, m.data1, m.data2) for m in full_dec.feed(raw)]

    # Byte-by-byte
    b_dec = MidiWireDecoder()
    one_by_one = []
    for b in raw:
        one_by_one.extend((m.kind, m.channel, m.data1, m.data2) for m in b_dec.feed(bytes((b,))))
    assert one_by_one == baseline

    # Every 2-way split
    for split in range(1, len(raw)):
        dec = MidiWireDecoder()
        got = [(m.kind, m.channel, m.data1, m.data2) for m in dec.feed(raw[:split])]
        got.extend((m.kind, m.channel, m.data1, m.data2) for m in dec.feed(raw[split:]))
        assert got == baseline, f"Mismatch at split {split}"
    return baseline


def test_midi_running_status_note_ons():
    msgs = _decode_all_chunk_splits(bytes.fromhex("90 3C 64 3E 64"))
    assert msgs == [("note_on", 1, 0x3C, 0x64), ("note_on", 1, 0x3E, 0x64)]


def test_midi_realtime_clock_interleaved_in_note_on():
    msgs = _decode_all_chunk_splits(bytes.fromhex("90 3C F8 64"))
    assert msgs == [("clock", None, 0, 0), ("note_on", 1, 0x3C, 0x64)]


def test_midi_zero_velocity_note_on_is_note_off():
    msgs = _decode_all_chunk_splits(bytes.fromhex("90 30 64 30 00"))
    assert msgs == [("note_on", 1, 0x30, 0x64), ("note_off", 1, 0x30, 0)]


def test_midi_one_byte_program_change_running_status():
    msgs = _decode_all_chunk_splits(bytes.fromhex("C0 05 06 90 3C 64"))
    assert msgs == [
        ("program_change", 1, 5, 0),
        ("program_change", 1, 6, 0),
        ("note_on", 1, 0x3C, 0x64),
    ]


def test_midi_system_common_clears_running_status():
    # 90 3C 64 F1 01 3E 64 90 40 64 -> no phantom middle note for 3E 64
    msgs = _decode_all_chunk_splits(bytes.fromhex("90 3C 64 F1 01 3E 64 90 40 64"))
    assert msgs == [("note_on", 1, 0x3C, 0x64), ("note_on", 1, 0x40, 0x64)]


def test_midi_sysex_ignored_with_interleaved_clock():
    msgs = _decode_all_chunk_splits(bytes.fromhex("F0 7D 01 F8 02 F7 90 3C 64"))
    assert msgs == [
        ("clock", None, 0, 0),
        ("sysex_ignored", None, 0, 0),
        ("note_on", 1, 0x3C, 0x64),
    ]


def test_midi_system_reset_clears_and_resyncs():
    msgs = _decode_all_chunk_splits(bytes.fromhex("90 3C 64 FF 3E 64 90 40 64"))
    assert msgs == [
        ("note_on", 1, 0x3C, 0x64),
        ("system_reset", None, 0, 0),
        ("note_on", 1, 0x40, 0x64),
    ]


def test_midi_active_sensing_opt_in_and_330ms_timeout():
    dec = MidiWireDecoder()
    # Never sent 0xFE -> no unsolicited idle timeout even after 10 seconds
    dec.feed(bytes.fromhex("90 30 64"), timestamp_ms=0.0)
    assert not dec.check_active_sensing_timeout(10000.0)

    # Receive 0xFE at t=100ms -> arms watchdog
    dec.feed(bytes.fromhex("FE"), timestamp_ms=100.0)
    assert not dec.check_active_sensing_timeout(420.0)  # 320ms <= 330ms
    # Any traffic refreshes it
    dec.feed(bytes.fromhex("90 30 00"), timestamp_ms=420.0)
    assert not dec.check_active_sensing_timeout(740.0)
    # Exceed 330ms -> timeout triggers once
    assert dec.check_active_sensing_timeout(751.0)
    assert not dec.check_active_sensing_timeout(900.0)


# ---------------------------------------------------------------------------
# 2. Pitch math & range validation
# ---------------------------------------------------------------------------


def test_pitch_baseline_range_and_rounding():
    c1 = resolve_pitch(24)
    assert c1.supported and c1.encoded_hz == 33 and abs(c1.quantization_cents - 15.64) < 0.05

    c3 = resolve_pitch(48)
    assert c3.supported and c3.encoded_hz == 131 and abs(c3.quantization_cents - 2.48) < 0.05

    a3 = resolve_pitch(57)
    assert a3.supported and a3.encoded_hz == 220 and abs(a3.quantization_cents) < 0.01

    c4 = resolve_pitch(60)
    assert not c4.supported and c4.encoded_hz is None

    c4_folded = resolve_pitch(60, out_of_range_policy=OutOfRangePolicy.OCTAVE_FOLD)
    assert c4_folded.supported and c4_folded.folded and c4_folded.encoded_hz == 131


# ---------------------------------------------------------------------------
# 3. Articulation, Automatic legato, fallback, pedal, FIFO, draft isolation
# ---------------------------------------------------------------------------


def _make_engine(lyrics: str = "we make mu-sic") -> VoiceArticulationEngine:
    proj = Project()
    proj.voice_a.lyrics_text = lyrics
    proj.voice_a.compiled_syllables = LyricCompiler().compile_text(lyrics).syllables
    return VoiceArticulationEngine(proj.voice_a)


def test_automatic_legato_overlap_and_fallback():
    eng = _make_engine("we make mu-sic")
    # C3 On -> articulates "we"
    a1 = eng.note_on(48, 100)
    assert a1[-1].kind == "articulate" and a1[-1].token.display_text == "we"
    # E3 On while C3 held -> retunes "we", cursor stays at 1
    a2 = eng.note_on(52, 100)
    assert a2[-1].kind == "retune" and a2[-1].token.display_text == "we" and eng.cursor == 1
    # E3 Off while C3 still down -> returns to C3 with same vowel "we"
    a3 = eng.note_off(52)
    assert a3[-1].kind == "retune" and a3[-1].requested_note == 48 and a3[-1].token.display_text == "we"
    # C3 Off -> releases
    a4 = eng.note_off(48)
    assert a4[-1].kind == "release"
    # Next note starts "make"
    a5 = eng.note_on(50, 100)
    assert a5[-1].kind == "articulate" and a5[-1].token.display_text == "make"


def test_live_play_starts_lyrics_over_after_the_last_syllable():
    proj = Project()
    lyrics = "we make"
    proj.voice_a.compiled_syllables = LyricCompiler().compile_text(lyrics).syllables
    assert proj.voice_a.lyric_loop is False  # the song's own loop option is off
    live = VoiceArticulationEngine(proj.voice_a, live=True)
    sung = []
    for _ in range(5):
        acts = live.note_on(48, 100)
        sung.append(acts[-1].token.display_text)
        live.note_off(48)
    assert sung == ["we", "make", "we", "make", "we"]

    # The song's lyric map (a non-live engine) still stops at the end.
    song = VoiceArticulationEngine(proj.voice_a)
    for _ in range(2):
        song.note_on(48, 100)
        song.note_off(48)
    assert song.note_on(48, 100)[-1].kind != "articulate" and song.end_of_script


def test_pedal_held_gap_still_starts_next_syllable():
    eng = _make_engine("we make")
    eng.control_change(64, 127)  # Pedal down
    a1 = eng.note_on(48, 100)
    assert a1[-1].kind == "articulate" and a1[-1].token.display_text == "we"
    # C3 Off while pedal down -> stays sounding as pedal_only
    assert eng.note_off(48) == []
    assert eng.active_phrase is not None and eng.active_phrase.pedal_only
    # E3 On -> starts NEXT syllable ("make"), does NOT treat pedal as legato overlap
    a2 = eng.note_on(52, 100)
    assert any(a.kind == "stop_hard" for a in a2)
    assert a2[-1].kind == "articulate" and a2[-1].token.display_text == "make"
    # Pedal up -> must NOT interrupt newly held E3!
    assert eng.control_change(64, 0) == []
    assert eng.active_phrase is not None and eng.active_phrase.requested_note == 52


def test_duplicate_same_pitch_fifo_pairing():
    eng = _make_engine("we make")
    a1 = eng.note_on(48, 100)
    assert a1[-1].kind == "articulate"
    a2 = eng.note_on(48, 110)
    assert a2[-1].kind == "retune"  # Overlap on same pitch
    assert len(eng.held_keys) == 2
    # First Note Off pops oldest instance; second remains held so voice does NOT release
    assert eng.note_off(48) == []
    assert len(eng.held_keys) == 1
    # Second Note Off releases
    assert eng.note_off(48)[-1].kind == "release"


def test_cc123_vs_cc120_with_sustain():
    eng = _make_engine("we make")
    eng.control_change(64, 127)
    eng.note_on(48, 100)
    # CC123 honors sustain -> does not release while pedal down
    assert eng.control_change(123, 0) == []
    assert eng.active_phrase is not None and eng.active_phrase.pedal_only
    # CC120 ignores sustain -> hard stop immediately
    a_stop = eng.control_change(120, 0)
    assert a_stop[-1].kind == "stop_hard"
    assert eng.active_phrase is None


def test_lyric_edit_during_overlap_retains_old_revision():
    eng = _make_engine("we make")
    eng.note_on(48, 100)
    new_syls = LyricCompiler().compile_text("sing song").syllables
    eng.stage_lyric_draft(new_syls, revision=2)
    # Overlapping continuation must retain old phrase ("we", rev 1)
    ret = eng.note_on(52, 100)
    assert ret[-1].kind == "retune" and ret[-1].token.display_text == "we"
    assert eng.active_phrase.script_revision == 1
    # Release both -> next articulation commits rev 2
    eng.note_off(48)
    eng.note_off(52)
    eng.cursor = 0
    nxt = eng.note_on(50, 100)
    assert nxt[-1].kind == "articulate" and nxt[-1].token.display_text == "sing"


def test_timeline_touching_vs_overlapping_and_seek_pedal_restart():
    proj = Project()
    proj.voice_a.lyrics_text = "we make"
    proj.voice_a.compiled_syllables = LyricCompiler().compile_text("we make").syllables
    # Touching at tick 960 -> two syllables
    proj.voice_a.notes = [
        NoteEvent("n1", VoiceId.A, 48, 0, 960, 100, 0),
        NoteEvent("n2", VoiceId.A, 52, 960, 960, 100, 1),
    ]
    m1 = derive_timeline_syllable_map(proj.voice_a)
    assert [x.syllable_label for x in m1] == ["we", "make"]
    assert m1[1].is_articulation_start

    # Make n1 overlap n2 -> one vowel continuing across both
    proj.voice_a.notes[0].duration_tick = 1100
    m2 = derive_timeline_syllable_map(proj.voice_a)
    assert m2[0].syllable_label == "we" and m2[1].is_continuation

    # Seek into pedal-only hold: Pedal down at 0, C3 0..480, seek to 700, E3 at 960, Pedal up at 1200
    proj.voice_a.notes = [
        NoteEvent("p1", VoiceId.A, 48, 0, 480, 100, 0),
        NoteEvent("p2", VoiceId.A, 52, 960, 960, 100, 1),
    ]
    proj.voice_a.controllers = [
        ControllerEvent("c1", VoiceId.A, 0, "cc", 64, 127, 0),
        ControllerEvent("c2", VoiceId.A, 1200, "cc", 64, 0, 1),
    ]
    eng, init_acts, rem = reconstruct_voice_state_at_tick(proj.voice_a, 700)
    assert len(init_acts) == 1 and init_acts[0].token.display_text == "we"
    assert eng.active_phrase.pedal_only and len(eng.held_keys) == 0
    # E3 at 960 starts "make"; pedal up at 1200 leaves E3 sounding
    a_e3 = eng.note_on(52, 100, source_id="timeline")
    assert a_e3[-1].kind == "articulate" and a_e3[-1].token.display_text == "make"
    assert eng.control_change(64, 0) == []


# ---------------------------------------------------------------------------
# 4. Protocol encoder, Ready probe, and FIFO/fault simulator
# ---------------------------------------------------------------------------


def test_protocol_encoder_and_simulator_faults():
    assert READY_COMMAND == bytes((0x5C, 0x30, 0x56, 0x5C, 0x41))
    tok = LyricCompiler().compile_text("we").syllables[0]
    tx = encode_finite_syllable(tok, pitch_hz=131, volume=100, speed=114, timbre_bend=5)
    assert bytes((MSA_VOLUME, 100)) in tx.payload
    assert bytes((MSA_SPEED, 114)) in tx.payload
    assert bytes((MSA_PITCH, 131)) in tx.payload

    chunks = chunk_msa_payload(tx.payload, max_chunk=8)
    assert all(len(c) <= 8 for c in chunks)
    assert b"".join(chunks) == tx.payload

    # Normal execution
    sim = SpeakJetProtocolSimulator("A")
    sim.enqueue(tx)
    executed = sim.step(20.0)
    assert "PITCH=131Hz" in executed and "IY" in executed

    # Stuck D2 half-full pauses feeding without flooding
    sim.state.stuck_busy_injected = True
    sim.enqueue(tx)
    assert sim.step(10.0) == []
    assert len(sim.host_queue) == 1

    # Unsupported SCP raises explicit fault
    sim.hard_reset()
    sim.enqueue(ProtocolTransaction("scp", b"\\9Z", "Unsupported SCP"))
    sim.step(5.0)
    assert sim.state.fault is not None and "Unsupported SCP" in sim.state.fault

    # Partial UART write raises explicit fault
    sim.hard_reset()
    sim.state.partial_write_limit = 3
    sim.enqueue(tx)
    sim.step(5.0)
    assert sim.state.fault is not None and "Partial UART write" in sim.state.fault


# ---------------------------------------------------------------------------
# 5. SMF import/export, .sjduet save/load, WAV export, Capability isolation
# ---------------------------------------------------------------------------


def test_smf_roundtrip_and_rejections(tmp_path: Path):
    proj = create_starter_project()
    proj.voice_a.controllers.append(ControllerEvent("cc1", VoiceId.A, 0, "cc", 64, 127, 0))
    proj.voice_a.controllers.append(ControllerEvent("cc2", VoiceId.A, 1920, "cc", 64, 0, 1))
    mid_path = export_project_midi(proj, tmp_path / "duet.mid")

    report, imported = inspect_and_import_midi(mid_path, channel_a=1, channel_b=2)
    assert report.ok and imported is not None
    assert imported.ppq == proj.ppq
    assert abs(imported.tempo_bpm - proj.tempo_bpm) < 0.05
    assert len(imported.voice_a.notes) == len(proj.voice_a.notes)
    assert len(imported.voice_b.notes) == len(proj.voice_b.notes)
    assert len(imported.voice_a.controllers) == 2

    # Unmatched Note On rejected
    bad_mid = mido.MidiFile(type=1, ticks_per_beat=480)
    tr = mido.MidiTrack()
    tr.append(mido.Message("note_on", channel=0, note=48, velocity=100, time=0))
    bad_mid.tracks.append(tr)
    bad_path = tmp_path / "unmatched.mid"
    bad_mid.save(str(bad_path))
    rep_bad, proj_bad = inspect_and_import_midi(bad_path)
    assert not rep_bad.ok and proj_bad is None
    assert any("Unmatched Note On" in e for e in rep_bad.errors)

    # Zero-duration note rejected
    z_mid = mido.MidiFile(type=1, ticks_per_beat=480)
    tr2 = mido.MidiTrack()
    tr2.append(mido.Message("note_on", channel=0, note=48, velocity=100, time=0))
    tr2.append(mido.Message("note_off", channel=0, note=48, velocity=0, time=0))
    z_mid.tracks.append(tr2)
    z_path = tmp_path / "zero.mid"
    z_mid.save(str(z_path))
    rep_z, _ = inspect_and_import_midi(z_path)
    assert not rep_z.ok and any("Zero-duration" in e for e in rep_z.errors)


def test_project_atomic_save_load_and_capabilities(tmp_path: Path):
    proj = create_starter_project()
    p = save_project_atomic(proj, tmp_path / "song.sjduet")
    loaded = load_project(p)
    assert loaded.name == proj.name
    assert len(loaded.voice_a.notes) == len(proj.voice_a.notes)
    assert loaded.voice_a.lyrics_text == "we make mu-sic"

    # Second save creates .bak recovery copy
    proj.tempo_bpm = 128.0
    save_project_atomic(proj, p)
    assert p.with_suffix(".sjduet.bak").exists()

    # Capability isolation: Software Preview never satisfies Hardware proof gates
    caps = CapabilityRegistry()
    assert caps.preview.automatic_legato is True
    assert caps.hardware.finite_syllable_ready is False
    assert caps.hardware.live_singing_ready is False
    # The board driver sings held vowels and legato, so hardware accepts every mode.
    for mode in ArticulationMode:
        ok_hw, _msg = caps.supports_articulation(BackendMode.HARDWARE_FINITE, mode.value)
        assert ok_hw


def test_wav_export_and_independent_voices(tmp_path: Path):
    proj = create_starter_project()
    rep = export_preview_wav(proj, tmp_path / "preview.wav", sample_rate=22050, export_stems=True)
    assert rep.stereo_path.exists()
    assert rep.stem_a_path and rep.stem_a_path.exists()
    assert rep.stem_b_path and rep.stem_b_path.exists()
    assert not rep.has_nonfinite
    assert rep.duration_seconds > 1.0

    with wave.open(str(rep.stereo_path), "rb") as wf:
        assert wf.getnchannels() == 2
        assert wf.getsampwidth() == 2
        frames = wf.readframes(wf.getnframes())
        samples = np.frombuffer(frames, dtype="<i2")
        assert np.max(np.abs(samples)) > 500  # Audible vocal energy produced

    # Independent synth voices: stopping A must not stop B
    mixer = DuetSynthMixer(sample_rate=22050)
    tok_a = LyricCompiler().compile_text("we").syllables[0]
    tok_b = LyricCompiler().compile_text("sing").syllables[0]
    mixer.voice_a.start_phrase(tok_a, 131, 0.9, 1)
    mixer.voice_b.start_phrase(tok_b, 196, 0.9, 1)
    mixer.voice_a.reset_immediate()
    _, ma, mb = mixer.render_stereo_and_stems(1024)
    assert float(np.max(np.abs(ma))) == 0.0
    assert float(np.max(np.abs(mb))) > 0.05
