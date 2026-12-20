"""Lyrics and allophone package."""

from speakjet_duet.lyrics.allophones import (
    ALLOPHONE_LIST,
    ALLOPHONES_BY_CODE,
    ALLOPHONES_BY_NAME,
    AllophoneSpec,
    get_allophone,
    is_valid_allophone,
    is_vowel_allophone,
)
from speakjet_duet.lyrics.compiler import BUILTIN_DICTIONARY, CompileResult, LyricCompiler, split_onset_nucleus_ending

__all__ = [
    "AllophoneSpec",
    "ALLOPHONE_LIST",
    "ALLOPHONES_BY_NAME",
    "ALLOPHONES_BY_CODE",
    "get_allophone",
    "is_valid_allophone",
    "is_vowel_allophone",
    "BUILTIN_DICTIONARY",
    "CompileResult",
    "LyricCompiler",
    "split_onset_nucleus_ending",
]
