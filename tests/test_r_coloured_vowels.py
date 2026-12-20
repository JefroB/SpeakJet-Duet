"""R-coloured diphthongs (IYRR, EYRR, AWRR, OWRR) hold the vowel and glide into /r/ late.

Regression for "shears" sung as "sh-irrrrz": the preview glided to /r/ in ~180 ms and held
the /r/ for the rest of the note.
"""

from speakjet_duet.audio.formant_synth import FormantVoiceRenderer
from speakjet_duet.models.project import ReleasePolicy, SyllableToken, VoiceId

SR = 22050
BLOCK = int(0.01 * SR)


def _token(onset, nucleus, ending):
    return SyllableToken("t", "w", "w", onset=onset, nucleus=nucleus, ending=ending)


def _f3_trace(token, note_s, expected):
    r = FormantVoiceRenderer(VoiceId.B, sample_rate=SR)
    n = int(note_s * SR)
    r.start_phrase(token, 110, 0.85, 1, expected_duration_samples=n if expected else None)
    trace = []
    for _ in range(n // BLOCK):
        r.render_block(BLOCK)
        trace.append((r._stage, r._cur_f3))
    r.release(ReleasePolicy.ARTICULATED_RELEASE, generation=1)
    for _ in range(40):
        r.render_block(BLOCK)
        trace.append((r._stage, r._cur_f3))
    return trace


def test_shears_holds_ee_for_most_of_the_note():
    trace = _f3_trace(_token(["SH"], ["IYRR"], ["ZZ"]), 0.70, expected=True)
    nucleus = [f3 for stage, f3 in trace if stage == "nucleus"]
    # /ee/ has a high F3 (2.75 kHz at the default preset); /r/ pulls it under ~2.2 kHz.
    ee_frames = sum(1 for f3 in nucleus if f3 > 2650)
    assert ee_frames >= 0.6 * len(nucleus)
    # ...and the /r/ is still reached before the Z.
    assert min(nucleus) < 2200


def test_unknown_length_holds_vowel_then_glides_on_release():
    trace = _f3_trace(_token(["SH"], ["IYRR"], ["ZZ"]), 0.70, expected=False)
    held = trace[: int(0.70 * SR) // BLOCK]
    assert all(stage == "nucleus" for stage, _ in held[10:])
    assert held[-1][1] > 2650  # still /ee/ at note-off
    after = trace[len(held):]
    stages = [stage for stage, _ in after]
    # Release glides into /r/ first, then plays the Z coda.
    assert stages[0] == "nucleus"
    assert "ending" in stages
    r_part = [f3 for stage, f3 in after if stage == "nucleus"]
    assert min(r_part) < 2300


def test_here_without_coda_glides_before_note_end():
    trace = _f3_trace(_token(["HE"], ["IYRR"], []), 0.70, expected=True)
    in_note = trace[: int(0.70 * SR) // BLOCK]
    assert in_note[len(in_note) // 2][1] > 2650
    assert min(f3 for _, f3 in in_note) < 2200


def test_other_diphthongs_keep_early_glide():
    trace = _f3_trace(_token(["MM"], ["EYIY"], ["ED"]), 0.70, expected=True)
    nucleus = [f3 for stage, f3 in trace if stage == "nucleus"]
    # EYIY still reaches its /ee/ target early in the note.
    assert max(nucleus[:25]) > 2750
