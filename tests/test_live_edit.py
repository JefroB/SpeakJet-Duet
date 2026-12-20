"""Live score edits update the running audio event schedule."""

from speakjet_duet.audio.formant_synth import DuetSynthMixer
from speakjet_duet.audio.qt_output import _DuetsPCMStream
from speakjet_duet.lyrics.allophones import ALLOPHONES_BY_NAME
from speakjet_duet.models.project import NoteEvent, VoiceId, create_starter_project


def test_future_note_is_scheduled_without_transport_restart():
    project = create_starter_project()
    project.voice_a.notes = [NoteEvent("first", VoiceId.A, 48, 0, 960, 100, 0)]
    project.voice_b.notes = []
    stream = _DuetsPCMStream(DuetSynthMixer(sample_rate=22050), sample_rate=22050)
    stream.start_transport(project.clone_snapshot(), 0)
    stream.readData(1024 * stream.bytes_per_frame)
    frame_before = stream._frames_in_segment
    origin_before = stream._origin_tick

    project.voice_a.notes.append(NoteEvent("added", VoiceId.A, 52, 1920, 480, 100, 1))
    stream.update_timeline(project.clone_snapshot())

    assert stream.playing
    assert stream._frames_in_segment == frame_before
    assert stream._origin_tick == origin_before
    assert any(ev.note and ev.note.note_id == "added" for _, _, _, ev in stream._scheduled)
    for _ in range(30):
        stream.readData(2048 * stream.bytes_per_frame)
        if stream._eng_a.active_phrase and stream._eng_a.active_phrase.requested_note == 52:
            break
    assert stream._eng_a.active_phrase is not None
    assert stream._eng_a.active_phrase.requested_note == 52


def test_softened_preview_consonants_keep_distinct_noise_levels():
    phones = ALLOPHONES_BY_NAME
    assert phones["VV"].noise_level < phones["ZZ"].noise_level
    assert phones["HE"].noise_level < phones["FF"].noise_level
    assert phones["SE"].noise_level < phones["SH"].noise_level
