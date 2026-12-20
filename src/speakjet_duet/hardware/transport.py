"""Hardware bring-up helpers (Ready probe, diagnostic export).

Optional dependencies (pyserial, gpiod) are imported lazily ONLY when hardware actions are invoked.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from speakjet_duet import APP_NAME, RENDERER_VERSION, __version__
from speakjet_duet.hardware.profiles import HostPlatformInfo, detect_host_platform
from speakjet_duet.models.capabilities import BackendMode, CapabilityRegistry
from speakjet_duet.protocol.encoder import READY_COMMAND


@dataclass
class ReadyProbeResult:
    ok: bool
    dry_run: bool
    device: str
    bytes_hex: str
    message: str


def send_ready_probe(device: str, dry_run: bool = True) -> ReadyProbeResult:
    """Send the verified 5-byte Ready command (5C 30 56 5C 41) at 9600 8N1.

    In dry_run mode, never opens any serial port.
    """
    hex_str = READY_COMMAND.hex(" ").upper()
    if dry_run:
        return ReadyProbeResult(
            ok=True,
            dry_run=True,
            device=device or "(dry-run)",
            bytes_hex=hex_str,
            message=f"Dry run: would send {hex_str} (\\0V\\A) at 9600 8N1, no flow control.",
        )

    if not device:
        return ReadyProbeResult(
            ok=False,
            dry_run=False,
            device="",
            bytes_hex=hex_str,
            message="No serial device path selected.",
        )

    try:
        import serial  # Lazy optional import
    except ImportError:
        return ReadyProbeResult(
            ok=False,
            dry_run=False,
            device=device,
            bytes_hex=hex_str,
            message="pyserial is not installed. Install optional hardware dependencies on the Raspberry Pi.",
        )

    try:
        with serial.Serial(
            port=device,
            baudrate=9600,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=1.0,
            write_timeout=1.0,
            xonxoff=False,
            rtscts=False,
            dsrdtr=False,
            exclusive=True,
        ) as ser:
            written = ser.write(READY_COMMAND)
            ser.flush()
            if written != len(READY_COMMAND):
                return ReadyProbeResult(
                    ok=False,
                    dry_run=False,
                    device=device,
                    bytes_hex=hex_str,
                    message=f"Partial write ({written}/{len(READY_COMMAND)} bytes) to {device}.",
                )
        return ReadyProbeResult(
            ok=True,
            dry_run=False,
            device=device,
            bytes_hex=hex_str,
            message=f"Sent {hex_str} to {device} at 9600 8N1. Listen for 'Ready' on that voice's analog output.",
        )
    except Exception as exc:
        return ReadyProbeResult(
            ok=False,
            dry_run=False,
            device=device,
            bytes_hex=hex_str,
            message=f"Failed to send Ready probe to {device}: {exc}",
        )


def export_diagnostic_report(
    output_path: str | Path,
    backend_mode: BackendMode,
    capabilities: CapabilityRegistry,
    audio_status: str,
    recent_logs: List[str],
    protocol_trace: Optional[List[dict]] = None,
    include_lyrics: bool = False,
    lyrics_snapshot: Optional[Dict[str, str]] = None,
) -> Path:
    """Export a standalone diagnostic report JSON (excludes lyrics unless user opts in)."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    host: HostPlatformInfo = detect_host_platform(check_hardware_deps=backend_mode.is_hardware)

    report: Dict[str, Any] = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "application": APP_NAME,
        "app_version": __version__,
        "renderer_version": RENDERER_VERSION,
        "active_backend": backend_mode.value,
        "active_backend_label": backend_mode.display_label,
        "host": {
            "os": host.os_name,
            "machine": host.machine,
            "python": host.python_version,
            "pi_model": host.pi_model,
            "detected_profile": host.detected_profile,
            "candidate_uarts": host.candidate_uarts,
            "candidate_gpiochips": host.candidate_gpiochips,
            "pyserial_available": host.pyserial_available,
            "gpiod_available": host.gpiod_available,
        },
        "audio_status": audio_status,
        "capabilities": capabilities.to_dict(),
        "recent_logs": list(recent_logs[-200:]),
        "protocol_trace": list((protocol_trace or [])[-200:]),
    }
    if include_lyrics and lyrics_snapshot is not None:
        report["lyrics"] = dict(lyrics_snapshot)

    target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target
