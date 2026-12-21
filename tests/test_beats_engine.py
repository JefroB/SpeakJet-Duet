"""Unit tests for the standalone SpeakJet beat catalog, compiler, timing, and event planner.

Covers `.kiro/specs/beats/tasks.md` items 2.1, 2.2, and 3.3.
"""

from __future__ import annotations

import pytest

from speakjet_duet.engine.beats import (
    DEFAULT_BEAT_SPEED,
    EFFECTS_BY_CODE,
    SOUND_EFFECT_CATALOG,
    STARTER_BEAT_SOUNDS,
    BeatCompileError,
    BeatRowSpec,
    compile_beat_expression,
    estimate_beat_duration_ms,
    plan_beat_events,
)


def test_catalog_has_55_distinct_table_e_codes():
    assert len(SOUND_EFFECT_CATALOG) == 55
    codes = {e.code for e in SOUND_EFFECT_CATALOG}
    assert codes == set(range(200, 255))
    assert EFFECTS_BY_CODE[252].canonical_id == "PING"
    assert EFFECTS_BY_CODE[253].canonical_id == "PISTOL"
    assert EFFECTS_BY_CODE[254].canonical_id == "WOW"


def test_all_nine_starter_sounds_compile():
    assert len(STARTER_BEAT_SOUNDS) == 9
    for label, expr in STARTER_BEAT_SOUNDS:
        compiled = compile_beat_expression(expr)
        assert compiled.sound_count >= 1, label
        assert len(compiled.payload) >= 1, label


def test_compiler_distinguishes_b_vs_b0_and_t_s_vs_ts():
    b_speech = compile_beat_expression("B")
    b0_effect = compile_beat_expression("B0")
    assert b_speech.payload == bytes((170,))
    assert b_speech.components[0].kind == "speech"
    assert b0_effect.payload == bytes((220,))
    assert b0_effect.components[0].kind == "effect"

    t_s = compile_beat_expression("T S")
    ts = compile_beat_expression("TS")
    assert t_s.payload == bytes((191, 187))
    assert ts.payload == bytes((193,))


def test_compiler_modifiers_and_fast_p_f_bytes():
    fast_pf = compile_beat_expression("Fast P F")
    assert fast_pf.payload == bytes((7, 198, 186))

    all_four = compile_beat_expression("Fast P Slow F Stress K Relax T")
    assert all_four.payload == bytes((7, 198, 8, 186, 14, 194, 15, 191))


def test_compiler_supports_renamed_effect_nicknames():
    nicknames = {203: "laser"}
    compiled = compile_beat_expression("laser", effect_nicknames=nicknames)
    assert compiled.payload == bytes((203,))
    assert compiled.components[0].token == "R3"


def test_compiler_rejects_dangling_modifiers_invalid_tokens_and_oversize():
    with pytest.raises(BeatCompileError):
        compile_beat_expression("Fast")
    with pytest.raises(BeatCompileError):
        compile_beat_expression("Fast Slow P")
    with pytest.raises(BeatCompileError):
        compile_beat_expression("NOT_A_SOUND")
    with pytest.raises(BeatCompileError):
        compile_beat_expression(" ".join(["K"] * 60))


def test_duration_estimates_match_design_examples():
    pf = compile_beat_expression("P F")
    fast_pf = compile_beat_expression("Fast P F")
    assert estimate_beat_duration_ms(pf.components, speed=DEFAULT_BEAT_SPEED) == pytest.approx(169.0)
    assert estimate_beat_duration_ms(fast_pf.components, speed=DEFAULT_BEAT_SPEED) == pytest.approx(119.5)

    # Higher chip speed shortens speech components
    faster_pf = estimate_beat_duration_ms(pf.components, speed=127)
    assert faster_pf < 169.0


def test_planner_design_example_delay_and_fast_clear():
    """At 120 BPM (125 ms/step): B plays P F on step 0, both chips play K on step 1."""
    row_pf = BeatRowSpec("r_pf", "B", "P F", compile_beat_expression("P F").components)
    row_k_a = BeatRowSpec("r_ka", "A", "K", compile_beat_expression("K").components)
    row_k_b = BeatRowSpec("r_kb", "B", "K", compile_beat_expression("K").components)

    events = plan_beat_events(
        rows=[row_pf, row_k_a, row_k_b],
        hits={("B", 0): "r_pf", ("A", 1): "r_ka", ("B", 1): "r_kb"},
        step_count=16,
        tempo_bpm=120.0,
        ppq=960,
    )
    by_key = {(e.chip, e.step): e for e in events}
    assert by_key[("B", 0)].status == "ok"
    assert by_key[("A", 1)].status == "ok"
    assert by_key[("A", 1)].effective_onset_ms == pytest.approx(125.0)
    assert by_key[("B", 1)].status == "delayed"
    assert by_key[("B", 1)].effective_onset_ms == pytest.approx(169.0)
    assert by_key[("B", 1)].delay_ms == pytest.approx(44.0)

    # Fast P F (119.5 ms) clears the warning on step 1
    row_fast_pf = BeatRowSpec("r_fpf", "B", "Fast P F", compile_beat_expression("Fast P F").components)
    events_fast = plan_beat_events(
        rows=[row_fast_pf, row_k_b],
        hits={("B", 0): "r_fpf", ("B", 1): "r_kb"},
        step_count=16,
        tempo_bpm=120.0,
        ppq=960,
    )
    assert events_fast[1].status == "ok"
    assert events_fast[1].delay_ms == pytest.approx(0.0)


def test_planner_full_step_overload_skip_and_loop_wrap():
    """250 ms Pistol on step 0 skips step 1 (+125 ms >= 1 step) and fits step 2 (250 ms)."""
    row_pistol = BeatRowSpec("r_pis", "B", "Pistol", compile_beat_expression("PISTOL").components)
    row_k = BeatRowSpec("r_k", "B", "K", compile_beat_expression("K").components)

    events = plan_beat_events(
        rows=[row_pistol, row_k],
        hits={("B", 0): "r_pis", ("B", 1): "r_k", ("B", 2): "r_k"},
        step_count=16,
        tempo_bpm=120.0,
        ppq=960,
    )
    assert [e.status for e in events] == ["ok", "skipped", "ok"]
    assert events[2].effective_onset_ms == pytest.approx(250.0)

    # Wrap across loop seam: Pistol on step 15 (1875 ms -> ends 2125 ms) skips step 0 of pass 1 (2000 ms)
    wrap_events = plan_beat_events(
        rows=[row_pistol, row_k],
        hits={("B", 15): "r_pis", ("B", 0): "r_k"},
        step_count=16,
        tempo_bpm=120.0,
        ppq=960,
        start_tick=0,
        end_tick=2 * 16 * 240,
    )
    pass1_step0 = [e for e in wrap_events if e.pass_index == 1 and e.step == 0][0]
    assert pass1_step0.status == "skipped"


def test_planner_respects_muted_rows_and_independent_speeds():
    row_pf_a = BeatRowSpec("r_pfa", "A", "P F", compile_beat_expression("P F").components, muted=True)
    row_pf_b = BeatRowSpec("r_pfb", "B", "P F", compile_beat_expression("P F").components, muted=False)
    events = plan_beat_events(
        rows=[row_pf_a, row_pf_b],
        hits={("A", 0): "r_pfa", ("B", 0): "r_pfb"},
        step_count=16,
        tempo_bpm=120.0,
        chip_speeds={"A": 114, "B": 127},
    )
    assert len(events) == 1
    assert events[0].chip == "B"
    assert events[0].duration_ms < 169.0


def test_lyrics_beat_sounds_compile_sound_contract():
    from speakjet_duet.lyrics.beat_sounds import compile_sound

    fast_pf = compile_sound("Fast P F", speed=114)
    assert fast_pf.payload == bytes((7, 198, 186))
    assert fast_pf.duration_ms == pytest.approx(119.5)

    pf = compile_sound("P F")
    assert pf.payload == bytes((198, 186))
    assert pf.duration_ms == pytest.approx(169.0)

    with pytest.raises(ValueError):
        compile_sound("Fast")
    with pytest.raises(ValueError):
        compile_sound("INVALID_TOKEN")
