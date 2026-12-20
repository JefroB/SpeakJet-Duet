"""Separate capability records for Software Preview, Protocol Simulation, and Hardware."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict


class BackendMode(str, Enum):
    SOFTWARE_PREVIEW = "software_preview"
    PROTOCOL_SIMULATION = "protocol_simulation"
    HARDWARE_FINITE = "hardware_finite"
    HARDWARE_LIVE = "hardware_live"

    @property
    def display_label(self) -> str:
        return {
            BackendMode.SOFTWARE_PREVIEW: "Software Preview — approximate SpeakJet sound",
            BackendMode.PROTOCOL_SIMULATION: "Software Preview (Simulated hardware timing)",
            BackendMode.HARDWARE_FINITE: "Hardware — Finite-syllable prototype (Every note)",
            BackendMode.HARDWARE_LIVE: "Hardware — Validated live singing",
        }[self]

    @property
    def is_hardware(self) -> bool:
        return self in (BackendMode.HARDWARE_FINITE, BackendMode.HARDWARE_LIVE)


@dataclass
class PreviewCapabilities:
    """Capabilities of the local software audio preview. Never sets hardware proof gates."""

    two_voice_synthesis: bool = True
    automatic_legato: bool = True
    every_note: bool = True
    repeat_syllable: bool = True
    held_vowels: bool = True
    legato_retuning: bool = True
    per_voice_stop: bool = True
    hard_gate_release: bool = True
    articulated_release: bool = True
    wav_export: bool = True
    audio_meter: bool = True
    approximate_sound_disclaimer: str = (
        "Software Preview produces approximate SpeakJet-style formant audio. "
        "It does not establish physical chip timbre, sustained-vowel control, "
        "per-voice stop latency, or board audio levels."
    )


@dataclass
class HardwareProofGates:
    """Bench-validated hardware proof gates. Always False until proven on physical hardware."""

    basic_connection_verified: bool = False
    voice_a_ready_audible: bool = False
    voice_b_ready_audible: bool = False
    din_midi_verified: bool = False
    pitched_lyrics_verified: bool = False
    two_part_performance_verified: bool = False
    live_sustain_30s_verified: bool = False
    legato_retuning_verified: bool = False
    per_voice_stop_verified: bool = False
    sequenced_timing_verified: bool = False
    recovery_verified: bool = False
    pi400_profile_verified: bool = False
    pi500_profile_verified: bool = False
    provenance_notes: Dict[str, str] = field(default_factory=dict)

    @property
    def finite_syllable_ready(self) -> bool:
        return (
            self.basic_connection_verified
            and self.voice_a_ready_audible
            and self.voice_b_ready_audible
            and self.pitched_lyrics_verified
        )

    @property
    def live_singing_ready(self) -> bool:
        return (
            self.finite_syllable_ready
            and self.live_sustain_30s_verified
            and self.legato_retuning_verified
            and self.per_voice_stop_verified
        )


@dataclass
class CapabilityRegistry:
    """Holds preview and hardware capabilities strictly separated."""

    preview: PreviewCapabilities = field(default_factory=PreviewCapabilities)
    hardware: HardwareProofGates = field(default_factory=HardwareProofGates)

    def supports_articulation(self, backend: BackendMode, articulation_mode: str) -> tuple[bool, str]:
        """Check whether the given backend supports the requested articulation mode."""
        if backend in (BackendMode.SOFTWARE_PREVIEW, BackendMode.PROTOCOL_SIMULATION):
            return True, ""

        if backend == BackendMode.HARDWARE_FINITE:
            if articulation_mode == "automatic_legato":
                return (
                    False,
                    "Finite-syllable hardware prototype does not support Automatic legato "
                    "(held vowel sustain and retuning are not yet bench-validated). "
                    "Create an explicit converted copy using Every note, or switch to Software Preview.",
                )
            return True, ""

        if backend == BackendMode.HARDWARE_LIVE:
            if articulation_mode == "automatic_legato" and not self.hardware.live_singing_ready:
                return (
                    False,
                    "Live hardware singing proof gates (30s sustain, legato retuning, per-voice stop) "
                    "are not validated on this hardware profile.",
                )
            return True, ""

        return False, f"Unknown backend mode: {backend}"

    def to_dict(self) -> dict:
        return {
            "preview": {
                "two_voice_synthesis": self.preview.two_voice_synthesis,
                "automatic_legato": self.preview.automatic_legato,
                "held_vowels": self.preview.held_vowels,
                "per_voice_stop": self.preview.per_voice_stop,
                "wav_export": self.preview.wav_export,
                "note": "Software preview flags never satisfy hardware proof gates.",
            },
            "hardware_proof_gates": {
                "basic_connection_verified": self.hardware.basic_connection_verified,
                "voice_a_ready_audible": self.hardware.voice_a_ready_audible,
                "voice_b_ready_audible": self.hardware.voice_b_ready_audible,
                "din_midi_verified": self.hardware.din_midi_verified,
                "pitched_lyrics_verified": self.hardware.pitched_lyrics_verified,
                "two_part_performance_verified": self.hardware.two_part_performance_verified,
                "live_sustain_30s_verified": self.hardware.live_sustain_30s_verified,
                "legato_retuning_verified": self.hardware.legato_retuning_verified,
                "per_voice_stop_verified": self.hardware.per_voice_stop_verified,
                "sequenced_timing_verified": self.hardware.sequenced_timing_verified,
                "recovery_verified": self.hardware.recovery_verified,
                "pi400_profile_verified": self.hardware.pi400_profile_verified,
                "pi500_profile_verified": self.hardware.pi500_profile_verified,
                "finite_syllable_ready": self.hardware.finite_syllable_ready,
                "live_singing_ready": self.hardware.live_singing_ready,
            },
        }
