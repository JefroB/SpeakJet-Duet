"""Approximate SpeakJet-style cascade formant vocal synthesizer for Software Preview.

Uses a Klatt-style cascade vocal tract (F1 -> F2 -> F3 -> F4) for crisp, intelligible
English vowels and diphthongs, combined with dedicated nasal attenuation, plosive
closure-plus-burst envelopes, and bandpass fricative noise shaping.

NOTE: This produces approximate robot vocals for composition and lyric validation.
It does not claim cycle-accurate emulation or identical physical SpeakJet chip timbre.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np

from speakjet_duet.audio.beat_preview import BeatPreview

from speakjet_duet import RENDERER_VERSION
from speakjet_duet.lyrics.allophones import ALLOPHONES_BY_NAME, AllophoneSpec
from speakjet_duet.models.project import ReleasePolicy, SyllableToken, VoiceId, VoicePreset

_scipy_lfilter = None
_scipy_checked = False


def _get_lfilter():
    global _scipy_lfilter, _scipy_checked
    if not _scipy_checked:
        _scipy_checked = True
        try:
            from scipy.signal import lfilter

            _scipy_lfilter = lfilter
        except ImportError:
            _scipy_lfilter = None
    return _scipy_lfilter


@dataclass
class _ResonatorState:
    y1: float = 0.0
    y2: float = 0.0


def _cascade_resonator(
    x: np.ndarray,
    freq_hz: float,
    bw_hz: float,
    sample_rate: int,
    state: _ResonatorState,
) -> np.ndarray:
    """Klatt-style 2-pole resonator normalized to unity DC gain (1 - a1 - a2).

    In a cascade (F1 -> F2 -> F3 -> F4), unity-DC resonators preserve exact relative
    formant heights and deep inter-formant valleys required for intelligible vowels.
    """
    f = max(80.0, min(sample_rate * 0.44, freq_hz))
    bw = max(35.0, min(1600.0, bw_hz))
    r = math.exp(-math.pi * bw / sample_rate)
    c_cos = math.cos(2.0 * math.pi * f / sample_rate)
    a1 = 2.0 * r * c_cos
    a2 = -(r * r)
    b0 = 1.0 - a1 - a2  # Unity DC gain

    lfilter_fn = _get_lfilter()
    if lfilter_fn is not None:
        # Direct-form II / I equivalence via zi
        zi = np.array([a1 * state.y1 + a2 * state.y2, a2 * state.y1], dtype=np.float64)
        y, _ = lfilter_fn([b0], [1.0, -a1, -a2], x, zi=zi)
        if len(y) >= 2:
            state.y2 = float(y[-2])
            state.y1 = float(y[-1])
        elif len(y) == 1:
            state.y2 = state.y1
            state.y1 = float(y[-1])
        return y

    n = len(x)
    y = np.empty(n, dtype=np.float64)
    y1 = state.y1
    y2 = state.y2
    bx = x * b0
    for i in range(n):
        yn = bx[i] + a1 * y1 + a2 * y2
        y[i] = yn
        y2 = y1
        y1 = yn
    state.y1 = y1
    state.y2 = y2
    return y


def _bandpass_noise(
    x: np.ndarray,
    center_hz: float,
    bw_hz: float,
    sample_rate: int,
    state: _ResonatorState,
) -> np.ndarray:
    """Peak-normalized 2-pole bandpass resonator for fricative and plosive burst shaping."""
    f = max(250.0, min(sample_rate * 0.45, center_hz))
    bw = max(120.0, min(3500.0, bw_hz))
    r = math.exp(-math.pi * bw / sample_rate)
    w0 = 2.0 * math.pi * f / sample_rate
    a1 = 2.0 * r * math.cos(w0)
    a2 = -(r * r)
    # Peak gain normalization at center frequency
    b0 = (1.0 - r) * math.sqrt(max(0.05, 1.0 + r * r - 2.0 * r * math.cos(2.0 * w0)))

    lfilter_fn = _get_lfilter()
    if lfilter_fn is not None:
        zi = np.array([a1 * state.y1 + a2 * state.y2, a2 * state.y1], dtype=np.float64)
        y, _ = lfilter_fn([b0], [1.0, -a1, -a2], x, zi=zi)
        if len(y) >= 2:
            state.y2 = float(y[-2])
            state.y1 = float(y[-1])
        elif len(y) == 1:
            state.y2 = state.y1
            state.y1 = float(y[-1])
        return y

    n = len(x)
    y = np.empty(n, dtype=np.float64)
    y1 = state.y1
    y2 = state.y2
    bx = x * b0
    for i in range(n):
        yn = bx[i] + a1 * y1 + a2 * y2
        y[i] = yn
        y2 = y1
        y1 = yn
    state.y1 = y1
    state.y2 = y2
    return y


# R-coloured diphthongs whose glide target is the /r/ off-glide. Sung, the vowel is
# held and the /r/ arrives only at the end ("sheee-rz", not "sh-irrrrz").
_LATE_GLIDE_NUCLEI = frozenset({"IYRR", "EYRR", "AWRR", "OWRR"})


class FormantVoiceRenderer:
    """Independent monophonic cascade-formant vocal renderer for one SpeakJet Duet voice."""

    def __init__(
        self,
        voice_id: VoiceId,
        sample_rate: int = 48000,
        seed: int = 20261203,
    ) -> None:
        self.voice_id = voice_id
        self.sample_rate = sample_rate
        self._rng = np.random.default_rng(seed + (0 if voice_id == VoiceId.A else 7919))
        self.preset = VoicePreset(name="Default")

        # Synthesis oscillator & cascade vocal tract states (preserved across blocks & legato)
        self._phase: float = 0.0
        self._prev_glottal: float = 0.0
        self._vib_phase: float = 0.0
        self._r1 = _ResonatorState()
        self._r2 = _ResonatorState()
        self._r3 = _ResonatorState()
        self._r4 = _ResonatorState()
        self._r_noise = _ResonatorState()
        self._hp_x1: float = 0.0
        self._hp_y1: float = 0.0

        # Active phrase envelope & allophone timeline
        self._active: bool = False
        self._stage: str = "idle"
        self._generation: int = 0
        self._current_pitch_hz: float = 131.0
        self._target_pitch_hz: float = 131.0
        self._current_level: float = 0.0
        self._target_level: float = 0.0
        # Per-note SpeakJet modifiers, approximated: Fast/Slow scale consonant
        # lengths like the chip (1/2, 1 1/2); Stress/Relax brighten/darken a little.
        self._cons_factor: float = 1.0
        self._tone_mult: float = 1.0
        self._env: float = 0.0

        self._onset_specs: List[AllophoneSpec] = []
        self._nucleus_specs: List[AllophoneSpec] = []
        self._ending_specs: List[AllophoneSpec] = []
        self._segment_idx: int = 0
        self._segment_samples_left: int = 0
        self._segment_total_samples: int = 1
        self._nucleus_elapsed_samples: int = 0
        self._release_samples_left: int = 0
        # Late off-glide for R-coloured vowels: nucleus sample where the glide starts
        # (None = hold until release) and a release deferred until the glide lands.
        self._late_glide_start: Optional[int] = None
        self._deferred_release: Optional[ReleasePolicy] = None

        # Smoothed formant frequencies & bandwidths
        self._cur_f1: float = 500.0
        self._cur_f2: float = 1500.0
        self._cur_f3: float = 2500.0

    @property
    def is_active(self) -> bool:
        return self._active

    def set_preset(self, preset: VoicePreset) -> None:
        self.preset = preset

    def _lookup_specs(self, names: List[str]) -> List[AllophoneSpec]:
        out = []
        for n in names:
            spec = ALLOPHONES_BY_NAME.get(n.upper())
            if spec is not None:
                out.append(spec)
        return out

    def _duration_samples(self, spec: AllophoneSpec) -> int:
        speed_scale = 114.0 / max(40.0, float(self.preset.speed))
        # Give consonants enough articulation clarity while staying snappy
        base_ms = float(spec.duration_ms)
        if spec.category == "plosive":
            base_ms = 55.0
        elif spec.category in ("fricative", "affricate"):
            base_ms = max(45.0, float(spec.duration_ms))
        elif spec.category in ("nasal", "liquid"):
            base_ms = 75.0
        if spec.category not in ("vowel", "diphthong"):
            base_ms *= self._cons_factor
        ms = max(30.0 * min(1.0, self._cons_factor), base_ms * speed_scale)
        return max(32, int(round((ms / 1000.0) * self.sample_rate)))

    def start_phrase(
        self,
        token: SyllableToken,
        pitch_hz: int,
        level: float,
        generation: int,
        expected_duration_samples: Optional[int] = None,
    ) -> None:
        self._generation = generation
        self._target_pitch_hz = float(max(32, min(255, pitch_hz)))
        if not self._active:
            self._current_pitch_hz = self._target_pitch_hz
        self._target_level = max(0.0, min(1.0, float(level)))
        self._cons_factor = {"fast": 0.5, "slow": 1.5}.get(getattr(token, "consonant_speed", "normal"), 1.0)
        self._tone_mult = {"stress": 1.04, "relax": 0.96}.get(getattr(token, "tone", "normal"), 1.0)
        self._onset_specs = self._lookup_specs(token.onset)
        self._nucleus_specs = self._lookup_specs(token.nucleus) or [ALLOPHONES_BY_NAME["AX"]]
        self._ending_specs = self._lookup_specs(token.ending)
        self._nucleus_elapsed_samples = 0
        self._ending_already_triggered = False
        self._auto_ending_at_sample: Optional[int] = None
        self._late_glide_start = None
        self._deferred_release = None
        onset_total = sum(self._duration_samples(s) for s in self._onset_specs)
        if expected_duration_samples is not None and self._ending_specs:
            ending_total = sum(self._duration_samples(s) for s in self._ending_specs)
            # Trigger coda consonants just before note end (leaving at least 40% for vowel)
            min_vowel = max(int(0.06 * self.sample_rate), int(expected_duration_samples * 0.40))
            coda_start = max(min_vowel, expected_duration_samples - onset_total - ending_total)
            if coda_start < expected_duration_samples - onset_total:
                self._auto_ending_at_sample = coda_start
        if expected_duration_samples is not None and self._has_late_glide():
            # Nucleus samples before the vowel ends, then start the /r/ glide that long before it.
            vowel_end = (
                self._auto_ending_at_sample
                if self._auto_ending_at_sample is not None
                else expected_duration_samples - onset_total
            )
            head = sum(self._duration_samples(s) for s in self._nucleus_specs[:-1])
            # Start a little early so the /r/ settles briefly before the coda.
            self._late_glide_start = max(head, vowel_end - (self._late_glide_samples() * 5) // 4)
        self._active = True

        # Snap initial formants to first phoneme so onset starts crisp rather than smearing from old vowel
        first_spec = self._onset_specs[0] if self._onset_specs else self._nucleus_specs[0]
        f_scale = self._formant_scale()
        self._cur_f1 = first_spec.f1 * f_scale
        self._cur_f2 = first_spec.f2 * f_scale
        self._cur_f3 = first_spec.f3 * f_scale

        if self._onset_specs:
            self._stage = "onset"
            self._segment_idx = 0
            self._segment_total_samples = self._duration_samples(self._onset_specs[0])
            self._segment_samples_left = self._segment_total_samples
        else:
            self._stage = "nucleus"
            self._segment_idx = 0
            self._segment_total_samples = self._duration_samples(self._nucleus_specs[0])
            self._segment_samples_left = self._segment_total_samples

    def _has_late_glide(self) -> bool:
        return bool(self._nucleus_specs) and self._nucleus_specs[-1].name in _LATE_GLIDE_NUCLEI

    def _late_glide_samples(self) -> int:
        return self._duration_samples(self._nucleus_specs[-1])

    def _in_late_glide_vowel(self) -> bool:
        return (
            self._stage == "nucleus"
            and self._has_late_glide()
            and self._segment_idx >= len(self._nucleus_specs) - 1
        )

    def _late_glide_done(self) -> bool:
        return (
            self._late_glide_start is not None
            and self._nucleus_elapsed_samples >= self._late_glide_start + self._late_glide_samples()
        )

    def _bend_mult(self) -> float:
        """Formant multiplier for MSA 23 Bend (0..15, default 5).

        On the chip, Bend moves the formant oscillators relative to the base, so it
        should be clearly audible: ~0.80x at Bend 0 (dark/large) up to ~1.45x at
        Bend 15 (small/squeaky). The step is exponential so each notch sounds alike.
        """
        bend = max(0.0, min(15.0, float(self.preset.timbre_bend)))
        return 2.0 ** ((bend - 5.0) * 0.054)

    def _formant_scale(self) -> float:
        # formant_shift is the Preview-only character trim (0.88..1.14); Bend is the
        # hardware parameter and must not be swallowed by that trim's clamp.
        shift = max(0.88, min(1.14, float(self.preset.formant_shift)))
        return max(0.70, min(1.60, shift * self._bend_mult() * self._tone_mult))

    def retune(self, pitch_hz: int, level: Optional[float] = None, generation: Optional[int] = None) -> None:
        if generation is not None and generation != self._generation:
            return
        self._target_pitch_hz = float(max(32, min(255, pitch_hz)))
        if level is not None:
            self._target_level = max(0.0, min(1.0, float(level)))
        # Legato continuation extends the vowel, so cancel any premature single-note auto-ending
        self._auto_ending_at_sample = None
        if self._deferred_release is None and not self._late_glide_done():
            # Keep holding the R-coloured vowel; its /r/ now waits for the release.
            self._late_glide_start = None

    def update_level(self, level: float, generation: Optional[int] = None) -> None:
        if generation is not None and generation != self._generation:
            return
        self._target_level = max(0.0, min(1.0, float(level)))

    def release(self, policy: ReleasePolicy, generation: Optional[int] = None) -> None:
        if generation is not None and generation != self._generation:
            return
        if not self._active:
            return
        if (
            policy == ReleasePolicy.ARTICULATED_RELEASE
            and self._in_late_glide_vowel()
            and not self._late_glide_done()
        ):
            # Let the held vowel glide into its /r/ before the coda or fade.
            if self._late_glide_start is None or self._late_glide_start > self._nucleus_elapsed_samples:
                self._late_glide_start = self._nucleus_elapsed_samples
            self._deferred_release = policy
            return
        self._deferred_release = None
        if policy == ReleasePolicy.ARTICULATED_RELEASE and self._ending_specs:
            self._stage = "ending"
            self._segment_idx = 0
            self._segment_total_samples = self._duration_samples(self._ending_specs[0])
            self._segment_samples_left = self._segment_total_samples
        else:
            self._stage = "hard_release"
            self._release_samples_left = max(32, int(round(0.025 * self.sample_rate)))

    def stop_hard(self) -> None:
        if self._active:
            self._stage = "hard_release"
            self._release_samples_left = max(16, int(round(0.008 * self.sample_rate)))

    def reset_immediate(self) -> None:
        self._active = False
        self._stage = "idle"
        self._env = 0.0
        self._current_level = 0.0
        self._target_level = 0.0
        self._prev_glottal = 0.0
        self._hp_x1 = 0.0
        self._hp_y1 = 0.0
        self._r1 = _ResonatorState()
        self._r2 = _ResonatorState()
        self._r3 = _ResonatorState()
        self._r4 = _ResonatorState()
        self._r_noise = _ResonatorState()
        self._late_glide_start = None
        self._deferred_release = None

    def _current_spec(self) -> Tuple[AllophoneSpec, float]:
        if self._stage == "onset" and self._onset_specs:
            spec = self._onset_specs[min(self._segment_idx, len(self._onset_specs) - 1)]
            prog = 1.0 - (self._segment_samples_left / max(1, self._segment_total_samples))
            return spec, prog
        if self._stage == "ending" and self._ending_specs:
            spec = self._ending_specs[min(self._segment_idx, len(self._ending_specs) - 1)]
            prog = 1.0 - (self._segment_samples_left / max(1, self._segment_total_samples))
            return spec, prog
        spec = (
            self._nucleus_specs[min(self._segment_idx, len(self._nucleus_specs) - 1)]
            if self._nucleus_specs
            else ALLOPHONES_BY_NAME["AX"]
        )
        if self._in_late_glide_vowel():
            # Map onto the 0.22..0.94 window the glide formula in _render_subblock uses.
            if self._late_glide_start is None or self._nucleus_elapsed_samples < self._late_glide_start:
                return spec, 0.0
            frac = (self._nucleus_elapsed_samples - self._late_glide_start) / max(1, self._late_glide_samples())
            return spec, 0.22 + 0.72 * min(1.0, frac)
        glide_len = max(1, int(0.18 * self.sample_rate))
        prog = min(1.0, self._nucleus_elapsed_samples / glide_len)
        return spec, prog

    def render_block(self, num_frames: int) -> np.ndarray:
        if num_frames <= 0:
            return np.zeros(0, dtype=np.float32)
        if not self._active:
            return np.zeros(num_frames, dtype=np.float32)

        out = np.zeros(num_frames, dtype=np.float64)
        pos = 0
        sub_max = max(64, int(self.sample_rate * 0.0025))  # ~2.5 ms control rate
        while pos < num_frames and self._active:
            chunk = min(num_frames - pos, sub_max)
            if self._stage in ("onset", "ending"):
                chunk = min(chunk, max(1, self._segment_samples_left))
            elif self._stage == "nucleus" and self._segment_idx < len(self._nucleus_specs) - 1:
                chunk = min(chunk, max(1, self._segment_samples_left))
            elif self._stage == "hard_release":
                chunk = min(chunk, max(1, self._release_samples_left))

            out[pos : pos + chunk] = self._render_subblock(chunk)
            pos += chunk

            if self._stage == "onset":
                self._segment_samples_left -= chunk
                if self._segment_samples_left <= 0:
                    self._segment_idx += 1
                    if self._segment_idx < len(self._onset_specs):
                        self._segment_total_samples = self._duration_samples(self._onset_specs[self._segment_idx])
                        self._segment_samples_left = self._segment_total_samples
                    else:
                        self._stage = "nucleus"
                        self._segment_idx = 0
                        self._nucleus_elapsed_samples = 0
            elif self._stage == "nucleus":
                self._nucleus_elapsed_samples += chunk
                # R-coloured and compound vowels must advance before the final
                # vowel is sustained. Otherwise "your" holds only its /yoo/.
                if self._segment_idx < len(self._nucleus_specs) - 1:
                    self._segment_samples_left -= chunk
                    if self._segment_samples_left <= 0:
                        self._segment_idx += 1
                        self._segment_total_samples = self._duration_samples(self._nucleus_specs[self._segment_idx])
                        self._segment_samples_left = self._segment_total_samples
                if self._deferred_release is not None and self._late_glide_done():
                    policy = self._deferred_release
                    self._deferred_release = None
                    self.release(policy)
                elif (
                    getattr(self, "_auto_ending_at_sample", None) is not None
                    and not getattr(self, "_ending_already_triggered", False)
                    and self._nucleus_elapsed_samples >= self._auto_ending_at_sample
                    and self._ending_specs
                ):
                    self._ending_already_triggered = True
                    self._stage = "ending"
                    self._segment_idx = 0
                    self._segment_total_samples = self._duration_samples(self._ending_specs[0])
                    self._segment_samples_left = self._segment_total_samples
            elif self._stage == "ending":
                self._segment_samples_left -= chunk
                if self._segment_samples_left <= 0:
                    self._segment_idx += 1
                    if self._segment_idx < len(self._ending_specs):
                        self._segment_total_samples = self._duration_samples(self._ending_specs[self._segment_idx])
                        self._segment_samples_left = self._segment_total_samples
                    else:
                        self._stage = "hard_release"
                        self._release_samples_left = max(16, int(round(0.015 * self.sample_rate)))
            elif self._stage == "hard_release":
                self._release_samples_left -= chunk
                if self._release_samples_left <= 0:
                    self._active = False
                    self._stage = "idle"
                    self._env = 0.0

        return np.clip(out, -1.0, 1.0).astype(np.float32)

    def _render_subblock(self, n: int) -> np.ndarray:
        spec, prog = self._current_spec()
        sr = self.sample_rate

        # Smooth legato pitch glide (~16 ms)
        pitch_alpha = min(1.0, n / (0.016 * sr))
        self._current_pitch_hz += (self._target_pitch_hz - self._current_pitch_hz) * pitch_alpha

        # Subtle vibrato during sustained vowel nucleus
        vib_depth = self.preset.vibrato_depth_cents if self._stage == "nucleus" else 0.0
        vib_rate = self.preset.vibrato_rate_hz
        t_idx = np.arange(n, dtype=np.float64)
        vib_phases = self._vib_phase + (2.0 * math.pi * vib_rate / sr) * t_idx
        self._vib_phase = float((vib_phases[-1] + (2.0 * math.pi * vib_rate / sr)) % (2.0 * math.pi))
        vib_mult = (
            np.power(2.0, (vib_depth * np.sin(vib_phases)) / 1200.0)
            if vib_depth > 0
            else np.ones(n, dtype=np.float64)
        )

        # Rosenberg glottal pulse with lip-radiation differentiation (+6 dB/oct bright harmonics for clear F2/F3!)
        inst_freq = self._current_pitch_hz * vib_mult
        phase_inc = inst_freq / sr
        phases = (self._phase + np.cumsum(phase_inc)) % 1.0
        self._phase = float(phases[-1])

        # Open quotient 0.45, closing 0.15 -> rich vocal-cord pulse
        oq = 0.45
        cq = 0.60
        g = np.zeros(n, dtype=np.float64)
        m1 = phases < oq
        m2 = (phases >= oq) & (phases < cq)
        g[m1] = 0.5 * (1.0 - np.cos(math.pi * phases[m1] / oq))
        g[m2] = np.cos(0.5 * math.pi * (phases[m2] - oq) / (cq - oq))

        # Lip radiation derivative (first difference scaled by sample rate / 22050 so loudness is rate-invariant)
        rate_norm = sr / 22050.0
        g_prev = np.empty(n, dtype=np.float64)
        g_prev[0] = self._prev_glottal
        if n > 1:
            g_prev[1:] = g[:-1]
        self._prev_glottal = float(g[-1])
        glottal_rad = (g - g_prev) * (2.6 * rate_norm)

        # Voicing gate & consonant articulation shaping
        white = self._rng.uniform(-1.0, 1.0, size=n)
        voiced_gain = 1.0 if spec.voiced else 0.0
        cons_noise = spec.noise_level * self.preset.consonant_emphasis

        if spec.category == "plosive":
            # First 55% is vocal-tract closure (quiet voice bar if voiced, silent if unvoiced),
            # then sharp release burst at 55%..100% -> makes P/B/T/D/K/G unmistakably crisp!
            if prog < 0.55:
                voiced_gain = 0.18 if spec.voiced else 0.0
                cons_noise = 0.0
            else:
                burst_pos = (prog - 0.55) / 0.45
                burst_env = math.exp(-3.5 * burst_pos)
                cons_noise = max(0.55, cons_noise) * burst_env * 1.4
                voiced_gain = 0.45 if spec.voiced else 0.0
        elif spec.category == "affricate":
            if prog < 0.30:
                voiced_gain = 0.15 if spec.voiced else 0.0
                cons_noise = 0.0
            else:
                cons_noise *= 1.15
        elif spec.category == "nasal":
            # Soft nasal murmur
            voiced_gain = 0.65

        breath = self.preset.breathiness * (0.25 if spec.voiced else 0.0)
        exc = glottal_rad * voiced_gain + white * breath

        # Target formants (with smooth coarticulation glide & diphthong transition)
        f_scale = self._formant_scale()
        f1, f2, f3 = spec.f1, spec.f2, spec.f3
        if spec.glide_target is not None:
            gf1, gf2, gf3 = spec.glide_target
            g_amt = max(0.0, min(1.0, (prog - 0.22) / 0.72))
            f1 = f1 + (gf1 - f1) * g_amt
            f2 = f2 + (gf2 - f2) * g_amt
            f3 = f3 + (gf3 - f3) * g_amt

        # Fast ~18 ms formant transition so consonants glide naturally into vowels (coarticulation!)
        formant_alpha = min(1.0, n / (0.018 * sr))
        self._cur_f1 += (f1 * f_scale - self._cur_f1) * formant_alpha
        self._cur_f2 += (f2 * f_scale - self._cur_f2) * formant_alpha
        self._cur_f3 += (f3 * f_scale - self._cur_f3) * formant_alpha

        # Cascade vocal tract: exc -> F1 -> F2 -> F3 -> F4 (3500 Hz fixed head resonance)
        b1, b2, b3 = spec.b1, spec.b2, spec.b3
        if spec.category == "nasal":
            # Wider F2/F3 bandwidths damp upper formants like a nasal cavity
            b2 = max(b2, 320.0)
            b3 = max(b3, 420.0)

        v = _cascade_resonator(exc, self._cur_f1, b1, sr, self._r1)
        v = _cascade_resonator(v, self._cur_f2, b2, sr, self._r2)
        v = _cascade_resonator(v, self._cur_f3, b3, sr, self._r3)
        v = _cascade_resonator(v, min(3500.0 * f_scale, sr * 0.42), 260.0, sr, self._r4)

        # Normalize cascade output cleanly (balanced with consonant noise branch)
        vocal = v * 0.90

        # Add shaped fricative / plosive burst noise in parallel (Klatt parallel frication branch)
        if cons_noise > 0.001:
            bw_n = 900.0 if spec.category == "fricative" else 1400.0
            nf = _bandpass_noise(white, spec.noise_center_hz * self._bend_mult(), bw_n, sr, self._r_noise)
            vocal = vocal + nf * cons_noise * 0.35

        # Envelope
        if self._stage == "hard_release":
            env_curve = np.linspace(self._env, 0.0, n, endpoint=False)
            self._env = float(env_curve[-1]) if n > 0 else 0.0
        else:
            lvl_alpha = min(1.0, n / (0.010 * sr))
            self._current_level += (self._target_level - self._current_level) * lvl_alpha
            target_env = self._current_level
            env_curve = np.linspace(self._env, target_env, n, endpoint=False)
            self._env = float(target_env)

        return np.tanh(vocal * 1.35) * env_curve * 0.90


class DuetSynthMixer:
    """Hosts independent Voice A and Voice B renderers with stereo mix, pan, and peak metering."""

    def __init__(self, sample_rate: int = 48000, seed: int = 20261203) -> None:
        self.sample_rate = sample_rate
        self.renderer_version = RENDERER_VERSION
        self.beats = BeatPreview(sample_rate)
        self.voice_a = FormantVoiceRenderer(VoiceId.A, sample_rate=sample_rate, seed=seed)
        self.voice_b = FormantVoiceRenderer(VoiceId.B, sample_rate=sample_rate, seed=seed)
        self.level_a: float = 0.85
        self.level_b: float = 0.85
        self.pan_a: float = -0.25
        self.pan_b: float = 0.25
        self.muted_a: bool = False
        self.muted_b: bool = False
        self.peak_a: float = 0.0
        self.peak_b: float = 0.0
        self.clipped: bool = False

    def voice(self, vid: VoiceId) -> FormantVoiceRenderer:
        return self.voice_a if vid == VoiceId.A else self.voice_b

    def reset_both(self, preserve_beats=False) -> None:
        if not preserve_beats:
            self.beats.clear()
        self.voice_a.reset_immediate()
        self.voice_b.reset_immediate()
        self.peak_a = 0.0
        self.peak_b = 0.0
        self.clipped = False

    def render_stereo_and_stems(self, num_frames: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Return (stereo_f32 [N, 2], mono_a_f32 [N], mono_b_f32 [N])."""
        a = self.voice_a.render_block(num_frames)
        b = self.voice_b.render_block(num_frames)
        self.beats.mix(a, b)
        if self.muted_a:
            a = np.zeros_like(a)
        if self.muted_b:
            b = np.zeros_like(b)

        a_scaled = a * self.level_a
        b_scaled = b * self.level_b
        self.peak_a = float(np.max(np.abs(a_scaled))) if len(a_scaled) else 0.0
        self.peak_b = float(np.max(np.abs(b_scaled))) if len(b_scaled) else 0.0

        pa = (self.pan_a + 1.0) * 0.25 * math.pi
        pb = (self.pan_b + 1.0) * 0.25 * math.pi
        headroom = 0.78
        left = (a_scaled * math.cos(pa) + b_scaled * math.cos(pb)) * headroom
        right = (a_scaled * math.sin(pa) + b_scaled * math.sin(pb)) * headroom

        if (len(left) and float(np.max(np.abs(left))) > 0.999) or (len(right) and float(np.max(np.abs(right))) > 0.999):
            self.clipped = True

        stereo = np.stack([np.clip(left, -1.0, 1.0), np.clip(right, -1.0, 1.0)], axis=1).astype(np.float32)
        return stereo, np.clip(a_scaled, -1.0, 1.0).astype(np.float32), np.clip(b_scaled, -1.0, 1.0).astype(np.float32)
