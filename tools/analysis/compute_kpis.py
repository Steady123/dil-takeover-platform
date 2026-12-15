"""Compute KPI summary (``kpis.json``) from one telemetry run."""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any

from infrastructure.telemetry.run_schema import KPI_SCHEMA_VERSION

# Use a package-qualified import so this module works when run as
# ``python -m tools.analysis.compute_kpis`` and when imported as part
# of the ``tools`` package.
from tools._data_helpers import (
    _to_float,
    align_event_times,
    compute_ttc_series,
    compute_ttlc_series,
    filter_active_rows,
    manual_phase_durations,
)

# =====================================================================
# IO helpers
# =====================================================================

def _load_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Return ``(fieldnames, rows)`` for a CSV file (empty when missing)."""
    if not path.exists():
        return [], []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


def _to_int(value: str | None) -> int | None:
    """Parse a CSV cell into ``int`` or ``None``."""
    f = _to_float(value)
    if f is None:
        return None
    return int(f)


# =====================================================================
# KPI groups
# =====================================================================

def _autonomy_kpis(rows: list[dict[str, str]]) -> dict[str, Any]:
    """Tracking / autonomy quality (mean / max / RMS angle error)."""
    errors: list[float] = []
    for row in rows:
        if row.get("state") != "AUTOMATED_DRIVING":
            continue
        target = _to_float(row.get("sim_effective_target_angle"))
        actual = _to_float(row.get("real_wheel_angle"))
        if target is None or actual is None:
            continue
        errors.append(abs(target - actual))

    if not errors:
        return {"samples": 0, "mean_abs_error_deg": None,
                "max_abs_error_deg": None, "rms_error_deg": None}

    rms = math.sqrt(sum(e * e for e in errors) / len(errors))
    return {
        "samples": len(errors),
        "mean_abs_error_deg": round(sum(errors) / len(errors), 3),
        "max_abs_error_deg": round(max(errors), 3),
        "rms_error_deg": round(rms, 3),
    }


def _takeover_kpis(events: list[dict[str, str]]) -> dict[str, Any]:
    """Counts and reason histogram of takeover events from ``events.csv``."""
    starts = [e for e in events if e.get("kind") == "takeover_start"]
    ends = [e for e in events if e.get("kind") == "takeover_end"]
    reasons: dict[str, int] = {}
    for e in starts:
        reason = e.get("details") or "UNKNOWN"
        reasons[reason] = reasons.get(reason, 0) + 1

    durations, unfinished = manual_phase_durations(events)

    return {
        "starts": len(starts),
        "ends": len(ends),
        "reasons": reasons,
        "unfinished": unfinished,
        "mean_duration_s": round(sum(durations) / len(durations), 3) if durations else None,
        "max_duration_s": round(max(durations), 3) if durations else None,
    }


def _re_engage_kpis(
    rows: list[dict[str, str]], events: list[dict[str, str]],
) -> dict[str, Any]:
    """Re-engage attempts, success rate and rejection histogram."""
    attempts = sum(1 for e in events if e.get("kind") == "re_engage_start")

    rejection_counter: dict[str, int] = {}
    prev_rejection = "NONE"
    success_count = 0
    prev_state: str | None = None
    for row in rows:
        rej = row.get("re_engage_rejection") or "NONE"
        if rej != prev_rejection and rej != "NONE":
            rejection_counter[rej] = rejection_counter.get(rej, 0) + 1
        prev_rejection = rej

        state = row.get("state")
        if (
            prev_state == "RE_ENGAGING"
            and state == "AUTOMATED_DRIVING"
        ):
            success_count += 1
        prev_state = state

    success_rate = (
        round(success_count / attempts, 3) if attempts > 0 else None
    )
    return {
        "attempts": attempts,
        "successes": success_count,
        "success_rate": success_rate,
        "rejections": rejection_counter,
    }


def _manual_feel_kpis(rows: list[dict[str, str]]) -> dict[str, Any]:
    """Basic spectrum-free KPIs for the manual-driving haptic feel."""
    torques: list[float] = []
    angles: list[float] = []
    for row in rows:
        if row.get("state") not in ("MANUAL_DRIVING", "DRIVER_OVERRIDE"):
            continue
        torque = _to_float(row.get("ffb_constant_force"))
        angle = _to_float(row.get("real_wheel_angle"))
        if torque is not None:
            torques.append(torque)
        if angle is not None:
            angles.append(angle)

    if not torques:
        return {"samples": 0, "mean_abs_torque": None,
                "max_abs_torque": None, "mean_abs_angle_deg": None}

    return {
        "samples": len(torques),
        "mean_abs_torque": round(sum(abs(t) for t in torques) / len(torques), 1),
        "max_abs_torque": round(max(abs(t) for t in torques), 1),
        "mean_abs_angle_deg": round(
            sum(abs(a) for a in angles) / len(angles), 3,
        ) if angles else None,
    }


def _system_health_kpis(
    rows: list[dict[str, str]],
    active_rows: list[dict[str, str]],
    events: list[dict[str, str]],
) -> dict[str, Any]:
    """Loop-timing and watchdog health KPIs."""
    last = rows[-1] if rows else {}
    deadline_misses = _to_int(last.get("loop_deadline_misses"))
    miss_rate = _to_float(last.get("loop_miss_rate_pct"))

    dt_clamped = sum(
        1 for r in active_rows if (r.get("dt_clamped") or "0") == "1"
    )
    safety_faults = sum(1 for e in events if e.get("kind") == "safety_fault")

    return {
        "frames": len(rows),
        "active_frames": len(active_rows),
        "loop_deadline_misses": deadline_misses,
        "loop_miss_rate_pct": miss_rate,
        "dt_clamped_frames": dt_clamped,
        "safety_faults": safety_faults,
    }


# =====================================================================
# Fault-response KPIs
# =====================================================================

# Thresholds for detecting "first driver input" (Option A from the plan).
_DRIVER_INPUT_WHEEL_VEL_DEG_S = 10.0
_DRIVER_INPUT_BRAKE_THRESHOLD = 0.05
# Angle error below this threshold counts as "recovered".
_RECOVERY_ANGLE_ERROR_DEG = 2.0
# TLC values above this threshold are considered unrealistic and capped.
_MAX_TLC_S = 30.0
# No TLC below this speed in m/s; the estimate diverges near standstill.
_MIN_TLC_SPEED_M_S = 0.5
# Telemetry logs sim_vehicle_speed in km/h; the KPIs below use m/s.
_KMH_PER_M_S = 3.6


def _fault_response_kpis(
    rows: list[dict[str, str]],
    events: list[dict[str, str]],
) -> dict[str, Any]:
    """Compute reaction-time and intervention-quality KPIs for fault injection.

    Assumes at most one fault per run (``once_per_run=True``).
    Returns an empty dict with ``"fault_detected": False`` when no fault event
    was found in the events log.
    """
    # 1. Locate fault events
    fault_start_ev = None
    fault_end_ev = None
    warning_ev = None
    takeover_start_ev = None
    last_takeover_ev = None
    takeover_is_injected = False

    for ev in events:
        kind = ev.get("kind")
        if kind == "fault_injection_start" and fault_start_ev is None:
            fault_start_ev = ev
            # In DRIVER_OVERRIDE mode the fault is the takeover. It is logged
            # before the fault start of the same frame.
            if last_takeover_ev is not None and ev.get("frame") and last_takeover_ev.get("frame") == ev["frame"]:
                takeover_start_ev = last_takeover_ev
                takeover_is_injected = True
        elif kind == "fault_injection_end" and fault_end_ev is None:
            fault_end_ev = ev
        elif kind == "fault_warning_shown" and warning_ev is None:
            warning_ev = ev
        # Only capture a takeover that occurred *after* fault onset.
        elif kind == "takeover_start" and fault_start_ev is not None and takeover_start_ev is None:
            takeover_start_ev = ev
        if kind == "takeover_start":
            last_takeover_ev = ev

    if fault_start_ev is None:
        return {"fault_detected": False}

    fault_start_time = _to_float(fault_start_ev.get("time"))
    fault_end_time = _to_float(fault_end_ev.get("time")) if fault_end_ev else None
    warning_time = _to_float(warning_ev.get("time")) if warning_ev else None
    takeover_time = _to_float(takeover_start_ev.get("time")) if takeover_start_ev else None

    # Parse fault details
    details = fault_start_ev.get("details", "")
    fault_mode = _parse_detail(details, "mode")
    trigger_distance = _to_float(_parse_detail(details, "trigger_distance_m"))
    target_delta = _to_float(_parse_detail(details, "target_delta_deg"))

    # --- Phase 3.1: Pre-fault baseline metrics (5 s window before fault onset) ---
    baseline_lat_devs: list[float] = []
    baseline_wheel_vels: list[float] = []
    baseline_speeds: list[float] = []
    _BASELINE_WINDOW_S = 5.0

    if fault_start_time is not None:
        baseline_start = fault_start_time - _BASELINE_WINDOW_S
        for row in rows:
            t = _to_float(row.get("time"))
            if t is None:
                continue
            if t < baseline_start:
                continue
            if t >= fault_start_time:
                break
            ld = _to_float(row.get("sim_lateral_deviation_m"))
            if ld is not None:
                baseline_lat_devs.append(ld)
            wv = _to_float(row.get("real_wheel_velocity"))
            if wv is not None:
                baseline_wheel_vels.append(abs(wv))
            sp = _to_float(row.get("sim_vehicle_speed"))
            if sp is not None:
                baseline_speeds.append(sp / _KMH_PER_M_S)

    _baseline_lat_dev_mean_raw = (
        sum(baseline_lat_devs) / len(baseline_lat_devs)
        if baseline_lat_devs else None
    )
    baseline_lateral_deviation_mean = (
        round(_baseline_lat_dev_mean_raw, 4)
        if _baseline_lat_dev_mean_raw is not None else None
    )
    baseline_lateral_deviation_std = (
        round(
            (sum((x - _baseline_lat_dev_mean_raw) ** 2
                 for x in baseline_lat_devs) / len(baseline_lat_devs)) ** 0.5,
            4,
        )
        if _baseline_lat_dev_mean_raw is not None else None
    )
    baseline_steering_activity_deg_s = (
        round(sum(baseline_wheel_vels) / len(baseline_wheel_vels), 3)
        if baseline_wheel_vels else None
    )
    baseline_vehicle_speed_m_s = (
        round(sum(baseline_speeds) / len(baseline_speeds), 3)
        if baseline_speeds else None
    )

    # 2. Reaction times from events. A takeover injected by the fault itself is
    # not a driver reaction.
    driver_takeover_time = None if takeover_is_injected else takeover_time
    reaction_onset_to_takeover = (
        round(driver_takeover_time - fault_start_time, 4)
        if driver_takeover_time is not None and fault_start_time is not None
        else None
    )
    reaction_warning_to_takeover = (
        round(driver_takeover_time - warning_time, 4)
        if driver_takeover_time is not None and warning_time is not None
        else None
    )

    # 3. Scan telemetry for input detection and peak metrics
    first_input_time: float | None = None
    peak_angle_error: float = 0.0
    peak_lateral_accel: float = 0.0
    peak_wheel_jerk: float = 0.0
    peak_torque_estimate: float = 0.0
    recovery_time: float | None = None

    # New signal peaks (Phase 4A)
    peak_lateral_deviation: float = 0.0
    peak_steering_torque: float = 0.0
    peak_longitudinal_accel: float = 0.0
    prev_vehicle_ax: float | None = None
    prev_time: float | None = None
    peak_longitudinal_jerk: float = 0.0

    # Phase 3 peaks
    peak_heading_error_rad: float = 0.0
    min_tlc_s: float = float("inf")

    # The fault window extends from fault_start until fault_end (or end of data).
    # Peaks are accumulated until fault_end or recovery, whichever comes first.
    in_fault_window = False
    takeover_found_in_telemetry = False

    for row in rows:
        t = _to_float(row.get("time"))
        if t is None or fault_start_time is None:
            continue

        if t < fault_start_time:
            continue

        # Past fault_end_time: only continue scanning for recovery detection;
        # peak metrics are no longer accumulated outside the fault window.
        past_fault_end = fault_end_time is not None and t > fault_end_time

        if not past_fault_end:
            in_fault_window = True

        # Stop accumulating peak metrics outside the fault window or after recovery
        peaks_active = (not past_fault_end) and (recovery_time is None)

        # Angle error (always computed for recovery detection)
        target = _to_float(row.get("sim_effective_target_angle"))
        actual = _to_float(row.get("real_wheel_angle"))
        if target is not None and actual is not None:
            error = abs(target - actual)
            if peaks_active:
                peak_angle_error = max(peak_angle_error, error)

            # Recovery detection: after takeover, error drops below threshold
            if takeover_found_in_telemetry and error < _RECOVERY_ANGLE_ERROR_DEG:
                if recovery_time is None:
                    recovery_time = t

        if peaks_active:
            # Lateral accel
            ay = _to_float(row.get("sim_vehicle_ay"))
            if ay is not None:
                peak_lateral_accel = max(peak_lateral_accel, abs(ay))

            # Wheel jerk
            jerk = _to_float(row.get("real_wheel_jerk"))
            if jerk is not None:
                peak_wheel_jerk = max(peak_wheel_jerk, abs(jerk))

            # Torque estimate
            torque = _to_float(row.get("real_wheel_torque_estimate"))
            if torque is not None:
                peak_torque_estimate = max(peak_torque_estimate, abs(torque))

            # New Phase 4A signals
            lat_dev = _to_float(row.get("sim_lateral_deviation_m"))
            if lat_dev is not None:
                peak_lateral_deviation = max(peak_lateral_deviation, abs(lat_dev))

            steer_trq = _to_float(row.get("sim_steering_torque_nm"))
            if steer_trq is not None:
                peak_steering_torque = max(peak_steering_torque, abs(steer_trq))

            veh_ax = _to_float(row.get("sim_vehicle_ax"))
            if veh_ax is not None:
                peak_longitudinal_accel = max(peak_longitudinal_accel, abs(veh_ax))
                if prev_vehicle_ax is not None and prev_time is not None and abs(t - prev_time) > 1e-9:
                    jerk = abs(veh_ax - prev_vehicle_ax) / (t - prev_time)
                    peak_longitudinal_jerk = max(peak_longitudinal_jerk, jerk)
                prev_vehicle_ax = veh_ax
                prev_time = t

            # Phase 3: heading error peak and TLC
            heading_err = _to_float(row.get("sim_heading_error_rad"))
            if heading_err is not None:
                peak_heading_error_rad = max(peak_heading_error_rad, abs(heading_err))
                # TLC = |lateral_deviation| / (speed × |sin(heading_error)|)
                if lat_dev is not None:
                    speed_kmh = _to_float(row.get("sim_vehicle_speed"))
                    speed_m_s = speed_kmh / _KMH_PER_M_S if speed_kmh is not None else 0.0
                    sin_he = abs(math.sin(heading_err))
                    if speed_m_s > _MIN_TLC_SPEED_M_S and sin_he > 1e-6:
                        tlc = abs(lat_dev) / (speed_m_s * sin_he)
                        min_tlc_s = min(min_tlc_s, min(tlc, _MAX_TLC_S))

        # First driver input detection (Option A)
        if first_input_time is None:
            vel = _to_float(row.get("real_wheel_velocity"))
            brake = _to_float(row.get("pedal_brake"))
            if (vel is not None and abs(vel) > _DRIVER_INPUT_WHEEL_VEL_DEG_S) or (
                brake is not None and brake > _DRIVER_INPUT_BRAKE_THRESHOLD
            ):
                first_input_time = t

        # Track takeover in telemetry for recovery detection
        if not takeover_found_in_telemetry:
            takeover_flag = row.get("takeover_flag")
            if takeover_flag == "1":
                takeover_found_in_telemetry = True
                # Reset recovery_time tracking
                recovery_time = None

    # 4. Compute derived reaction times
    reaction_onset_to_input = (
        round(first_input_time - fault_start_time, 4)
        if first_input_time is not None and fault_start_time is not None
        else None
    )
    reaction_warning_to_input = (
        round(first_input_time - warning_time, 4)
        if first_input_time is not None and warning_time is not None
        else None
    )

    # Recovery time relative to takeover
    recovery_duration = None
    if recovery_time is not None and takeover_time is not None:
        recovery_duration = round(recovery_time - takeover_time, 4)

    takeover_reason = takeover_start_ev.get("details") if takeover_start_ev else None

    # Smoothness score (Phase 4A): composite of normalised peaks (0=perfect, 1=worst)
    # Reference values represent approximate "worst acceptable" thresholds:
    # - ay: 10 m/s² ≈ 1 g lateral (vehicle stability limit)
    # - ax: 10 m/s² ≈ 1 g longitudinal (comfort/safety boundary)
    # - lateral deviation: 2 m (typical lane half-width)
    # - jerk: 50 m/s³ (aggressive manoeuvre upper bound)
    smoothness_score: float | None = None
    if in_fault_window:
        _REF_AY = 10.0   # m/s² reference for lateral accel
        _REF_AX = 10.0   # m/s² reference for longitudinal accel
        _REF_LAT = 2.0   # m reference for lateral deviation
        _REF_JERK = 50.0  # m/s³ reference for jerk
        norm_ay = min(peak_lateral_accel / _REF_AY, 1.0)
        norm_ax = min(peak_longitudinal_accel / _REF_AX, 1.0)
        norm_lat = min(peak_lateral_deviation / _REF_LAT, 1.0)
        norm_jerk = min(peak_longitudinal_jerk / _REF_JERK, 1.0)
        smoothness_score = round(0.3 * norm_ay + 0.2 * norm_ax + 0.3 * norm_lat + 0.2 * norm_jerk, 4)

    return {
        "fault_detected": True,
        "fault_mode": fault_mode,
        "trigger_distance_m": trigger_distance,
        "target_delta_deg": target_delta,
        "reaction_time_onset_to_input_s": reaction_onset_to_input,
        "reaction_time_onset_to_takeover_s": reaction_onset_to_takeover,
        "reaction_time_warning_to_input_s": reaction_warning_to_input,
        "reaction_time_warning_to_takeover_s": reaction_warning_to_takeover,
        "peak_angle_error_deg": round(peak_angle_error, 3) if in_fault_window else None,
        "peak_lateral_accel_m_s2": round(peak_lateral_accel, 3) if in_fault_window else None,
        "peak_wheel_jerk_deg_s3": round(peak_wheel_jerk, 1) if in_fault_window else None,
        "torque_estimate_peak": round(peak_torque_estimate, 1) if in_fault_window else None,
        "peak_lateral_deviation_m": round(peak_lateral_deviation, 4) if in_fault_window else None,
        "peak_steering_torque_nm": round(peak_steering_torque, 3) if in_fault_window else None,
        "peak_longitudinal_accel_m_s2": round(peak_longitudinal_accel, 3) if in_fault_window else None,
        "longitudinal_jerk_m_s3": round(peak_longitudinal_jerk, 3) if in_fault_window else None,
        "peak_heading_error_rad": round(peak_heading_error_rad, 5) if in_fault_window else None,
        "min_tlc_s": round(min_tlc_s, 3) if in_fault_window and min_tlc_s != float("inf") else None,
        "smoothness_score": smoothness_score,
        "recovery_time_s": recovery_duration,
        "takeover_reason": takeover_reason,
        "baseline_lateral_deviation_mean_m": baseline_lateral_deviation_mean,
        "baseline_lateral_deviation_std_m": baseline_lateral_deviation_std,
        "baseline_steering_activity_deg_s": baseline_steering_activity_deg_s,
        "baseline_vehicle_speed_m_s": baseline_vehicle_speed_m_s,
    }


def _parse_detail(details: str, key: str) -> str | None:
    """Extract a value from a semicolon-separated ``key=value`` detail string."""
    for part in details.split(";"):
        if "=" in part:
            k, _, v = part.partition("=")
            if k.strip() == key:
                return v.strip()
    return None


# =====================================================================
# Intervention-quality KPIs
# =====================================================================

# Threshold for detecting driver corrective torque (Nm).
_DRIVER_TORQUE_REACTION_NM = 0.5


def _intervention_quality_kpis(
    rows: list[dict[str, str]],
    events: list[dict[str, str]],
) -> dict[str, Any]:
    """Compute dedicated intervention-quality KPIs for the fault window.

    These complement the fault_response group with safety-critical metrics:
    max lateral deviation, min TTLC, min TTC, max |ax|, peak driver torque.

    Returns an empty dict with ``"fault_detected": False`` when no fault
    event is found.
    """
    # Locate fault onset
    fault_start_time: float | None = None
    for ev in events:
        if ev.get("kind") == "fault_injection_start":
            t = _to_float(ev.get("time"))
            if t is not None:
                fault_start_time = t
                break

    if fault_start_time is None:
        return {"fault_detected": False}

    # Find recovery time (first time angle error < threshold after takeover)
    recovery_time: float | None = None
    takeover_found = False
    for row in rows:
        t = _to_float(row.get("time"))
        if t is None or t < fault_start_time:
            continue
        if not takeover_found:
            if row.get("takeover_flag") == "1":
                takeover_found = True
            continue
        target = _to_float(row.get("sim_effective_target_angle"))
        actual = _to_float(row.get("real_wheel_angle"))
        if target is not None and actual is not None:
            if abs(target - actual) < _RECOVERY_ANGLE_ERROR_DEG:
                recovery_time = t
                break

    # Define the intervention window: fault_start → recovery (or end of data)
    window_rows = []
    for row in rows:
        t = _to_float(row.get("time"))
        if t is None:
            continue
        if t < fault_start_time:
            continue
        if recovery_time is not None and t > recovery_time:
            break
        window_rows.append(row)

    if not window_rows:
        return {"fault_detected": True, "window_frames": 0}

    # 1. Max lateral deviation
    max_lat_dev: float = 0.0
    for row in window_rows:
        val = _to_float(row.get("sim_lateral_deviation_m"))
        if val is not None:
            max_lat_dev = max(max_lat_dev, abs(val))

    # 2. Min TTLC
    ttlc_series = compute_ttlc_series(window_rows)
    valid_ttlc = [v for v in ttlc_series if v is not None]
    min_ttlc = min(valid_ttlc) if valid_ttlc else None

    # 3. Min TTC
    ttc_series = compute_ttc_series(window_rows)
    valid_ttc = [v for v in ttc_series if v is not None]
    min_ttc = min(valid_ttc) if valid_ttc else None

    # 4. Max |Car.ax|
    max_abs_ax: float = 0.0
    for row in window_rows:
        val = _to_float(row.get("sim_vehicle_ax"))
        if val is not None:
            max_abs_ax = max(max_abs_ax, abs(val))

    # 5. Peak driver torque
    peak_driver_torque: float = 0.0
    for row in window_rows:
        val = _to_float(row.get("sim_steering_torque_nm"))
        if val is not None:
            peak_driver_torque = max(peak_driver_torque, abs(val))

    # 6. Driver reaction time (first corrective torque > threshold)
    driver_reaction_time: float | None = None
    for row in window_rows:
        trq = _to_float(row.get("sim_steering_torque_nm"))
        if trq is not None and abs(trq) > _DRIVER_TORQUE_REACTION_NM:
            driver_reaction_time = _to_float(row.get("time"))
            break

    reaction_delay_s: float | None = None
    if driver_reaction_time is not None:
        reaction_delay_s = round(driver_reaction_time - fault_start_time, 4)

    return {
        "fault_detected": True,
        "window_frames": len(window_rows),
        "max_lateral_deviation_m": round(max_lat_dev, 4),
        "min_ttlc_s": round(min_ttlc, 3) if min_ttlc is not None else None,
        "min_ttc_s": round(min_ttc, 3) if min_ttc is not None else None,
        "max_abs_ax_m_s2": round(max_abs_ax, 3),
        "peak_driver_torque_nm": round(peak_driver_torque, 3),
        "driver_torque_reaction_time_s": reaction_delay_s,
    }


# =====================================================================
# CLI
# =====================================================================

def compute(run_dir: Path) -> dict[str, Any]:
    """Compute the full KPI dictionary for one run directory."""
    telemetry_path = run_dir / "telemetry.csv"
    events_path = run_dir / "events.csv"

    _, rows = _load_csv(telemetry_path)
    _, events = _load_csv(events_path)
    events = align_event_times(events, rows)

    # Drop INIT/IDLE bookkeeping frames before aggregation so KPIs
    # describe the active portion of the run only. The full row list
    # is still passed to ``_system_health_kpis`` for the total frame
    # count and the cumulative loop-timing counters on the last row.
    active_rows = filter_active_rows(rows)

    return {
        "kpi_schema_version": KPI_SCHEMA_VERSION,
        "source": {
            "run_dir": str(run_dir),
            "telemetry_rows": len(rows),
            "event_rows": len(events),
        },
        "autonomy": _autonomy_kpis(active_rows),
        "takeover": _takeover_kpis(events),
        "re_engage": _re_engage_kpis(active_rows, events),
        "manual_feel": _manual_feel_kpis(active_rows),
        "system_health": _system_health_kpis(rows, active_rows, events),
        "fault_response": _fault_response_kpis(active_rows, events),
        "intervention": _intervention_quality_kpis(active_rows, events),
    }


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compute KPI summary (kpis.json) for one telemetry run.",
    )
    parser.add_argument(
        "run_dir", type=Path,
        help="Directory containing telemetry.csv (and optionally events.csv).",
    )
    parser.add_argument(
        "--out", type=Path, default=None,
        help="Output JSON path. Defaults to <run_dir>/kpis.json.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(argv) if argv is not None else sys.argv[1:])
    run_dir = args.run_dir
    if not run_dir.is_dir():
        print(f"compute_kpis: not a directory: {run_dir}", file=sys.stderr)
        return 2

    out_path = args.out or (run_dir / "kpis.json")
    kpis = compute(run_dir)
    out_path.write_text(json.dumps(kpis, indent=2, sort_keys=True), encoding="utf-8")
    print(f"compute_kpis: wrote {out_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
