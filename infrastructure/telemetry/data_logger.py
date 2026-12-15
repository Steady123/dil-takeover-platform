"""DataLogger: high-performance RAM logger for high-rate control telemetry.

Collects every relevant field from ``ControlLoopContext`` and
``ControlCommand`` into a RAM buffer and writes it to CSV on shutdown.
"""
import csv
import logging
import time
from collections.abc import Mapping

from core.context import ControlLoopContext
from core.enums import SystemState
from core.results import ControlCommand
from infrastructure.telemetry.columns import TelemetryColumns as COL
from infrastructure.timing import LoopTimer

# Value types accepted in the ``extra_metrics`` mapping. Watchdog
# counters arrive as ``int``, blender flags as ``bool`` / ``int``,
# floats are common throughout, and string-valued enums (e.g. blend
# kinds) round out the set. The CSV writer normalises them in
# :meth:`DataLogger._build_row`.
ExtraMetricValue = float | int | bool | str
ExtraMetrics = Mapping[str, Mapping[str, ExtraMetricValue]]

logger = logging.getLogger(__name__)

_SELECTOR_LABELS = {
    -9: "P",
    -1: "R",
    0: "N",
    1: "D",
}


class DataLogger:
    """High-performance, non-blocking RAM logger for real-time telemetry."""

    # Rounding precision (centralised, not duplicated 30x inline).
    _R_TIME = 4
    _R_ANGLE = 2
    _R_VEL = 2
    _R_ACCEL = 2
    _R_PEDAL = 2
    _R_TORQUE = 1
    _R_CMD = 3
    _R_DEBUG = 4  # dbg_* mixes torques with factors between 0 and 1

    # Prefix groups whose columns are sorted alphabetically on save. The
    # core "preamble" (timing, sim, wheel, ...) keeps its declaration
    # order so the schema stays stable across runs (L3).
    _SORTED_PREFIXES: tuple[str, ...] = ("dbg_", "ffbq_", "wd_", "blend_", "to_")

    def __init__(self):
        """Initialise an empty RAM buffer and start frame counting."""
        self.data_buffer: list[dict] = []
        self._start_time = time.perf_counter()
        self._frame_count: int = 0

        # Previous-cycle markers used to derive event flanks.
        self._prev_state: SystemState | None = None
        self._prev_takeover: bool = False

    @property
    def frame_count(self) -> int:
        """Number of frames logged so far."""
        return self._frame_count

    @property
    def start_time(self) -> float:
        """``time.perf_counter()`` value that corresponds to ``time = 0`` of this run."""
        return self._start_time

    def reset(self) -> None:
        """Clear the RAM buffer and reset all per-run derived state."""
        self.data_buffer = []
        self._frame_count = 0
        self._start_time = time.perf_counter()
        self._prev_state = None
        self._prev_takeover = False

    def log_frame(
        self,
        context: ControlLoopContext,
        command: ControlCommand,
        timer: LoopTimer | None = None,
        extra_metrics: ExtraMetrics | None = None,
    ) -> None:
        """Append a single frame of data to RAM."""
        self.data_buffer.append(
            self._build_row(context, command, timer, extra_metrics or {})
        )
        self._frame_count += 1

    def save_to_csv(self, filepath: str = "telemetry_run_01.csv") -> None:
        """Write the RAM buffer to disk."""
        if not self.data_buffer:
            logger.info("No data to save.")
            return

        fieldnames = self._collect_fieldnames(self.data_buffer)

        try:
            with open(filepath, 'w', newline='', encoding='utf-8') as output_file:
                writer = csv.DictWriter(output_file, fieldnames=fieldnames,
                                        extrasaction='ignore')
                writer.writeheader()
                writer.writerows(self.data_buffer)

            logger.info("Telemetry saved: %d frames written to %s",
                        self._frame_count, filepath)

        except OSError as e:
            logger.error("Failed to save telemetry: %s", e)

    def _collect_fieldnames(self, rows: list[dict]) -> list[str]:
        """Return the merged field list with the L3 ordering policy."""
        all_keys: dict[str, None] = {}
        for row in rows:
            for key in row:
                if key not in all_keys:
                    all_keys[key] = None

        preamble: list[str] = []
        groups: dict[str, list[str]] = {p: [] for p in self._SORTED_PREFIXES}
        for key in all_keys:
            for prefix in self._SORTED_PREFIXES:
                if key.startswith(prefix):
                    groups[prefix].append(key)
                    break
            else:
                preamble.append(key)

        ordered = list(preamble)
        for prefix in self._SORTED_PREFIXES:
            ordered.extend(sorted(groups[prefix]))
        return ordered

    def _build_row(
        self,
        context: ControlLoopContext,
        command: ControlCommand,
        timer: LoopTimer | None = None,
        extra_metrics: ExtraMetrics | None = None,
    ) -> dict:
        """Build a single telemetry row as a dictionary."""
        timestamp = time.perf_counter() - self._start_time
        flags = context.flags

        row: dict = {}
        row.update(self._row_timing(timestamp, context, flags, timer))
        row.update(self._row_simulator(context.sim))
        row.update(self._row_wheel(context.wheel))
        row.update(self._row_pedals(context.pedals))
        row.update(self._row_ffb(command))
        row.update(self._row_takeover_and_safety(flags))
        row.update(self._row_event_markers(flags))
        row.update(self._row_strategy_debug(context.strategy_debug))
        row.update(self._row_takeover_debug(context.takeover_debug))
        row.update(self._row_extras(extra_metrics))

        # --- Update flank-detection state for the next call ---
        self._prev_state = flags.system_state
        self._prev_takeover = bool(flags.takeover_detected)

        return row

    # =================================================================
    # Per-group row builders
    # =================================================================

    def _row_timing(
        self,
        timestamp: float,
        context: ControlLoopContext,
        flags,
        timer: LoopTimer | None,
    ) -> dict:
        """Timing & state columns plus optional loop-timing KPIs."""
        try:
            sim_status_val = int(context.sim.status)
        except (TypeError, ValueError):
            sim_status_val = -1

        row = {
            COL.TIME: round(timestamp, self._R_TIME),
            COL.FRAME: self._frame_count,
            COL.DT: round(context.dt, self._R_TIME),
            COL.DT_RAW: round(context.dt_raw, self._R_TIME),
            COL.DT_CLAMPED: int(context.dt_clamped),
            COL.STATE: flags.system_state.value,
            COL.SIM_STATUS: sim_status_val,
        }
        if timer is not None:
            row[COL.TARGET_LOOP_HZ] = 1.0 / timer.target_dt
            row[COL.LOOP_DEADLINE_MISSES] = int(timer.deadline_misses)
            row[COL.LOOP_MISS_RATE_PCT] = round(timer.miss_rate_pct, self._R_CMD)
        return row

    def _row_simulator(self, sim) -> dict:
        """Simulator targets, liveness and lateral-dynamics columns."""
        return {
            COL.SIM_TARGET_ANGLE: round(sim.target_angle, self._R_ANGLE),
            COL.SIM_TARGET_ANGLE_RAW: round(sim.target_angle_raw, self._R_ANGLE),
            COL.SIM_TARGET_VELOCITY: round(sim.target_velocity, self._R_VEL),
            COL.SIM_TARGET_VELOCITY_RAW: round(sim.target_velocity_raw, self._R_VEL),
            COL.SIM_EFFECTIVE_TARGET_ANGLE: round(sim.effective_target_angle, self._R_ANGLE),
            COL.SIM_EFFECTIVE_TARGET_VELOCITY: round(sim.effective_target_velocity, self._R_VEL),
            COL.SIM_VEHICLE_GAS: round(sim.vehicle_gas, self._R_CMD),
            COL.SIM_SELECTOR_CTRL: (
                int(sim.selector_ctrl) if sim.selector_ctrl is not None else None
            ),
            COL.SIM_SELECTOR_CTRL_LABEL: _selector_label(sim.selector_ctrl),
            COL.SIM_DISTANCE_FROM_START_M: round(sim.distance_from_start_m, self._R_CMD),
            COL.SIM_IS_ACTIVE: int(sim.is_active),
            COL.SIM_UPDATE_SEQ: int(sim.update_seq),
            COL.SIM_AGE_MS: round(sim.sample_age_s * 1000.0, 2),
            COL.SIM_CMD_QUEUE_AGE_MS: round(sim.cmd_queue_age_s * 1000.0, 2),
            COL.SIM_SNAPSHOT_AGE_AT_CMD_MS: round(sim.snapshot_age_at_cmd_s * 1000.0, 2),
            COL.SIM_YAW_RATE: round(sim.vehicle_yaw_rate, self._R_CMD),
            COL.SIM_VEHICLE_AY: round(sim.vehicle_ay, self._R_ACCEL),
            COL.SIM_LATERAL_DEVIATION_M: round(sim.lateral_deviation_m, self._R_CMD),
            COL.SIM_STEERING_TORQUE_NM: round(sim.steering_torque_nm, self._R_TORQUE),
            COL.SIM_VEHICLE_AX: round(sim.vehicle_ax, self._R_ACCEL),
            COL.SIM_VEHICLE_SPEED: round(sim.vehicle_speed, self._R_CMD),
            COL.SIM_HEADING_ERROR_RAD: round(sim.heading_error_rad, self._R_CMD),
            COL.SIM_ROAD_LAT_SLOPE_RAD: round(sim.road_lat_slope_rad, self._R_CMD),
            COL.SIM_INDICATOR_LEFT: (
                int(sim.indicator_left) if sim.indicator_left is not None else None
            ),
            COL.SIM_INDICATOR_RIGHT: (
                int(sim.indicator_right) if sim.indicator_right is not None else None
            ),
            COL.SIM_SPEED_LIMIT_M_S: (
                round(sim.speed_limit_m_s, self._R_CMD)
                if sim.speed_limit_m_s is not None else None
            ),
            COL.SIM_LANE_RIGHT_TYPE: (
                int(sim.lane_right_type) if sim.lane_right_type is not None else None
            ),
            COL.SIM_LANE_RIGHT_WIDTH_M: (
                round(sim.lane_right_width_m, self._R_CMD)
                if sim.lane_right_width_m is not None else None
            ),
            COL.SIM_LANE_LEFT_TYPE: (
                int(sim.lane_left_type) if sim.lane_left_type is not None else None
            ),
            COL.SIM_LANE_LEFT_WIDTH_M: (
                round(sim.lane_left_width_m, self._R_CMD)
                if sim.lane_left_width_m is not None else None
            ),
            COL.SIM_OBJ_LEFT_DIST_M: (
                round(sim.obj_left_dist_m, self._R_CMD)
                if sim.obj_left_dist_m is not None else None
            ),
            COL.SIM_OBJ_CENTER_DIST_M: (
                round(sim.obj_center_dist_m, self._R_CMD)
                if sim.obj_center_dist_m is not None else None
            ),
            COL.SIM_OBJ_RIGHT_DIST_M: (
                round(sim.obj_right_dist_m, self._R_CMD)
                if sim.obj_right_dist_m is not None else None
            ),
        }

    def _row_wheel(self, wheel) -> dict:
        """Wheel kinematics + torque-estimate columns."""
        return {
            COL.REAL_WHEEL_ANGLE: round(wheel.angle, self._R_ANGLE),
            COL.REAL_WHEEL_VELOCITY: round(wheel.velocity, self._R_VEL),
            COL.REAL_WHEEL_ACCELERATION: round(wheel.acceleration, self._R_ACCEL),
            COL.REAL_WHEEL_JERK: round(wheel.jerk, self._R_ACCEL),
            COL.REAL_WHEEL_TORQUE_ESTIMATE: round(wheel.torque_estimate, self._R_TORQUE),
        }

    def _row_pedals(self, pedals) -> dict:
        """Pedal-input columns."""
        return {
            COL.PEDAL_ACCELERATOR: round(pedals.accelerator, self._R_PEDAL),
            COL.PEDAL_BRAKE: round(pedals.brake, self._R_PEDAL),
            COL.PEDAL_CLUTCH: round(pedals.clutch, self._R_PEDAL),
        }

    def _row_ffb(self, command: ControlCommand) -> dict:
        """Force-feedback + simulator-command columns."""
        ffb = command.ffb
        return {
            COL.FFB_CONSTANT_FORCE: ffb.constant_force,
            COL.FFB_SPRING_COEFF: ffb.spring_coeff,
            COL.FFB_DAMPER_COEFF: ffb.damper_coeff,
            COL.FFB_FRICTION_COEFF: ffb.friction_coeff,
            COL.FFB_SINE_AMPLITUDE: ffb.sine_amplitude,
            COL.SIM_ACCEL_CMD: (
                round(command.sim_accel_cmd, self._R_CMD)
                if command.sim_accel_cmd is not None else None
            ),
            COL.SIM_BRAKE_CMD: (
                round(command.sim_brake_cmd, self._R_CMD)
                if command.sim_brake_cmd is not None else None
            ),
            COL.SIM_SELECTOR_CMD: command.sim_selector_cmd,
            COL.SIM_SELECTOR_CMD_LABEL: _selector_label(command.sim_selector_cmd),
            COL.SIM_ACCEL_OVERRIDE: (
                round(command.sim_accel_override, self._R_CMD)
                if command.sim_accel_override is not None else None
            ),
        }

    def _row_takeover_and_safety(self, flags) -> dict:
        """Takeover, button action, re-engage and safety-watchdog columns."""
        return {
            COL.TAKEOVER_FLAG: int(flags.takeover_detected),
            COL.TAKEOVER_SUPPRESSED_BY_GRACE: int(flags.takeover_suppressed_by_grace),
            COL.TAKEOVER_LEVEL: flags.takeover_level.value,
            COL.TAKEOVER_REASON: flags.takeover_reason,
            COL.SOFT_ACCEL_INTENSITY: round(flags.soft_accel_intensity, self._R_CMD),
            COL.REQUESTED_ACTION: flags.requested_action.value,
            COL.RE_ENGAGE_PROGRESS: round(flags.re_engage_progress, self._R_CMD),
            COL.RE_ENGAGE_REJECTION: flags.re_engage_rejection.value,
            COL.SAFETY_FAULT: int(flags.safety_fault),
            COL.SAFETY_REASON: flags.safety_reason.value,
        }

    def _row_event_markers(self, flags) -> dict:
        """Edge-detected event markers using the previous-cycle snapshot."""
        state_change = (
            self._prev_state is not None
            and flags.system_state != self._prev_state
        )
        takeover_start = bool(flags.takeover_detected) and not self._prev_takeover
        re_engage_start = (
            flags.system_state == SystemState.RE_ENGAGING
            and self._prev_state != SystemState.RE_ENGAGING
        )
        return {
            COL.EVENT_STATE_CHANGE: int(state_change),
            COL.EVENT_TAKEOVER_START: int(takeover_start),
            COL.EVENT_RE_ENGAGE_START: int(re_engage_start),
        }

    def _row_strategy_debug(self, strategy_debug: Mapping[str, object]) -> dict:
        """Strategy-debug columns (``dbg_*``) with float rounding to ``_R_DEBUG``."""
        row: dict = {}
        for key, val in strategy_debug.items():
            if isinstance(val, bool):
                row[f"dbg_{key}"] = int(val)
            elif isinstance(val, int | float):
                row[f"dbg_{key}"] = round(float(val), self._R_DEBUG)
            else:
                row[f"dbg_{key}"] = val
        return row

    def _row_takeover_debug(self, takeover_debug: Mapping[str, float | int | bool]) -> dict:
        """Takeover-detector debug columns (``to_*``) emitted verbatim."""
        row: dict = {}
        for key, val in takeover_debug.items():
            row[key] = self._normalise_metric_value(val, round_digits=self._R_TORQUE)
        return row

    def _row_extras(self, extra_metrics: ExtraMetrics | None) -> dict:
        """Extra grouped metrics (``wd_*`` / ``blend_*`` / ``ffbq_*`` / …)."""
        row: dict = {}
        for prefix, group in (extra_metrics or {}).items():
            for key, val in group.items():
                row[f"{prefix}_{key}"] = self._normalise_metric_value(
                    val, round_digits=self._R_CMD
                )
        return row

    @staticmethod
    def _normalise_metric_value(val, *, round_digits: int):
        """Coerce a metric value to a numeric/string CSV-friendly form."""
        if isinstance(val, bool):
            return int(val)
        if isinstance(val, int):
            return val
        if isinstance(val, float):
            return round(val, round_digits)
        return val


def _selector_label(value: int | None) -> str:
    """Return a compact dashboard label for a CarMaker selector value."""
    if value is None:
        return "NONE"
    return _SELECTOR_LABELS.get(int(value), str(int(value)))
