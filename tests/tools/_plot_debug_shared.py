"""Smoke tests for debug plotters and their shared resolver."""
from __future__ import annotations

import csv
import json
import math
import os
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import pytest  # noqa: E402

from tools._run_paths import (  # noqa: E402
    TelemetryNotFoundError,
    resolve_telemetry_csv,
)
from tools.plots import (  # noqa: E402
    plot_driver_dynamics,
    plot_ffb_analysis,
    plot_general_view,
    plot_kpi_dashboard,
    plot_loop_health,
    plot_re_engage_deep,
    plot_scenario_auto,
    plot_scenario_manual,
    plot_steering_control,
    plot_steering_feel,
    plot_tabbed,
    plot_takeover_detected,
)
from tools.plots._common import fault_steering_summary_lines  # noqa: E402

# ---------------------------------------------------------------------------
# Telemetry fixture
# ---------------------------------------------------------------------------

# Columns covering the union of fields read by the three plotters. Values
# are kept non-zero where the plotters use ``any(v != 0.0 for v in ...)``
# to detect the presence of a debug feature.
_FIELDS = [
    "time", "state",
    "sim_target_angle", "sim_target_angle_raw",
    "sim_target_velocity", "sim_target_velocity_raw",
    "sim_effective_target_angle", "sim_effective_target_velocity",
    "real_wheel_angle", "real_wheel_velocity", "real_wheel_acceleration",
    "ffb_constant_force",
    "takeover_flag", "takeover_reason", "takeover_level",
    "takeover_suppressed_by_grace",
    "pedal_accelerator", "pedal_brake",
    "soft_accel_intensity", "sim_accel_override",
    "re_engage_progress", "re_engage_rejection",
    "event_takeover_start", "event_re_engage_start",
    "to_torque_est", "to_hard_enter", "to_hard_exit",
    "to_soft_enter", "to_soft_exit",
    "to_hard_latched", "to_soft_latched",
    "to_raw_is_hard", "to_raw_is_soft",
    "blend_alpha",
    "safety_fault", "safety_reason",
    "sim_vehicle_ay", "sim_yaw_rate", "sim_vehicle_speed",
    "sim_selector_ctrl", "sim_selector_ctrl_label",
    "sim_selector_cmd", "sim_selector_cmd_label",
    # PID debug
    "dbg_error_angle",
    "dbg_p_term", "dbg_i_term",
    "dbg_d_term_raw", "dbg_d_term", "dbg_d_fade",
    "dbg_ff_vel_term", "dbg_ff_friction_term",
    "dbg_raw_output", "dbg_clamped_output",
    "dbg_integral_error",
    "dbg_is_saturated", "dbg_rate_limited",
    "dbg_zero_cross_fired", "dbg_cond_int_active",
    # PD V2 debug
    "dbg_speed_factor", "dbg_kp", "dbg_kd", "dbg_angle_soft",
    "dbg_centering_torque", "dbg_damping_torque",
    "dbg_friction_torque", "dbg_lateral_torque",
    "dbg_total_before_clamp", "dbg_total_after_clamp",
    "dbg_total_after_slew", "dbg_fallback_active",
    # Loop-health columns (read by plot_loop_health.py)
    "dt", "dt_raw", "dt_clamped",
    "target_loop_hz",
    "loop_deadline_misses", "loop_miss_rate_pct",
    "sim_age_ms", "sim_is_active", "sim_update_seq",
    "sim_cmd_queue_age_ms", "sim_snapshot_age_at_cmd_ms",
    "ffbq_updates",
    "wd_loop_overrun_count", "wd_stale_sim_count", "wd_endstop_count",
    "wd_stall_count", "wd_mismatch_count", "wd_runaway_count",
    "wd_stuck_fault_count",
    # FFB component breakdown + wheel dynamics for the new plotters.
    "ffb_spring_coeff", "ffb_damper_coeff", "ffb_friction_coeff",
    "real_wheel_torque_estimate", "real_wheel_jerk",
    # Steering fault-injection debug columns.
    "dbg_fault_steering_enabled", "dbg_fault_steering_mode",
    "dbg_fault_steering_mode_is_driver_override", "dbg_fault_steering_armed",
    "dbg_fault_steering_active", "dbg_fault_steering_disarmed",
    "dbg_fault_steering_progress", "dbg_fault_steering_delta_deg",
    "dbg_fault_steering_target_delta_deg",
    "dbg_fault_steering_original_target_deg",
    "dbg_fault_steering_faulty_target_deg",
    "dbg_fault_steering_velocity_delta_deg_s",
    "dbg_fault_steering_trigger_distance_m",
    "dbg_fault_steering_distance_m",
    "dbg_fault_steering_takeover_reason",
    "dbg_fault_steering_takeover_reason_is_driver_override",
    # Gear-shift debug columns.
    "dbg_gear_shift_current", "dbg_gear_shift_requested",
    "dbg_gear_shift_accepted", "dbg_gear_shift_blocked",
    "dbg_gear_shift_both_hold_s",
]

_LOOP_HEALTH_DEFAULTS = {
    "dt": 0.01,
    "dt_raw": 0.01,
    "target_loop_hz": 100.0,
    "sim_is_active": 1,
    "sim_age_ms": 5.0,
    "sim_cmd_queue_age_ms": 0.5,
    "sim_snapshot_age_at_cmd_ms": 5.5,
}


def _row(t: float, state: str = "AUTOMATED_DRIVING", **overrides: object) -> dict:
    base = {name: 0 for name in _FIELDS}
    base["time"] = t
    base["state"] = state
    base["takeover_reason"] = "NONE"
    base["takeover_level"] = "NONE"
    base["dbg_fault_steering_mode"] = "DRIVER_OVERRIDE"
    base["dbg_fault_steering_mode_is_driver_override"] = 1
    base["dbg_fault_steering_takeover_reason"] = "NONE"
    base["re_engage_rejection"] = "NONE"
    base["safety_reason"] = "NONE"
    base["sim_selector_ctrl_label"] = "N"
    base["sim_selector_cmd_label"] = "NONE"
    # Keep all debug terms non-zero so the plotters render every panel.
    for col in (
        "dbg_p_term", "dbg_i_term", "dbg_d_term", "dbg_d_term_raw",
        "dbg_d_fade", "dbg_ff_vel_term", "dbg_ff_friction_term",
        "dbg_raw_output", "dbg_clamped_output",
        "dbg_centering_torque", "dbg_damping_torque",
        "dbg_friction_torque", "dbg_lateral_torque",
        "dbg_total_before_clamp", "dbg_total_after_clamp",
        "dbg_total_after_slew",
        "dbg_speed_factor", "dbg_kp", "dbg_kd", "dbg_angle_soft",
        "sim_vehicle_ay",
        # FFB / wheel-dynamics defaults so the new plotters render full panels.
        "ffb_constant_force",
        "ffb_spring_coeff", "ffb_damper_coeff", "ffb_friction_coeff",
        "real_wheel_torque_estimate", "real_wheel_jerk",
        "sim_vehicle_speed", "sim_yaw_rate",
        "ffbq_updates",
    ):
        base[col] = 1.0
    # Loop-health defaults: nominal 100 Hz with sane sim freshness so the
    # plot_loop_health smoke tests have something realistic to render.
    base.update(_LOOP_HEALTH_DEFAULTS)
    # Caller overrides are applied last by design.
    base.update(overrides)
    return base


def _make_run(tmp_path: Path, name: str = "run",
              write_profile: bool = True) -> Path:
    run_dir = tmp_path / name
    run_dir.mkdir()
    rows = [
        _row(0.00, sim_target_angle=5.0, real_wheel_angle=4.5,
             sim_target_velocity=10.0, real_wheel_velocity=9.0,
             dbg_cond_int_active=1),
        _row(0.01, sim_target_angle=5.0, real_wheel_angle=5.0,
             sim_target_velocity=8.0, real_wheel_velocity=8.0,
             takeover_flag=1, takeover_reason="DRIVER",
             takeover_level="HARD",
             event_takeover_start=1,
             to_torque_est=2.5, to_hard_enter=3, to_hard_latched=1,
             to_raw_is_hard=1,
             pedal_brake=0.5,
             safety_fault=1, safety_reason="OVERRIDE",
             dbg_is_saturated=1, dbg_rate_limited=1,
             dbg_zero_cross_fired=1, dbg_cond_int_active=1,
             dbg_fallback_active=1,
              dbg_fault_steering_enabled=1,
              dbg_fault_steering_mode="DRIVER_OVERRIDE",
              dbg_fault_steering_mode_is_driver_override=1,
              dbg_fault_steering_active=1,
              dbg_fault_steering_progress=0.5,
             dbg_fault_steering_delta_deg=10.0,
             dbg_fault_steering_target_delta_deg=20.0,
             dbg_fault_steering_original_target_deg=5.0,
             dbg_fault_steering_faulty_target_deg=15.0,
              dbg_fault_steering_velocity_delta_deg_s=12.0,
              dbg_fault_steering_trigger_distance_m=100.0,
              dbg_fault_steering_distance_m=101.0,
              dbg_fault_steering_takeover_reason="FAULT_INJECTION_DRIVER_OVERRIDE",
              dbg_fault_steering_takeover_reason_is_driver_override=1),
        _row(0.02, state="MANUAL_DRIVING", real_wheel_angle=1.0,
              takeover_level="HARD",
              to_torque_est=1.0, to_hard_latched=1,
              dbg_cond_int_active=0, dbg_fallback_active=1,
              sim_selector_ctrl=1, sim_selector_ctrl_label="D",
              sim_selector_cmd=1, sim_selector_cmd_label="D",
              dbg_gear_shift_current=0, dbg_gear_shift_requested=1,
              dbg_gear_shift_accepted=1),
        _row(0.03, state="RE_ENGAGING", real_wheel_angle=1.5,
             event_re_engage_start=1,
             re_engage_progress=0.5, blend_alpha=0.4,
             dbg_cond_int_active=1),
        _row(0.04, state="AUTOMATED_DRIVING", real_wheel_angle=2.0,
             re_engage_progress=1.0, blend_alpha=1.0,
             dbg_cond_int_active=1),
    ]
    with (run_dir / "telemetry.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    if write_profile:
        # Minimal RunProfile snapshot -- enough to exercise the summary
        # box branch in plot_general_view without dragging in the real
        # dataclass hierarchy.
        profile = {
            "wheel": "MOCK",
            "simulator": "MOCK",
            "steering_model": "SCHEDULED_STEERING_FEEL",
            "takeover_strategy": "THRESHOLD",
            "auto_control_strategy": "PID_CONTROLLER",
            "pid": {"Kp": 1.0, "Ki": 0.1, "Kd": 0.05},
            "orchestrator": {"target_mode": "FULL"},
            "scheduled_steering_feel": {"spring_stiffness_low": 240.0, "spring_stiffness_high": 280.0},
            "takeover": {
                "max_angle_error_deg": 5.0,
                "max_angle_error_abs_deg": 10.0,
                "max_vel_error_deg_s": 100.0,
                "soft_accel_threshold": 0.05,
                "hard_accel_threshold": 0.95,
                "brake_takeover_threshold": 0.10,
                "torque_hard_threshold": 1.0,
            },
            "fault_injection": {
                "steering": {
                    "enabled": True,
                    "mode": "DRIVER_OVERRIDE",
                    "trigger_distance_m": 100.0,
                    "target_delta_deg": 20.0,
                    "ramp_time_s": 1.5,
                    "max_abs_delta_deg": 90.0,
                    "once_per_run": True,
                },
            },
        }
        (run_dir / "profile.json").write_text(
            json.dumps(profile, indent=2), encoding="utf-8"
        )
    return run_dir


def _make_run_without_fault_columns(tmp_path: Path) -> Path:
    """Create a normal smoke-test run, then rewrite telemetry without fault columns."""
    run_dir = _make_run(tmp_path, name="legacy_no_fault_columns")
    fault_columns = [name for name in _FIELDS if name.startswith("dbg_fault_steering_")]
    fields = [name for name in _FIELDS if name not in fault_columns]
    with (run_dir / "telemetry.csv").open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        for col in fault_columns:
            row.pop(col, None)
    with (run_dir / "telemetry.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return run_dir


def _make_loop_health_run(tmp_path: Path) -> Path:
    """Create telemetry with loop-health columns for plot_loop_health."""
    return _make_run(tmp_path, name="loop_health")

def _write_events_csv(run_dir: Path) -> None:
    """Write a small events.csv covering takeover/re-engage flanks."""
    rows = [
        {"time": "0.01", "kind": "takeover_start", "details": "DRIVER"},
        {"time": "0.02", "kind": "takeover_end", "details": ""},
        {"time": "0.03", "kind": "re_engage_start", "details": ""},
    ]
    with (run_dir / "events.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["time", "kind", "details"])
        writer.writeheader()
        writer.writerows(rows)

