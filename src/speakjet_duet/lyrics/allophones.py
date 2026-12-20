"""SpeakJet MSA allophone table (codes 128-199) with formant synthesis metadata.

Allophone codes follow the Magnevation SpeakJet User Manual Rev 1.1 (MSA sound table).
Formant targets (F1, F2, F3 in Hz and bandwidths) are approximate vocal-tract parameters
for the local Software Preview renderer; they do not claim exact physical chip timbre.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple


@dataclass(frozen=True)
class AllophoneSpec:
    name: str
    code: int
    category: str  # "vowel", "diphthong", "liquid", "nasal", "fricative", "plosive", "affricate", "pause"
    voiced: bool
    duration_ms: int
    f1: float
    f2: float
    f3: float
    b1: float = 80.0
    b2: float = 110.0
    b3: float = 170.0
    noise_level: float = 0.0
    noise_center_hz: float = 3200.0
    glide_target: Optional[Tuple[float, float, float]] = None  # For diphthongs (F1, F2, F3)
    example: str = ""


# Complete core SpeakJet speech allophones (128-199)
ALLOPHONE_LIST = (
    # Vowels (128-140)
    AllophoneSpec("IY", 128, "vowel", True, 70, 280, 2250, 2900, 60, 90, 150, example="see"),
    AllophoneSpec("IH", 129, "vowel", True, 70, 400, 1950, 2550, 70, 100, 150, example="sit"),
    AllophoneSpec("EY", 130, "diphthong", True, 90, 480, 1850, 2550, 70, 100, 150, glide_target=(320, 2200, 2850), example="say"),
    AllophoneSpec("EH", 131, "vowel", True, 70, 550, 1770, 2490, 75, 100, 160, example="met"),
    AllophoneSpec("AY", 132, "vowel", True, 70, 660, 1700, 2410, 80, 110, 160, example="cat"),
    AllophoneSpec("AX", 133, "vowel", True, 70, 500, 1500, 2450, 80, 110, 160, example="about"),
    AllophoneSpec("UX", 134, "vowel", True, 70, 440, 1020, 2240, 75, 100, 150, example="book"),
    AllophoneSpec("OH", 135, "vowel", True, 70, 570, 840, 2410, 80, 100, 160, example="saw"),
    AllophoneSpec("AW", 136, "vowel", True, 70, 730, 1090, 2440, 85, 110, 160, example="father"),
    AllophoneSpec("OW", 137, "diphthong", True, 90, 500, 900, 2350, 75, 100, 150, glide_target=(330, 780, 2250), example="go"),
    AllophoneSpec("UH", 138, "vowel", True, 70, 620, 1220, 2450, 80, 110, 160, example="cut"),
    AllophoneSpec("UW", 139, "vowel", True, 70, 310, 870, 2250, 65, 95, 150, example="two"),
    AllophoneSpec("MM", 140, "nasal", True, 70, 280, 1100, 2200, 90, 140, 200, example="mom"),
    # Nasals & Liquids (141-149)
    AllophoneSpec("NE", 141, "nasal", True, 70, 300, 1450, 2450, 90, 140, 200, example="no"),
    AllophoneSpec("NO", 142, "nasal", True, 70, 300, 1300, 2350, 90, 140, 200, example="on"),
    AllophoneSpec("NGE", 143, "nasal", True, 70, 320, 1750, 2400, 95, 150, 200, example="sing"),
    AllophoneSpec("NGO", 144, "nasal", True, 70, 320, 1200, 2300, 95, 150, 200, example="song"),
    AllophoneSpec("LE", 145, "liquid", True, 70, 360, 1300, 2700, 80, 120, 180, example="let"),
    AllophoneSpec("LO", 146, "liquid", True, 70, 380, 950, 2550, 80, 120, 180, example="all"),
    AllophoneSpec("WW", 147, "liquid", True, 70, 300, 680, 2200, 70, 100, 160, example="we"),
    AllophoneSpec("RR", 148, "liquid", True, 70, 420, 1300, 1650, 80, 110, 140, example="red"),
    AllophoneSpec("IYRR", 149, "diphthong", True, 110, 300, 2200, 2750, 70, 100, 150, glide_target=(450, 1350, 1680), example="near"),
    # R-colored & diphthongs (150-164)
    AllophoneSpec("EYRR", 150, "diphthong", True, 110, 520, 1800, 2450, 75, 105, 150, glide_target=(460, 1350, 1680), example="care"),
    AllophoneSpec("AXRR", 151, "vowel", True, 90, 490, 1350, 1690, 80, 110, 150, example="bird"),
    AllophoneSpec("AWRR", 152, "diphthong", True, 110, 700, 1100, 2400, 85, 110, 160, glide_target=(480, 1300, 1680), example="star"),
    AllophoneSpec("OWRR", 153, "diphthong", True, 110, 520, 880, 2350, 80, 105, 160, glide_target=(460, 1250, 1680), example="more"),
    AllophoneSpec("EYIY", 154, "diphthong", True, 110, 500, 1820, 2520, 75, 100, 150, glide_target=(300, 2220, 2850), example="make"),
    AllophoneSpec("OHIY", 155, "diphthong", True, 120, 540, 880, 2400, 80, 105, 160, glide_target=(320, 2150, 2750), example="boy"),
    AllophoneSpec("OWIY", 156, "diphthong", True, 120, 540, 920, 2380, 80, 105, 160, glide_target=(320, 2150, 2750), example="toy"),
    AllophoneSpec("OHIH", 157, "diphthong", True, 120, 720, 1180, 2450, 80, 110, 160, glide_target=(360, 2100, 2700), example="my"),
    AllophoneSpec("IYEH", 158, "diphthong", True, 110, 320, 2200, 2850, 70, 100, 150, glide_target=(540, 1750, 2480), example="yes"),
    AllophoneSpec("EHLL", 159, "liquid", True, 90, 520, 1400, 2550, 85, 120, 170, example="bell"),
    AllophoneSpec("IYUW", 160, "diphthong", True, 110, 300, 2180, 2820, 70, 100, 150, glide_target=(310, 880, 2240), example="music"),
    AllophoneSpec("AXUW", 161, "diphthong", True, 110, 680, 1220, 2450, 80, 110, 160, glide_target=(340, 820, 2240), example="now"),
    AllophoneSpec("IHWW", 162, "diphthong", True, 110, 420, 1850, 2500, 75, 105, 155, glide_target=(310, 740, 2200), example="few"),
    AllophoneSpec("AYWW", 163, "diphthong", True, 110, 680, 1300, 2440, 80, 110, 160, glide_target=(340, 780, 2220), example="out"),
    AllophoneSpec("OWWW", 164, "diphthong", True, 110, 500, 900, 2360, 75, 105, 155, glide_target=(320, 760, 2220), example="show"),
    # Affricates & Fricatives (165-189)
    AllophoneSpec("JH", 165, "affricate", True, 65, 320, 1950, 2650, 90, 140, 200, noise_level=0.45, noise_center_hz=2800, example="joy"),
    AllophoneSpec("VV", 166, "fricative", True, 55, 320, 1350, 2450, 90, 150, 220, noise_level=0.16, noise_center_hz=2600, example="voice"),
    AllophoneSpec("ZZ", 167, "fricative", True, 65, 300, 1650, 2700, 90, 140, 200, noise_level=0.55, noise_center_hz=4600, example="zoo"),
    AllophoneSpec("ZH", 168, "fricative", True, 65, 320, 1900, 2600, 90, 140, 200, noise_level=0.50, noise_center_hz=2700, example="vision"),
    AllophoneSpec("DH", 169, "fricative", True, 60, 340, 1500, 2500, 90, 140, 200, noise_level=0.38, noise_center_hz=3200, example="the"),
    AllophoneSpec("BE", 170, "plosive", True, 45, 260, 1150, 2300, 90, 140, 200, noise_level=0.22, noise_center_hz=1200, example="be"),
    AllophoneSpec("BO", 171, "plosive", True, 45, 260, 950, 2200, 90, 140, 200, noise_level=0.22, noise_center_hz=1100, example="boat"),
    AllophoneSpec("EB", 172, "plosive", True, 45, 260, 1100, 2250, 90, 140, 200, noise_level=0.20, noise_center_hz=1200, example="web"),
    AllophoneSpec("OB", 173, "plosive", True, 45, 260, 950, 2200, 90, 140, 200, noise_level=0.20, noise_center_hz=1100, example="rob"),
    AllophoneSpec("DE", 174, "plosive", True, 45, 280, 1750, 2650, 90, 140, 200, noise_level=0.28, noise_center_hz=2800, example="day"),
    AllophoneSpec("DO", 175, "plosive", True, 45, 280, 1550, 2550, 90, 140, 200, noise_level=0.28, noise_center_hz=2600, example="do"),
    AllophoneSpec("ED", 176, "plosive", True, 45, 280, 1700, 2600, 90, 140, 200, noise_level=0.25, noise_center_hz=2700, example="red"),
    AllophoneSpec("OD", 177, "plosive", True, 45, 280, 1500, 2500, 90, 140, 200, noise_level=0.25, noise_center_hz=2500, example="nod"),
    AllophoneSpec("GE", 178, "plosive", True, 45, 270, 2050, 2500, 90, 140, 200, noise_level=0.25, noise_center_hz=2200, example="get"),
    AllophoneSpec("GO", 179, "plosive", True, 45, 270, 1250, 2300, 90, 140, 200, noise_level=0.25, noise_center_hz=1800, example="go"),
    AllophoneSpec("EG", 180, "plosive", True, 45, 270, 1950, 2480, 90, 140, 200, noise_level=0.22, noise_center_hz=2100, example="egg"),
    AllophoneSpec("OG", 181, "plosive", True, 45, 270, 1200, 2280, 90, 140, 200, noise_level=0.22, noise_center_hz=1750, example="dog"),
    AllophoneSpec("CH", 182, "affricate", False, 65, 400, 2000, 2800, 120, 180, 250, noise_level=0.85, noise_center_hz=3100, example="chip"),
    AllophoneSpec("HE", 183, "fricative", False, 45, 450, 1800, 2600, 140, 200, 260, noise_level=0.24, noise_center_hz=2100, example="he"),
    AllophoneSpec("HO", 184, "fricative", False, 45, 500, 1100, 2400, 140, 200, 260, noise_level=0.24, noise_center_hz=1600, example="home"),
    AllophoneSpec("WH", 185, "fricative", False, 50, 380, 900, 2300, 140, 200, 260, noise_level=0.28, noise_center_hz=1400, example="who"),
    AllophoneSpec("FF", 186, "fricative", False, 65, 400, 1400, 2500, 140, 200, 260, noise_level=0.72, noise_center_hz=3600, example="fun"),
    AllophoneSpec("SE", 187, "fricative", False, 55, 380, 1750, 2850, 120, 180, 250, noise_level=0.48, noise_center_hz=5200, example="see"),
    AllophoneSpec("SO", 188, "fricative", False, 55, 380, 1650, 2800, 120, 180, 250, noise_level=0.48, noise_center_hz=4900, example="so"),
    AllophoneSpec("SH", 189, "fricative", False, 70, 380, 2000, 2650, 120, 180, 250, noise_level=0.88, noise_center_hz=2700, example="she"),
    # Unvoiced fricatives & plosives (190-199)
    AllophoneSpec("TH", 190, "fricative", False, 65, 400, 1600, 2600, 140, 200, 260, noise_level=0.65, noise_center_hz=4200, example="with"),
    AllophoneSpec("TT", 191, "plosive", False, 45, 380, 1800, 2750, 120, 180, 250, noise_level=0.78, noise_center_hz=3800, example="to"),
    AllophoneSpec("TU", 192, "plosive", False, 45, 380, 1500, 2600, 120, 180, 250, noise_level=0.75, noise_center_hz=3400, example="two"),
    AllophoneSpec("TS", 193, "affricate", False, 60, 380, 1800, 2800, 120, 180, 250, noise_level=0.85, noise_center_hz=4800, example="its"),
    AllophoneSpec("KE", 194, "plosive", False, 45, 380, 2100, 2650, 120, 180, 250, noise_level=0.75, noise_center_hz=2600, example="make"),
    AllophoneSpec("KO", 195, "plosive", False, 45, 380, 1300, 2400, 120, 180, 250, noise_level=0.75, noise_center_hz=1900, example="call"),
    AllophoneSpec("EK", 196, "plosive", False, 45, 380, 2000, 2600, 120, 180, 250, noise_level=0.70, noise_center_hz=2500, example="sic"),
    AllophoneSpec("OK", 197, "plosive", False, 45, 380, 1250, 2350, 120, 180, 250, noise_level=0.70, noise_center_hz=1850, example="rock"),
    AllophoneSpec("PE", 198, "plosive", False, 45, 360, 1200, 2350, 120, 180, 250, noise_level=0.72, noise_center_hz=1400, example="play"),
    AllophoneSpec("PO", 199, "plosive", False, 45, 360, 1000, 2250, 120, 180, 250, noise_level=0.72, noise_center_hz=1250, example="pop"),
)

ALLOPHONES_BY_NAME: Dict[str, AllophoneSpec] = {a.name: a for a in ALLOPHONE_LIST}
ALLOPHONES_BY_CODE: Dict[int, AllophoneSpec] = {a.code: a for a in ALLOPHONE_LIST}

VOWEL_CATEGORIES = frozenset({"vowel", "diphthong"})


def get_allophone(name: str) -> Optional[AllophoneSpec]:
    return ALLOPHONES_BY_NAME.get(name.strip().upper())


def is_valid_allophone(name: str) -> bool:
    return name.strip().upper() in ALLOPHONES_BY_NAME


def is_vowel_allophone(name: str) -> bool:
    spec = get_allophone(name)
    return spec is not None and spec.category in VOWEL_CATEGORIES
