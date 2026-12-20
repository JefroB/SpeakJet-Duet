"""Offline CMUdict pronunciation lookup and approximate SpeakJet conversion.

CMUdict is copyright Carnegie Mellon University; see data/CMUDICT_LICENSE.
Stress and dialect variants are necessarily approximated by the SpeakJet MSA set.
"""

from __future__ import annotations

import re
from functools import lru_cache
from importlib.resources import files


PHONES = {
    "AA": "AW", "AE": "AY", "AH": "UH", "AO": "OH", "AW": "AXUW",
    "AY": "OHIH", "EH": "EH", "ER": "AXRR", "EY": "EYIY", "IH": "IH",
    "IY": "IY", "OW": "OW", "OY": "OHIY", "UH": "UX", "UW": "UW",
    "B": "BE", "CH": "CH", "D": "DE", "DH": "DH", "F": "FF",
    "G": "GE", "HH": "HE", "JH": "JH", "K": "KE", "L": "LE",
    "M": "MM", "N": "NE", "NG": "NGE", "P": "PE", "R": "RR",
    "S": "SE", "SH": "SH", "T": "TT", "TH": "TH", "V": "VV",
    "W": "WW", "Y": "IY", "Z": "ZZ", "ZH": "ZH",
}
VOWELS = frozenset({"AA", "AE", "AH", "AO", "AW", "AY", "EH", "ER", "EY", "IH", "IY", "OW", "OY", "UH", "UW"})
VALID_ONSETS = frozenset({"BL", "BR", "CL", "CR", "DR", "FL", "FR", "GL", "GR", "KL", "KR", "KW", "PL", "PR", "SL", "SM", "SN", "SP", "ST", "SW", "TR", "TW", "SK", "SHR", "SPL", "SPR", "STR", "SKR"})


@lru_cache(maxsize=1)
def _dictionary() -> dict[str, tuple[str, ...]]:
    entries: dict[str, tuple[str, ...]] = {}
    data = files("speakjet_duet.lyrics").joinpath("data/cmudict.dict")
    with data.open("r", encoding="utf-8") as source:
        for line in source:
            parts = line.strip().split()
            if len(parts) < 2:
                continue
            word = re.sub(r"\(\d+\)$", "", parts[0].lower())
            if word not in entries and all(re.sub(r"[012]$", "", p) in PHONES for p in parts[1:]):
                entries[word] = tuple(parts[1:])
    return entries


def lookup_cmu(word: str) -> list[list[str]] | None:
    """Return syllables mapped to MSA names, or None for absent words."""
    raw = _dictionary().get(word.lower())
    if raw is None:
        return None
    arp = [re.sub(r"[012]$", "", p) for p in raw]
    # Collapse /j u/ into the SpeakJet's built-in /yu/ glide.
    phones: list[str] = []
    vowel_positions: list[int] = []
    i = 0
    while i < len(arp):
        if arp[i:i + 2] in (["Y", "UW"], ["Y", "UH"]):
            vowel_positions.append(len(phones))
            phones.append("IYUW")
            i += 2
        elif arp[i:i + 2] == ["Y", "EH"]:
            vowel_positions.append(len(phones))
            phones.append("IYEH")
            i += 2
        elif arp[i] == "AH" and raw[i].endswith("0"):
            vowel_positions.append(len(phones))
            phones.append("AX")
            i += 1
        else:
            if arp[i] in VOWELS:
                vowel_positions.append(len(phones))
            phones.append(PHONES[arp[i]])
            i += 1

    # Use the source vowel count and put legal consonant clusters at the next
    # syllable onset. Each output syllable retains exactly one vowel nucleus.
    if not vowel_positions:
        return None
    syllables: list[list[str]] = []
    consonant_names = {v: k for k, v in PHONES.items() if k not in VOWELS}
    start = 0
    for left, right in zip(vowel_positions, vowel_positions[1:]):
        cluster = phones[left + 1:right]
        onset_length = 1 if cluster else 0
        for length in range(min(3, len(cluster)), 1, -1):
            # Compare MSA consonants by their ARPAbet source names via reverse map.
            if "".join(consonant_names.get(p, "") for p in cluster[-length:]) in VALID_ONSETS:
                onset_length = length
                break
        boundary = right - onset_length
        syllables.append(phones[start:boundary])
        start = boundary
    syllables.append(phones[start:])
    return syllables
