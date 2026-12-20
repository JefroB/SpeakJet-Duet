"""Deterministic SpeakJet serial, 64-byte FIFO, and SCP protocol simulator."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Deque, List, Optional

from speakjet_duet.lyrics.allophones import ALLOPHONES_BY_CODE
from speakjet_duet.protocol.encoder import (
    MSA_BEND,
    MSA_PITCH,
    MSA_PORTCTR,
    MSA_REPEAT,
    MSA_RESET_PARAMS,
    MSA_SPEED,
    MSA_VOLUME,
    READY_COMMAND,
    SCP_ESCAPE,
    TWO_BYTE_MSA_COMMANDS,
    ProtocolTransaction,
    chunk_msa_payload,
)

MSA_FIFO_CAPACITY = 64
MSA_HALF_FULL_THRESHOLD = 32
MS_PER_BYTE_9600 = (10.0 / 9600.0) * 1000.0  # ~1.0417 ms at 9600 8N1


@dataclass
class TraceEvent:
    timestamp_ms: float
    timeline: str  # "musical", "host_queue", "tx_wire", "chip_exec", "fault"
    voice: str
    detail: str
    data_hex: str = ""


@dataclass
class SimulatedChipState:
    volume: int = 96
    speed: int = 114
    pitch_hz: int = 88
    timbre_bend: int = 5
    port_ctr: int = 7
    fifo: Deque[int] = field(default_factory=deque)
    stuck_busy_injected: bool = False
    partial_write_limit: Optional[int] = None
    fail_after_bytes: Optional[int] = None
    bytes_written_total: int = 0
    in_scp_mode: bool = False
    fault: Optional[str] = None
    ready_announcements: int = 0

    @property
    def buffer_half_full(self) -> bool:
        return self.stuck_busy_injected or len(self.fifo) >= MSA_HALF_FULL_THRESHOLD


class SpeakJetProtocolSimulator:
    """Models one SpeakJet voice's bounded host queue, 9600-baud wire, 64-byte FIFO, and D2 half-full."""

    def __init__(self, voice_name: str = "A", max_host_queue: int = 64) -> None:
        self.voice_name = voice_name
        self.max_host_queue = max_host_queue
        self.state = SimulatedChipState()
        self.host_queue: Deque[ProtocolTransaction] = deque()
        self.trace: List[TraceEvent] = []
        self.now_ms: float = 0.0
        self.generation: int = 0
        self._pending_bytes: bytearray = bytearray()

    def _log(self, timeline: str, detail: str, data: bytes = b"") -> None:
        self.trace.append(
            TraceEvent(
                timestamp_ms=round(self.now_ms, 3),
                timeline=timeline,
                voice=self.voice_name,
                detail=detail,
                data_hex=data.hex(" ") if data else "",
            )
        )
        if len(self.trace) > 2000:
            del self.trace[:500]

    def enqueue(self, tx: ProtocolTransaction) -> bool:
        """Queue a protocol transaction in the bounded host queue."""
        if self.state.fault is not None:
            self._log("fault", f"Rejected enqueue while faulted: {self.state.fault}")
            return False
        if len(self.host_queue) >= self.max_host_queue:
            self._log("fault", "Host queue full; dropping transaction")
            return False
        tagged = ProtocolTransaction(
            kind=tx.kind,
            payload=tx.payload,
            description=tx.description,
            generation=self.generation,
        )
        self.host_queue.append(tagged)
        self._log("host_queue", f"Queued {tx.kind}: {tx.description}", tx.payload)
        return True

    def cancel_pending(self) -> int:
        """Advance generation and discard unsubmitted host transactions."""
        self.generation += 1
        dropped = len(self.host_queue)
        self.host_queue.clear()
        self._log("host_queue", f"Cancelled {dropped} queued transactions (gen={self.generation})")
        return dropped

    def hard_reset(self) -> None:
        """Simulate shared hardware reset: clears FIFO, host queue, and restores defaults."""
        self.generation += 1
        self.host_queue.clear()
        self._pending_bytes.clear()
        self.state = SimulatedChipState()
        self._log("chip_exec", "Shared reset executed; chip FIFO and registers cleared")

    def step(self, delta_ms: float) -> List[str]:
        """Advance simulated clock, drain host queue respecting D2 half-full, and execute FIFO bytes."""
        self.now_ms += max(0.0, delta_ms)
        executed: List[str] = []

        # 1. Try transmitting from host_queue if D2 half-full is low
        if not self.state.buffer_half_full and self.state.fault is None:
            while self.host_queue and not self.state.buffer_half_full:
                tx = self.host_queue.popleft()
                if tx.generation != self.generation:
                    self._log("host_queue", f"Discarded stale generation tx: {tx.description}")
                    continue

                if tx.kind == "ready" or tx.payload == READY_COMMAND:
                    self._write_wire(tx.payload, is_scp=True)
                    if self.state.fault is None:
                        self.state.ready_announcements += 1
                        self._log("chip_exec", "Audible Ready command executed (simulated)")
                        executed.append("READY")
                    break

                if tx.kind == "scp":
                    # Only documented Ready probe is supported in this simulator
                    self.state.fault = f"Unsupported SCP command in simulator: {tx.payload.hex(' ')}"
                    self._log("fault", self.state.fault, tx.payload)
                    break

                # Ordinary MSA transaction: chunk to <= 8 bytes preserving command pairs
                chunks = chunk_msa_payload(tx.payload, max_chunk=8)
                for chunk in chunks:
                    if self.state.buffer_half_full:
                        # Re-queue remainder at front
                        rem_idx = chunks.index(chunk)
                        rem = b"".join(chunks[rem_idx:])
                        self.host_queue.appendleft(
                            ProtocolTransaction(tx.kind, rem, f"{tx.description} (remainder)", tx.generation)
                        )
                        break
                    ok = self._write_wire(chunk, is_scp=False)
                    if not ok:
                        break
                if self.state.fault is not None:
                    break
        elif self.state.stuck_busy_injected and self.host_queue:
            self._log("fault", "Waiting: D2 half-full stuck high; feeding paused")

        # 2. Execute buffered MSA bytes from chip FIFO
        executed.extend(self._execute_fifo())
        return executed

    def _write_wire(self, data: bytes, is_scp: bool) -> bool:
        """Write bytes to simulated UART with optional partial-write/failure injection."""
        to_write = data
        if self.state.partial_write_limit is not None and len(data) > self.state.partial_write_limit:
            partial = data[: self.state.partial_write_limit]
            self.state.bytes_written_total += len(partial)
            self._log("tx_wire", f"Partial UART write ({len(partial)}/{len(data)} bytes)", partial)
            self.state.fault = (
                f"Partial UART write fault ({len(partial)}/{len(data)} bytes); framing uncertain"
            )
            self._log("fault", self.state.fault)
            return False

        if (
            self.state.fail_after_bytes is not None
            and self.state.bytes_written_total + len(to_write) > self.state.fail_after_bytes
        ):
            allowed = max(0, self.state.fail_after_bytes - self.state.bytes_written_total)
            if allowed > 0:
                self._log("tx_wire", f"Partial write before I/O failure ({allowed} bytes)", to_write[:allowed])
            self.state.fault = "UART write I/O failure"
            self._log("fault", self.state.fault)
            return False

        self.state.bytes_written_total += len(to_write)
        self.now_ms += len(to_write) * MS_PER_BYTE_9600
        self._log("tx_wire", f"Sent {len(to_write)} bytes at 9600 8N1", to_write)

        if not is_scp:
            for b in to_write:
                if len(self.state.fifo) >= MSA_FIFO_CAPACITY:
                    self.state.fault = "Simulated 64-byte MSA FIFO overflow"
                    self._log("fault", self.state.fault)
                    return False
                self.state.fifo.append(b)
        return True

    def _execute_fifo(self) -> List[str]:
        executed: List[str] = []
        while self.state.fifo:
            b = self.state.fifo[0]
            if b == SCP_ESCAPE:
                self.state.fifo.popleft()
                self.state.fault = "Unsupported raw SCP escape byte inside MSA stream"
                self._log("fault", self.state.fault)
                break
            if b == MSA_REPEAT:
                if len(self.state.fifo) < 3:
                    break
                self.state.fifo.popleft()
                cnt = self.state.fifo.popleft()
                code = self.state.fifo.popleft()
                spec = ALLOPHONES_BY_CODE.get(code)
                label = spec.name if spec else f"CODE_{code}"
                executed.append(f"REPEAT({cnt}x{label})")
                self._log("chip_exec", f"Repeat {cnt}x {label}")
            elif b in TWO_BYTE_MSA_COMMANDS:
                if len(self.state.fifo) < 2:
                    break
                cmd = self.state.fifo.popleft()
                arg = self.state.fifo.popleft()
                if cmd == MSA_VOLUME:
                    self.state.volume = arg
                    executed.append(f"VOL={arg}")
                elif cmd == MSA_SPEED:
                    self.state.speed = arg
                    executed.append(f"SPD={arg}")
                elif cmd == MSA_PITCH:
                    self.state.pitch_hz = arg
                    executed.append(f"PITCH={arg}Hz")
                elif cmd == MSA_BEND:
                    self.state.timbre_bend = arg
                    executed.append(f"BEND={arg}")
                elif cmd == MSA_PORTCTR:
                    self.state.port_ctr = arg
                    executed.append(f"PORTCTR={arg}")
                else:
                    executed.append(f"CMD_{cmd}={arg}")
                self._log("chip_exec", executed[-1])
            elif b == MSA_RESET_PARAMS:
                self.state.fifo.popleft()
                self.state.volume = 96
                self.state.speed = 114
                self.state.pitch_hz = 88
                self.state.timbre_bend = 5
                executed.append("PARAM_RESET")
                self._log("chip_exec", "Parameter reset (not an acoustic stop)")
            else:
                self.state.fifo.popleft()
                spec = ALLOPHONES_BY_CODE.get(b)
                if spec is not None:
                    executed.append(spec.name)
                    self._log("chip_exec", f"Allophone {spec.name} ({b})")
                else:
                    executed.append(f"MSA_{b}")
                    self._log("chip_exec", f"MSA code {b}")
        return executed
