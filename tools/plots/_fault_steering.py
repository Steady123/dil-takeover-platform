"""Steering fault-injection helpers shared by the ``tools/plots`` plotters."""
from __future__ import annotations

import math
from collections.abc import Iterable

from tools.plots._row_values import row_float, row_int, row_str
from tools.plots._state_colors import compute_bool_blocks

FAULT_ACTIVE_COLOR = "#c1121f"
FAULT_ACTIVE_LABEL = "STEERING FAULT ACTIVE"

FAULT_STEERING_COLUMN_MAP: dict[str, str] = {
    "fault_enabled": "dbg_fault_steering_enabled",
    "fault_mode": "dbg_fault_steering_mode",
    "fault_mode_is_driver_override": "dbg_fault_steering_mode_is_driver_override",
    "fault_armed": "dbg_fault_steering_armed",
    "fault_active": "dbg_fault_steering_active",
    "fault_disarmed": "dbg_fault_steering_disarmed",
    "fault_progress": "dbg_fault_steering_progress",
    "fault_delta_deg": "dbg_fault_steering_delta_deg",
    "fault_target_delta_deg": "dbg_fault_steering_target_delta_deg",
    "fault_original_target_deg": "dbg_fault_steering_original_target_deg",
    "fault_faulty_target_deg": "dbg_fault_steering_faulty_target_deg",
    "fault_velocity_delta_deg_s": "dbg_fault_steering_velocity_delta_deg_s",
    "fault_trigger_distance_m": "dbg_fault_steering_trigger_distance_m",
    "fault_distance_m": "dbg_fault_steering_distance_m",
    "fault_takeover_reason": "dbg_fault_steering_takeover_reason",
    "fault_takeover_reason_is_driver_override": (
        "dbg_fault_steering_takeover_reason_is_driver_override"
    ),
}

_FAULT_STEERING_INT_KEYS = {
    "fault_enabled",
    "fault_mode_is_driver_override",
    "fault_armed",
    "fault_active",
    "fault_disarmed",
    "fault_takeover_reason_is_driver_override",
}

_FAULT_STEERING_STR_KEYS = {"fault_mode", "fault_takeover_reason"}


def fault_steering_columns_present(fieldnames: Iterable[str] | None) -> bool:
    """Return whether a telemetry header contains steering fault debug columns."""
    present = set(fieldnames or ())
    return any(column in present for column in FAULT_STEERING_COLUMN_MAP.values())


def init_fault_steering_data(data: dict) -> None:
    """Initialise optional steering fault-injection lists in ``data``."""
    for key in FAULT_STEERING_COLUMN_MAP:
        data[key] = []
    data["_has_fault_steering"] = False


def append_fault_steering_row(data: dict, row: dict) -> None:
    """Append steering fault-injection values from one telemetry row."""
    has_fault = any(
        row.get(column) not in (None, "")
        for column in FAULT_STEERING_COLUMN_MAP.values()
    )
    data["_has_fault_steering"] = bool(data.get("_has_fault_steering") or has_fault)
    for key, column in FAULT_STEERING_COLUMN_MAP.items():
        if key in _FAULT_STEERING_INT_KEYS:
            data[key].append(row_int(row, column))
        elif key in _FAULT_STEERING_STR_KEYS:
            fallback = "UNKNOWN" if key == "fault_mode" else "NONE"
            data[key].append(row_str(row, column, fallback=fallback))
        else:
            data[key].append(row_float(row, column, fallback=math.nan))


def compute_fault_active_blocks(data: dict) -> list[tuple[float, float]]:
    """Return active steering fault-injection windows for a plotter data dict."""
    if not data.get("_has_fault_steering"):
        return []
    return compute_bool_blocks(data.get("times", []), data.get("fault_active", []))


def apply_fault_active_spans(
    ax,
    fault_blocks: list[tuple[float, float]],
    *,
    alpha: float = 0.18,
) -> None:
    """Shade steering fault-injection windows on a time-series axes."""
    for t_start, t_end in fault_blocks:
        ax.axvspan(t_start, t_end, color=FAULT_ACTIVE_COLOR, alpha=alpha, lw=0)


def has_finite_nonzero_series(values: Iterable) -> bool:
    """Return whether a numeric series contains any finite non-zero value."""
    for value in values:
        if not isinstance(value, int | float):
            continue
        numeric = float(value)
        if math.isfinite(numeric) and abs(numeric) > 1e-9:
            return True
    return False


def extract_fault_steering_profile(profile: dict | None) -> dict:
    """Return ``fault_injection.steering`` from a profile snapshot, if present."""
    if not isinstance(profile, dict):
        return {}
    fault = profile.get("fault_injection")
    if not isinstance(fault, dict):
        return {}
    steering = fault.get("steering")
    return steering if isinstance(steering, dict) else {}


def fault_steering_observed_stats(data: dict) -> dict[str, float | int | bool | str]:
    """Compute compact observed fault-injection statistics from telemetry."""
    times = data.get("times", [])
    active = [bool(v) for v in data.get("fault_active", [])]
    modes = _unique_nonempty_strings(data.get("fault_mode", []), skip={"UNKNOWN"})
    takeover_reasons = _unique_nonempty_strings(
        data.get("fault_takeover_reason", []), skip={"NONE", "UNKNOWN"},
    )
    delta = [
        float(v) for v in data.get("fault_delta_deg", [])
        if isinstance(v, int | float) and not math.isnan(float(v))
    ]
    driver_override_flags = [
        bool(v) for v in data.get("fault_mode_is_driver_override", [])
    ]
    active_duration = 0.0
    for t_start, t_end in compute_bool_blocks(times, active):
        active_duration += max(0.0, t_end - t_start)
    return {
        "present": bool(data.get("_has_fault_steering")),
        "observed_active": any(active),
        "observed_modes": ", ".join(modes),
        "takeover_reasons": ", ".join(takeover_reasons),
        "active_frames": sum(1 for flag in active if flag),
        "driver_override_active_frames": sum(
            1 for flag, is_override in zip(active, driver_override_flags)
            if flag and is_override
        ),
        "active_duration_s": active_duration,
        "max_abs_delta_deg": max((abs(v) for v in delta), default=0.0),
    }


def fault_steering_summary_lines(
    profile: dict | None = None,
    data: dict | None = None,
) -> list[str]:
    """Return concise profile/telemetry summary lines for steering fault injection."""
    cfg = extract_fault_steering_profile(profile)
    stats = fault_steering_observed_stats(data or {}) if data is not None else {}
    if not cfg and not stats.get("present"):
        return []

    lines = ["--- STEERING FAULT INJECTION ---"]
    if cfg:
        mode = cfg.get("mode", "ANGLE_OFFSET")
        lines.append(f"  enabled: {cfg.get('enabled', '?')}")
        lines.append(f"  mode: {mode}")
        lines.append(f"  trigger_m: {cfg.get('trigger_distance_m', '?')}")
        if str(mode).upper() in {"ANGLE_OFFSET", "STEERING_ANGLE_OFFSET"}:
            lines.append(f"  target_delta_deg: {cfg.get('target_delta_deg', '?')}")
            lines.append(f"  ramp_time_s: {cfg.get('ramp_time_s', '?')}")
            lines.append(f"  max_abs_delta_deg: {cfg.get('max_abs_delta_deg', '?')}")
        lines.append(f"  once_per_run: {cfg.get('once_per_run', '?')}")
    if stats.get("present"):
        if stats.get("observed_modes"):
            lines.append(f"  observed_mode: {stats['observed_modes']}")
        lines.append(f"  observed_active: {'YES' if stats['observed_active'] else 'NO'}")
        lines.append(f"  active_frames: {stats['active_frames']}")
        if stats.get("driver_override_active_frames"):
            lines.append(f"  override_frames: {stats['driver_override_active_frames']}")
        lines.append(f"  active_duration_s: {stats['active_duration_s']:.3f}")
        if stats.get("max_abs_delta_deg"):
            lines.append(f"  observed_max_delta: {stats['max_abs_delta_deg']:.1f} deg")
        if stats.get("takeover_reasons"):
            lines.append(f"  takeover_reason: {stats['takeover_reasons']}")
    return lines


def _unique_nonempty_strings(values: Iterable, *, skip: set[str]) -> list[str]:
    """Return unique, ordered non-empty strings excluding sentinel values."""
    unique: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value).strip()
        if not text or text in skip or text in seen:
            continue
        seen.add(text)
        unique.append(text)
    return unique
