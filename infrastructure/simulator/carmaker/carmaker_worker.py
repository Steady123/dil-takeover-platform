"""CarMaker network worker: background thread for TCP read/write."""
from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from infrastructure.simulator.carmaker.carmaker_channels import (
    READ_CHANNELS,
    WRITE_CHANNELS,
    ReadChannel,
    WriteChannel,
)
from infrastructure.simulator.carmaker.carmaker_connection import CarMakerConnection

logger = logging.getLogger(__name__)


def _default_values() -> dict[str, float | int | None]:
    """Return the values of all read channels before the first read."""
    return {channel.field: channel.default for channel in READ_CHANNELS}


@dataclass(slots=True)
class ReadSnapshot:
    """Data of one CarMaker read. Never changed after the worker has published it."""
    seq: int = 0
    sim_time_s: float = 0.0
    wall_time_s: float = 0.0
    sim_status: int = -1
    selector_ctrl: int | None = None
    # Converted values by ``SimulatorState`` field, one per line of READ_CHANNELS.
    values: dict[str, float | int | None] = field(default_factory=_default_values)
    valid: bool = False

    @property
    def dm_gas(self) -> float:
        """IPGDriver throttle (0.0 to 1.0), for the soft-throttle mix."""
        return self.values["autopilot_gas"]

    @property
    def dm_brake(self) -> float:
        """IPGDriver brake (0.0 to 1.0), for the soft-throttle gate."""
        return self.values["autopilot_brake"]


@dataclass(slots=True)
class PendingCommand:
    """Command values by ``WriteChannel.command``; ``None`` releases the channel."""
    values: dict[str, float | int | None] = field(default_factory=dict)
    enqueue_time_s: float = 0.0


class CarMakerWorker:
    """Background thread that runs the TCP I/O with CarMaker.

    One thread does all cyclic reads and writes, so their requests and answers cannot mix on the one socket.
    ``_lock`` protects the handover of commands and snapshots between this thread and the control loop. It is
    never held during TCP I/O, so the control loop never waits for the network.
    """

    def __init__(self, conn: CarMakerConnection, sleep_s: float = 0.001):
        """Start the background thread and initialise snapshot/diagnostics counters."""
        self._conn = conn
        self._sleep_s = sleep_s

        # Which channels are currently overridden. Only the worker thread writes this.
        self._dva_active = {channel.command: False for channel in WRITE_CHANNELS}

        # Shared State
        self._lock = threading.Lock()
        self._latest_snapshot = ReadSnapshot(
            sim_status=conn.initial_status,
            valid=True,
            wall_time_s=time.perf_counter(),
        )
        # One slot instead of a queue: a newer command replaces one that was not sent yet.
        self._pending_command: PendingCommand | None = None

        # Diagnostics
        self._worker_cycle_count = 0
        self._read_fail_count = 0
        self._write_fail_count = 0
        self._last_read_exception: str | None = None
        self._last_write_exception: str | None = None
        # Latency diagnostics (updated each time a command is dequeued).
        self._last_cmd_queue_age_s: float = 0.0
        self._last_snapshot_age_at_cmd_s: float = 0.0
        # ObjByLane availability transition tracking for one-time logging.
        self._objbylane_missing_active = False

        # Thread
        self._stop_event = threading.Event()
        self._thread = threading.Thread(
            target=self._run,
            name="CarMakerNetworkWorker",
            daemon=True,
        )
        self._thread.start()

    # =================================================================
    # Public: snapshot read
    # =================================================================

    def get_snapshot(self) -> ReadSnapshot:
        """Return the latest snapshot in a thread-safe manner."""
        with self._lock:
            return self._latest_snapshot

    # =================================================================
    # Public: send command
    # =================================================================

    def send_command(
        self,
        steering_deg: float | None,
        gas: float | None,
        brake: float | None,
        selector: int | None = None,
    ) -> None:
        """Hand a new command over to the worker thread. ``None`` releases a channel."""
        command = PendingCommand(
            values={"steer": steering_deg, "gas": gas, "brake": brake, "selector": selector},
            enqueue_time_s=time.perf_counter(),
        )
        with self._lock:
            self._pending_command = command

    # =================================================================
    # Public: shutdown & debug
    # =================================================================

    def stop(self) -> None:
        """Stop the worker thread."""
        self._stop_event.set()
        if self._thread.is_alive():
            try:
                self._thread.join(timeout=1.0)
            except KeyboardInterrupt:
                logger.warning("Interrupted while waiting for CarMaker worker thread to stop")
                raise

    @property
    def dva_steer_active(self) -> bool:
        """True when the steering DVA channel is currently overridden."""
        return self._dva_active["steer"]

    @property
    def dva_gas_active(self) -> bool:
        """True when the accelerator DVA channel is currently overridden."""
        return self._dva_active["gas"]

    @property
    def dva_brake_active(self) -> bool:
        """True when the brake DVA channel is currently overridden."""
        return self._dva_active["brake"]

    @property
    def dva_selector_active(self) -> bool:
        """True when the selector DVA channel is currently overridden."""
        return self._dva_active["selector"]

    def get_diagnostics(self) -> dict:
        """Return worker diagnostics."""
        return {
            "worker_cycles": self._worker_cycle_count,
            "read_fails": self._read_fail_count,
            "write_fails": self._write_fail_count,
            "last_read_err": self._last_read_exception,
            "last_write_err": self._last_write_exception,
            "last_cmd_queue_age_s": self._last_cmd_queue_age_s,
            "last_snapshot_age_at_cmd_s": self._last_snapshot_age_at_cmd_s,
        }

    @property
    def last_cmd_queue_age_s(self) -> float:
        """Return the most recent command queue age without allocating diagnostics."""
        return self._last_cmd_queue_age_s

    @property
    def last_snapshot_age_at_cmd_s(self) -> float:
        """Return snapshot age after the most recent ``_apply_dva_commands`` call."""
        return self._last_snapshot_age_at_cmd_s

    # =================================================================
    # Thread Loop
    # =================================================================

    def _run(self) -> None:
        """Background thread: write first, then read."""
        while not self._stop_event.is_set():
            self._worker_cycle_count += 1

            # --- WRITE FIRST (minimal latency to the simulator) ---
            with self._lock:
                command, self._pending_command = self._pending_command, None
                snapshot_time_s = self._latest_snapshot.wall_time_s

            if command is not None:
                self._last_cmd_queue_age_s = time.perf_counter() - command.enqueue_time_s
                self._apply_dva_commands(command.values)
                self._last_snapshot_age_at_cmd_s = time.perf_counter() - snapshot_time_s

            # --- THEN READ (refresh the snapshot) ---
            # Time stamp before the read: the sample may look older than it is, but never younger.
            read_start_s = time.perf_counter()
            try:
                self._conn.cm.read()
                snapshot = self._parse_snapshot(read_start_s)
            except Exception as e:
                # Keep the old snapshot with its ``seq``; the watchdog detects a stalled simulator by it.
                self._read_fail_count += 1
                self._last_read_exception = str(e)
                if self._should_log_failure(self._read_fail_count):
                    logger.warning(
                        "CarMaker read failed in worker loop (count=%d): %s",
                        self._read_fail_count,
                        e,
                    )
            else:
                with self._lock:
                    self._latest_snapshot = snapshot

            # --- SLEEP only when idle: after a command the next one may already be waiting ---
            if command is None and self._sleep_s > 0.0:
                time.sleep(self._sleep_s)

    # =================================================================
    # Read path
    # =================================================================

    def _parse_snapshot(self, wall_time_s: float) -> ReadSnapshot:
        """Convert the values of the last ``cm.read()`` into a new snapshot."""
        conn = self._conn
        # Read without the lock: only this thread replaces the snapshot.
        previous = self._latest_snapshot

        values = {
            channel.field: self._parse(channel, conn.read_quantities[channel.field].data)
            for channel in READ_CHANNELS
        }
        self._update_objbylane_availability_logging(
            values["obj_left_dist_m"], values["obj_center_dist_m"], values["obj_right_dist_m"],
        )
        raw_status = CarMakerConnection.safe_int(conn.q_sim_status.data, -2)

        return ReadSnapshot(
            # Rises only here, so after a successful read.
            seq=previous.seq + 1,
            sim_time_s=CarMakerConnection.safe_float(conn.q_sim_time.data),
            wall_time_s=wall_time_s,
            # CarMakerSimStatus has no value above 1 (RUNNING).
            sim_status=1 if raw_status >= 1 else raw_status,
            # An unreadable selector keeps its last value. A default would look like a gear change.
            selector_ctrl=CarMakerConnection.safe_int(conn.q_selector_ctrl.data, previous.selector_ctrl),
            values=values,
            valid=True,
        )

    @staticmethod
    def _parse(channel: ReadChannel, data: Any) -> float | int | None:
        """Convert one raw value to the type and unit of its context field."""
        convert = CarMakerConnection.safe_int if channel.kind is int else CarMakerConnection.safe_float
        value = convert(data, channel.default, channel.log_invalid)
        return value if value is None or channel.factor == 1.0 else value * channel.factor

    # =================================================================
    # DVA Command Logic
    # =================================================================

    def _apply_dva_commands(self, values: dict[str, float | int | None]) -> None:
        """Release the channels without a value and write all others."""
        dropped = [
            channel.command for channel in WRITE_CHANNELS
            if values.get(channel.command) is None and self._dva_active[channel.command]
        ]
        if dropped:
            # ``DVA_release()`` releases EVERY channel (pycarmaker limit). The writes below
            # take back the channels that should stay active.
            try:
                self._conn.cm.DVA_release()
            except Exception as e:
                # The flags stay set, so the next command tries the release again.
                self._record_write_failure("DVA_release failed", e)
                return
            for name in self._dva_active:
                self._dva_active[name] = False

        for channel in WRITE_CHANNELS:
            value = values.get(channel.command)
            if value is not None:
                self._dva_write(channel, value)

    def _dva_write(self, channel: WriteChannel, value: float | int) -> None:
        """Single ``DVA_write`` with error handling and status tracking."""
        out_val = channel.convert(value)
        try:
            self._conn.cm.DVA_write(self._conn.write_quantities[channel.command], out_val)
            self._dva_active[channel.command] = True
        except Exception as e:
            self._record_write_failure(f"DVA_write failed for {channel.command}", e)

    def _record_write_failure(self, what: str, error: Exception) -> None:
        """Count a failed DVA call and log it at a limited rate."""
        self._write_fail_count += 1
        self._last_write_exception = str(error)
        if self._should_log_failure(self._write_fail_count):
            logger.warning("CarMaker %s (count=%d): %s", what, self._write_fail_count, error)

    @staticmethod
    def _should_log_failure(count: int) -> bool:
        """Return ``True`` for the first failure and every 100th subsequent failure."""
        return count == 1 or count % 100 == 0

    def _update_objbylane_availability_logging(
        self,
        left_m: float | None,
        center_m: float | None,
        right_m: float | None,
    ) -> None:
        """Log ObjByLane channel availability only on state transitions."""
        any_channel_present = any(
            value is not None and math.isfinite(value)
            for value in (left_m, center_m, right_m)
        )
        if not any_channel_present and not self._objbylane_missing_active:
            logger.info(
                "CarMaker ObjByLane data unavailable; cluster lead-object lanes "
                "will be hidden until data recovers",
            )
            self._objbylane_missing_active = True
            return
        if any_channel_present and self._objbylane_missing_active:
            logger.info(
                "CarMaker ObjByLane data recovered; cluster lead-object lanes "
                "are available again",
            )
            self._objbylane_missing_active = False
