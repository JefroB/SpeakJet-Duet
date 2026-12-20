"""Hardware profiles, bring-up Ready probe, and diagnostics."""

from speakjet_duet.hardware.profiles import (
    A0_PIN_CONTRACT,
    HARDWARE_PROFILES,
    PI400_PROFILE,
    PI500_PROFILE,
    HostPlatformInfo,
    PiHardwareProfile,
    PinContract,
    build_config_diff_preview,
    detect_host_platform,
)
from speakjet_duet.hardware.transport import ReadyProbeResult, export_diagnostic_report, send_ready_probe

__all__ = [
    "PinContract",
    "A0_PIN_CONTRACT",
    "PiHardwareProfile",
    "PI500_PROFILE",
    "PI400_PROFILE",
    "HARDWARE_PROFILES",
    "HostPlatformInfo",
    "detect_host_platform",
    "build_config_diff_preview",
    "ReadyProbeResult",
    "send_ready_probe",
    "export_diagnostic_report",
]
