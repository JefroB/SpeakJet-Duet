"""Regressions for words whose guessed or compound vowels lost sounds."""

from pathlib import Path

from speakjet_duet.lyrics.compiler import LyricCompiler
from speakjet_duet.lyrics.cmu import _dictionary


def _phones(token):
    return token.onset + token.nucleus + token.ending


def test_your_retains_r_coloured_vowel():
    result = LyricCompiler().compile_text("your")
    assert not result.unknown_words
    assert len(result.syllables) == 1
    assert result.syllables[0].nucleus == ["IYUW", "AXRR"]


def test_reviewed_has_two_syllables_and_final_d():
    result = LyricCompiler().compile_text("reviewed")
    assert not result.unknown_words
    assert [_phones(token) for token in result.syllables] == [
        ["RR", "IH"], ["VV", "IYUW", "OD"]
    ]


def test_project_override_still_takes_precedence():
    result = LyricCompiler({"your": [["IYEH", "RR"]]}).compile_text("your")
    assert _phones(result.syllables[0]) == ["IYEH", "RR"]
    assert result.syllables[0].user_override


def test_offline_dictionary_covers_song_vocabulary_and_contractions():
    compiler = LyricCompiler()
    assert len(_dictionary()) > 100_000
    for word in ("beautiful", "unbelievable", "heartache", "you're", "wouldn't"):
        result = compiler.compile_text(word)
        assert not result.unknown_words, word
        assert all(token.nucleus for token in result.syllables)


def test_cmu_syllables_are_separate_tokens():
    result = LyricCompiler().compile_text("beautiful")
    assert len(result.syllables) == 3
    assert [_phones(token) for token in result.syllables][0] == ["BE", "IYUW"]


def test_required_keeps_kw_together_at_syllable_onset():
    result = LyricCompiler().compile_text("required")
    assert [_phones(token) for token in result.syllables] == [
        ["RR", "IY"], ["KE", "WW", "OHIH"], ["AXRR", "DE"]
    ]


def test_all_is_well_song_vocabulary_compiles_without_guesses():
    song = Path(__file__).resolve().parents[1] / "docs" / "all_is_well_lyrics.txt"
    lyric_lines = [line for line in song.read_text(encoding="utf-8").splitlines()
                   if line and not line.startswith("[")]
    result = LyricCompiler().compile_text("\n".join(lyric_lines))
    assert len(lyric_lines) == 86
    assert not result.unknown_words
    assert len(result.syllables) == 526
    assert sum(token.phrase_break_after for token in result.syllables) == 85
