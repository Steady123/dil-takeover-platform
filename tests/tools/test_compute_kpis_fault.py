"""Unit tests for _fault_response_kpis in compute_kpis."""
from __future__ import annotations

import csv
import math
from pathlib import Path

import pytest

from tools.analysis import compute_kpis

# =====================================================================
# Helpers
# =====================================================================


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


_TELEMETRY_FIELDS = [
    "time", "state", "sim_effective_target_angle", "real_wheel_angle",
    "real_wheel_velocity", "real_wheel_jerk", "real_wheel_torque_estimate",
    "pedal_brake", "sim_vehicle_ay", "takeover_flag",
    "ffb_constant_force", "re_engage_rejection",
    "loop_deadline_misses", "loop_miss_rate_pct", "dt_clamped",
]

_EVENT_FIELDS = ["time", "frame", "kind", "details"]


def _build_run_dir(
    tmp_path: Path,
    telemetry_rows: list[dict[str, object]],
    event_rows: list[dict[str, object]],
) -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    _write_csv(run_dir / "telemetry.csv", _TELEMETRY_FIELDS, telemetry_rows)
    _write_csv(run_dir / "events.csv", _EVENT_FIELDS, event_rows)
    return run_dir


# =====================================================================
# Tests — No fault
# =====================================================================


def test_no_fault_returns_not_detected(tmp_path: Path) -> None:
    """When no fault events exist, fault_detected is False."""
    rows = [
        {"time": 0.0, "state": "AUTOMATED_DRIVING", "sim_effective_target_angle": 0.0,
         "real_wheel_angle": 0.0, "real_wheel_velocity": 0.0},
    ]
    run_dir = _build_run_dir(tmp_path, rows, [])
    kpis = compute_kpis.compute(run_dir)
    assert kpis["fault_response"]["fault_detected"] is False


# =====================================================================
# Tests — Full fault scenario
# =====================================================================


def test_full_fault_scenario(tmp_path: Path) -> None:
    """Complete fault scenario computes all reaction times and peaks."""
    # Timeline:
    # t=1.0: fault_injection_start + fault_warning_shown
    # t=1.5: first driver input (brake > threshold)
    # t=2.0: takeover_start (takeover_flag=1)
    # t=3.0: angle error drops below recovery threshold
    # t=4.0: fault_injection_end
    telemetry_rows = [
        {"time": 0.5, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 0.0, "real_wheel_angle": 0.0,
         "real_wheel_velocity": 0.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 0.0, "real_wheel_jerk": 0.0,
         "real_wheel_torque_estimate": 0.0, "takeover_flag": 0},
        {"time": 1.0, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 5.0, "real_wheel_angle": 0.0,
         "real_wheel_velocity": 2.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 1.5, "real_wheel_jerk": 50.0,
         "real_wheel_torque_estimate": 0.1, "takeover_flag": 0},
        {"time": 1.5, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 10.0, "real_wheel_angle": 2.0,
         "real_wheel_velocity": 5.0, "pedal_brake": 0.1,
         "sim_vehicle_ay": 3.0, "real_wheel_jerk": 200.0,
         "real_wheel_torque_estimate": 0.5, "takeover_flag": 0},
        {"time": 2.0, "state": "DRIVER_OVERRIDE",
         "sim_effective_target_angle": 10.0, "real_wheel_angle": 3.0,
         "real_wheel_velocity": 15.0, "pedal_brake": 0.2,
         "sim_vehicle_ay": 4.5, "real_wheel_jerk": 500.0,
         "real_wheel_torque_estimate": 1.2, "takeover_flag": 1},
        {"time": 2.5, "state": "DRIVER_OVERRIDE",
         "sim_effective_target_angle": 10.0, "real_wheel_angle": 7.0,
         "real_wheel_velocity": 20.0, "pedal_brake": 0.3,
         "sim_vehicle_ay": 5.0, "real_wheel_jerk": 300.0,
         "real_wheel_torque_estimate": 1.5, "takeover_flag": 1},
        {"time": 3.0, "state": "MANUAL_DRIVING",
         "sim_effective_target_angle": 10.0, "real_wheel_angle": 9.5,
         "real_wheel_velocity": 3.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 1.0, "real_wheel_jerk": 50.0,
         "real_wheel_torque_estimate": 0.2, "takeover_flag": 0},
    ]

    event_rows = [
        {"time": 1.0, "frame": 1, "kind": "fault_injection_start",
         "details": "mode=ANGLE_OFFSET;trigger_distance_m=500.0;target_delta_deg=15.0"},
        {"time": 1.0, "frame": 1, "kind": "fault_warning_shown",
         "details": "mode=ANGLE_OFFSET;trigger_distance_m=500.0;target_delta_deg=15.0"},
        {"time": 2.0, "frame": 3, "kind": "takeover_start",
         "details": "ABS_ANGLE"},
        {"time": 4.0, "frame": 10, "kind": "fault_injection_end",
         "details": ""},
    ]

    run_dir = _build_run_dir(tmp_path, telemetry_rows, event_rows)
    kpis = compute_kpis.compute(run_dir)
    fr = kpis["fault_response"]

    assert fr["fault_detected"] is True
    assert fr["fault_mode"] == "ANGLE_OFFSET"
    assert fr["trigger_distance_m"] == pytest.approx(500.0)
    assert fr["target_delta_deg"] == pytest.approx(15.0)

    # Reaction times
    assert fr["reaction_time_onset_to_takeover_s"] == pytest.approx(1.0)
    assert fr["reaction_time_warning_to_takeover_s"] == pytest.approx(1.0)
    # First input at t=1.5 (brake > 0.05)
    assert fr["reaction_time_onset_to_input_s"] == pytest.approx(0.5)
    assert fr["reaction_time_warning_to_input_s"] == pytest.approx(0.5)

    # Peak metrics
    assert fr["peak_angle_error_deg"] == pytest.approx(8.0, abs=0.1)  # 10-2=8 at t=1.5
    assert fr["peak_lateral_accel_m_s2"] == pytest.approx(5.0)
    assert fr["peak_wheel_jerk_deg_s3"] == pytest.approx(500.0)
    assert fr["torque_estimate_peak"] == pytest.approx(1.5)

    # Recovery: after takeover at t=2.0, error drops below 2° at t=3.0 (error=0.5)
    assert fr["recovery_time_s"] == pytest.approx(1.0)
    assert fr["takeover_reason"] == "ABS_ANGLE"


def test_fault_without_warning(tmp_path: Path) -> None:
    """Fault without warning_triangle produces None for warning-based KPIs."""
    telemetry_rows = [
        {"time": 1.0, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 5.0, "real_wheel_angle": 0.0,
         "real_wheel_velocity": 15.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 1.0, "real_wheel_jerk": 100.0,
         "real_wheel_torque_estimate": 0.3, "takeover_flag": 0},
        {"time": 2.0, "state": "DRIVER_OVERRIDE",
         "sim_effective_target_angle": 5.0, "real_wheel_angle": 4.0,
         "real_wheel_velocity": 20.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 2.0, "real_wheel_jerk": 200.0,
         "real_wheel_torque_estimate": 0.8, "takeover_flag": 1},
    ]

    event_rows = [
        {"time": 1.0, "frame": 0, "kind": "fault_injection_start",
         "details": "mode=DRIVER_OVERRIDE;trigger_distance_m=300.0;target_delta_deg=0.0"},
        {"time": 2.0, "frame": 1, "kind": "takeover_start",
         "details": "FAULT_INJECTION_DRIVER_OVERRIDE"},
    ]

    run_dir = _build_run_dir(tmp_path, telemetry_rows, event_rows)
    kpis = compute_kpis.compute(run_dir)
    fr = kpis["fault_response"]

    assert fr["fault_detected"] is True
    assert fr["fault_mode"] == "DRIVER_OVERRIDE"
    assert fr["reaction_time_warning_to_input_s"] is None
    assert fr["reaction_time_warning_to_takeover_s"] is None
    assert fr["reaction_time_onset_to_takeover_s"] == pytest.approx(1.0)
    assert fr["takeover_reason"] == "FAULT_INJECTION_DRIVER_OVERRIDE"


def test_fault_without_takeover(tmp_path: Path) -> None:
    """Fault where the driver doesn't trigger a full takeover."""
    telemetry_rows = [
        {"time": 1.0, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 3.0, "real_wheel_angle": 0.0,
         "real_wheel_velocity": 12.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 0.5, "real_wheel_jerk": 30.0,
         "real_wheel_torque_estimate": 0.2, "takeover_flag": 0},
        {"time": 2.0, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 3.0, "real_wheel_angle": 2.5,
         "real_wheel_velocity": 5.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 0.3, "real_wheel_jerk": 10.0,
         "real_wheel_torque_estimate": 0.1, "takeover_flag": 0},
    ]

    event_rows = [
        {"time": 1.0, "frame": 0, "kind": "fault_injection_start",
         "details": "mode=ANGLE_OFFSET;trigger_distance_m=200.0;target_delta_deg=3.0"},
        {"time": 3.0, "frame": 5, "kind": "fault_injection_end", "details": ""},
    ]

    run_dir = _build_run_dir(tmp_path, telemetry_rows, event_rows)
    kpis = compute_kpis.compute(run_dir)
    fr = kpis["fault_response"]

    assert fr["fault_detected"] is True
    assert fr["reaction_time_onset_to_takeover_s"] is None
    assert fr["recovery_time_s"] is None
    # First input at t=1.0 (wheel velocity 12 > threshold 10)
    assert fr["reaction_time_onset_to_input_s"] == pytest.approx(0.0)


# =====================================================================
# Tests — New Phase 4A signals
# =====================================================================


_EXTENDED_FIELDS = [
    "time", "state", "sim_effective_target_angle", "real_wheel_angle",
    "real_wheel_velocity", "real_wheel_jerk", "real_wheel_torque_estimate",
    "pedal_brake", "sim_vehicle_ay", "takeover_flag",
    "ffb_constant_force", "re_engage_rejection",
    "loop_deadline_misses", "loop_miss_rate_pct", "dt_clamped",
    "sim_lateral_deviation_m", "sim_steering_torque_nm", "sim_vehicle_ax",
]


def _build_extended_run(tmp_path: Path, telemetry_rows, event_rows):
    run_dir = tmp_path / "run_ext"
    run_dir.mkdir()
    _write_csv(run_dir / "telemetry.csv", _EXTENDED_FIELDS, telemetry_rows)
    _write_csv(run_dir / "events.csv", _EVENT_FIELDS, event_rows)
    return run_dir


def test_new_signal_kpis(tmp_path: Path) -> None:
    """New columns produce peak_lateral_deviation_m, peak_steering_torque_nm, etc."""
    telemetry_rows = [
        {"time": 0.5, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 0.0, "real_wheel_angle": 0.0,
         "real_wheel_velocity": 0.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 0.0, "real_wheel_jerk": 0.0,
         "real_wheel_torque_estimate": 0.0, "takeover_flag": 0,
         "sim_lateral_deviation_m": 0.0, "sim_steering_torque_nm": 0.0,
         "sim_vehicle_ax": 0.0},
        {"time": 1.0, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 5.0, "real_wheel_angle": 0.0,
         "real_wheel_velocity": 2.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 1.5, "real_wheel_jerk": 50.0,
         "real_wheel_torque_estimate": 0.1, "takeover_flag": 0,
         "sim_lateral_deviation_m": 0.3, "sim_steering_torque_nm": 2.5,
         "sim_vehicle_ax": 1.0},
        {"time": 1.5, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 10.0, "real_wheel_angle": 2.0,
         "real_wheel_velocity": 5.0, "pedal_brake": 0.1,
         "sim_vehicle_ay": 3.0, "real_wheel_jerk": 200.0,
         "real_wheel_torque_estimate": 0.5, "takeover_flag": 0,
         "sim_lateral_deviation_m": 0.8, "sim_steering_torque_nm": 5.0,
         "sim_vehicle_ax": 3.0},
        {"time": 2.0, "state": "DRIVER_OVERRIDE",
         "sim_effective_target_angle": 10.0, "real_wheel_angle": 3.0,
         "real_wheel_velocity": 15.0, "pedal_brake": 0.2,
         "sim_vehicle_ay": 4.5, "real_wheel_jerk": 500.0,
         "real_wheel_torque_estimate": 1.2, "takeover_flag": 1,
         "sim_lateral_deviation_m": 1.2, "sim_steering_torque_nm": 8.0,
         "sim_vehicle_ax": -2.0},
    ]

    event_rows = [
        {"time": 1.0, "frame": 1, "kind": "fault_injection_start",
         "details": "mode=ANGLE_OFFSET;trigger_distance_m=500.0;target_delta_deg=15.0"},
        {"time": 2.0, "frame": 3, "kind": "takeover_start", "details": "ABS_ANGLE"},
    ]

    run_dir = _build_extended_run(tmp_path, telemetry_rows, event_rows)
    kpis = compute_kpis.compute(run_dir)
    fr = kpis["fault_response"]

    assert fr["fault_detected"] is True
    assert fr["peak_lateral_deviation_m"] == pytest.approx(1.2)
    assert fr["peak_steering_torque_nm"] == pytest.approx(8.0)
    assert fr["peak_longitudinal_accel_m_s2"] == pytest.approx(3.0)
    # Jerk: max |Δax/Δt| = |(-2 - 3) / 0.5| = 10.0
    assert fr["longitudinal_jerk_m_s3"] == pytest.approx(10.0)
    assert fr["smoothness_score"] is not None
    assert 0.0 <= fr["smoothness_score"] <= 1.0


def test_graceful_null_when_columns_missing(tmp_path: Path) -> None:
    """When new columns are absent, KPIs report None/0 gracefully."""
    telemetry_rows = [
        {"time": 1.0, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 5.0, "real_wheel_angle": 0.0,
         "real_wheel_velocity": 15.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 1.0, "real_wheel_jerk": 100.0,
         "real_wheel_torque_estimate": 0.3, "takeover_flag": 0},
        {"time": 2.0, "state": "DRIVER_OVERRIDE",
         "sim_effective_target_angle": 5.0, "real_wheel_angle": 4.0,
         "real_wheel_velocity": 20.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 2.0, "real_wheel_jerk": 200.0,
         "real_wheel_torque_estimate": 0.8, "takeover_flag": 1},
    ]

    event_rows = [
        {"time": 1.0, "frame": 0, "kind": "fault_injection_start",
         "details": "mode=ANGLE_OFFSET;trigger_distance_m=300.0;target_delta_deg=5.0"},
        {"time": 2.0, "frame": 1, "kind": "takeover_start", "details": "ABS_ANGLE"},
    ]

    run_dir = _build_run_dir(tmp_path, telemetry_rows, event_rows)
    kpis = compute_kpis.compute(run_dir)
    fr = kpis["fault_response"]

    # Columns missing → peaks at 0 (not error)
    assert fr["peak_lateral_deviation_m"] == pytest.approx(0.0)
    assert fr["peak_steering_torque_nm"] == pytest.approx(0.0)
    assert fr["peak_longitudinal_accel_m_s2"] == pytest.approx(0.0)
    assert fr["longitudinal_jerk_m_s3"] == pytest.approx(0.0)
    # Smoothness score still computed (with 0 contributions)
    assert fr["smoothness_score"] is not None


# =====================================================================
# Tests — Intervention KPI group (TTLC / TTC)
# =====================================================================


def test_intervention_kpis_ttlc_and_ttc(tmp_path: Path) -> None:
    """Intervention KPIs compute min TTLC and min TTC with synthetic sensor data."""
    fields = [
        "time", "state", "sim_effective_target_angle", "real_wheel_angle",
        "real_wheel_velocity", "real_wheel_jerk", "real_wheel_torque_estimate",
        "pedal_brake", "sim_vehicle_ay", "takeover_flag",
        "ffb_constant_force", "re_engage_rejection",
        "loop_deadline_misses", "loop_miss_rate_pct", "dt_clamped",
        "sim_lateral_deviation_m", "sim_steering_torque_nm", "sim_vehicle_ax",
        "sim_lane_left_width_m", "sim_lane_right_width_m",
        "sim_obj_center_dist_m",
    ]

    # Timeline: fault at t=1.0, takeover at t=2.0
    # Vehicle drifts left (positive deviation increases), lane width=3.5m
    # Object ahead at decreasing distance
    telemetry_rows = [
        {"time": 0.5, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 0.0, "real_wheel_angle": 0.0,
         "real_wheel_velocity": 0.0, "real_wheel_jerk": 0.0,
         "real_wheel_torque_estimate": 0.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 0.0, "takeover_flag": 0,
         "sim_lateral_deviation_m": 0.0, "sim_steering_torque_nm": 0.0,
         "sim_vehicle_ax": 0.0,
         "sim_lane_left_width_m": 3.5, "sim_lane_right_width_m": 3.5,
         "sim_obj_center_dist_m": 50.0},
        {"time": 1.0, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 0.0, "real_wheel_angle": 0.0,
         "real_wheel_velocity": 0.0, "real_wheel_jerk": 0.0,
         "real_wheel_torque_estimate": 0.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 0.0, "takeover_flag": 0,
         "sim_lateral_deviation_m": 0.2, "sim_steering_torque_nm": 0.0,
         "sim_vehicle_ax": 0.0,
         "sim_lane_left_width_m": 3.5, "sim_lane_right_width_m": 3.5,
         "sim_obj_center_dist_m": 45.0},
        {"time": 1.5, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 5.0, "real_wheel_angle": 2.0,
         "real_wheel_velocity": 0.0, "real_wheel_jerk": 0.0,
         "real_wheel_torque_estimate": 0.0, "pedal_brake": 0.0,
         "sim_vehicle_ay": 1.0, "takeover_flag": 0,
         "sim_lateral_deviation_m": 0.5, "sim_steering_torque_nm": 1.0,
         "sim_vehicle_ax": -2.0,
         "sim_lane_left_width_m": 3.5, "sim_lane_right_width_m": 3.5,
         "sim_obj_center_dist_m": 35.0},
        {"time": 2.0, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 5.0, "real_wheel_angle": 4.5,
         "real_wheel_velocity": 5.0, "real_wheel_jerk": 10.0,
         "real_wheel_torque_estimate": 3.0, "pedal_brake": 0.5,
         "sim_vehicle_ay": 2.0, "takeover_flag": 1,
         "sim_lateral_deviation_m": 0.8, "sim_steering_torque_nm": 4.0,
         "sim_vehicle_ax": -3.0,
         "sim_lane_left_width_m": 3.5, "sim_lane_right_width_m": 3.5,
         "sim_obj_center_dist_m": 25.0},
    ]

    event_rows = [
        {"time": 1.0, "frame": 0, "kind": "fault_injection_start",
         "details": "mode=ANGLE_OFFSET;trigger_distance_m=300.0;target_delta_deg=5.0"},
        {"time": 2.0, "frame": 1, "kind": "takeover_start", "details": "ABS_ANGLE"},
    ]

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    _write_csv(run_dir / "telemetry.csv", fields, telemetry_rows)
    _write_csv(run_dir / "events.csv", _EVENT_FIELDS, event_rows)

    kpis = compute_kpis.compute(run_dir)
    intervention = kpis["intervention"]

    assert intervention["fault_detected"] is True
    # TTLC should be computed (positive velocity → left lane boundary)
    assert intervention["min_ttlc_s"] is not None
    assert intervention["min_ttlc_s"] > 0
    # TTC should be computed (distance decreasing → positive closing speed)
    assert intervention["min_ttc_s"] is not None
    assert intervention["min_ttc_s"] > 0
    # Other intervention metrics
    assert intervention["max_lateral_deviation_m"] == pytest.approx(0.8)
    assert intervention["max_abs_ax_m_s2"] == pytest.approx(3.0)
    assert intervention["peak_driver_torque_nm"] == pytest.approx(4.0)


def test_speed_based_kpis_use_metres_per_second(tmp_path: Path) -> None:
    """sim_vehicle_speed is logged in km/h; TLC and the baseline speed are m/s based."""
    heading_rad = 0.1
    fields = [*_EXTENDED_FIELDS, "sim_vehicle_speed", "sim_heading_error_rad"]
    common = {
        "state": "AUTOMATED_DRIVING", "sim_effective_target_angle": 10.0,
        "real_wheel_angle": 0.0, "takeover_flag": 0,
        "sim_vehicle_speed": 72.0, "sim_heading_error_rad": heading_rad,
    }
    telemetry_rows = [
        {**common, "time": 0.5, "sim_lateral_deviation_m": 0.0},
        {**common, "time": 1.0, "sim_lateral_deviation_m": 1.0},
        {**common, "time": 1.5, "sim_lateral_deviation_m": 1.0},
    ]
    event_rows = [
        {"time": 1.0, "frame": 1, "kind": "fault_injection_start",
         "details": "mode=ANGLE_OFFSET;trigger_distance_m=500.0;target_delta_deg=15.0"},
    ]
    run_dir = tmp_path / "run_speed"
    run_dir.mkdir()
    _write_csv(run_dir / "telemetry.csv", fields, telemetry_rows)
    _write_csv(run_dir / "events.csv", _EVENT_FIELDS, event_rows)

    fr = compute_kpis.compute(run_dir)["fault_response"]

    # 72 km/h = 20 m/s; TLC = 1 m / (20 m/s * sin(0.1 rad))
    assert fr["baseline_vehicle_speed_m_s"] == pytest.approx(20.0)
    assert fr["min_tlc_s"] == pytest.approx(1.0 / (20.0 * math.sin(heading_rad)), abs=1e-3)


def _write_run(run_dir: Path, rows: list[dict[str, object]], events: list[dict[str, object]]) -> Path:
    run_dir.mkdir()
    _write_csv(run_dir / "telemetry.csv", ["frame", *_TELEMETRY_FIELDS], rows)
    _write_csv(run_dir / "events.csv", _EVENT_FIELDS, events)
    return run_dir


def test_events_are_matched_to_telemetry_by_frame(tmp_path: Path) -> None:
    """Old recordings have an offset between the clocks of the two files."""
    rows = [
        {"frame": i, "time": 10.4 + 0.1 * i, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 0.0, "real_wheel_angle": 0.0,
         "real_wheel_velocity": 50.0 if i >= 5 else 0.0, "takeover_flag": 0}
        for i in range(10)
    ]
    events = [
        # The event clock started 0.4 s after the telemetry clock.
        {"time": 10.2, "frame": 2, "kind": "fault_injection_start",
         "details": "mode=ANGLE_OFFSET;trigger_distance_m=1.0;target_delta_deg=5.0"},
    ]

    fr = compute_kpis.compute(_write_run(tmp_path / "run_clock", rows, events))["fault_response"]

    assert fr["reaction_time_onset_to_input_s"] == pytest.approx(0.3)


def test_injected_takeover_is_found_but_is_no_driver_reaction(tmp_path: Path) -> None:
    """In DRIVER_OVERRIDE mode the takeover is logged before the fault start."""
    rows = [
        {"frame": 0, "time": 1.0, "state": "AUTOMATED_DRIVING", "takeover_flag": 0,
         "sim_effective_target_angle": 8.0, "real_wheel_angle": 0.0},
        {"frame": 1, "time": 1.1, "state": "DRIVER_OVERRIDE", "takeover_flag": 1,
         "sim_effective_target_angle": 8.0, "real_wheel_angle": 0.0},
        {"frame": 2, "time": 1.2, "state": "MANUAL_DRIVING", "takeover_flag": 0,
         "sim_effective_target_angle": 8.0, "real_wheel_angle": 0.0},
        {"frame": 3, "time": 1.3, "state": "MANUAL_DRIVING", "takeover_flag": 0,
         "sim_effective_target_angle": 1.0, "real_wheel_angle": 0.0},
    ]
    events = [
        {"time": 1.1, "frame": 1, "kind": "state_change", "details": "AUTOMATED_DRIVING->DRIVER_OVERRIDE"},
        {"time": 1.1, "frame": 1, "kind": "takeover_start", "details": "FAULT_INJECTION_DRIVER_OVERRIDE"},
        {"time": 1.1, "frame": 1, "kind": "fault_injection_start",
         "details": "mode=DRIVER_OVERRIDE;trigger_distance_m=1.0;target_delta_deg=0.0"},
        {"time": 1.2, "frame": 2, "kind": "fault_injection_end", "details": ""},
    ]

    fr = compute_kpis.compute(_write_run(tmp_path / "run_override", rows, events))["fault_response"]

    assert fr["takeover_reason"] == "FAULT_INJECTION_DRIVER_OVERRIDE"
    assert fr["recovery_time_s"] == pytest.approx(0.2)
    assert fr["reaction_time_onset_to_takeover_s"] is None


# =====================================================================
# Tests: window of the heading error peak
# =====================================================================

_FAULT_START_AT_1_S = {
    "time": 1.0, "frame": 1, "kind": "fault_injection_start",
    "details": "mode=ANGLE_OFFSET;trigger_distance_m=500.0;target_delta_deg=15.0",
}


def _heading_fault_response(
    run_dir: Path,
    heading_by_time_s: dict[float, float | str],
    events: list[dict[str, object]],
    *,
    takeover_from_s: float = math.inf,
    recovered_from_s: float = math.inf,
) -> dict[str, object]:
    """Return ``fault_response`` of a run with the given heading errors in rad."""
    rows = [
        {"time": t, "state": "AUTOMATED_DRIVING", "sim_heading_error_rad": heading,
         "sim_effective_target_angle": 0.0 if t >= recovered_from_s else 10.0, "real_wheel_angle": 0.0,
         "takeover_flag": int(t >= takeover_from_s),
         "sim_lateral_deviation_m": 1.0, "sim_vehicle_speed": 72.0}
        for t, heading in heading_by_time_s.items()
    ]
    run_dir.mkdir()
    fields = [*_EXTENDED_FIELDS, "sim_vehicle_speed", "sim_heading_error_rad"]
    _write_csv(run_dir / "telemetry.csv", fields, rows)
    _write_csv(run_dir / "events.csv", _EVENT_FIELDS, events)
    return compute_kpis.compute(run_dir)["fault_response"]


def test_heading_error_peak_ends_with_the_fault(tmp_path: Path) -> None:
    """The larger heading error of the manoeuvre after the fault is not the peak."""
    events = [
        _FAULT_START_AT_1_S,
        {"time": 3.0, "frame": 3, "kind": "fault_injection_end", "details": ""},
    ]
    heading = {0.0: 0.3, 1.0: 0.01, 2.0: -0.05, 3.0: 0.02, 4.0: 0.4, 5.0: -0.5}

    fr = _heading_fault_response(tmp_path / "run", heading, events)

    assert fr["peak_heading_error_rad"] == pytest.approx(0.05)
    assert fr["min_tlc_s"] == pytest.approx(1.0 / (20.0 * math.sin(0.05)), abs=1e-3)


def test_heading_error_peak_without_fault_end_lasts_to_the_end_of_the_file(tmp_path: Path) -> None:
    """Without an end event and without a recovery, all rows after the fault start count."""
    heading = {0.0: 0.3, 1.0: 0.01, 2.0: -0.05, 4.0: 0.2}

    fr = _heading_fault_response(tmp_path / "run", heading, [_FAULT_START_AT_1_S])

    assert fr["peak_heading_error_rad"] == pytest.approx(0.2)


def test_heading_error_peak_without_fault_end_stops_at_the_recovery(tmp_path: Path) -> None:
    """Without an end event the recovery ends the window, as for the other peaks."""
    events = [
        _FAULT_START_AT_1_S,
        {"time": 2.0, "frame": 2, "kind": "takeover_start", "details": "ABS_ANGLE"},
    ]
    heading = {1.0: 0.01, 2.0: -0.05, 3.0: 0.02, 4.0: 0.4}

    fr = _heading_fault_response(
        tmp_path / "run", heading, events, takeover_from_s=2.0, recovered_from_s=3.0,
    )

    assert fr["recovery_time_s"] == pytest.approx(1.0)
    assert fr["peak_heading_error_rad"] == pytest.approx(0.05)


def test_heading_error_peak_is_zero_without_a_value_in_the_window(tmp_path: Path) -> None:
    """A window without heading values gives 0.0 like the other peaks, not a later value."""
    events = [
        _FAULT_START_AT_1_S,
        {"time": 3.0, "frame": 3, "kind": "fault_injection_end", "details": ""},
    ]

    fr = _heading_fault_response(tmp_path / "run", {1.0: "", 2.0: "", 4.0: 0.4}, events)

    assert fr["peak_heading_error_rad"] == 0.0
    assert fr["min_tlc_s"] is None
