"""CarMaker network worker: background thread for TCP read/write."""
from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass
from typing import Any

from infrastructure.simulator.carmaker.carmaker_connection import CarMakerConnection

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ReadSnapshot:
    """Current data record from CarMaker (thread-safe copy)."""
    seq: int = 0
    sim_time_s: float = 0.0
    wall_time_s: float = 0.0
    target_angle_deg: float = 0.0
    target_velocity_deg_s: float = 0.0
    veh_speed_kmh: float = 0.0
    distance_from_start_m: float = 0.0
    veh_gas: float = 0.0
    dm_gas: float = 0.0
    dm_brake: float = 0.0
    sim_status: int = -1
    yaw_rate_deg_s: float = 0.0
    lateral_accel_m_s2: float = 0.0
    lateral_deviation_m: float = 0.0
    steering_torque_nm: float = 0.0
    longitudinal_accel_m_s2: float = 0.0
    selector_ctrl: int | None = None
    indicator_left: int | None = None
    indicator_right: int | None = None
    speed_limit_m_s: float | None = None
    lane_right_type: int | None = None
    lane_right_width_m: float | None = None
    lane_left_type: int | None = None
    lane_left_width_m: float | None = None
    heading_error_rad: float = 0.0
    road_lat_slope_rad: float = 0.0
    obj_left_dist_m: float | None = None
    obj_center_dist_m: float | None = None
    obj_right_dist_m: float | None = None
    valid: bool = False


@dataclass(slots=True)
class PendingCommand:
    """Control command for CarMaker (every DVA channel)."""
    steering_cmd_deg: float | None = None
    gas_cmd: float | None = None
    brake_cmd: float | None = None
    selector_cmd: int | None = None
    seq: int = 0
    valid: bool = False
    enqueue_time_s: float = 0.0


class CarMakerWorker:
    """Background thread that runs the TCP I/O with CarMaker."""

    def __init__(self, conn: CarMakerConnection, sleep_s: float = 0.001, verbose: bool = False):
        """Start the background thread and initialise snapshot/diagnostics counters."""
        self._conn = conn
        self._sleep_s = sleep_s
        self._verbose = verbose

        # DVA status per channel.
        self._dva_steer_active = False
        self._dva_gas_active = False
        self._dva_brake_active = False
        self._dva_selector_active = False

        # Shared State
        self._lock = threading.Lock()
        self._latest_snapshot = ReadSnapshot(
            sim_status=conn.initial_status,
            valid=True,
            wall_time_s=time.perf_counter(),
        )
        self._pending_command = PendingCommand()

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
        """Hand a new command over to the worker thread."""
        with self._lock:
            self._pending_command.steering_cmd_deg = steering_deg
            self._pending_command.gas_cmd = gas
            self._pending_command.brake_cmd = brake
            self._pending_command.selector_cmd = selector
            self._pending_command.seq += 1
            self._pending_command.valid = True
            self._pending_command.enqueue_time_s = time.perf_counter()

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
        return self._dva_steer_active

    @property
    def dva_gas_active(self) -> bool:
        """True when the accelerator DVA channel is currently overridden."""
        return self._dva_gas_active

    @property
    def dva_brake_active(self) -> bool:
        """True when the brake DVA channel is currently overridden."""
        return self._dva_brake_active

    @property
    def dva_selector_active(self) -> bool:
        """True when the selector DVA channel is currently overridden."""
        return self._dva_selector_active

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
        read_seq = 0
        cm = self._conn.cm
        sf = CarMakerConnection.safe_float
        si = CarMakerConnection.safe_int
        q = self._conn

        while not self._stop_event.is_set():
            self._worker_cycle_count += 1
            had_command = False

            # --- WRITE FIRST (minimal latency to the simulator) ---
            enqueue_time = 0.0
            snap_wall_time = 0.0
            with self._lock:
                if self._pending_command.valid:
                    steer_deg = self._pending_command.steering_cmd_deg
                    gas_val = self._pending_command.gas_cmd
                    brake_val = self._pending_command.brake_cmd
                    selector_val = self._pending_command.selector_cmd
                    enqueue_time = self._pending_command.enqueue_time_s
                    snap_wall_time = self._latest_snapshot.wall_time_s
                    self._pending_command.valid = False
                    had_command = True

            if had_command:
                dequeue_time = time.perf_counter()
                self._last_cmd_queue_age_s = dequeue_time - enqueue_time
                self._apply_dva_commands(cm, q, steer_deg, gas_val, brake_val, selector_val)
                apply_time = time.perf_counter()
                self._last_snapshot_age_at_cmd_s = apply_time - snap_wall_time

            # --- THEN READ (refresh the snapshot) ---
            read_ok = False
            now = time.perf_counter()
            with self._lock:
                last_selector_ctrl = self._latest_snapshot.selector_ctrl

            try:
                cm.read()

                target_angle_deg = sf(q.q_target_steer_angle.data) * (180.0 / math.pi)
                target_velocity_deg_s = sf(q.q_target_steer_vel.data) * (180.0 / math.pi)
                veh_speed_kmh = sf(q.q_veh_speed.data) * 3.6
                distance_from_start_m = sf(q.q_distance.data)
                veh_gas = sf(q.q_vehicle_gas.data)
                dm_gas = sf(q.q_dm_gas.data)
                dm_brake = sf(q.q_dm_brake.data)
                selector_ctrl = si(q.q_selector_ctrl.data, last_selector_ctrl)
                sim_time_s = sf(q.q_sim_time.data)
                yaw_rate_deg_s = sf(q.q_yaw_rate.data) * (180.0 / math.pi)
                lateral_accel = sf(q.q_lateral_accel.data)
                longitudinal_accel = sf(q.q_longitudinal_accel.data)
                lateral_deviation = sf(q.q_lateral_deviation.data)
                steering_torque = sf(q.q_steering_torque.data)
                indicator_left = si(q.q_indicator_left.data, None)
                indicator_right = si(q.q_indicator_right.data, None)
                speed_limit_m_s = sf(q.q_speed_limit.data, None)
                lane_right_type = si(q.q_lane_right_type.data, None)
                lane_right_width_m = sf(q.q_lane_right_width.data, None)
                lane_left_type = si(q.q_lane_left_type.data, None)
                lane_left_width_m = sf(q.q_lane_left_width.data, None)
                heading_error_rad = sf(q.q_heading_error.data, 0.0)
                road_lat_slope_rad = sf(q.q_lateral_slope.data, 0.0)
                obj_left_dist_m = self._safe_optional_obj_distance(q.q_obj_left_dist.data)
                obj_center_dist_m = self._safe_optional_obj_distance(q.q_obj_center_dist.data)
                obj_right_dist_m = self._safe_optional_obj_distance(q.q_obj_right_dist.data)
                self._update_objbylane_availability_logging(
                    obj_left_dist_m,
                    obj_center_dist_m,
                    obj_right_dist_m,
                )

                raw_status = si(q.q_sim_status.data, -2)
                sim_status = 1 if raw_status >= 1 else raw_status

                read_ok = True
            except Exception as e:
                self._read_fail_count += 1
                self._last_read_exception = str(e)
                if self._should_log_failure(self._read_fail_count):
                    logger.warning(
                        "CarMaker read failed in worker loop (count=%d): %s",
                        self._read_fail_count,
                        e,
                    )

            if read_ok:
                read_seq += 1
                snapshot = ReadSnapshot(
                    seq=read_seq,
                    sim_time_s=sim_time_s,
                    wall_time_s=now,
                    target_angle_deg=target_angle_deg,
                    target_velocity_deg_s=target_velocity_deg_s,
                    veh_speed_kmh=veh_speed_kmh,
                    distance_from_start_m=distance_from_start_m,
                    veh_gas=veh_gas,
                    dm_gas=dm_gas,
                    dm_brake=dm_brake,
                    selector_ctrl=selector_ctrl,
                    sim_status=sim_status,
                    yaw_rate_deg_s=yaw_rate_deg_s,
                    lateral_accel_m_s2=lateral_accel,
                    lateral_deviation_m=lateral_deviation,
                    steering_torque_nm=steering_torque,
                    longitudinal_accel_m_s2=longitudinal_accel,
                    indicator_left=indicator_left,
                    indicator_right=indicator_right,
                    speed_limit_m_s=speed_limit_m_s,
                    lane_right_type=lane_right_type,
                    lane_right_width_m=lane_right_width_m,
                    lane_left_type=lane_left_type,
                    lane_left_width_m=lane_left_width_m,
                    heading_error_rad=heading_error_rad,
                    road_lat_slope_rad=road_lat_slope_rad,
                    obj_left_dist_m=obj_left_dist_m,
                    obj_center_dist_m=obj_center_dist_m,
                    obj_right_dist_m=obj_right_dist_m,
                    valid=True,
                )
                with self._lock:
                    self._latest_snapshot = snapshot

            # --- SLEEP only when idle (no command was pending) ---
            if not had_command and self._sleep_s > 0.0:
                time.sleep(self._sleep_s)

    # =================================================================
    # DVA Command Logic
    # =================================================================

    def _apply_dva_commands(self, cm, q, steer_deg, gas_val, brake_val, selector_val) -> None:
        """Process all DVA channels atomically in one cycle."""
        channels = [
            (q.q_steer_cmd, steer_deg, "steer", lambda d: d * (math.pi / 180.0)),
            (q.q_gas_cmd, gas_val, "gas", lambda v: max(0.0, min(1.0, v))),
            (q.q_brake_cmd, brake_val, "brake", lambda v: max(0.0, min(1.0, v))),
            (q.q_selector_cmd, selector_val, "selector", int),
        ]
        active_by_name = {
            "steer": self._dva_steer_active,
            "gas": self._dva_gas_active,
            "brake": self._dva_brake_active,
            "selector": self._dva_selector_active,
        }

        # Classify: which channels want to write, which want to release?
        want_write = [(qty, val, name, conv)
                      for qty, val, name, conv in channels if val is not None]
        want_release = [(qty, val, name, conv)
                        for qty, val, name, conv in channels if val is None]

        # Check whether any active channel actually needs to be released.
        any_needs_release = any(
            active_by_name[name]
            for _, _, name, _ in want_release
        )

        # --- Case 1: no channel needs releasing -> DVA_write only ---
        if not any_needs_release:
            for qty, val, name, conv in want_write:
                self._dva_write(cm, qty, conv(val), name)
            return

        # --- Case 2/3: at least one active channel will be released ---
        # ``DVA_release()`` releases EVERY channel (pycarmaker limit).
        try:
            cm.DVA_release()
            self._dva_steer_active = False
            self._dva_gas_active = False
            self._dva_brake_active = False
            self._dva_selector_active = False
            if self._verbose:
                released_names = [name for _, _, name, _ in want_release if active_by_name[name]]
                kept_names = [name for _, _, name, _ in want_write]
                logger.debug("[DVA] Released all for %s | re-writing: %s", released_names, kept_names)
        except Exception as e:
            self._write_fail_count += 1
            self._last_write_exception = str(e)
            if self._should_log_failure(self._write_fail_count):
                logger.warning(
                    "CarMaker DVA_release failed (count=%d): %s",
                    self._write_fail_count,
                    e,
                )
            return

        # Immediately DVA_write() the channels that should stay active.
        for qty, val, name, conv in want_write:
            self._dva_write(cm, qty, conv(val), name)

    def _dva_write(self, cm, quantity, out_val, channel_name: str) -> None:
        """Single ``DVA_write`` with error handling and status tracking."""
        try:
            cm.DVA_write(quantity, out_val)
            setattr(self, f"_dva_{channel_name}_active", True)
        except Exception as e:
            self._write_fail_count += 1
            self._last_write_exception = str(e)
            if self._should_log_failure(self._write_fail_count):
                logger.warning(
                    "CarMaker DVA_write failed for %s (count=%d): %s",
                    channel_name,
                    self._write_fail_count,
                    e,
                )

    @staticmethod
    def _should_log_failure(count: int) -> bool:
        """Return ``True`` for the first failure and every 100th subsequent failure."""
        return count == 1 or count % 100 == 0

    @staticmethod
    def _safe_optional_obj_distance(data: Any) -> float | None:
        """Parse optional ObjByLane values without conversion-fallback warning spam."""
        if data is None:
            return None
        try:
            return float(data)
        except (TypeError, ValueError):
            return None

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
