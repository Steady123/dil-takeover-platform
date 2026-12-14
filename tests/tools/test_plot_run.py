"""Smoke tests for ``tools.plots.plot_run`` (no visual assertions)."""
from __future__ import annotations

import csv
from pathlib import Path

# Force a non-interactive backend before plot_run is imported (it would
# pick the same anyway, but this protects parallel test runs).
import matplotlib
import pytest

matplotlib.use("Agg")

from tools.plots import plot_run  # noqa: E402  (after backend select)


def _make_run(tmp_path: Path) -> Path:
    """Build a tiny run directory exercising every code path."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    fields = [
        "time", "state",
        "sim_target_angle", "sim_effective_target_angle",
        "sim_effective_target_velocity",
        "real_wheel_angle",
        "ffb_constant_force", "pedal_accelerator", "pedal_brake",
        "takeover_flag", "re_engage_progress",
        "blend_alpha", "blend_is_blending",
    ]
    rows = [
        # AUTOMATED with mild tracking error.
        {"time": 0.00, "state": "AUTOMATED_DRIVING",
         "sim_target_angle": 5.0, "sim_effective_target_angle": 5.0,
         "sim_effective_target_velocity": 0.0,
         "real_wheel_angle": 4.5,
         "ffb_constant_force": 1500, "pedal_accelerator": 0.2,
         "pedal_brake": 0.0, "takeover_flag": 0,
         "re_engage_progress": 1.0, "blend_alpha": 1.0,
         "blend_is_blending": 0},
        # Takeover with brake pressed -- AUTO -> OVERRIDE transition.
        {"time": 0.01, "state": "DRIVER_OVERRIDE",
         "sim_target_angle": 5.0, "sim_effective_target_angle": 5.0,
         "sim_effective_target_velocity": 0.0,
         "real_wheel_angle": 5.0,
         "ffb_constant_force": -200, "pedal_accelerator": 0.0,
         "pedal_brake": 0.5, "takeover_flag": 1,
         "re_engage_progress": 0.0, "blend_alpha": 0.0,
         "blend_is_blending": 1},
        # MANUAL afterwards.
        {"time": 0.02, "state": "MANUAL_DRIVING",
         "sim_target_angle": 0.0, "sim_effective_target_angle": 0.0,
         "sim_effective_target_velocity": 0.0,
         "real_wheel_angle": 1.0,
         "ffb_constant_force": 100, "pedal_accelerator": 0.0,
         "pedal_brake": 0.0, "takeover_flag": 0,
         "re_engage_progress": 0.0, "blend_alpha": 1.0,
         "blend_is_blending": 0},
        # MANUAL -> RE_ENGAGING entry: smoothstep just started, effective
        # target equals wheel angle, velocity FF is zero.
        {"time": 0.03, "state": "RE_ENGAGING",
         "sim_target_angle": 0.0, "sim_effective_target_angle": 1.0,
         "sim_effective_target_velocity": 0.0,
         "real_wheel_angle": 1.0,
         "ffb_constant_force": 50, "pedal_accelerator": 0.0,
         "pedal_brake": 0.0, "takeover_flag": 0,
         "re_engage_progress": 0.1, "blend_alpha": 0.1,
         "blend_is_blending": 1},
        # RE_ENGAGING mid-trajectory: setpoint is between wheel and goal.
        {"time": 0.04, "state": "RE_ENGAGING",
         "sim_target_angle": 0.0, "sim_effective_target_angle": 0.5,
         "sim_effective_target_velocity": -5.0,
         "real_wheel_angle": 1.5,
         "ffb_constant_force": 800, "pedal_accelerator": 0.0,
         "pedal_brake": 0.0, "takeover_flag": 0,
         "re_engage_progress": 0.5, "blend_alpha": 0.5,
         "blend_is_blending": 1},
    ]
    with (run_dir / "telemetry.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return run_dir


@pytest.mark.parametrize("command,filename", [
    ("autonomy_tracking", "autonomy_tracking.png"),
    ("takeover_sequence", "takeover_sequence.png"),
    ("re_engage_sequence", "re_engage_sequence.png"),
    ("manual_feel_spectrum", "manual_feel_spectrum.png"),
])
def test_individual_commands_create_png(
    tmp_path: Path, command: str, filename: str,
) -> None:
    run_dir = _make_run(tmp_path)
    rc = plot_run.main([str(run_dir), command])
    assert rc == 0
    assert (run_dir / "plots" / filename).exists()


def test_transitions_command_creates_png_per_event(tmp_path: Path) -> None:
    """The transitions command emits one PNG per detected event."""
    run_dir = _make_run(tmp_path)
    rc = plot_run.main([str(run_dir), "transitions"])
    assert rc == 0
    plots = sorted((run_dir / "plots").glob("transition_*.png"))
    # Fixture has two events: AUTOMATED -> DRIVER_OVERRIDE and
    # MANUAL_DRIVING -> RE_ENGAGING.
    assert len(plots) == 2
    names = [p.name for p in plots]
    assert any("auto_to_manual" in n for n in names)
    assert any("manual_to_re_engage" in n for n in names)


def test_transitions_command_handles_no_events(tmp_path: Path) -> None:
    """A run with no AUTO<->MANUAL transitions still completes cleanly."""
    run_dir = tmp_path / "flat"
    run_dir.mkdir()
    fields = ["time", "state", "real_wheel_angle"]
    with (run_dir / "telemetry.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for i in range(5):
            writer.writerow({
                "time": i * 0.01, "state": "AUTOMATED_DRIVING",
                "real_wheel_angle": 0.0,
            })
    rc = plot_run.main([str(run_dir), "transitions"])
    assert rc == 0
    assert (run_dir / "plots" / "transitions_none.png").exists()


def test_all_command_creates_every_png(tmp_path: Path) -> None:
    run_dir = _make_run(tmp_path)
    rc = plot_run.main([str(run_dir), "all"])
    assert rc == 0
    for filename in (
        "autonomy_tracking.png",
        "takeover_sequence.png",
        "re_engage_sequence.png",
        "manual_feel_spectrum.png",
    ):
        assert (run_dir / "plots" / filename).exists(), filename
    # At least one per-event transition PNG.
    assert list((run_dir / "plots").glob("transition_*.png"))


def test_main_returns_error_on_missing_telemetry(tmp_path: Path) -> None:
    run_dir = tmp_path / "empty"
    run_dir.mkdir()
    rc = plot_run.main([str(run_dir), "autonomy_tracking"])
    assert rc == 1
