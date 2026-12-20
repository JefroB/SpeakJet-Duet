"""English lyric compiler: normalization, dictionary lookup, syllable segmentation, and SpeakJet allophones."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from speakjet_duet.lyrics.allophones import is_valid_allophone, is_vowel_allophone
from speakjet_duet.lyrics.cmu import lookup_cmu
from speakjet_duet.models.project import SyllableToken

# Bundled English pronunciation dictionary (word -> list of syllables, each a list of SpeakJet allophones).
# Includes core musical, vocal, robot, and everyday English vocabulary plus digits.
# Project-specific override_dictionary entries always take precedence.
BUILTIN_DICTIONARY: Dict[str, List[List[str]]] = {
    "a": [["EY"]],
    "all": [["OH", "LO"]],
    "alone": [["AX"], ["LE", "OW", "NO"]],
    "am": [["AY", "MM"]],
    "and": [["AY", "NE", "ED"]],
    "are": [["AWRR"]],
    "as": [["AY", "ZZ"]],
    "at": [["AY", "TT"]],
    "awake": [["AX"], ["WW", "EYIY", "KE"]],
    "away": [["AX"], ["WW", "EYIY"]],
    "baby": [["BE", "EYIY"], ["BE", "IY"]],
    "back": [["BE", "AY", "EK"]],
    "bass": [["BE", "EYIY", "SE"]],
    "be": [["BE", "IY"]],
    "beat": [["BE", "IY", "TT"]],
    "blue": [["BE", "LE", "UW"]],
    "bright": [["BE", "RR", "OHIH", "TT"]],
    "by": [["BE", "OHIH"]],
    "call": [["KO", "OH", "LO"]],
    "can": [["KE", "AY", "NE"]],
    "chip": [["CH", "IH", "PE"]],
    "chips": [["CH", "IH", "PE", "SE"]],
    "chord": [["KO", "OWRR", "OD"]],
    "come": [["KO", "UH", "MM"]],
    "dance": [["DE", "AY", "NE", "SE"]],
    "dark": [["DE", "AWRR", "OK"]],
    "day": [["DE", "EYIY"]],
    "deep": [["DE", "IY", "PE"]],
    "do": [["DO", "UW"]],
    "down": [["DO", "AXUW", "NO"]],
    "dream": [["DE", "RR", "IY", "MM"]],
    "duet": [["DO", "UW"], ["EH", "TT"]],
    "echo": [["EH", "KE"], ["OW"]],
    "electric": [["IY"], ["LE", "EH", "EK"], ["TT", "RR", "IH", "EK"]],
    "end": [["EH", "NE", "ED"]],
    "every": [["EH", "VV"], ["RR", "IY"]],
    "fade": [["FF", "EYIY", "ED"]],
    "fall": [["FF", "OH", "LO"]],
    "feel": [["FF", "IY", "LE"]],
    "fire": [["FF", "OHIH"], ["AXRR"]],
    "fly": [["FF", "LE", "OHIH"]],
    "for": [["FF", "OWRR"]],
    "free": [["FF", "RR", "IY"]],
    "from": [["FF", "RR", "UH", "MM"]],
    "future": [["FF", "IYUW"], ["CH", "AXRR"]],
    "get": [["GE", "EH", "TT"]],
    "give": [["GE", "IH", "VV"]],
    "glow": [["GE", "LE", "OW"]],
    "go": [["GO", "OW"]],
    "good": [["GO", "UX", "OD"]],
    "hand": [["HE", "AY", "NE", "ED"]],
    "harmony": [["HO", "AWRR"], ["MM", "AX"], ["NE", "IY"]],
    "have": [["HE", "AY", "VV"]],
    "he": [["HE", "IY"]],
    "hear": [["HE", "IYRR"]],
    "heart": [["HO", "AWRR", "TT"]],
    "hello": [["HE", "EH"], ["LE", "OW"]],
    "here": [["HE", "IYRR"]],
    "hey": [["HE", "EYIY"]],
    "high": [["HE", "OHIH"]],
    "hold": [["HO", "OW", "LO", "OD"]],
    "home": [["HO", "OW", "MM"]],
    "i": [["OHIH"]],
    "in": [["IH", "NE"]],
    "into": [["IH", "NE"], ["TU", "UW"]],
    "is": [["IH", "ZZ"]],
    "it": [["IH", "TT"]],
    "its": [["IH", "TS"]],
    "jet": [["JH", "EH", "TT"]],
    "joy": [["JH", "OHIY"]],
    "just": [["JH", "UH", "SE", "TT"]],
    "keep": [["KE", "IY", "PE"]],
    "know": [["NO", "OW"]],
    "la": [["LE", "AW"]],
    "let": [["LE", "EH", "TT"]],
    "life": [["LE", "OHIH", "FF"]],
    "light": [["LE", "OHIH", "TT"]],
    "like": [["LE", "OHIH", "KE"]],
    "line": [["LE", "OHIH", "NE"]],
    "listen": [["LE", "IH"], ["SE", "AX", "NE"]],
    "little": [["LE", "IH"], ["TT", "AX", "LO"]],
    "live": [["LE", "IH", "VV"]],
    "long": [["LE", "OH", "NGO"]],
    "look": [["LE", "UX", "OK"]],
    "love": [["LE", "UH", "VV"]],
    "low": [["LE", "OW"]],
    "machine": [["MM", "AX"], ["SH", "IY", "NE"]],
    "make": [["MM", "EYIY", "KE"]],
    "me": [["MM", "IY"]],
    "melody": [["MM", "EH"], ["LE", "AX"], ["DE", "IY"]],
    "midi": [["MM", "IH"], ["DE", "IY"]],
    "mind": [["MM", "OHIH", "NE", "ED"]],
    "moon": [["MM", "UW", "NO"]],
    "more": [["MM", "OWRR"]],
    "move": [["MM", "UW", "VV"]],
    "music": [["MM", "IYUW"], ["ZZ", "IH", "EK"]],
    "my": [["MM", "OHIH"]],
    "name": [["NE", "EYIY", "MM"]],
    "near": [["NE", "IYRR"]],
    "never": [["NE", "EH"], ["VV", "AXRR"]],
    "new": [["NE", "UW"]],
    "night": [["NE", "OHIH", "TT"]],
    "no": [["NO", "OW"]],
    "note": [["NO", "OW", "TT"]],
    "notes": [["NO", "OW", "TS"]],
    "now": [["NO", "AXUW"]],
    "of": [["UH", "VV"]],
    "oh": [["OW"]],
    "on": [["OH", "NO"]],
    "one": [["WW", "UH", "NO"]],
    "only": [["OW", "NE"], ["LE", "IY"]],
    "ooh": [["UW"]],
    "open": [["OW"], ["PE", "AX", "NE"]],
    "or": [["OWRR"]],
    "our": [["AXUW", "AXRR"]],
    "out": [["AYWW", "TT"]],
    "over": [["OW"], ["VV", "AXRR"]],
    "part": [["PO", "AWRR", "TT"]],
    "pi": [["PE", "OHIH"]],
    "pitch": [["PE", "IH", "CH"]],
    "play": [["PE", "LE", "EYIY"]],
    "pulse": [["PO", "UH", "LO", "SE"]],
    "ready": [["RR", "EH"], ["DE", "IY"]],
    "review": [["RR", "IH"], ["VV", "IYUW"]],
    "reviewed": [["RR", "IH"], ["VV", "IYUW", "OD"]],
    "reviewing": [["RR", "IH"], ["VV", "IYUW"], ["IH", "NGE"]],
    "rhythm": [["RR", "IH"], ["DH", "AX", "MM"]],
    "rise": [["RR", "OHIH", "ZZ"]],
    "robot": [["RR", "OW"], ["BO", "AW", "TT"]],
    "robots": [["RR", "OW"], ["BO", "AW", "TS"]],
    "run": [["RR", "UH", "NO"]],
    "say": [["SE", "EYIY"]],
    "see": [["SE", "IY"]],
    "shine": [["SH", "OHIH", "NE"]],
    "show": [["SH", "OWWW"]],
    "signal": [["SE", "IH", "EG"], ["NE", "AX", "LO"]],
    "sing": [["SE", "IH", "NGE"]],
    "singing": [["SE", "IH", "NGE"], ["IH", "NGE"]],
    "sky": [["SE", "KE", "OHIH"]],
    "slow": [["SE", "LE", "OW"]],
    "so": [["SO", "OW"]],
    "soft": [["SO", "OH", "FF", "TT"]],
    "song": [["SO", "OH", "NGO"]],
    "sound": [["SO", "AXUW", "NE", "ED"]],
    "space": [["SE", "PE", "EYIY", "SE"]],
    "speak": [["SE", "PE", "IY", "KE"]],
    "speakjet": [["SE", "PE", "IY", "KE"], ["JH", "EH", "TT"]],
    "star": [["SE", "TT", "AWRR"]],
    "stars": [["SE", "TT", "AWRR", "ZZ"]],
    "stay": [["SE", "TT", "EYIY"]],
    "step": [["SE", "TT", "EH", "PE"]],
    "still": [["SE", "TT", "IH", "LO"]],
    "stop": [["SE", "TT", "AW", "PO"]],
    "sweet": [["SE", "WW", "IY", "TT"]],
    "synth": [["SE", "IH", "NE", "TH"]],
    "take": [["TT", "EYIY", "KE"]],
    "talk": [["TT", "OH", "OK"]],
    "tell": [["TT", "EH", "LO"]],
    "that": [["DH", "AY", "TT"]],
    "the": [["DH", "AX"]],
    "then": [["DH", "EH", "NE"]],
    "there": [["DH", "EYRR"]],
    "they": [["DH", "EYIY"]],
    "this": [["DH", "IH", "SE"]],
    "through": [["TH", "RR", "UW"]],
    "time": [["TT", "OHIH", "MM"]],
    "to": [["TU", "UW"]],
    "together": [["TU", "AX"], ["GE", "EH"], ["DH", "AXRR"]],
    "tone": [["TU", "OW", "NO"]],
    "tonight": [["TU", "AX"], ["NE", "OHIH", "TT"]],
    "too": [["TU", "UW"]],
    "true": [["TT", "RR", "UW"]],
    "tune": [["TU", "UW", "NO"]],
    "two": [["TU", "UW"]],
    "up": [["UH", "PE"]],
    "us": [["UH", "SE"]],
    "voice": [["VV", "OHIY", "SE"]],
    "voices": [["VV", "OHIY"], ["SE", "IH", "ZZ"]],
    "vowel": [["VV", "AXUW"], ["AX", "LO"]],
    "wait": [["WW", "EYIY", "TT"]],
    "wake": [["WW", "EYIY", "KE"]],
    "wave": [["WW", "EYIY", "VV"]],
    "waves": [["WW", "EYIY", "VV", "ZZ"]],
    "way": [["WW", "EYIY"]],
    "we": [["WW", "IY"]],
    "welcome": [["WW", "EH", "LO"], ["KO", "AX", "MM"]],
    "what": [["WH", "UH", "TT"]],
    "when": [["WH", "EH", "NE"]],
    "where": [["WH", "EYRR"]],
    "whisper": [["WH", "IH", "SE"], ["PE", "AXRR"]],
    "who": [["HO", "UW"]],
    "why": [["WH", "OHIH"]],
    "will": [["WW", "IH", "LO"]],
    "wind": [["WW", "IH", "NE", "ED"]],
    "wire": [["WW", "OHIH"], ["AXRR"]],
    "with": [["WW", "IH", "TH"]],
    "word": [["WW", "AXRR", "ED"]],
    "words": [["WW", "AXRR", "ED", "ZZ"]],
    "world": [["WW", "AXRR", "LO", "OD"]],
    "yeah": [["IYEH"]],
    "yes": [["IYEH", "SE"]],
    "you": [["IYUW"]],
    "your": [["IYUW", "AXRR"]],
    "zero": [["ZZ", "IYRR"], ["OW"]],
    "three": [["TH", "RR", "IY"]],
    "four": [["FF", "OWRR"]],
    "five": [["FF", "OHIH", "VV"]],
    "six": [["SE", "IH", "EK", "SE"]],
    "seven": [["SE", "EH"], ["VV", "AX", "NE"]],
    "eight": [["EYIY", "TT"]],
    "nine": [["NE", "OHIH", "NE"]],
    "ten": [["TT", "EH", "NE"]],
}

DIGIT_WORDS = {
    "0": "zero",
    "1": "one",
    "2": "two",
    "3": "three",
    "4": "four",
    "5": "five",
    "6": "six",
    "7": "seven",
    "8": "eight",
    "9": "nine",
    "10": "ten",
}

WORD_PATTERN = re.compile(r"[A-Za-z0-9'-]+")


@dataclass
class CompileResult:
    syllables: List[SyllableToken] = field(default_factory=list)
    unknown_words: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def split_onset_nucleus_ending(allophones: List[str]) -> Tuple[List[str], List[str], List[str]]:
    """Split an allophone sequence into (onset, vowel nucleus, ending)."""
    first_vowel = -1
    last_vowel = -1
    for i, a in enumerate(allophones):
        if is_vowel_allophone(a):
            if first_vowel == -1:
                first_vowel = i
            last_vowel = i
    if first_vowel == -1:
        # No vowel found; treat whole sequence as nucleus fallback so it can still sustain
        return [], list(allophones) if allophones else ["AX"], []
    onset = list(allophones[:first_vowel])
    nucleus = list(allophones[first_vowel : last_vowel + 1])
    ending = list(allophones[last_vowel + 1 :])
    return onset, nucleus, ending


def _fallback_g2p_syllable(text: str) -> List[str]:
    """Conservative grapheme-to-allophone guess for unknown words (always flagged unknown_word=True)."""
    s = re.sub(r"[^a-z]", "", text.lower())
    if not s:
        return ["AX"]
    out: List[str] = []
    i = 0
    while i < len(s):
        pair = s[i : i + 2]
        if pair == "sh":
            out.append("SH")
            i += 2
        elif pair == "ch":
            out.append("CH")
            i += 2
        elif pair == "th":
            out.append("TH")
            i += 2
        elif pair == "ng":
            out.append("NGE")
            i += 2
        elif pair == "ee" or pair == "ea":
            out.append("IY")
            i += 2
        elif pair == "oo":
            out.append("UW")
            i += 2
        elif pair == "ou" or pair == "ow":
            out.append("AXUW")
            i += 2
        elif pair == "ai" or pair == "ay":
            out.append("EYIY")
            i += 2
        else:
            ch = s[i]
            mapping = {
                "a": "AY",
                "b": "BE",
                "c": "KE",
                "d": "DE",
                "e": "EH",
                "f": "FF",
                "g": "GE",
                "h": "HE",
                "i": "IH",
                "j": "JH",
                "k": "KE",
                "l": "LE",
                "m": "MM",
                "n": "NE",
                "o": "OW",
                "p": "PE",
                "q": "KE",
                "r": "RR",
                "s": "SE",
                "t": "TT",
                "u": "UH",
                "v": "VV",
                "w": "WW",
                "x": "KE",
                "y": "IY",
                "z": "ZZ",
            }
            if ch in mapping:
                out.append(mapping[ch])
            i += 1
    if not any(is_vowel_allophone(a) for a in out):
        out.append("AX")
    return out


class LyricCompiler:
    """Compiles English text with optional hyphen hints into SpeakJet SyllableTokens."""

    def __init__(self, override_dictionary: Optional[Dict[str, List[List[str]]]] = None) -> None:
        self.override_dictionary: Dict[str, List[List[str]]] = {}
        if override_dictionary:
            for k, v in override_dictionary.items():
                self.override_dictionary[k.strip().lower()] = v

    def lookup_word(self, word: str) -> Tuple[Optional[List[List[str]]], bool]:
        """Return (syllables_allophones, is_override) or (None, False) if unknown."""
        key = word.strip().lower().strip("'")
        if key in self.override_dictionary:
            return self.override_dictionary[key], True
        if key in BUILTIN_DICTIONARY:
            return BUILTIN_DICTIONARY[key], False
        if key in DIGIT_WORDS:
            expanded = DIGIT_WORDS[key]
            return BUILTIN_DICTIONARY.get(expanded), False
        cmu_entry = lookup_cmu(key)
        if cmu_entry is not None:
            return cmu_entry, False
        return None, False

    def compile_text(self, text: str) -> CompileResult:
        """Compile multi-line lyric text into SyllableTokens.

        - Hyphens suggest explicit syllable splits (e.g. 'mu-sic' -> 'mu', 'sic').
        - Line breaks mark phrase_break_after on the last syllable of that line,
          without creating silent musical rests.
        - Unknown words are flagged for review (unknown_word=True).
        """
        result = CompileResult()
        lines = text.splitlines()
        char_offset = 0

        for line_idx, line in enumerate(lines):
            line_tokens: List[SyllableToken] = []
            for match in WORD_PATTERN.finditer(line):
                raw_word = match.group(0)
                start_pos = char_offset + match.start()
                end_pos = char_offset + match.end()

                # Check if user explicitly hyphenated the word (e.g., "mu-sic")
                parts = [p for p in raw_word.split("-") if p]
                joined = "".join(parts)

                # First try looking up the joined word (or override)
                entry, is_override = self.lookup_word(joined)

                if entry is not None:
                    # Align display labels with hyphen parts if counts match
                    if len(parts) == len(entry):
                        display_parts = parts
                    elif len(entry) == 1:
                        display_parts = [raw_word]
                    else:
                        display_parts = self._split_display_word(joined, len(entry))

                    for idx, (disp, phones) in enumerate(zip(display_parts, entry)):
                        clean_phones = [p.upper() for p in phones if is_valid_allophone(p)]
                        if not clean_phones:
                            clean_phones = ["AX"]
                        onset, nucleus, ending = split_onset_nucleus_ending(clean_phones)
                        tok = SyllableToken(
                            token_id=f"tok_{uuid.uuid4().hex[:8]}",
                            word=raw_word,
                            display_text=disp,
                            source_start=start_pos,
                            source_end=end_pos,
                            onset=onset,
                            nucleus=nucleus,
                            ending=ending,
                            stress=1 if idx == 0 else 0,
                            duration_hint_ms=max(90, len(clean_phones) * 65),
                            user_override=is_override,
                            unknown_word=False,
                        )
                        line_tokens.append(tok)
                else:
                    # Unknown word: if hyphenated, try each part; otherwise flag for review
                    if len(parts) > 1:
                        all_known = True
                        sub_tokens: List[SyllableToken] = []
                        for idx, part in enumerate(parts):
                            part_entry, part_ovr = self.lookup_word(part)
                            if part_entry is not None:
                                for p_phones in part_entry:
                                    onset, nucleus, ending = split_onset_nucleus_ending(p_phones)
                                    sub_tokens.append(
                                        SyllableToken(
                                            token_id=f"tok_{uuid.uuid4().hex[:8]}",
                                            word=raw_word,
                                            display_text=part,
                                            source_start=start_pos,
                                            source_end=end_pos,
                                            onset=onset,
                                            nucleus=nucleus,
                                            ending=ending,
                                            stress=1 if idx == 0 else 0,
                                            duration_hint_ms=max(90, len(p_phones) * 65),
                                            user_override=part_ovr,
                                            unknown_word=False,
                                        )
                                    )
                            else:
                                all_known = False
                                guessed = _fallback_g2p_syllable(part)
                                onset, nucleus, ending = split_onset_nucleus_ending(guessed)
                                sub_tokens.append(
                                    SyllableToken(
                                        token_id=f"tok_{uuid.uuid4().hex[:8]}",
                                        word=raw_word,
                                        display_text=part,
                                        source_start=start_pos,
                                        source_end=end_pos,
                                        onset=onset,
                                        nucleus=nucleus,
                                        ending=ending,
                                        stress=1 if idx == 0 else 0,
                                        duration_hint_ms=max(90, len(guessed) * 65),
                                        user_override=False,
                                        unknown_word=True,
                                    )
                                )
                        if not all_known:
                            result.unknown_words.append(raw_word)
                            result.warnings.append(
                                f"Unknown word '{raw_word}' flagged for pronunciation review."
                            )
                        line_tokens.extend(sub_tokens)
                    else:
                        result.unknown_words.append(raw_word)
                        result.warnings.append(
                            f"Unknown word '{raw_word}' flagged for pronunciation review."
                        )
                        guessed = _fallback_g2p_syllable(raw_word)
                        onset, nucleus, ending = split_onset_nucleus_ending(guessed)
                        line_tokens.append(
                            SyllableToken(
                                token_id=f"tok_{uuid.uuid4().hex[:8]}",
                                word=raw_word,
                                display_text=raw_word,
                                source_start=start_pos,
                                source_end=end_pos,
                                onset=onset,
                                nucleus=nucleus,
                                ending=ending,
                                stress=1,
                                duration_hint_ms=max(90, len(guessed) * 65),
                                user_override=False,
                                unknown_word=True,
                            )
                        )

            if line_tokens and line_idx < len(lines) - 1:
                line_tokens[-1].phrase_break_after = True
            result.syllables.extend(line_tokens)
            char_offset += len(line) + 1

        return result

    @staticmethod
    def _split_display_word(word: str, count: int) -> List[str]:
        if count <= 1 or len(word) <= count:
            return [word] + [""] * max(0, count - 1)
        step = len(word) / count
        parts = []
        for i in range(count):
            a = int(round(i * step))
            b = int(round((i + 1) * step))
            parts.append(word[a:b] or word[-1])
        return parts
