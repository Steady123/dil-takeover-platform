"""Tests for tools/plots/plot_fault_response.py."""
from __future__ import annotations

import csv
from pathlib import Path

from tools.plots.plot_fault_response import plot_fault_response


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


_FIELDS = [
    "time", "state", "sim_effective_target_angle", "sim_target_angle_raw",
    "real_wheel_angle", "real_wheel_velocity", "pedal_brake",
    "ffb_constant_force", "sim_steering_torque_nm",
    "sim_vehicle_ay", "sim_lateral_deviation_m", "sim_vehicle_ax",
]

_EVENT_FIELDS = ["time", "frame", "kind", "details"]


def _build_run_dir(tmp_path: Path) -> Path:
    run_dir = tmp_path / "run_plot"
    run_dir.mkdir()
    rows = [
        {"time": 0.0, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 0.0, "sim_target_angle_raw": 0.0,
         "real_wheel_angle": 0.0, "real_wheel_velocity": 0.0,
         "pedal_brake": 0.0, "ffb_constant_force": 0.0,
         "sim_steering_torque_nm": 0.0, "sim_vehicle_ay": 0.0,
         "sim_lateral_deviation_m": 0.0, "sim_vehicle_ax": 0.0},
        {"time": 1.0, "state": "AUTOMATED_DRIVING",
         "sim_effective_target_angle": 5.0, "sim_target_angle_raw": 3.0,
         "real_wheel_angle": 1.0, "real_wheel_velocity": 10.0,
         "pedal_brake": 0.0, "ffb_constant_force": 500.0,
         "sim_steering_torque_nm": 3.0, "sim_vehicle_ay": 2.0,
         "sim_lateral_deviation_m": 0.5, "sim_vehicle_ax": 1.5},
        {"time": 2.0, "state": "DRIVER_OVERRIDE",
         "sim_effective_target_angle": 10.0, "sim_target_angle_raw": 8.0,
         "real_wheel_angle": 5.0, "real_wheel_velocity": 25.0,
         "pedal_brake": 0.3, "ffb_constant_force": 1000.0,
         "sim_steering_torque_nm": 7.0, "sim_vehicle_ay": 4.0,
         "sim_lateral_deviation_m": 1.0, "sim_vehicle_ax": -1.0},
    ]
    _write_csv(run_dir / "telemetry.csv", _FIELDS, rows)
    events = [
        {"time": 1.0, "frame": 1, "kind": "fault_injection_start",
         "details": "mode=ANGLE_OFFSET;trigger_distance_m=500;target_delta_deg=10"},
        {"time": 1.0, "frame": 1, "kind": "fault_warning_shown", "details": ""},
        {"time": 2.0, "frame": 2, "kind": "takeover_start", "details": "ABS_ANGLE"},
    ]
    _write_csv(run_dir / "events.csv", _EVENT_FIELDS, events)
    return run_dir


def test_plot_creates_figure(tmp_path: Path) -> None:
    """plot_fault_response creates a PNG without errors."""
    run_dir = _build_run_dir(tmp_path)
    out_path = tmp_path / "output.png"
    result = plot_fault_response(run_dir, out_path)
    assert result == out_path
    assert out_path.exists()
    assert out_path.stat().st_size > 0


def test_plot_with_empty_telemetry(tmp_path: Path) -> None:
    """Gracefully handles empty telemetry."""
    run_dir = tmp_path / "empty_run"
    run_dir.mkdir()
    _write_csv(run_dir / "telemetry.csv", _FIELDS, [])
    _write_csv(run_dir / "events.csv", _EVENT_FIELDS, [])
    out_path = tmp_path / "empty.png"
    result = plot_fault_response(run_dir, out_path)
    assert result == out_path
    assert out_path.exists()


def test_cli_message_is_printable_on_a_windows_pipe(tmp_path: Path, capsys) -> None:
    """Redirected output uses cp1252 on Windows, which has no arrow character."""
    from tools.plots.plot_fault_response import main

    assert main([str(_build_run_dir(tmp_path)), "--out", str(tmp_path / "out.png")]) == 0

    capsys.readouterr().out.encode("cp1252")
