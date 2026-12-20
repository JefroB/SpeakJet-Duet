"""Raspberry Pi 500 and Pi 400 hardware profiles and safe platform discovery.

Strictly matches reference/Hardware_Contract_A0.json.
Never imports pyserial or gpiod at module load time so Software Preview runs
hardware-free on Pi 500, Pi 400, and Windows.
"""

from __future__ import annotations

import platform
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


@dataclass(frozen=True)
class PinContract:
    physical_pin: int
    bcm: int
    net: str
    direction: str
    role: str
    baud: Optional[int] = None
    safe_initial_value: Optional[int] = None
    input_bias: Optional[str] = None
    restriction: str = ""


A0_PIN_CONTRACT: tuple[PinContract, ...] = (
    PinContract(8, 14, "PI_SJ_A_TX", "Pi output", "voice_a_uart_tx", baud=9600),
    PinContract(32, 12, "PI_SJ_B_TX", "Pi output", "voice_b_uart_tx", baud=9600),
    PinContract(29, 5, "MIDI_RX", "Pi input", "din_midi_rx", baud=31250),
    PinContract(36, 16, "SJ_A_BUSY", "Pi input", "buffer_half_full", input_bias="disabled"),
    PinContract(38, 20, "SJ_B_BUSY", "Pi input", "buffer_half_full", input_bias="disabled"),
    PinContract(40, 21, "PI_RESET", "Pi output", "shared_reset_request", safe_initial_value=0),
    PinContract(15, 22, "PI_LED_A", "Pi output", "activity_led_a", safe_initial_value=0),
    PinContract(16, 23, "PI_LED_B", "Pi output", "activity_led_b", safe_initial_value=0),
    PinContract(
        37,
        26,
        "SJ_RESET_N",
        "Pi input only",
        "shared_reset_monitor",
        input_bias="disabled",
        restriction="Never configure as an output; physical reset button/Q1 can ground this net.",
    ),
)


@dataclass(frozen=True)
class PiHardwareProfile:
    profile_id: str
    display_name: str
    voice_a_uart: int
    voice_b_uart: int
    din_rx_uart: int
    gpio_controller_family: str
    config_lines: tuple[str, ...]
    bluetooth_warning: str = ""
    service_review: str = ""


PI500_PROFILE = PiHardwareProfile(
    profile_id="pi500",
    display_name="Raspberry Pi 500 (RP1)",
    voice_a_uart=0,
    voice_b_uart=4,
    din_rx_uart=2,
    gpio_controller_family="RP1",
    config_lines=(
        "dtoverlay=uart0-pi5",
        "dtoverlay=uart2-pi5",
        "dtoverlay=uart4-pi5",
    ),
    bluetooth_warning="Onboard Bluetooth is unaffected on Pi 500.",
    service_review="Disable serial console/getty on UART0, UART2, UART4. Leave CTS/RTS and RS485 off.",
)

PI400_PROFILE = PiHardwareProfile(
    profile_id="pi400",
    display_name="Raspberry Pi 400 (BCM2711)",
    voice_a_uart=0,
    voice_b_uart=5,
    din_rx_uart=3,
    gpio_controller_family="Broadcom BCM2711",
    config_lines=(
        "enable_uart=1",
        "dtoverlay=disable-bt",
        "dtoverlay=uart3",
        "dtoverlay=uart5",
    ),
    bluetooth_warning=(
        "IMPORTANT: The baseline Pi 400 hardware profile disables onboard Bluetooth "
        "(dtoverlay=disable-bt) to release UART0 for Voice A. Software Preview does NOT need this change."
    ),
    service_review="Disable hciuart where present; remove serial consoles/gettys on selected UARTs; keep CTS/RTS off.",
)

HARDWARE_PROFILES: Dict[str, PiHardwareProfile] = {
    "pi500": PI500_PROFILE,
    "pi400": PI400_PROFILE,
}


@dataclass
class HostPlatformInfo:
    os_name: str
    machine: str
    python_version: str
    pi_model: str = ""
    detected_profile: Optional[str] = None
    hardware_capable_os: bool = False
    candidate_uarts: List[str] = field(default_factory=list)
    candidate_gpiochips: List[str] = field(default_factory=list)
    pyserial_available: bool = False
    gpiod_available: bool = False


def detect_host_platform(check_hardware_deps: bool = False) -> HostPlatformInfo:
    """Safely inspect host OS and Pi model without opening any UART or GPIO."""
    os_name = platform.system()
    info = HostPlatformInfo(
        os_name=os_name,
        machine=platform.machine(),
        python_version=platform.python_version(),
        hardware_capable_os=(os_name == "Linux"),
    )

    if os_name == "Linux":
        model_path = Path("/proc/device-tree/model")
        if model_path.exists():
            try:
                model = model_path.read_text(encoding="utf-8", errors="ignore").replace("\x00", "").strip()
                info.pi_model = model
                low = model.lower()
                if "500" in low or "pi 5" in low:
                    info.detected_profile = "pi500"
                elif "400" in low or "pi 4" in low:
                    info.detected_profile = "pi400"
            except OSError:
                pass

        dev_dir = Path("/dev")
        if dev_dir.exists():
            info.candidate_uarts = sorted(str(p) for p in dev_dir.glob("ttyAMA*"))
            info.candidate_gpiochips = sorted(str(p) for p in dev_dir.glob("gpiochip*"))

    if check_hardware_deps:
        try:
            import importlib.util

            info.pyserial_available = importlib.util.find_spec("serial") is not None
            info.gpiod_available = importlib.util.find_spec("gpiod") is not None
        except Exception:
            pass

    return info


def build_config_diff_preview(profile_id: str, existing_config_text: str = "") -> str:
    """Generate a human-readable proposed /boot/firmware/config.txt diff (read-only preview)."""
    prof = HARDWARE_PROFILES[profile_id]
    existing_lines = {line.strip() for line in existing_config_text.splitlines()}
    lines = [
        f"# Proposed /boot/firmware/config.txt additions for {prof.display_name}",
        f"# GPIO controller family: {prof.gpio_controller_family}",
        f"# {prof.bluetooth_warning}",
        f"# {prof.service_review}",
        "",
    ]
    for cfg in prof.config_lines:
        prefix = "  (already present) " if cfg in existing_lines else "+ "
        lines.append(f"{prefix}{cfg}")
    return "\n".join(lines)
