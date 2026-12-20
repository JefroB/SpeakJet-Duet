"""Shared articulation engine and runtime controller."""

from speakjet_duet.engine.articulation import (
    ArticulationPhrase,
    DerivedNoteAssignment,
    EngineAction,
    KeyInstance,
    TimelineScoreEvent,
    VoiceArticulationEngine,
    VoiceRuntimeState,
    apply_velocity_curve,
    build_sorted_timeline_events,
    derive_timeline_syllable_map,
    reconstruct_voice_state_at_tick,
)

__all__ = [
    "VoiceRuntimeState",
    "KeyInstance",
    "ArticulationPhrase",
    "EngineAction",
    "TimelineScoreEvent",
    "DerivedNoteAssignment",
    "VoiceArticulationEngine",
    "apply_velocity_curve",
    "build_sorted_timeline_events",
    "derive_timeline_syllable_map",
    "reconstruct_voice_state_at_tick",
]
