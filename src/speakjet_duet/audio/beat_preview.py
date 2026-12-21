"""Shared sample-clock beat renderer for live preview and WAV stems."""

from collections import deque
from functools import lru_cache

import numpy as np

from speakjet_duet.engine.beats import estimate_component_duration_ms, project_events
from speakjet_duet.lyrics.allophones import ALLOPHONES_BY_CODE


@lru_cache(maxsize=96)
def _component(code, modifier, rate, size, seed):
    """Short deterministic formant/noise bursts and approximate chip effects."""
    t = np.arange(size) / rate
    phase = 2 * np.pi * t
    rng = np.random.default_rng((seed + code) % (2**32))
    noise = rng.standard_normal(size)
    if code < 200:
        spec = ALLOPHONES_BY_CODE[code]
        bend = {"stress": 1.09, "relax": .92}.get(modifier, 1.)
        voiced = sum(gain * np.sin(phase * freq * bend)
                     for gain, freq in ((.5, spec.f1), (.3, spec.f2), (.2, spec.f3)))
        # Center the air noise on the consonant's frication band.
        air = np.sin(phase * spec.noise_center_hz) * np.convolve(noise, np.ones(8) / 3, 'same')
        data = (.65 if spec.voiced else .15) * voiced + max(.16, spec.noise_level) * air
        if spec.category in ("plosive", "affricate"):
            data *= np.exp(-4 * t / (size / rate))
    elif 240 <= code <= 251:
        row, col = divmod("123456789*0#".index("0123456789*#"[code - 240]), 3)
        data = .45 * (np.sin(phase * (697, 770, 852, 941)[row]) + np.sin(phase * (1209, 1336, 1477)[col]))
    elif code == 253:
        data = noise * np.exp(-18 * t)
    elif code == 252:
        data = np.sin(phase * 1240) * np.exp(-16 * t)
    else:
        pitch = (140, 660, 990, 105, 220)[min((code - 200) // 10, 4)] + 29 * (code % 10)
        wave = np.sin(phase * pitch + (25 if code == 254 else 6) * np.sin(phase * (3 + code % 7)))
        data = np.tanh(wave * 3) if code < 220 else wave
    fade = np.minimum(1, np.minimum(t, size / rate - t) * 1000)
    return (.55 * fade * np.tanh(data)).astype(np.float32)


class BeatPreview:
    def __init__(self, rate):
        self.rate = rate
        self.seed = 0
        self.pending = deque()
        self.active = {}
        self.frame = 0
        self.speeds = {}

    def clear(self):
        self.pending.clear()
        self.active.clear()
        self.frame = 0

    def busy_ms(self):
        return {chip: len(samples) * 1000 / self.rate for chip, samples in self.active.items()}

    def schedule(self, project, start, end, *, elapsed_frames=0):
        self.seed = project.preview_noise_seed
        self.speeds = project.beat_speeds.copy()
        origin = project.tick_to_seconds(start)
        segment_start = self.frame - elapsed_frames
        busy = self.busy_ms()
        first_tick = start
        if elapsed_frames:
            # A hit can still be waiting for a tail after its grid tick has passed.
            # Keep it only if it still exists and is audible after this edit.
            first_tick += int(np.ceil(elapsed_frames / (project.seconds_per_tick * self.rate)))
            kept = deque()
            for frame, e in self.pending:
                if e.nominal_tick >= first_tick:
                    break
                if any(new.row_id == e.row_id and new.payload == e.payload
                       for new in project_events(project, e.nominal_tick, e.nominal_tick+1)):
                    kept.append((frame, e))
                    busy[e.chip] = (frame-self.frame)*1000/self.rate + e.duration_ms
            self.pending = kept
        else:
            self.pending.clear()
        # Convert remaining busy durations back to the absolute grid, preserving sub-tick offsets.
        offset_ms = (elapsed_frames / self.rate - project.tick_to_seconds(first_tick-start)) * 1000
        events = project_events(project, first_tick, end, {k: t+offset_ms for k, t in busy.items()})
        for e in events:
            if not e.skipped:
                frame = segment_start + round((e.effective_onset_ms / 1000 - origin) * self.rate)
                self.pending.append((frame, e))
        self.pending = deque(sorted(self.pending, key=lambda pair: pair[0]))

    def trigger(self, chip, components, speed):
        pieces = []
        for c in components:
            n = max(1, round(estimate_component_duration_ms(c, speed) * self.rate / 1000))
            pieces.append(_component(c.code, c.modifier, self.rate, n, self.seed))
        self.active[chip] = np.concatenate(pieces)

    def mix(self, a, b):
        end = self.frame + len(a)
        start = self.frame
        while self.frame < end:
            while self.pending and self.pending[0][0] <= self.frame:
                _, event = self.pending.popleft()
                self.trigger(event.chip, event.components, self.speeds[event.chip])
            boundary = min(end, self.pending[0][0]) if self.pending else end
            for chip, dest in (("A", a), ("B", b)):
                if chip not in self.active:
                    continue
                samples = self.active[chip]
                count = min(boundary - self.frame, len(samples))
                offset = self.frame - start
                dest[offset:offset+count] += samples[:count]
                if count == len(samples):
                    del self.active[chip]
                else:
                    self.active[chip] = samples[count:]
            self.frame = boundary
