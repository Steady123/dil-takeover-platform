"""Force-feedback pipeline deep-dive.

Usage: ``python tools/plots/plot_ffb_analysis.py [RUN_DIR|CSV] [--out out.png]``.
Panels show FFB components, coefficient envelope, queue health, saturation,
and the force/angle Lissajous view.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

sys.path.append(str(Path(__file__).resolve().parents[2]))


from config.hardware_config import HardwareConfig
from tools._run_paths import TelemetryNotFoundError, resolve_telemetry_csv  # noqa: E402
from tools.plots._common import (  # noqa: E402
    FAULT_ACTIVE_COLOR,
    FAULT_ACTIVE_LABEL,
    INACTIVE_STATES,
    STATE_COLORS,
    apply_fault_active_spans,
    apply_standard_figure_layout,
    apply_state_background,
    compute_fault_active_blocks,
    compute_state_blocks,
    interactive_show,
)
from tools.plots._loader import (  # noqa: E402
    COL,
    LEGACY_FFB_CONSTANT_FORCE,
    ColumnSpec,
    TelemetrySchema,
    load_telemetry,
)

# ``ffb_constant_force`` is logged in hardware counts (SDL2 nominal range
# -32767..+32767), but commands are safety-clamped to ±MAX_SAFE_TORQUE_COMMAND
# by FFBManager. Saturation for Panel 4 is therefore based on the reachable
# clamp limit.
_FFB_FULL_SCALE_COUNTS = float(HardwareConfig.MAX_SAFE_TORQUE_COMMAND)
_FFB_SAT_LEVEL = 0.99

# Subsample cap for the scatter panels (5 & 6); long runs would otherwise
# render hundreds of thousands of points.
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
            "plot_ffb_analysis: no active frames in telemetry CSV "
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
        print(f"plot_ffb_analysis: wrote {args.out}")
    else:
        interactive_show(fig)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Plot the force-feedback pipeline breakdown for one telemetry "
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
    """Render the 5-panel FFB analysis figure and return it."""
    has_ffbq = data.get("_has_ffbq", False)
    state_blocks = compute_state_blocks(data["times"], data["states"])
    fault_active_blocks = compute_fault_active_blocks(data)

    # 5 panels: first four share the time axis; the last is an
    # independent scatter panel.
    fig = plt.figure(figsize=(15, 16))
    gs = fig.add_gridspec(
        nrows=5, ncols=1,
        height_ratios=[2.2, 2.0, 1.6, 0.8, 2.4],
    )

    ax_components = fig.add_subplot(gs[0])
    ax_envelope = fig.add_subplot(gs[1], sharex=ax_components)
    ax_queue = fig.add_subplot(gs[2], sharex=ax_components)
    ax_sat = fig.add_subplot(gs[3], sharex=ax_components)
    ax_lissajous = fig.add_subplot(gs[4])

    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title(
            "FFB Analysis - Force-Feedback Pipeline",
        )

    # State background only on time-axis panels (consistent with the
    # other plotters and to keep the scatter panels readable).
    for ax in (ax_components, ax_envelope, ax_queue, ax_sat):
        apply_state_background(ax, state_blocks)
        apply_fault_active_spans(ax, fault_active_blocks)

    # Hide redundant tick labels on the shared-X stack.
    for ax in (ax_components, ax_envelope, ax_queue):
        plt.setp(ax.get_xticklabels(), visible=False)

    _panel_components(ax_components, data)
    _panel_envelope(ax_envelope, data)
    _panel_queue(ax_queue, data, has_ffbq)
    _panel_saturation(ax_sat, data)
    _panel_lissajous(ax_lissajous, data)

    legend_patches = [
        Patch(color=c, alpha=0.4, label=s)
        for s, c in STATE_COLORS.items() if s not in INACTIVE_STATES
    ]
    if fault_active_blocks:
        legend_patches.append(Patch(color=FAULT_ACTIVE_COLOR, alpha=0.25, label=FAULT_ACTIVE_LABEL))
    apply_standard_figure_layout(
        fig,
        title="Force-Feedback Analysis - Components, Saturation, Lissajous",
        legend_handles=legend_patches,
    )
    return fig


# =================================================================
# Panels
# =================================================================

def _panel_components(ax, data: dict) -> None:
    t = data["times"]
    ax.plot(t, data["constant_force"], color='#1f77b4', lw=1.4,
            label='ffb_constant_force')
    ax.axhline(0, color='gray', lw=0.6, ls='--')
    ax.set_ylabel("constant force\n(counts)", fontweight='bold')
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)

    ax_coef = ax.twinx()
    ax_coef.plot(t, data["spring_coeff"], color='#2ca02c', lw=1.0,
                 label='spring_coeff', alpha=0.85)
    ax_coef.plot(t, data["damper_coeff"], color='#9467bd', lw=1.0,
                 label='damper_coeff', alpha=0.85)
    ax_coef.plot(t, data["friction_coeff"], color='#8c564b', lw=1.0,
                 label='friction_coeff', alpha=0.85)
    ax_coef.set_ylabel("coefficients", color='#444')
    ax_coef.legend(loc='upper right', fontsize=8)


def _panel_envelope(ax, data: dict) -> None:
    t = data["times"]
    spring = [abs(v) for v in data["spring_coeff"]]
    damper = [abs(v) for v in data["damper_coeff"]]
    friction = [abs(v) for v in data["friction_coeff"]]
    ax.stackplot(
        t, spring, damper, friction,
        labels=['|spring|', '|damper|', '|friction|'],
        colors=['#2ca02c', '#9467bd', '#8c564b'],
        alpha=0.7,
    )
    ax.set_ylabel("|coefficient|\nstacked", fontweight='bold')
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)


def _panel_queue(ax, data: dict, has_ffbq: bool) -> None:
    if not has_ffbq:
        _empty_axes(ax, "ffbq_updates column not present in telemetry")
        return
    t = data["times"]
    updates = data["ffbq_updates"]
    ax.plot(t, updates, color='#17becf', lw=0.8, alpha=0.85,
            label='ffbq_updates')
    rolling = _rolling_mean(updates, window=max(1, len(updates) // 50 or 10))
    ax.plot(t, rolling, color='#0b6e7a', lw=1.6, alpha=0.95,
            label='rolling mean')
    ax.axhline(0, color='gray', lw=0.6, ls='--')
    ax.set_ylabel("updates / cycle", fontweight='bold')
    ax.legend(loc='upper right', fontsize=8)
    ax.grid(True, alpha=0.3)


def _panel_saturation(ax, data: dict) -> None:
    t = data["times"]
    sat_threshold = _FFB_SAT_LEVEL * _FFB_FULL_SCALE_COUNTS
    sat = [1.0 if abs(v) >= sat_threshold else 0.0
           for v in data["constant_force"]]
    ax.fill_between(t, 0, sat, step='pre', color='#d62728', alpha=0.7,
                    label=f'|force| >= {_FFB_SAT_LEVEL:.0%} of clamp limit')
    sat_pct = 100.0 * sum(sat) / len(sat) if sat else 0.0
    ax.text(0.01, 0.92, f"saturated: {sat_pct:.1f}% of frames",
            transform=ax.transAxes, ha='left', va='top', fontsize=7,
            family='monospace',
            bbox=dict(boxstyle='round,pad=0.25', facecolor='white',
                      edgecolor='#aaaaaa', alpha=0.85))
    ax.set_yticks([0, 1])
    ax.set_ylim(-0.1, 1.2)
    ax.set_xlabel("time (s)")
    ax.set_ylabel("saturation", fontweight='bold')
    ax.legend(loc='upper right', fontsize=8)
    ax.grid(True, axis='x', alpha=0.3)


def _panel_lissajous(ax, data: dict) -> None:
    angle = data["real_angles"]
    force = data["constant_force"]
    states = data["states"]
    if not angle or not force:
        _empty_axes(ax, "no data")
        return

    if len(angle) > _SCATTER_MAX_POINTS:
        idx = np.linspace(0, len(angle) - 1, _SCATTER_MAX_POINTS).astype(int)
        xs = [angle[i] for i in idx]
        ys = [force[i] for i in idx]
        cs = [STATE_COLORS.get(states[i], '#888') for i in idx]
    else:
        xs, ys = angle, force
        cs = [STATE_COLORS.get(s, '#888') for s in states]

    ax.scatter(xs, ys, c=cs, s=8, alpha=0.55, edgecolor='none')
    ax.axhline(0, color='gray', lw=0.6, ls='--')
    ax.axvline(0, color='gray', lw=0.6, ls='--')
    ax.set_xlabel("real_wheel_angle (deg)")
    ax.set_ylabel("ffb_constant_force (counts)")
    ax.grid(True, alpha=0.3)


# =================================================================
# Helpers
# =================================================================

def _rolling_mean(values: list[float], *, window: int) -> list[float]:
    if window <= 1 or not values:
        return list(values)
    out: list[float] = []
    acc = 0.0
    for i, v in enumerate(values):
        acc += v
        if i >= window:
            acc -= values[i - window]
        denom = min(i + 1, window)
        out.append(acc / denom)
    return out


def _subsample_pairs(
    xs: list[float], ys: list[float],
) -> tuple[list[float], list[float]]:
    if len(xs) <= _SCATTER_MAX_POINTS:
        return xs, ys
    idx = np.linspace(0, len(xs) - 1, _SCATTER_MAX_POINTS).astype(int)
    return [xs[i] for i in idx], [ys[i] for i in idx]


_SCHEMA = TelemetrySchema(
    tool_name="plot_ffb_analysis",
    include_fault_steering=True,
    presence_flags=(("_has_ffbq", COL.FFBQ_UPDATES),),
    columns=(
        ColumnSpec(
            "constant_force",
            (COL.FFB_CONSTANT_FORCE, LEGACY_FFB_CONSTANT_FORCE),
        ),
        ColumnSpec("spring_coeff", (COL.FFB_SPRING_COEFF,)),
        ColumnSpec("damper_coeff", (COL.FFB_DAMPER_COEFF,)),
        ColumnSpec("friction_coeff", (COL.FFB_FRICTION_COEFF,)),
        ColumnSpec("real_angles", (COL.REAL_WHEEL_ANGLE,)),
        ColumnSpec("vehicle_speed", (COL.SIM_VEHICLE_SPEED,)),
        ColumnSpec("ffbq_updates", (COL.FFBQ_UPDATES,), kind="int"),
    ),
)


def _read_csv(filepath: str) -> dict | None:
    """Load every column needed by the FFB-analysis panels."""
    return load_telemetry(filepath, _SCHEMA)


def _empty_axes(ax, message: str) -> None:
    ax.text(0.5, 0.5, message, ha='center', va='center',
            transform=ax.transAxes, color='#888', fontsize=11, style='italic')
    ax.set_xticks([])
    ax.set_yticks([])


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
