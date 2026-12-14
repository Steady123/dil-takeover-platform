"""Scenario analysis for AUTOMATED_DRIVING frames.

Usage: ``python tools/plots/plot_scenario_auto.py [RUN_DIR|CSV] [--out out.png]``.
Panels show tracking-error histograms, wheel dynamics, vehicle speed/lateral
acceleration, and error-vs-speed correlation.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

sys.path.append(str(Path(__file__).resolve().parents[2]))

from core.enums import SystemState  # noqa: E402
from tools._run_paths import TelemetryNotFoundError, resolve_telemetry_csv  # noqa: E402
from tools.plots._common import (  # noqa: E402
    apply_standard_figure_layout,
    fault_steering_summary_lines,
    interactive_show,
    load_profile_snapshot,
    plot_hist_with_stats,
)
from tools.plots._loader import (  # noqa: E402
    COL,
    NAN,
    ColumnSpec,
    TelemetrySchema,
    load_telemetry,
)

# State subset this plotter scopes to. Kept as a module-level constant so
# the manual mirror can re-use the same filter idiom and tests can
# override it explicitly.
TARGET_STATES: frozenset[str] = frozenset({SystemState.AUTOMATED_DRIVING.value})

# Cap the per-state scatter sample count: long runs produce >50k points
# which both clutter the figure and slow down the interactive backend.
_SCATTER_MAX_POINTS = 4000


# =================================================================
# CLI entry point
# =================================================================

def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(argv) if argv is not None else sys.argv[1:])

    if args.out is not None:
        plt.switch_backend("Agg")

    try:
        filepath = resolve_telemetry_csv(args.path)
    except TelemetryNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    data = _read_csv(filepath)
    if data is None:
        return 1

    if not data["times"]:
        print(
            "plot_scenario_auto: no AUTOMATED_DRIVING frames in telemetry CSV "
            "(file is empty or driver never engaged the autonomy); "
            "nothing to plot.",
            file=sys.stderr,
        )
        return 0

    profile = load_profile_snapshot(filepath)
    fig = build_figure(data, profile=profile)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.out, dpi=120)
        plt.close(fig)
        print(f"plot_scenario_auto: wrote {args.out}")
    else:
        interactive_show(fig)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Plot histogram-based scenario analysis for the "
            "AUTOMATED_DRIVING segments of one telemetry run. "
            "With no PATH argument the most recently modified "
            "runs/*/telemetry.csv is used."
        ),
    )
    parser.add_argument(
        "path", nargs="?", default=None,
        help="Run directory (containing telemetry.csv) or CSV file path.",
    )
    parser.add_argument(
        "--out", type=Path, default=None,
        help="Save the figure as PNG instead of opening an interactive window.",
    )
    return parser.parse_args(argv)


# =================================================================
# Figure builder
# =================================================================

def build_figure(data: dict, *, profile: dict | None = None) -> plt.Figure:
    """Render the 3x3 scenario dashboard and return the figure."""
    fig, axes = plt.subplots(3, 3, figsize=(17, 13))
    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title(
            "Scenario Analysis - AUTOMATED_DRIVING",
        )

    safety = _safety_thresholds(profile)
    angle_err = _diff(data["real_angles"], data["effective_angles"])
    vel_err = _diff(data["real_velocities"], data["effective_velocity"])

    _hist(axes[0][0], angle_err, label="Angle tracking error", units="deg",
          color="#9b59b6",
          extra_lines=safety.get("angle_lines", []),
          title="Angle tracking error (real - eff. target)")
    _annotate_fault_tracking_split(axes[0][0], angle_err, data)
    _hist(axes[0][1], vel_err, label="Velocity tracking error", units="deg/s",
          color="#8e44ad",
          extra_lines=safety.get("vel_lines", []),
          title="Velocity tracking error (real - eff. target)")
    _annotate_fault_tracking_split(axes[0][1], vel_err, data, units="deg/s")
    _hist_wheel_angle(axes[0][2], data)

    _hist(axes[1][0], data["real_velocities"], label="Wheel velocity",
          units="deg/s", color="#3498db", abs_for_percentiles=True,
          show_zero_line=True)
    _hist(axes[1][1], data["real_acceleration"], label="Wheel acceleration",
          units="deg/s\u00b2", color="#1abc9c", abs_for_percentiles=True,
          show_zero_line=True)
    _hist(axes[1][2], data["real_jerk"], label="Wheel jerk",
          units="deg/s\u00b3", color="#e67e22", abs_for_percentiles=True,
          show_zero_line=True,
          title="Wheel jerk (dynamism indicator)")

    _hist(axes[2][0], data["vehicle_speed"], label="Vehicle speed",
          units="km/h", color="#2ecc71", abs_for_percentiles=False,
          show_zero_line=False)
    _hist_lateral_accel(axes[2][1], data)
    _scatter_error_vs_speed(axes[2][2], angle_err, data["vehicle_speed"])
    _annotate_fault_config(axes[2][2], profile, data)

    apply_standard_figure_layout(
        fig,
        title=(
            "Scenario Analysis (AUTOMATED_DRIVING) - "
            "tracking, dynamics & vehicle distributions"
        ),
        legend_handles=None,
    )
    return fig


# =================================================================
# Panels
# =================================================================

def _hist(ax, values: list[float], **kwargs) -> None:
    """Histogram panel with graceful degradation for empty inputs."""
    if not values:
        _empty_axes(ax, "no data")
        return
    filtered = [v for v in values if not math.isnan(v)]
    if not filtered:
        # Every sample is NaN -> the source column is absent from the
        # CSV header. Show a friendly notice rather than an empty plot.
        _empty_axes(ax, "column not logged")
        ax.set_title(kwargs.get("title", kwargs.get("label", "")),
                     fontweight="bold")
        return
    plot_hist_with_stats(ax, filtered, **kwargs)


def _hist_wheel_angle(ax, data: dict) -> None:
    """Wheel-angle distribution with a thin target overlay."""
    real = [v for v in data["real_angles"] if not math.isnan(v)]
    target = [v for v in data["effective_angles"] if not math.isnan(v)]
    if not real:
        _empty_axes(ax, "no data")
        return
    plot_hist_with_stats(
        ax, real, label="Wheel angle", units="deg",
        color="#5b8def", abs_for_percentiles=True,
        show_zero_line=True,
        title="Wheel angle (real, with target overlay)",
    )
    if target:
        # Overlay the target distribution as an unfilled outline so the
        # operating range covered by the scenario stays visible without
        # competing with the dominant real-wheel histogram.
        ax.hist(target, bins=40, histtype="step", color="#222222",
                linewidth=1.0, alpha=0.6, label="effective target")
        ax.legend(loc="upper left", fontsize=7)


def _hist_lateral_accel(ax, data: dict) -> None:
    """Lateral acceleration histogram - graceful when ay is not logged."""
    ay = [v for v in data["vehicle_ay"] if not math.isnan(v)]
    if not ay:
        _empty_axes(ax, "lateral acceleration not logged")
        ax.set_title("Lateral acceleration ay", fontweight="bold")
        return
    plot_hist_with_stats(
        ax, ay, label="Lateral acceleration ay", units="m/s\u00b2",
        color="#f1c40f", abs_for_percentiles=True, show_zero_line=True,
    )


def _scatter_error_vs_speed(ax, errors: list[float],
                            speeds: list[float]) -> None:
    """|angle error| vs. vehicle speed scatter."""
    ax.set_title("|angle error| vs. vehicle speed", fontweight="bold")
    if not errors or not speeds:
        _empty_axes(ax, "no data")
        return
    # Filter out (NaN, NaN) pairs so points with a missing column don't
    # land at (0, 0) or break ``np.percentile`` further down.
    pairs = [
        (s, abs(e))
        for s, e in zip(speeds, errors)
        if not (math.isnan(s) or math.isnan(e))
    ]
    if not pairs:
        _empty_axes(ax, "column not logged")
        return
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    n = len(xs)
    if n > _SCATTER_MAX_POINTS:
        idx = np.linspace(0, n - 1, _SCATTER_MAX_POINTS).astype(int)
        xs = [xs[i] for i in idx]
        ys = [ys[i] for i in idx]
    ax.scatter(xs, ys, s=6, alpha=0.45, color="#2a9d8f", edgecolor="none")

    # Speed-binned p95 trend overlay - the "is the controller failing
    # at high speed?" headline. 12 bins is a sensible compromise between
    # detail and noise on typical 60-300 s runs. Use ``np.digitize`` with
    # half-open buckets so points on a bin boundary land in exactly one
    # bucket and don't get double-counted into the binned p95 trend.
    if n >= 24:
        bins = np.linspace(min(xs), max(xs), 13)
        if bins[-1] > bins[0]:
            centers = 0.5 * (bins[:-1] + bins[1:])
            xs_arr = np.asarray(xs)
            ys_arr = np.asarray(ys)
            # right=False -> half-open ``[lo, hi)``; clamp the rightmost
            # boundary so the max-speed sample joins the last bucket
            # instead of falling into an out-of-range bin.
            idx = np.digitize(xs_arr, bins[1:-1], right=False)
            p95s = []
            for b in range(len(centers)):
                bucket = ys_arr[idx == b]
                p95s.append(
                    float(np.percentile(bucket, 95))
                    if bucket.size else float("nan")
                )
            ax.plot(centers, p95s, color="#c0392b", lw=1.4,
                    marker="o", ms=3, label="binned p95")
            ax.legend(loc="upper left", fontsize=7)

    ax.set_xlabel("vehicle speed (km/h)")
    ax.set_ylabel("|angle error| (deg)")
    ax.grid(True, alpha=0.3)


def _annotate_fault_tracking_split(
    ax,
    values: list[float],
    data: dict,
    *,
    units: str = "deg",
) -> None:
    """Add fault-active vs baseline tracking stats when fault telemetry exists."""
    if not data.get("_has_fault_steering"):
        return
    active_values = [
        abs(v) for v, active in zip(values, data["fault_active"])
        if active and not math.isnan(v)
    ]
    baseline_values = [
        abs(v) for v, active in zip(values, data["fault_active"])
        if not active and not math.isnan(v)
    ]

    def _line(label: str, samples: list[float]) -> str:
        if not samples:
            return f"{label}: n/a"
        rms = math.sqrt(sum(v * v for v in samples) / len(samples))
        p95 = float(np.percentile(samples, 95))
        return f"{label}: RMS {rms:.2f}, p95 {p95:.2f} {units}"

    # Bottom-left placement: the top corners are already occupied by the
    # threshold-line legend (upper left) and the stats box (upper right).
    ax.text(
        0.02, 0.02,
        "Fault split\n" + _line("active", active_values) + "\n" + _line("baseline", baseline_values),
        transform=ax.transAxes,
        ha="left", va="bottom", fontsize=7, family="monospace",
        bbox=dict(boxstyle="round,pad=0.3", facecolor="white",
                  alpha=0.85, edgecolor="#c1121f"),
    )


def _annotate_fault_config(ax, profile: dict | None, data: dict) -> None:
    """Render a compact fault-injection config/observed summary if available."""
    lines = fault_steering_summary_lines(profile, data)
    if not lines:
        return
    # Upper-right corner: the densest scatter mass sits at the bottom of
    # this panel, so the summary box obscures the fewest points here.
    ax.text(
        0.98, 0.98, "\n".join(lines),
        transform=ax.transAxes,
        ha="right", va="top", fontsize=7, family="monospace",
        bbox=dict(boxstyle="round,pad=0.3", facecolor="white",
                  alpha=0.85, edgecolor="#c1121f"),
    )


# =================================================================
# Helpers
# =================================================================

def _diff(a: list[float], b: list[float]) -> list[float]:
    """Element-wise ``a - b`` truncated to the shorter list."""
    return [x - y for x, y in zip(a, b)]


def _safety_thresholds(profile: dict | None) -> dict:
    """Extract optional takeover thresholds from a profile snapshot."""
    if not profile:
        return {}
    takeover = profile.get("takeover") or {}
    angle_lines: list[tuple[float, str]] = []
    vel_lines: list[tuple[float, str]] = []
    for key, label in (
        ("max_angle_error_deg", "max_angle_error_deg"),
        ("max_angle_error_abs_deg", "max_angle_error_abs_deg"),
    ):
        if key in takeover:
            angle_lines.append((takeover[key], label))
    if "max_vel_error_deg_s" in takeover:
        vel_lines.append((takeover["max_vel_error_deg_s"],
                          "max_vel_error_deg_s"))
    return {"angle_lines": angle_lines, "vel_lines": vel_lines}


def _empty_axes(ax, message: str) -> None:
    ax.text(0.5, 0.5, message, ha="center", va="center",
            transform=ax.transAxes, color="#888", fontsize=11, style="italic")
    ax.set_xticks([])
    ax.set_yticks([])


_SCHEMA = TelemetrySchema(
    tool_name="plot_scenario_auto",
    include_states=TARGET_STATES,
    include_fault_steering=True,
    # ``absent_fallback=NAN`` (not ``fallback=NAN``) preserves the original
    # semantics of this plotter: a column missing from the CSV header plots
    # as gaps (NaN), while an empty cell in a present column coerces to 0.0.
    # The manual mirror intentionally uses ``fallback=NAN`` for both cases.
    columns=(
        ColumnSpec("vehicle_speed", (COL.SIM_VEHICLE_SPEED,), absent_fallback=NAN),
        ColumnSpec("vehicle_ay", (COL.SIM_VEHICLE_AY,), absent_fallback=NAN),
        ColumnSpec(
            "effective_angles",
            (COL.SIM_EFFECTIVE_TARGET_ANGLE, COL.SIM_TARGET_ANGLE),
            absent_fallback=NAN,
        ),
        ColumnSpec(
            "effective_velocity",
            (COL.SIM_EFFECTIVE_TARGET_VELOCITY, COL.SIM_TARGET_VELOCITY),
            absent_fallback=NAN,
        ),
        ColumnSpec("real_angles", (COL.REAL_WHEEL_ANGLE,), absent_fallback=NAN),
        ColumnSpec("real_velocities", (COL.REAL_WHEEL_VELOCITY,), absent_fallback=NAN),
        ColumnSpec(
            "real_acceleration", (COL.REAL_WHEEL_ACCELERATION,), absent_fallback=NAN
        ),
        ColumnSpec("real_jerk", (COL.REAL_WHEEL_JERK,), absent_fallback=NAN),
    ),
)


def _read_csv(filepath: str) -> dict | None:
    """Load every column the scenario panels need, scoped to TARGET_STATES."""
    return load_telemetry(filepath, _SCHEMA)


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
