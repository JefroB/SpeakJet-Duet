"""Standard MIDI File (SMF) import and export using Mido.

Import rules (per specification):
- Accepts synchronous Type 0 and Type 1 files with PPQ timing and one effective tempo & time signature.
- Rejects Type 2, SMPTE timing, changing tempo/meter, unmatched Note Ons/Offs, and zero-duration notes.
- Pairs repeated same-pitch Note Ons/Offs in FIFO order.
- Preserves PPQ, tempo, time signature, notes, velocities, CC7/11/64/120/121/123, and pitch bend.
- Produces a ConversionReport before applying.

Export rules:
- Writes a Type 1 MIDI file with a conductor track + Voice A track + Voice B track.
- Sorts same-tick CC/pitch-bend before Note Offs before Note Ons.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Deque, Dict, List, Optional, Tuple

import mido

from speakjet_duet.models.project import ControllerEvent, NoteEvent, Project, VoiceId

SUPPORTED_CCS = frozenset({7, 11, 64, 120, 121, 123})


@dataclass
class MidiImportReport:
    ok: bool = True
    file_path: str = ""
    midi_type: int = 1
    ppq: int = 960
    tempo_bpm: float = 120.0
    time_sig_numerator: int = 4
    time_sig_denominator: int = 4
    channels_found: List[int] = field(default_factory=list)  # 1..16
    channel_a: int = 1
    channel_b: int = 2
    notes_a_count: int = 0
    notes_b_count: int = 0
    controllers_a_count: int = 0
    controllers_b_count: int = 0
    unsupported_event_counts: Dict[str, int] = field(default_factory=dict)
    excess_channels: List[int] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def summary_text(self) -> str:
        lines = [
            f"File: {self.file_path}",
            f"Type {self.midi_type}, PPQ={self.ppq}, Tempo={self.tempo_bpm:.2f} BPM, Time Sig={self.time_sig_numerator}/{self.time_sig_denominator}",
            f"Channels found: {self.channels_found}",
            f"Mapped Voice A -> Ch {self.channel_a} ({self.notes_a_count} notes, {self.controllers_a_count} CCs)",
            f"Mapped Voice B -> Ch {self.channel_b} ({self.notes_b_count} notes, {self.controllers_b_count} CCs)",
        ]
        if self.excess_channels:
            lines.append(f"Other channels not imported: {self.excess_channels}")
        if self.unsupported_event_counts:
            lines.append(f"Unsupported events skipped: {self.unsupported_event_counts}")
        if self.warnings:
            lines.append("Warnings:\n  - " + "\n  - ".join(self.warnings))
        if self.errors:
            lines.append("Errors:\n  - " + "\n  - ".join(self.errors))
        return "\n".join(lines)


def inspect_and_import_midi(
    path: str | Path,
    channel_a: int = 1,
    channel_b: int = 2,
    allow_supported_subset: bool = True,
) -> Tuple[MidiImportReport, Optional[Project]]:
    """Inspect a Standard MIDI File, validate against spec rules, and build a Project if valid."""
    target = Path(path)
    report = MidiImportReport(file_path=str(target), channel_a=channel_a, channel_b=channel_b)

    try:
        mid = mido.MidiFile(str(target))
    except Exception as exc:
        report.ok = False
        report.errors.append(f"Could not parse MIDI file: {exc}")
        return report, None

    report.midi_type = mid.type
    if mid.type not in (0, 1):
        report.ok = False
        report.errors.append(f"Unsupported MIDI file type {mid.type}; only Type 0 and Type 1 are supported.")
        return report, None

    # SMPTE timing is signaled by negative ticks_per_beat in SMF (high bit set)
    if mid.ticks_per_beat <= 0 or (mid.ticks_per_beat & 0x8000):
        report.ok = False
        report.errors.append("SMPTE timecode MIDI files are not supported in version 1; use PPQ timing.")
        return report, None
    report.ppq = int(mid.ticks_per_beat)

    tempos: List[Tuple[int, int]] = []
    time_sigs: List[Tuple[int, int, int]] = []
    channels_seen: set[int] = set()

    # Collect absolute-tick events preserving (tick, track_idx, event_idx)
    raw_events: List[Tuple[int, int, int, mido.Message | mido.MetaMessage]] = []
    for t_idx, track in enumerate(mid.tracks):
        abs_tick = 0
        for e_idx, msg in enumerate(track):
            abs_tick += msg.time
            raw_events.append((abs_tick, t_idx, e_idx, msg))
            if msg.is_meta:
                if msg.type == "set_tempo":
                    tempos.append((abs_tick, msg.tempo))
                elif msg.type == "time_signature":
                    time_sigs.append((abs_tick, msg.numerator, msg.denominator))
            elif hasattr(msg, "channel"):
                channels_seen.add(msg.channel + 1)

    report.channels_found = sorted(channels_seen)

    # Reject changing tempo
    unique_tempos = []
    for tick, tempo_us in sorted(tempos):
        if not unique_tempos or unique_tempos[-1] != tempo_us:
            unique_tempos.append(tempo_us)
    if len(unique_tempos) > 1:
        report.ok = False
        report.errors.append(
            f"Changing tempo map detected ({len(unique_tempos)} distinct tempos). "
            "Version 1 requires a single effective tempo and will not silently flatten a tempo map."
        )
    elif len(unique_tempos) == 1:
        report.tempo_bpm = round(mido.tempo2bpm(unique_tempos[0]), 4)

    # Reject changing time signature
    unique_ts = []
    for tick, num, den in sorted(time_sigs):
        if not unique_ts or unique_ts[-1] != (num, den):
            unique_ts.append((num, den))
    if len(unique_ts) > 1:
        report.ok = False
        report.errors.append(
            f"Changing time signature detected ({unique_ts}). "
            "Version 1 requires a single effective time signature."
        )
    elif len(unique_ts) == 1:
        report.time_sig_numerator, report.time_sig_denominator = unique_ts[0]

    selected_channels = {channel_a, channel_b}
    report.excess_channels = [ch for ch in report.channels_found if ch not in selected_channels]

    # Track which (ch, pitch) have a same-tick Note On followed by Note Off with no earlier open note
    # Sort by (tick, track, event) first only for zero-duration detection, then apply canonical same-tick order
    # where Note Off precedes Note On for legitimate touching notes.
    def _sort_key(item: Tuple[int, int, int, mido.Message | mido.MetaMessage]) -> Tuple[int, int, int, int]:
        tick, t_idx, e_idx, msg = item
        if msg.is_meta:
            prio = -1
        elif msg.type in ("control_change", "pitchwheel"):
            prio = 0
        elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            prio = 1
        elif msg.type == "note_on":
            prio = 2
        else:
            prio = 3
        return (tick, prio, t_idx, e_idx)

    # First check raw track-order zero-duration pairs (Note On then Note Off at identical tick)
    for t_idx, track in enumerate(mid.tracks):
        abs_tick = 0
        open_at_tick: Dict[Tuple[int, int], int] = {}
        for msg in track:
            abs_tick += msg.time
            if msg.is_meta or not hasattr(msg, "channel"):
                continue
            ch = msg.channel + 1
            if ch not in selected_channels:
                continue
            if msg.type == "note_on" and msg.velocity > 0:
                open_at_tick[(ch, msg.note)] = abs_tick
            elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
                if open_at_tick.get((ch, msg.note)) == abs_tick:
                    report.ok = False
                    report.errors.append(
                        f"Zero-duration note pair on Ch {ch}, pitch {msg.note} at tick {abs_tick} (track {t_idx})."
                    )
                    del open_at_tick[(ch, msg.note)]
                else:
                    open_at_tick.pop((ch, msg.note), None)

    raw_events.sort(key=_sort_key)

    # Pair Note Ons / Note Offs using FIFO per (channel, pitch)
    open_notes: Dict[Tuple[int, int], Deque[Tuple[int, int, int]]] = defaultdict(deque)  # (start_tick, velocity, order_idx)
    notes_by_voice: Dict[VoiceId, List[NoteEvent]] = {VoiceId.A: [], VoiceId.B: []}
    ccs_by_voice: Dict[VoiceId, List[ControllerEvent]] = {VoiceId.A: [], VoiceId.B: []}
    order_seq = 0

    for tick, t_idx, e_idx, msg in raw_events:
        if msg.is_meta:
            continue
        if not hasattr(msg, "channel"):
            report.unsupported_event_counts[msg.type] = report.unsupported_event_counts.get(msg.type, 0) + 1
            continue

        ch = msg.channel + 1
        if ch not in selected_channels:
            continue
        voice = VoiceId.A if ch == channel_a else VoiceId.B

        if msg.type == "note_on" and msg.velocity > 0:
            order_seq += 1
            open_notes[(ch, msg.note)].append((tick, msg.velocity, order_seq))
        elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            q = open_notes[(ch, msg.note)]
            if not q:
                report.ok = False
                report.errors.append(
                    f"Unmatched Note Off on Ch {ch}, pitch {msg.note} at tick {tick} (track {t_idx})."
                )
                continue
            start_tick, velocity, ord_idx = q.popleft()
            dur = tick - start_tick
            if dur <= 0:
                report.ok = False
                report.errors.append(
                    f"Zero-duration note pair on Ch {ch}, pitch {msg.note} at tick {start_tick} (track {t_idx})."
                )
                continue
            notes_by_voice[voice].append(
                NoteEvent(
                    note_id=f"{voice.value}_{len(notes_by_voice[voice]) + 1}",
                    voice=voice,
                    pitch=msg.note,
                    start_tick=start_tick,
                    duration_tick=dur,
                    velocity=velocity,
                    order_index=ord_idx,
                )
            )
        elif msg.type == "control_change":
            if msg.control in SUPPORTED_CCS:
                order_seq += 1
                ccs_by_voice[voice].append(
                    ControllerEvent(
                        event_id=f"cc_{voice.value}_{len(ccs_by_voice[voice]) + 1}",
                        voice=voice,
                        tick=tick,
                        kind="cc",
                        control=msg.control,
                        value=msg.value,
                        order_index=order_seq,
                    )
                )
            else:
                key = f"cc_{msg.control}"
                report.unsupported_event_counts[key] = report.unsupported_event_counts.get(key, 0) + 1
        elif msg.type == "pitchwheel":
            order_seq += 1
            ccs_by_voice[voice].append(
                ControllerEvent(
                    event_id=f"pb_{voice.value}_{len(ccs_by_voice[voice]) + 1}",
                    voice=voice,
                    tick=tick,
                    kind="pitch_bend",
                    control=0,
                    value=msg.pitch,
                    order_index=order_seq,
                )
            )
        else:
            report.unsupported_event_counts[msg.type] = report.unsupported_event_counts.get(msg.type, 0) + 1

    # Check for any unmatched Note Ons left open
    for (ch, pitch), q in open_notes.items():
        while q:
            start_tick, _, _ = q.popleft()
            report.ok = False
            report.errors.append(f"Unmatched Note On on Ch {ch}, pitch {pitch} starting at tick {start_tick}.")

    if (report.excess_channels or report.unsupported_event_counts) and not allow_supported_subset:
        report.ok = False
        report.errors.append("File contains unsupported events or excess channels; confirm subset import to proceed.")

    if report.excess_channels:
        report.warnings.append(f"Excess MIDI channels ignored: {report.excess_channels}")
    if report.unsupported_event_counts:
        report.warnings.append(f"Unsupported MIDI events omitted: {report.unsupported_event_counts}")

    report.notes_a_count = len(notes_by_voice[VoiceId.A])
    report.notes_b_count = len(notes_by_voice[VoiceId.B])
    report.controllers_a_count = len(ccs_by_voice[VoiceId.A])
    report.controllers_b_count = len(ccs_by_voice[VoiceId.B])

    if not report.ok:
        return report, None

    proj = Project(
        name=target.stem,
        ppq=report.ppq,
        tempo_bpm=report.tempo_bpm,
        time_sig_numerator=report.time_sig_numerator,
        time_sig_denominator=report.time_sig_denominator,
    )
    proj.voice_a.midi_channel = channel_a
    proj.voice_b.midi_channel = channel_b
    proj.voice_a.notes = sorted(notes_by_voice[VoiceId.A], key=lambda n: (n.start_tick, n.order_index))
    proj.voice_b.notes = sorted(notes_by_voice[VoiceId.B], key=lambda n: (n.start_tick, n.order_index))
    proj.voice_a.controllers = sorted(ccs_by_voice[VoiceId.A], key=lambda c: (c.tick, c.order_index))
    proj.voice_b.controllers = sorted(ccs_by_voice[VoiceId.B], key=lambda c: (c.tick, c.order_index))
    return report, proj


def export_project_midi(project: Project, path: str | Path) -> Path:
    """Export project as a Type 1 Standard MIDI File (conductor + Voice A + Voice B)."""
    target = Path(path)
    if target.suffix.lower() not in (".mid", ".midi"):
        target = target.with_suffix(".mid")
    target.parent.mkdir(parents=True, exist_ok=True)

    mid = mido.MidiFile(type=1, ticks_per_beat=project.ppq)

    # Track 0: Conductor
    conductor = mido.MidiTrack()
    conductor.append(mido.MetaMessage("track_name", name=project.name, time=0))
    conductor.append(mido.MetaMessage("set_tempo", tempo=int(round(mido.bpm2tempo(project.tempo_bpm))), time=0))
    conductor.append(
        mido.MetaMessage(
            "time_signature",
            numerator=project.time_sig_numerator,
            denominator=project.time_sig_denominator,
            clocks_per_click=24,
            notated_32nd_notes_per_beat=8,
            time=0,
        )
    )
    conductor.append(mido.MetaMessage("end_of_track", time=0))
    mid.tracks.append(conductor)

    for voice_track, label in ((project.voice_a, "Voice A"), (project.voice_b, "Voice B")):
        tr = mido.MidiTrack()
        tr.append(mido.MetaMessage("track_name", name=label, time=0))
        ch0 = max(0, min(15, voice_track.midi_channel - 1))

        # Collect events with strict same-tick order: 0=CC/bend, 1=Note Off, 2=Note On
        ev_list: List[Tuple[int, int, int, mido.Message]] = []
        for c in voice_track.controllers:
            if c.kind == "cc":
                ev_list.append((c.tick, 0, c.order_index, mido.Message("control_change", channel=ch0, control=c.control, value=c.value, time=0)))
            elif c.kind == "pitch_bend":
                ev_list.append((c.tick, 0, c.order_index, mido.Message("pitchwheel", channel=ch0, pitch=c.value, time=0)))
        for n in voice_track.notes:
            ev_list.append((n.end_tick, 1, n.order_index, mido.Message("note_off", channel=ch0, note=n.pitch, velocity=0, time=0)))
            ev_list.append((n.start_tick, 2, n.order_index, mido.Message("note_on", channel=ch0, note=n.pitch, velocity=n.velocity, time=0)))

        ev_list.sort(key=lambda item: (item[0], item[1], item[2]))

        prev_tick = 0
        for abs_tick, _, _, msg in ev_list:
            delta = max(0, abs_tick - prev_tick)
            prev_tick = abs_tick
            tr.append(msg.copy(time=delta))
        tr.append(mido.MetaMessage("end_of_track", time=0))
        mid.tracks.append(tr)

    mid.save(str(target))
    return target
