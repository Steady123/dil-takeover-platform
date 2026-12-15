"""Driver/vehicle dynamics correlation inspector.

Usage: ``python tools/plots/plot_driver_dynamics.py [RUN_DIR|CSV] [--out out.png]``.
Panels show speed-vs-angle, lateral phase, manual hysteresis, wheel phase,
pedal overlap, and hysteresis density.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

sys.path.append(str(Path(__file__).resolve().parents[2]))

from tools._run_paths import TelemetryNotFoundError, resolve_telemetry_csv  # noqa: E402
from tools.plots._common import (  # noqa: E402
    INACTIVE_STATES,
    STATE_COLORS,
    apply_standard_figure_layout,
    interactive_show,
)
from tools.plots._loader import (  # noqa: E402
    COL,
    LEGACY_FFB_CONSTANT_FORCE,
    ColumnSpec,
    TelemetrySchema,
    load_telemetry,
)

# Maximum number of points used per scatter panel. Long runs (100 Hz x
# minutes) easily produce >50 k points which both clutters the plot and
# slows down the interactive backend; uniform sub-sampling is plenty
# for a correlation view.
_SCATTER_MAX_POINTS = 4000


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
            "plot_driver_dynamics: no active frames in telemetry CSV "
            "(file is empty or only INIT/IDLE rows remain after filtering); "
            "nothing to plot.",
            file=sys.stderr,
        )
        return 0

    fig = build_figure(data)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.out, dpi=120)
        plt.close(fig)
        print(f"plot_driver_dynamics: wrote {args.out}")
    else:
        interactive_show(fig)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Plot driver/vehicle dynamics correlations for one telemetry "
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
    """Render the 3x2 dynamics dashboard and return the figure."""
    fig, axes = plt.subplots(3, 2, figsize=(15, 13))
    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title(
            "Driver Dynamics - Correlation Inspector",
        )

    (ax_speed_angle, ax_phase_lat), (ax_hyst, ax_phase_wheel), (ax_pedals, ax_hyst_density) = axes

    _panel_speed_vs_angle(ax_speed_angle, data)
    _panel_phase_lateral(ax_phase_lat, data)
    _panel_manual_hysteresis(ax_hyst, data)
    _panel_phase_wheel(ax_phase_wheel, data)
    _panel_pedal_overlap(ax_pedals, data)
    _panel_manual_hysteresis_density(ax_hyst_density, data)

    legend_patches = [
        Patch(color=c, alpha=0.6, label=s)
        for s, c in STATE_COLORS.items() if s not in INACTIVE_STATES
    ]
    apply_standard_figure_layout(
        fig,
        title="Driver Dynamics - Vehicle/Wheel/Pedal Correlations",
        legend_handles=legend_patches,
    )
    return fig


# =================================================================
# Panels
# =================================================================

def _panel_speed_vs_angle(ax, data: dict) -> None:
    speed = data["vehicle_speed"]
    angle = data["effective_angles"]
    states = data["states"]
    if not speed or not angle:
        _empty_axes(ax, "no data")
        return

    xs, ys, cs = _subsample_per_state(speed, angle, states)
    ax.scatter(xs, ys, c=cs, s=8, alpha=0.55, edgecolor='none')
    ax.axhline(0, color='gray', lw=0.6, ls='--')
    ax.set_xlabel("vehicle speed (km/h)")
    ax.set_ylabel("effective target angle (deg)")
    ax.grid(True, alpha=0.3)


def _panel_phase_lateral(ax, data: dict) -> None:
    ay = data["vehicle_ay"]
    yaw = data["yaw_rate"]
    states = data["states"]
    if not any(v != 0.0 for v in ay) and not any(v != 0.0 for v in yaw):
        _empty_axes(ax, "lateral telemetry not available")
        return

    xs, ys, cs = _subsample_per_state(ay, yaw, states)
    ax.scatter(xs, ys, c=cs, s=8, alpha=0.55, edgecolor='none')
    ax.axhline(0, color='gray', lw=0.6, ls='--')
    ax.axvline(0, color='gray', lw=0.6, ls='--')
    ax.set_xlabel("lateral acceleration ay (m/s²)")
    ax.set_ylabel("yaw rate (deg/s)")
    ax.grid(True, alpha=0.3)


def _panel_manual_hysteresis(ax, data: dict) -> None:
    angle = data["real_angles"]
    force = data["wheel_force"]
    states = data["states"]
    manual_states = {"MANUAL_DRIVING", "DRIVER_OVERRIDE"}

    pairs = [
        (a, f, s) for a, f, s in zip(angle, force, states)
        if s in manual_states
    ]
    if not pairs:
        _empty_axes(ax, "no MANUAL frames")
        return

    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    cs = [STATE_COLORS.get(p[2], '#888') for p in pairs]
    if len(xs) > _SCATTER_MAX_POINTS:
        idx = np.linspace(0, len(xs) - 1, _SCATTER_MAX_POINTS).astype(int)
        xs = [xs[i] for i in idx]
        ys = [ys[i] for i in idx]
        cs = [cs[i] for i in idx]

    ax.scatter(xs, ys, c=cs, s=8, alpha=0.55, edgecolor='none')
    ax.axhline(0, color='gray', lw=0.6, ls='--')
    ax.axvline(0, color='gray', lw=0.6, ls='--')
    ax.set_xlabel("real wheel angle (deg)")
    ax.set_ylabel("commanded wheel force (raw force-feedback units)")
    ax.grid(True, alpha=0.3)


def _panel_phase_wheel(ax, data: dict) -> None:
    angle = data["real_angles"]
    vel = data["real_velocities"]
    states = data["states"]
    if not angle or not vel:
        _empty_axes(ax, "no data")
        return

    xs, ys, cs = _subsample_per_state(angle, vel, states)
    ax.scatter(xs, ys, c=cs, s=8, alpha=0.55, edgecolor='none')
    ax.axhline(0, color='gray', lw=0.6, ls='--')
    ax.axvline(0, color='gray', lw=0.6, ls='--')
    ax.set_xlabel("real wheel angle (deg)")
    ax.set_ylabel("real wheel velocity (deg/s)")
    ax.grid(True, alpha=0.3)


def _panel_pedal_overlap(ax, data: dict) -> None:
    brake = data["pedal_brake"]
    accel = data["pedal_accel"]
    if not brake or not accel:
        _empty_axes(ax, "no data")
        return

    bins = np.linspace(0.0, 1.0, 26)
    hist, xedges, yedges = np.histogram2d(accel, brake, bins=[bins, bins])
    # Log scale so single-point overlap pixels stay visible against
    # large "released" peaks at (0, 0). +1 inside log avoids -inf for
    # empty bins; we mask them anyway to keep them transparent.
    masked = np.ma.masked_where(hist == 0, hist + 1.0)
    im = ax.imshow(
        np.ma.log10(masked.T),
        origin='lower',
        extent=(xedges[0], xedges[-1], yedges[0], yedges[-1]),
        aspect='auto', cmap='viridis',
    )
    cbar = plt.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cbar.set_label("log10(frame count + 1)", fontsize=8)

    # Diagonal = full overlap. Annotate fraction of frames where both
    # pedals exceed 0.1.
    overlap = sum(1 for a, b in zip(accel, brake) if a > 0.1 and b > 0.1)
    overlap_pct = 100.0 * overlap / len(accel) if accel else 0.0
    ax.text(0.98, 0.95, f"overlap >10%: {overlap_pct:.1f} %",
            transform=ax.transAxes, ha='right', va='top',
            color='white', fontsize=9, fontweight='bold',
            bbox=dict(boxstyle='round,pad=0.3', facecolor='black',
                      alpha=0.55, edgecolor='none'))

    ax.set_xlabel("pedal_accelerator (0..1)")
    ax.set_ylabel("pedal_brake (0..1)")


def _panel_manual_hysteresis_density(ax, data: dict) -> None:
    """Render a 2-D histogram of wheel angle versus commanded wheel force in manual states."""
    ax.set_title("Manual hysteresis density (angle vs. commanded wheel force)",
                 fontweight='bold')
    angle = data["real_angles"]
    force = data["wheel_force"]
    states = data["states"]
    manual_states = {"MANUAL_DRIVING", "DRIVER_OVERRIDE"}

    pairs = [
        (a, f) for a, f, s in zip(angle, force, states)
        if s in manual_states
    ]
    if not pairs:
        _empty_axes(ax, "no MANUAL frames")
        return

    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    if not any(v != 0.0 for v in ys):
        _empty_axes(ax, "commanded wheel force is zero or not logged")
        return

    # Use 40 bins per axis - enough resolution to see the hysteresis
    # loop without dropping too many samples per bin on short manual
    # segments.
    x_range = (min(xs), max(xs)) if min(xs) != max(xs) else (min(xs) - 1, max(xs) + 1)
    y_range = (min(ys), max(ys)) if min(ys) != max(ys) else (min(ys) - 1, max(ys) + 1)
    hist, xedges, yedges = np.histogram2d(
        xs, ys, bins=[40, 40], range=[x_range, y_range],
    )
    masked = np.ma.masked_where(hist == 0, hist + 1.0)
    im = ax.imshow(
        np.ma.log10(masked.T),
        origin='lower',
        extent=(xedges[0], xedges[-1], yedges[0], yedges[-1]),
        aspect='auto', cmap='magma',
    )
    cbar = plt.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cbar.set_label("log10(frame count + 1)", fontsize=8)

    ax.axhline(0, color='white', lw=0.6, ls='--', alpha=0.6)
    ax.axvline(0, color='white', lw=0.6, ls='--', alpha=0.6)
    ax.set_xlabel("real wheel angle (deg)")
    ax.set_ylabel("commanded wheel force (raw force-feedback units)")


# =================================================================
# Helpers
# =================================================================

def _subsample_per_state(
    xs: list[float], ys: list[float], states: list[str],
) -> tuple[list[float], list[float], list[str]]:
    """Return ``(xs, ys, colors)`` capped at ``_SCATTER_MAX_POINTS``."""
    if len(xs) > _SCATTER_MAX_POINTS:
        idx = np.linspace(0, len(xs) - 1, _SCATTER_MAX_POINTS).astype(int)
        xs = [xs[i] for i in idx]
        ys = [ys[i] for i in idx]
        states = [states[i] for i in idx]
    colors = [STATE_COLORS.get(s, '#888') for s in states]
    return xs, ys, colors


_SCHEMA = TelemetrySchema(
    tool_name="plot_driver_dynamics",
    columns=(
        ColumnSpec("vehicle_speed", (COL.SIM_VEHICLE_SPEED,)),
        ColumnSpec("vehicle_ay", (COL.SIM_VEHICLE_AY,)),
        ColumnSpec("yaw_rate", (COL.SIM_YAW_RATE,)),
        ColumnSpec(
            "effective_angles",
            (COL.SIM_EFFECTIVE_TARGET_ANGLE, COL.SIM_TARGET_ANGLE),
        ),
        ColumnSpec("real_angles", (COL.REAL_WHEEL_ANGLE,)),
        ColumnSpec("real_velocities", (COL.REAL_WHEEL_VELOCITY,)),
        ColumnSpec("wheel_force", (COL.FFB_CONSTANT_FORCE, LEGACY_FFB_CONSTANT_FORCE)),
        ColumnSpec("wheel_jerk", (COL.REAL_WHEEL_JERK,)),
        ColumnSpec("pedal_brake", (COL.PEDAL_BRAKE,)),
        ColumnSpec("pedal_accel", (COL.PEDAL_ACCELERATOR,)),
    ),
)


def _read_csv(filepath: str) -> dict | None:
    """Load every column the dynamics panels need."""
    return load_telemetry(filepath, _SCHEMA)


def _empty_axes(ax, message: str) -> None:
    ax.text(0.5, 0.5, message, ha='center', va='center',
            transform=ax.transAxes, color='#888', fontsize=11, style='italic')
    ax.set_xticks([])
    ax.set_yticks([])


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
