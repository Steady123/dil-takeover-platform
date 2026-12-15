"""Canonical telemetry CSV column names.

Single source of truth for the column-name contract between the telemetry
producer (:mod:`infrastructure.telemetry.data_logger`) and the offline
consumers (``tools/plots/_loader.py`` and the analysis tools). Renaming a
stable preamble column should happen here, once, instead of in a dozen
plotters. A new column needs changes in other files too, see "Adding a context
field or telemetry column" in ``docs/extending.md``. The test
``tests/infrastructure/test_telemetry_columns.py`` checks that the constants,
the logged row and ``docs/telemetry_columns.md`` agree.

Dynamically named column families (``dbg_*``, ``to_*``, ``wd_*``,
``blend_*``, ``ffbq_*``) are produced from runtime debug dictionaries and are
intentionally not enumerated here; only their well-known members used by the
plotters are listed.
"""

from __future__ import annotations

from typing import Final


class TelemetryColumns:
    """Names of the stable telemetry CSV columns.

    The order in the CSV file is the order of the entries in the ``_row_*``
    methods of ``DataLogger``, not the order of declaration here.
    """

    # --- Timing & state ---------------------------------------------------
    TIME: Final = "time"
    FRAME: Final = "frame"
    DT: Final = "dt"
    DT_RAW: Final = "dt_raw"
    DT_CLAMPED: Final = "dt_clamped"
    TARGET_LOOP_HZ: Final = "target_loop_hz"
    STATE: Final = "state"
    SIM_STATUS: Final = "sim_status"
    LOOP_DEADLINE_MISSES: Final = "loop_deadline_misses"
    LOOP_MISS_RATE_PCT: Final = "loop_miss_rate_pct"

    # --- Simulator targets, liveness & vehicle dynamics --------------------
    SIM_TARGET_ANGLE: Final = "sim_target_angle"
    SIM_TARGET_ANGLE_RAW: Final = "sim_target_angle_raw"
    SIM_TARGET_VELOCITY: Final = "sim_target_velocity"
    SIM_TARGET_VELOCITY_RAW: Final = "sim_target_velocity_raw"
    SIM_EFFECTIVE_TARGET_ANGLE: Final = "sim_effective_target_angle"
    SIM_EFFECTIVE_TARGET_VELOCITY: Final = "sim_effective_target_velocity"
    SIM_VEHICLE_GAS: Final = "sim_vehicle_gas"
    SIM_SELECTOR_CTRL: Final = "sim_selector_ctrl"
    SIM_SELECTOR_CTRL_LABEL: Final = "sim_selector_ctrl_label"
    SIM_DISTANCE_FROM_START_M: Final = "sim_distance_from_start_m"
    SIM_IS_ACTIVE: Final = "sim_is_active"
    SIM_UPDATE_SEQ: Final = "sim_update_seq"
    SIM_AGE_MS: Final = "sim_age_ms"
    SIM_CMD_QUEUE_AGE_MS: Final = "sim_cmd_queue_age_ms"
    SIM_SNAPSHOT_AGE_AT_CMD_MS: Final = "sim_snapshot_age_at_cmd_ms"
    SIM_YAW_RATE: Final = "sim_yaw_rate"
    SIM_VEHICLE_AY: Final = "sim_vehicle_ay"
    SIM_LATERAL_DEVIATION_M: Final = "sim_lateral_deviation_m"
    SIM_STEERING_TORQUE_NM: Final = "sim_steering_torque_nm"
    SIM_VEHICLE_AX: Final = "sim_vehicle_ax"
    SIM_VEHICLE_SPEED: Final = "sim_vehicle_speed"
    SIM_HEADING_ERROR_RAD: Final = "sim_heading_error_rad"
    SIM_ROAD_LAT_SLOPE_RAD: Final = "sim_road_lat_slope_rad"
    SIM_INDICATOR_LEFT: Final = "sim_indicator_left"
    SIM_INDICATOR_RIGHT: Final = "sim_indicator_right"
    SIM_SPEED_LIMIT_M_S: Final = "sim_speed_limit_m_s"
    SIM_LANE_RIGHT_TYPE: Final = "sim_lane_right_type"
    SIM_LANE_RIGHT_WIDTH_M: Final = "sim_lane_right_width_m"
    SIM_LANE_LEFT_TYPE: Final = "sim_lane_left_type"
    SIM_LANE_LEFT_WIDTH_M: Final = "sim_lane_left_width_m"
    SIM_OBJ_LEFT_DIST_M: Final = "sim_obj_left_dist_m"
    SIM_OBJ_CENTER_DIST_M: Final = "sim_obj_center_dist_m"
    SIM_OBJ_RIGHT_DIST_M: Final = "sim_obj_right_dist_m"

    # --- Wheel kinematics ---------------------------------------------------
    REAL_WHEEL_ANGLE: Final = "real_wheel_angle"
    REAL_WHEEL_VELOCITY: Final = "real_wheel_velocity"
    REAL_WHEEL_ACCELERATION: Final = "real_wheel_acceleration"
    REAL_WHEEL_JERK: Final = "real_wheel_jerk"
    REAL_WHEEL_TORQUE_ESTIMATE: Final = "real_wheel_torque_estimate"

    # --- Pedals ---------------------------------------------------------------
    PEDAL_ACCELERATOR: Final = "pedal_accelerator"
    PEDAL_BRAKE: Final = "pedal_brake"
    PEDAL_CLUTCH: Final = "pedal_clutch"

    # --- Force feedback & simulator commands ---------------------------------
    FFB_CONSTANT_FORCE: Final = "ffb_constant_force"
    FFB_SPRING_COEFF: Final = "ffb_spring_coeff"
    FFB_DAMPER_COEFF: Final = "ffb_damper_coeff"
    FFB_FRICTION_COEFF: Final = "ffb_friction_coeff"
    FFB_SINE_AMPLITUDE: Final = "ffb_sine_amplitude"
    SIM_ACCEL_CMD: Final = "sim_accel_cmd"
    SIM_BRAKE_CMD: Final = "sim_brake_cmd"
    SIM_SELECTOR_CMD: Final = "sim_selector_cmd"
    SIM_SELECTOR_CMD_LABEL: Final = "sim_selector_cmd_label"
    SIM_ACCEL_OVERRIDE: Final = "sim_accel_override"

    # --- Takeover, re-engage & safety -----------------------------------------
    TAKEOVER_FLAG: Final = "takeover_flag"
    TAKEOVER_SUPPRESSED_BY_GRACE: Final = "takeover_suppressed_by_grace"
    TAKEOVER_LEVEL: Final = "takeover_level"
    TAKEOVER_REASON: Final = "takeover_reason"
    SOFT_ACCEL_INTENSITY: Final = "soft_accel_intensity"
    REQUESTED_ACTION: Final = "requested_action"
    RE_ENGAGE_PROGRESS: Final = "re_engage_progress"
    RE_ENGAGE_REJECTION: Final = "re_engage_rejection"
    SAFETY_FAULT: Final = "safety_fault"
    SAFETY_REASON: Final = "safety_reason"

    # --- Event markers ----------------------------------------------------------
    EVENT_STATE_CHANGE: Final = "event_state_change"
    EVENT_TAKEOVER_START: Final = "event_takeover_start"
    EVENT_RE_ENGAGE_START: Final = "event_re_engage_start"

    # --- Well-known dynamic-family members used by plotters ----------------------
    BLEND_ALPHA: Final = "blend_alpha"
    BLEND_IS_BLENDING: Final = "blend_is_blending"
    FFBQ_UPDATES: Final = "ffbq_updates"


# Legacy alias written by pre-rename builds; plotters accept both.
LEGACY_FFB_CONSTANT_FORCE: Final = "ffb.constant_force"
