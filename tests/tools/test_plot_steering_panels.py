"""Panel structure of the steering-control and steering-feel plotters."""
from __future__ import annotations

import csv
from pathlib import Path

import pytest
from matplotlib.colors import to_rgba
from matplotlib.patches import Rectangle

from tests.tools._plot_debug_shared import _make_run
from tools.plots import plot_steering_control, plot_steering_feel


@pytest.fixture
def run_csv(tmp_path: Path) -> Path:
    return _make_run(tmp_path) / "telemetry.csv"


def _bands(ax, color: str, alpha: float) -> list:
    return [
        p for p in ax.patches
        if isinstance(p, Rectangle) and p.get_facecolor() == to_rgba(color, alpha)
    ]


def _visible_ylabels(fig) -> list[str]:
    return [ax.get_ylabel() for ax in fig.axes if ax.get_visible()]


def test_steering_control_figure_has_all_panels(run_csv: Path) -> None:
    fig = plot_steering_control.build_figure(plot_steering_control._read_csv(run_csv))
    try:
        assert _visible_ylabels(fig) == [
            "Angle (deg)", "Velocity (deg/s)", "FFB command/counts", "D-Term (FFB counts)",
            "Integral Error", "FFB command/counts", "deg/dt (deg/s)",
            # second y axes
            "Error (deg)", "Accel (deg/s²)", "d_fade factor",
        ]
        pipeline = fig.axes[5]
        assert len(_bands(pipeline, "#e74c3c", 0.15)) == 1  # rate limit
        assert len(_bands(pipeline, "#f39c12", 0.12)) == 1  # saturation
    finally:
        plot_steering_control.plt.close(fig)


def test_steering_control_zero_cross_has_one_legend_entry(run_csv: Path) -> None:
    data = plot_steering_control._read_csv(run_csv)
    data["dbg_zero_cross_fired"] = [1] * len(data["times"])
    fig, ax = plot_steering_control.plt.subplots()
    try:
        plot_steering_control._panel_integral(ax, data)
        assert [text.get_text() for text in ax.get_legend().get_texts()] == [
            "integral_error", "Zero-Cross Reset", "cond_int active", "cond_int off",
        ]
    finally:
        plot_steering_control.plt.close(fig)


def test_steering_control_without_debug_columns_writes_nothing(
    run_csv: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    with run_csv.open(newline="", encoding="utf-8") as fh:
        rows = [
            {key: value for key, value in row.items() if not key.startswith("dbg_")}
            for row in csv.DictReader(fh)
        ]
    with run_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    out = tmp_path / "out.png"
    assert plot_steering_control.main([str(run_csv), "--out", str(out)]) == 0
    assert "No PID dbg_* columns" in capsys.readouterr().out
    assert not out.exists()


def test_steering_feel_figure_has_all_panels_and_fallback_bands(run_csv: Path) -> None:
    """The fallback flag is only set in old recordings, which still have to be shaded."""
    fig = plot_steering_feel.build_figure(plot_steering_feel._read_csv(run_csv))
    try:
        assert _visible_ylabels(fig) == [
            "Angle (deg)", "Velocity (deg/s)", "FFB command/counts", "speed_factor (0-1)",
            "Lateral Accel (m/s²)", "FFB command/counts", "Torque budget (%)",
            # second y axes
            "Speed (km/h)", "Gains", "Lateral Torque",
        ]
        strong = [len(_bands(ax, "red", 0.25)) for ax in fig.axes[:7]]
        light = [len(_bands(ax, "red", 0.10)) for ax in fig.axes[:7]]
        assert strong == [0, 0, 0, 0, 0, 1, 0]
        assert light == [1, 1, 1, 1, 1, 0, 1]
    finally:
        plot_steering_feel.plt.close(fig)
