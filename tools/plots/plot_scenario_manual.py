"""Scenario analysis for MANUAL_DRIVING and DRIVER_OVERRIDE frames.

Usage: ``python tools/plots/plot_scenario_manual.py [RUN_DIR|CSV] [--out out.png]``.
Panels show hardware/CarMaker offsets, pedals, wheel dynamics, and vehicle
speed while the driver is in control.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Patch

sys.path.append(str(Path(__file__).resolve().parents[2]))

from core.enums import SystemState  # noqa: E402
from tools._run_paths import TelemetryNotFoundError, resolve_telemetry_csv  # noqa: E402
from tools.plots._common import (  # noqa: E402
    STATE_COLORS,
    apply_standard_figure_layout,
    apply_state_background,
    compute_state_blocks,
    interactive_show,
    plot_hist_with_stats,
)
from tools.plots._loader import (  # noqa: E402
    COL,
    NAN,
    ColumnSpec,
    TelemetrySchema,
    load_telemetry,
)

# State subset this plotter scopes to. Module-level so tests and the
# tabbed launcher can reference it without re-importing the helpers.
TARGET_STATES: frozenset[str] = frozenset(
    {SystemState.MANUAL_DRIVING.value, SystemState.DRIVER_OVERRIDE.value}
)

_GEAR_POSITIONS = {
    -9: 0,
    -1: 1,
    0: 2,
    1: 3,
}
_GEAR_LABELS = {
    0: "P",
    1: "R",
    2: "N",
    3: "D",
}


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
            "plot_scenario_manual: no MANUAL_DRIVING / DRIVER_OVERRIDE frames "
            "in telemetry CSV (autonomy was never disengaged); "
            "nothing to plot.",
            file=sys.stderr,
        )
        return 0

    fig = build_figure(data)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.out, dpi=120)
        plt.close(fig)
        print(f"plot_scenario_manual: wrote {args.out}")
    else:
        interactive_show(fig)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Plot histogram-based scenario analysis for the "
            "MANUAL_DRIVING / DRIVER_OVERRIDE segments of one telemetry "
            "run. With no PATH argument the most recently modified "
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

def build_figure(data: dict) -> plt.Figure:
    """Render the 3x3 manual-scenario dashboard and return the figure."""
    fig, axes = plt.subplots(3, 3, figsize=(17, 13))
    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title(
            "Scenario Analysis - MANUAL_DRIVING / DRIVER_OVERRIDE",
        )

    angle_offset = _diff(data["real_angles"], data["effective_angles"])
    vel_offset = _diff(data["real_velocities"], data["effective_velocity"])

    _hist(axes[0][0], angle_offset, label="HW-CM angle offset", units="deg",
          color="#9b59b6",
          title="HW vs. CM angle offset (real - eff. target)")
    _panel_angle_timeseries(axes[0][1], data)
    _hist(axes[0][2], vel_offset, label="HW-CM velocity offset", units="deg/s",
          color="#8e44ad",
          title="HW vs. CM velocity offset (real - eff. target)")

    _panel_pedals_timeseries(axes[1][0], data)
    _panel_pedals_distribution(axes[1][1], data)
    _hist(axes[1][2], data["real_velocities"], label="Wheel velocity",
          units="deg/s", color="#3498db", abs_for_percentiles=True,
          show_zero_line=True)

    _hist(axes[2][0], data["real_acceleration"], label="Wheel acceleration",
          units="deg/s\u00b2", color="#1abc9c", abs_for_percentiles=True,
          show_zero_line=True)
    _hist(axes[2][1], data["real_jerk"], label="Wheel jerk",
          units="deg/s\u00b3", color="#e67e22", abs_for_percentiles=True,
          show_zero_line=True,
          title="Wheel jerk (dynamism indicator)")
    _panel_gear_selector(axes[2][2], data)

    legend_patches = [
        Patch(color=STATE_COLORS["MANUAL_DRIVING"], alpha=0.6,
              label="MANUAL_DRIVING"),
        Patch(color=STATE_COLORS["DRIVER_OVERRIDE"], alpha=0.6,
              label="DRIVER_OVERRIDE"),
    ]
    apply_standard_figure_layout(
        fig,
        title=(
            "Scenario Analysis (MANUAL) - "
            "HW/CM offsets, pedals & wheel dynamics"
        ),
        legend_handles=legend_patches,
        # Top-row panel titles would otherwise collide with the
        # state-color legend ribbon on this 3x3 grid.
        top=0.90,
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
        _empty_axes(ax, "column not logged")
        ax.set_title(kwargs.get("title", kwargs.get("label", "")),
                     fontweight="bold")
        return
    plot_hist_with_stats(ax, filtered, **kwargs)


def _panel_angle_timeseries(ax, data: dict) -> None:
    """Overlay HW vs. CM angle and shade the offset between traces."""
    ax.set_title("HW vs. CM angle (offset shaded)", fontweight="bold")
    t = data["times"]
    real = data["real_angles"]
    target = data["effective_angles"]
    if not t or not real:
        _empty_axes(ax, "no data")
        return

    blocks = compute_state_blocks(t, data["states"])
    apply_state_background(ax, blocks, alpha=0.12)

    ax.plot(t, target, color="#222222", lw=1.4, alpha=0.9,
            label="CM effective target")
    ax.plot(t, real, color="#e67e22", lw=1.4, alpha=0.9,
            label="HW real wheel")
    if real and target:
        ax.fill_between(t, real, target, color="#9b59b6", alpha=0.25,
                        linewidth=0)
    ax.axhline(0.0, color="gray", lw=0.6, ls="--")
    ax.set_xlabel("time (s)")
    ax.set_ylabel("angle (deg)")
    ax.legend(loc="upper right", fontsize=8)
    ax.grid(True, alpha=0.3)


def _panel_pedals_timeseries(ax, data: dict) -> None:
    """Pedal traces with optional sim_*_cmd overlays."""
    ax.set_title("Pedals (accelerator / brake)", fontweight="bold")
    t = data["times"]
    accel = data["pedal_accel"]
    brake = data["pedal_brake"]
    if not t or (not accel and not brake):
        _empty_axes(ax, "no data")
        return

    blocks = compute_state_blocks(t, data["states"])
    apply_state_background(ax, blocks, alpha=0.12)

    ax.plot(t, accel, color="#2ecc71", lw=1.4, alpha=0.9,
            label="pedal_accelerator")
    ax.plot(t, brake, color="#e74c3c", lw=1.4, alpha=0.9,
            label="pedal_brake")

    if any(not math.isnan(v) for v in data["sim_accel_cmd"]):
        ax.plot(t, data["sim_accel_cmd"], color="#27ae60", lw=0.9,
                ls="--", alpha=0.7, label="sim_accel_cmd")
    if any(not math.isnan(v) for v in data["sim_brake_cmd"]):
        ax.plot(t, data["sim_brake_cmd"], color="#c0392b", lw=0.9,
                ls="--", alpha=0.7, label="sim_brake_cmd")

    ax.set_xlabel("time (s)")
    ax.set_ylabel("pedal (0..1)")
    ax.set_ylim(-0.05, 1.05)
    ax.legend(loc="upper right", fontsize=8)
    ax.grid(True, alpha=0.3)


def _panel_pedals_distribution(ax, data: dict) -> None:
    """Stacked accelerator + brake histograms with overlap annotation."""
    ax.set_title("Pedal distribution + overlap", fontweight="bold")
    accel_raw = data["pedal_accel"]
    brake_raw = data["pedal_brake"]
    # Filter NaNs (used as the "column not logged" sentinel) before
    # plotting so matplotlib doesn't warn about all-NaN slices.
    accel = [v for v in accel_raw if not math.isnan(v)]
    brake = [v for v in brake_raw if not math.isnan(v)]
    if not accel and not brake:
        _empty_axes(ax, "no data")
        return

    bins = [i / 20.0 for i in range(21)]  # 20 bins from 0..1
    if accel:
        ax.hist(accel, bins=bins, color="#2ecc71", alpha=0.55,
                edgecolor="#1e8449", linewidth=0.4, label="accelerator")
    if brake:
        ax.hist(brake, bins=bins, color="#e74c3c", alpha=0.55,
                edgecolor="#922b21", linewidth=0.4, label="brake")

    # Overlap counts row-aligned both-pedals-pressed frames; only valid
    # when both columns are logged (i.e. neither side is NaN at row i).
    overlap = 0
    valid = 0
    for a, b in zip(accel_raw, brake_raw):
        if math.isnan(a) or math.isnan(b):
            continue
        valid += 1
        if a > 0.1 and b > 0.1:
            overlap += 1
    overlap_pct = 100.0 * overlap / valid if valid else 0.0
    ax.text(
        0.97, 0.95,
        f"both pedals >10%:\n{overlap_pct:.1f} % of frames",
        transform=ax.transAxes, fontsize=7, fontfamily="monospace",
        ha="right", va="top",
        bbox=dict(boxstyle="round,pad=0.25", facecolor="white",
                  edgecolor="#aaaaaa", alpha=0.85),
    )

    ax.set_xlabel("pedal value (0..1)")
    ax.set_ylabel("count")
    ax.set_xlim(-0.02, 1.02)
    ax.legend(loc="upper center", fontsize=7)
    ax.grid(True, alpha=0.3)


def _panel_gear_selector(ax, data: dict) -> None:
    """Show manual gear selector state plus shift requests/blocks."""
    ax.set_title("Gear selector + shift requests", fontweight="bold")
    t = data["times"]
    current = [_gear_position(v) for v in data["gear_current"]]
    command = [_gear_position(v) for v in data["gear_cmd"]]
    requested = [_gear_position(v) for v in data["gear_requested"]]
    has_current = any(_is_finite(v) for v in current)
    has_command = any(_is_finite(v) for v in command)
    has_requested = any(_is_finite(v) for v in requested)
    if not t or not (has_current or has_command or has_requested):
        _empty_axes(ax, "gear columns not logged")
        return

    blocks = compute_state_blocks(t, data["states"])
    apply_state_background(ax, blocks, alpha=0.12)

    if has_current:
        ax.step(t, current, where="post", color="#34495e", lw=1.6,
                label="sim_selector_ctrl")
    if has_command:
        cmd_t, cmd_y = _finite_points(t, command)
        ax.scatter(cmd_t, cmd_y, color="#2980b9", s=28, marker="o",
                   label="sim_selector_cmd", zorder=4)
    if has_requested:
        req_t, req_y = _finite_points(t, requested)
        ax.scatter(req_t, req_y, color="#8e44ad", s=24, marker="x",
                   label="dbg requested", zorder=5)

    _plot_shift_markers(ax, t, requested, data["gear_accepted"], marker="^",
                        color="#27ae60", label="accepted")
    _plot_shift_markers(ax, t, requested, data["gear_blocked"], marker="v",
                        color="#c0392b", label="blocked")

    ax_speed = ax.twinx()
    ax_speed.plot(t, data["vehicle_speed"], color="#2ecc71", lw=0.9,
                  alpha=0.45, label="vehicle speed")
    ax_speed.set_ylabel("speed (km/h)", color="#2ecc71")
    ax_speed.tick_params(axis="y", labelcolor="#2ecc71")

    ax.set_xlabel("time (s)")
    ax.set_ylabel("selector")
    gear_ticks = list(_GEAR_LABELS)
    ax.set_yticks(gear_ticks)
    ax.set_yticklabels([_GEAR_LABELS[i] for i in gear_ticks])
    ax.set_ylim(min(_GEAR_POSITIONS.values()) - 0.5,
                max(_GEAR_POSITIONS.values()) + 0.5)
    ax.grid(True, alpha=0.3)

    handles, labels = ax.get_legend_handles_labels()
    speed_handles, speed_labels = ax_speed.get_legend_handles_labels()
    ax.legend(handles + speed_handles, labels + speed_labels,
              loc="upper right", fontsize=7)


# =================================================================
# Helpers
# =================================================================

def _diff(a: list[float], b: list[float]) -> list[float]:
    """Element-wise ``a - b`` truncated to the shorter list."""
    return [x - y for x, y in zip(a, b)]


def _empty_axes(ax, message: str) -> None:
    ax.text(0.5, 0.5, message, ha="center", va="center",
            transform=ax.transAxes, color="#888", fontsize=11, style="italic")
    ax.set_xticks([])
    ax.set_yticks([])


def _is_finite(value: float) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _gear_position(selector_value: float) -> float:
    """Map CarMaker selector values to compact P/R/N/D plot positions."""
    if not _is_finite(selector_value):
        return float("nan")
    selector = int(selector_value)
    if selector not in _GEAR_POSITIONS:
        return float("nan")
    return float(_GEAR_POSITIONS[selector])


def _finite_points(times: list[float], values: list[float]) -> tuple[list[float], list[float]]:
    """Return row-aligned ``(filtered_times, filtered_values)`` for finite values."""
    filtered_times: list[float] = []
    filtered_values: list[float] = []
    for t, value in zip(times, values):
        if _is_finite(value):
            filtered_times.append(t)
            filtered_values.append(float(value))
    return filtered_times, filtered_values


def _plot_shift_markers(
    ax,
    times: list[float],
    requested_positions: list[float],
    flags: list[float],
    *,
    marker: str,
    color: str,
    label: str,
) -> None:
    """Overlay accepted/blocked request markers when gear debug is present."""
    xs: list[float] = []
    ys: list[float] = []
    for t, pos, flag in zip(times, requested_positions, flags):
        if not _is_finite(pos) or not _is_finite(flag) or float(flag) <= 0.0:
            continue
        xs.append(t)
        ys.append(float(pos))
    if xs:
        ax.scatter(xs, ys, color=color, s=34, marker=marker,
                   label=label, zorder=6)


_SCHEMA = TelemetrySchema(
    tool_name="plot_scenario_manual",
    include_states=TARGET_STATES,
    columns=(
        ColumnSpec("vehicle_speed", (COL.SIM_VEHICLE_SPEED,), fallback=NAN),
        ColumnSpec(
            "effective_angles",
            (COL.SIM_EFFECTIVE_TARGET_ANGLE, COL.SIM_TARGET_ANGLE),
            fallback=NAN,
        ),
        ColumnSpec(
            "effective_velocity",
            (COL.SIM_EFFECTIVE_TARGET_VELOCITY, COL.SIM_TARGET_VELOCITY),
            fallback=NAN,
        ),
        ColumnSpec("real_angles", (COL.REAL_WHEEL_ANGLE,), fallback=NAN),
        ColumnSpec("real_velocities", (COL.REAL_WHEEL_VELOCITY,), fallback=NAN),
        ColumnSpec("real_acceleration", (COL.REAL_WHEEL_ACCELERATION,), fallback=NAN),
        ColumnSpec("real_jerk", (COL.REAL_WHEEL_JERK,), fallback=NAN),
        ColumnSpec("pedal_accel", (COL.PEDAL_ACCELERATOR,), fallback=NAN),
        ColumnSpec("pedal_brake", (COL.PEDAL_BRAKE,), fallback=NAN),
        ColumnSpec("sim_accel_cmd", (COL.SIM_ACCEL_CMD,), fallback=NAN),
        ColumnSpec("sim_brake_cmd", (COL.SIM_BRAKE_CMD,), fallback=NAN),
        ColumnSpec("gear_current", (COL.SIM_SELECTOR_CTRL,), fallback=NAN),
        ColumnSpec("gear_cmd", (COL.SIM_SELECTOR_CMD,), fallback=NAN),
        ColumnSpec("gear_requested", ("dbg_gear_shift_requested",), fallback=NAN),
        ColumnSpec("gear_accepted", ("dbg_gear_shift_accepted",), fallback=NAN),
        ColumnSpec("gear_blocked", ("dbg_gear_shift_blocked",), fallback=NAN),
    ),
)


def _read_csv(filepath: str) -> dict | None:
    """Load every column the manual-scenario panels need."""
    return load_telemetry(filepath, _SCHEMA)


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
