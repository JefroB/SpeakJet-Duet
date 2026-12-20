"""Timbre Bend (MSA 23) must audibly change the Software Preview, not just the hardware bytes."""

from __future__ import annotations

from speakjet_duet.audio.formant_synth import FormantVoiceRenderer
from speakjet_duet.models.project import SyllableToken, VoiceId, VoicePreset


def _renderer(bend: int, formant_shift: float = 1.0) -> FormantVoiceRenderer:
    r = FormantVoiceRenderer(VoiceId.A, sample_rate=22050)
    r.set_preset(VoicePreset(name="t", timbre_bend=bend, formant_shift=formant_shift))
    return r


def test_bend_default_is_neutral():
    assert abs(_renderer(5)._formant_scale() - 1.0) < 1e-9


def test_bend_range_is_audible_and_monotonic():
    scales = [_renderer(b)._formant_scale() for b in range(16)]
    assert all(b > a for a, b in zip(scales, scales[1:]))
    # Old mapping only moved formants ~4-8%; the full range must now span well over that.
    assert scales[0] < 0.85
    assert scales[15] > 1.35


def test_bend_not_swallowed_by_formant_shift_clamp():
    # Max preview formant trim plus max bend must still be brighter than trim alone.
    assert _renderer(15, 1.14)._formant_scale() > _renderer(5, 1.14)._formant_scale() * 1.2


def test_bend_changes_rendered_audio():
    tok = SyllableToken("t", "ee", "ee", nucleus=["IY"])
    outs = []
    for b in (0, 15):
        r = _renderer(b)
        r.start_phrase(tok, 131, 0.8, 1)
        outs.append(r.render_block(8000))
    diff = float(abs(outs[0] - outs[1]).mean())
    assert diff > 0.01
