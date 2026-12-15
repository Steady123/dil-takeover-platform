"""Unit tests for ``tools.analysis.compute_kpis``."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from tools.analysis import compute_kpis

# =====================================================================
# Test helpers
# =====================================================================

def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    """Write ``rows`` to ``path`` using ``fieldnames`` as header."""
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _build_run_dir(
    tmp_path: Path,
    telemetry_rows: list[dict[str, object]],
    event_rows: list[dict[str, object]],
) -> Path:
    """Create a minimal run directory with ``telemetry.csv`` + ``events.csv``."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()

    telemetry_fields = [
        "time", "state", "sim_effective_target_angle", "real_wheel_angle",
        "ffb_constant_force", "re_engage_rejection",
        "loop_deadline_misses", "loop_miss_rate_pct", "dt_clamped",
    ]
    _write_csv(run_dir / "telemetry.csv", telemetry_fields, telemetry_rows)

    event_fields = ["time", "frame", "kind", "details"]
    _write_csv(run_dir / "events.csv", event_fields, event_rows)
    return run_dir


# =====================================================================
# Autonomy
# =====================================================================

def test_autonomy_kpis_filters_to_automated_state(tmp_path: Path) -> None:
    rows = [
        {"time": 0.0, "state": "MANUAL_DRIVING",
         "sim_effective_target_angle": 5.0, "real_wheel_angle": 0.0},
        {"time": 0.01, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 10.0, "real_wheel_angle": 9.0},
        {"time": 0.02, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 10.0, "real_wheel_angle": 8.0},
    ]
    run_dir = _build_run_dir(tmp_path, rows, [])

    kpis = compute_kpis.compute(run_dir)

    assert kpis["autonomy"]["samples"] == 2
    assert kpis["autonomy"]["mean_abs_error_deg"] == pytest.approx(1.5)
    assert kpis["autonomy"]["max_abs_error_deg"] == pytest.approx(2.0)


def test_autonomy_kpis_returns_nulls_when_no_automated_cycles(tmp_path: Path) -> None:
    rows = [
        {"time": 0.0, "state": "MANUAL_DRIVING",
         "sim_effective_target_angle": 5.0, "real_wheel_angle": 0.0},
    ]
    run_dir = _build_run_dir(tmp_path, rows, [])

    kpis = compute_kpis.compute(run_dir)

    assert kpis["autonomy"]["samples"] == 0
    assert kpis["autonomy"]["mean_abs_error_deg"] is None


# =====================================================================
# Takeover
# =====================================================================

def test_takeover_kpis_pairs_starts_and_ends(tmp_path: Path) -> None:
    events = [
        {"time": 1.0, "frame": 0, "kind": "state_change", "details": "AUTOMATED_DRIVING->DRIVER_OVERRIDE"},
        {"time": 1.0, "frame": 0, "kind": "takeover_start", "details": "BRAKE_PEDAL"},
        {"time": 1.01, "frame": 1, "kind": "state_change", "details": "DRIVER_OVERRIDE->MANUAL_DRIVING"},
        {"time": 1.01, "frame": 1, "kind": "takeover_end", "details": "BRAKE_PEDAL"},
        {"time": 5.0, "frame": 2, "kind": "state_change", "details": "MANUAL_DRIVING->RE_ENGAGING"},
        {"time": 5.2, "frame": 3, "kind": "state_change", "details": "RE_ENGAGING->AUTOMATED_DRIVING"},
        {"time": 7.0, "frame": 4, "kind": "state_change", "details": "AUTOMATED_DRIVING->DRIVER_OVERRIDE"},
        {"time": 7.0, "frame": 4, "kind": "takeover_start", "details": "ABS_ANGLE"},
        {"time": 7.01, "frame": 5, "kind": "state_change", "details": "DRIVER_OVERRIDE->MANUAL_DRIVING"},
        {"time": 7.01, "frame": 5, "kind": "takeover_end", "details": "ABS_ANGLE"},
    ]
    run_dir = _build_run_dir(tmp_path, [], events)

    kpis = compute_kpis.compute(run_dir)

    assert kpis["takeover"]["starts"] == 2
    assert kpis["takeover"]["ends"] == 2
    assert kpis["takeover"]["reasons"] == {"BRAKE_PEDAL": 1, "ABS_ANGLE": 1}
    # The duration is the time the driver steers, not the one-cycle detector pulse.
    assert kpis["takeover"]["mean_duration_s"] == pytest.approx(4.0)
    assert kpis["takeover"]["max_duration_s"] == pytest.approx(4.0)
    assert kpis["takeover"]["unfinished"] == 1


# =====================================================================
# Re-engage
# =====================================================================

def test_re_engage_kpis_counts_attempts_and_successes(tmp_path: Path) -> None:
    rows = [
        {"time": 0.0, "state": "MANUAL_DRIVING", "re_engage_rejection": "NONE"},
        {"time": 0.01, "state": "RE_ENGAGING", "re_engage_rejection": "NONE"},
        {"time": 0.02, "state": "AUTOMATED_DRIVING", "re_engage_rejection": "NONE"},
        # Failed attempt: rejection registered, no transition to AUTOMATED.
        {"time": 0.03, "state": "MANUAL_DRIVING",
         "re_engage_rejection": "ANGLE_TOO_LARGE"},
    ]
    events = [
        {"time": 0.01, "frame": 0, "kind": "re_engage_start", "details": "RE_ENGAGING"},
    ]
    run_dir = _build_run_dir(tmp_path, rows, events)

    kpis = compute_kpis.compute(run_dir)

    assert kpis["re_engage"]["attempts"] == 1
    assert kpis["re_engage"]["successes"] == 1
    assert kpis["re_engage"]["success_rate"] == pytest.approx(1.0)
    assert kpis["re_engage"]["rejections"] == {"ANGLE_TOO_LARGE": 1}


# =====================================================================
# Manual feel
# =====================================================================

def test_manual_feel_uses_only_manual_and_override_states(tmp_path: Path) -> None:
    rows = [
        {"time": 0.0, "state": "AUTOMATED_DRIVING",
         "ffb_constant_force": 5000, "real_wheel_angle": 1.0},
        {"time": 0.01, "state": "MANUAL_DRIVING",
         "ffb_constant_force": 100, "real_wheel_angle": 2.0},
        {"time": 0.02, "state": "DRIVER_OVERRIDE",
         "ffb_constant_force": -200, "real_wheel_angle": -3.0},
    ]
    run_dir = _build_run_dir(tmp_path, rows, [])

    kpis = compute_kpis.compute(run_dir)

    assert kpis["manual_feel"]["samples"] == 2
    assert kpis["manual_feel"]["mean_abs_torque"] == pytest.approx(150.0)
    assert kpis["manual_feel"]["max_abs_torque"] == pytest.approx(200.0)


# =====================================================================
# System health
# =====================================================================

def test_system_health_reads_last_row_and_counts(tmp_path: Path) -> None:
    rows = [
        {"time": 0.0, "state": "AUTOMATED_DRIVING",
         "loop_deadline_misses": 0, "loop_miss_rate_pct": 0.0, "dt_clamped": 0},
        {"time": 0.01, "state": "AUTOMATED_DRIVING",
         "loop_deadline_misses": 1, "loop_miss_rate_pct": 50.0, "dt_clamped": 1},
    ]
    events = [
        {"time": 0.01, "frame": 0, "kind": "safety_fault", "details": "LOOP_OVERRUN"},
    ]
    run_dir = _build_run_dir(tmp_path, rows, events)

    kpis = compute_kpis.compute(run_dir)

    assert kpis["system_health"]["frames"] == 2
    assert kpis["system_health"]["loop_deadline_misses"] == 1
    assert kpis["system_health"]["loop_miss_rate_pct"] == pytest.approx(50.0)
    assert kpis["system_health"]["dt_clamped_frames"] == 1
    assert kpis["system_health"]["safety_faults"] == 1


# =====================================================================
# Inactive-frame filtering (INIT / IDLE)
# =====================================================================

def test_system_health_counts_active_frames_separately(tmp_path: Path) -> None:
    """``active_frames`` excludes INIT/IDLE rows; ``dt_clamped_frames`` is active-only."""
    rows = [
        {"time": 0.0, "state": "INIT",
         "loop_deadline_misses": 0, "loop_miss_rate_pct": 0.0, "dt_clamped": 1},
        {"time": 0.01, "state": "IDLE",
         "loop_deadline_misses": 0, "loop_miss_rate_pct": 0.0, "dt_clamped": 1},
        {"time": 0.02, "state": "AUTOMATED_DRIVING",
         "loop_deadline_misses": 0, "loop_miss_rate_pct": 0.0, "dt_clamped": 0},
        {"time": 0.03, "state": "AUTOMATED_DRIVING",
         "loop_deadline_misses": 1, "loop_miss_rate_pct": 25.0, "dt_clamped": 1},
    ]
    run_dir = _build_run_dir(tmp_path, rows, [])

    kpis = compute_kpis.compute(run_dir)

    sh = kpis["system_health"]
    assert sh["frames"] == 4          # total including INIT/IDLE
    assert sh["active_frames"] == 2   # only the two AUTOMATED_DRIVING rows
    # dt_clamped in the two INIT/IDLE rows must NOT be counted
    assert sh["dt_clamped_frames"] == 1


def test_re_engage_idle_gap_counts_as_success_after_filtering(tmp_path: Path) -> None:
    """Filtered IDLE gaps still count as successful re-engage."""
    rows = [
        {"time": 0.0, "state": "RE_ENGAGING", "re_engage_rejection": "NONE"},
        {"time": 0.01, "state": "IDLE", "re_engage_rejection": "NONE"},
        {"time": 0.02, "state": "AUTOMATED_DRIVING", "re_engage_rejection": "NONE"},
    ]
    events = [
        {"time": 0.0, "frame": 0, "kind": "re_engage_start", "details": "RE_ENGAGING"},
    ]
    run_dir = _build_run_dir(tmp_path, rows, events)

    kpis = compute_kpis.compute(run_dir)

    assert kpis["re_engage"]["attempts"] == 1
    assert kpis["re_engage"]["successes"] == 1
    assert kpis["re_engage"]["success_rate"] == pytest.approx(1.0)


def test_re_engage_direct_transition_still_counts(tmp_path: Path) -> None:
    """RE_ENGAGING → AUTOMATED_DRIVING with no gap must still be a success."""
    rows = [
        {"time": 0.0, "state": "RE_ENGAGING", "re_engage_rejection": "NONE"},
        {"time": 0.01, "state": "AUTOMATED_DRIVING", "re_engage_rejection": "NONE"},
    ]
    events = [
        {"time": 0.0, "frame": 0, "kind": "re_engage_start", "details": "RE_ENGAGING"},
    ]
    run_dir = _build_run_dir(tmp_path, rows, events)

    kpis = compute_kpis.compute(run_dir)

    assert kpis["re_engage"]["successes"] == 1
    assert kpis["re_engage"]["success_rate"] == pytest.approx(1.0)


# =====================================================================
# CLI smoke test
# =====================================================================

def test_main_writes_kpis_json(tmp_path: Path) -> None:
    rows = [
        {"time": 0.0, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 1.0, "real_wheel_angle": 0.0},
    ]
    run_dir = _build_run_dir(tmp_path, rows, [])

    rc = compute_kpis.main([str(run_dir)])

    assert rc == 0
    out = run_dir / "kpis.json"
    assert out.exists()
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["autonomy"]["samples"] == 1
