"""Scheduled steering-feel debug dashboard.

Usage: ``python tools/plots/plot_steering_feel.py [RUN_DIR|CSV] [--out out.png]``.
Panels show angle, wheel speed, force components, scheduled gains, lateral
feedback, clamp/slew output, and the share of each torque term.
"""
import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Patch

sys.path.append(str(Path(__file__).resolve().parents[2]))

from tools._run_paths import TelemetryNotFoundError, resolve_telemetry_csv  # noqa: E402
from tools.plots._common import (  # noqa: E402
    INACTIVE_STATES,
    STATE_COLORS,
    apply_standard_figure_layout as _apply_standard_figure_layout,
    apply_state_background as _apply_state_background,
    compute_bool_blocks as _compute_bool_blocks,
    compute_state_blocks as _compute_state_blocks,
    interactive_show,
)
from tools.plots._loader import (  # noqa: E402
    COL,
    LEGACY_FFB_CONSTANT_FORCE,
    NAN,
    ColumnSpec,
    TelemetrySchema,
    load_telemetry,
)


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
            "plot_steering_feel: telemetry CSV has no rows to plot "
            "(file is empty or only INIT/IDLE rows are present).",
            file=sys.stderr,
        )
        return 0

    fig = build_figure(data)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.out, dpi=120)
        plt.close(fig)
        print(f"plot_steering_feel: wrote {args.out}")
    else:
        interactive_show(fig)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Plot SCHEDULED_STEERING_FEEL debug terms. With no PATH "
            "argument the most recently modified runs/*/telemetry.csv is used."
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
    """Return the figure with the seven steering-feel panels. Needs at least one row."""
    t = data["times"]
    state_blocks = _compute_state_blocks(t, data["states"])
    fallback_blocks = _compute_bool_blocks(t, data["dbg_fallback_active"])
    blending_blocks = _compute_bool_blocks(t, data["blend_is_blending"])

    fig, axes = plt.subplots(7, 1, figsize=(16, 24), sharex=True,
                             gridspec_kw={'height_ratios': [2, 1.5, 3, 1.5, 2, 2, 2]})
    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title('SCHEDULED_STEERING_FEEL - Debug Analysis')
    (ax_angle, ax_vel, ax_torques, ax_sched, ax_lateral,
     ax_pipeline, ax_budget) = axes

    for ax in axes:
        _apply_state_background(ax, state_blocks)

    _panel_angle(ax_angle, data)
    _panel_velocity(ax_vel, data)
    _panel_torques(ax_torques, data)
    _panel_schedule(ax_sched, data)
    _panel_lateral(ax_lateral, data)
    _panel_pipeline(ax_pipeline, data, fallback_blocks)
    _panel_torque_budget(ax_budget, data)

    # Light fallback band in every panel except the pipeline panel, which draws a strong one.
    for ax in (ax_angle, ax_vel, ax_torques, ax_sched, ax_lateral, ax_budget):
        for t_start, t_end in fallback_blocks:
            ax.axvspan(t_start, t_end, color='red', alpha=0.10, lw=0)
    for ax in (ax_pipeline, ax_budget):
        for t_start, t_end in blending_blocks:
            ax.axvspan(t_start, t_end, color='#3498db', alpha=0.10, lw=0)

    # Text box with the observed parameters, to the right of the torque panel.
    fig.text(
        0.99, 0.55, _extract_params_from_csv(data),
        transform=fig.transFigure,
        fontsize=7, fontfamily='monospace',
        verticalalignment='center', horizontalalignment='right',
        bbox=dict(boxstyle='round,pad=0.5', facecolor='#f0f0f0',
                  edgecolor='#cccccc', alpha=0.9),
    )

    legend_patches = [
        Patch(color=c, alpha=0.4, label=s)
        for s, c in STATE_COLORS.items() if s not in INACTIVE_STATES
    ]
    legend_patches.append(Patch(color='red', alpha=0.20, label='FALLBACK'))
    legend_patches.append(Patch(color='#3498db', alpha=0.10, label='BLENDING'))
    _apply_standard_figure_layout(
        fig,
        title='SCHEDULED_STEERING_FEEL - Torque Decomposition',
        legend_handles=legend_patches,
        right=0.82,
    )
    return fig


# =================================================================
# Panels
# =================================================================

def _panel_angle(ax, data: dict) -> None:
    """Simulator target, wheel angle and tanh-softened angle."""
    t = data["times"]
    ax.plot(t, data["sim_angles"], 'b--', label='Sim Target', alpha=0.7, lw=1.5)
    ax.plot(t, data["real_angles"], 'k-', label='Physical Wheel', lw=2)
    ax.plot(t, data["dbg_angle_soft"], color='#e67e22', lw=1.5,
            linestyle=':', label='angle_soft (tanh)', alpha=0.8)
    ax.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax.set_ylabel('Angle (deg)', fontweight='bold')
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)


def _panel_velocity(ax, data: dict) -> None:
    """Wheel velocity, with the vehicle speed on the right axis."""
    t = data["times"]
    ax.plot(t, data["velocities"], color='darkorange', lw=2, label='Wheel Velocity (deg/s)')
    ax.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax.set_ylabel('Velocity (deg/s)', color='darkorange', fontweight='bold')
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)

    ax_speed = ax.twinx()
    ax_speed.plot(t, data["vehicle_speeds"], color='#3498db', lw=1.2,
                  linestyle='--', alpha=0.6, label='Vehicle Speed (km/h)')
    ax_speed.set_ylabel('Speed (km/h)', color='#3498db', fontweight='bold')
    ax_speed.legend(loc='upper right', fontsize=8)


def _panel_torques(ax, data: dict) -> None:
    """Force-feedback components and the final command."""
    t = data["times"]
    ax.plot(t, data["dbg_centering_torque"], color='#2ecc71', lw=1.5,
            label='Centering', alpha=0.9)
    ax.plot(t, data["dbg_damping_torque"], color='#3498db', lw=1.5,
            label='Damping', alpha=0.9)
    ax.plot(t, data["dbg_friction_torque"], color='#9b59b6', lw=1.5,
            label='Friction', alpha=0.9)
    ax.plot(t, data["dbg_lateral_torque"], color='#e74c3c', lw=1.5,
            label='Lateral', alpha=0.9)
    ax.plot(t, data["torques"], color='black', lw=2.5,
            label='final ffb_constant_force', alpha=0.9)
    ax.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax.set_ylabel('FFB command/counts', fontweight='bold')
    ax.legend(loc='upper left', ncol=3, fontsize=8)
    ax.grid(True, alpha=0.3)


def _panel_schedule(ax, data: dict) -> None:
    """Speed factor, with the scheduled and effective gains on the right axis."""
    t = data["times"]
    speed_factor, kp, kd = data["dbg_speed_factor"], data["dbg_kp"], data["dbg_kd"]
    ax.plot(t, speed_factor, color='#e67e22', lw=2, label='speed_factor', alpha=0.9)
    ax.set_ylabel('speed_factor (0-1)', color='#e67e22', fontweight='bold')
    ax.set_ylim(-0.05, 1.15)
    ax.axhline(1.0, color='gray', linewidth=0.5, linestyle='--', alpha=0.5)
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)

    ax_gains = ax.twinx()
    ax_gains.plot(t, kp, color='#2ecc71', lw=1.2,
                  linestyle='--', label='Kp (scheduled)', alpha=0.7)
    ax_gains.plot(t, kd, color='#3498db', lw=1.2,
                  linestyle=':', label='Kd (scheduled)', alpha=0.7)
    # Effective gains: schedule * speed_factor -- this is what the loop
    # actually applies, which is usually NOT the scheduled value.
    ax_gains.plot(t, [sf * k for sf, k in zip(speed_factor, kp)], color='#2ecc71', lw=1.8,
                  label='Kp_eff (sf*Kp)', alpha=0.95)
    ax_gains.plot(t, [sf * k for sf, k in zip(speed_factor, kd)], color='#3498db', lw=1.8,
                  label='Kd_eff (sf*Kd)', alpha=0.95)
    ax_gains.set_ylabel('Gains', fontweight='bold')
    ax_gains.legend(loc='upper right', fontsize=7, ncol=2)


def _panel_lateral(ax, data: dict) -> None:
    """Lateral acceleration, with the lateral torque on the right axis."""
    t = data["times"]
    lines = ax.plot(t, data["vehicle_ay"], color='#e74c3c', lw=2,
                    label='Lateral Accel (m/s²)', alpha=0.9)
    ax.fill_between(t, data["vehicle_ay"], alpha=0.08, color='#e74c3c')
    ax.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax.set_ylabel('Lateral Accel (m/s²)', color='#e74c3c', fontweight='bold')

    ax_torque = ax.twinx()
    lines += ax_torque.plot(t, data["dbg_lateral_torque"], color='#f39c12', lw=1.5,
                            linestyle='--', label='Lateral Torque', alpha=0.8)
    ax_torque.set_ylabel('Lateral Torque', color='#f39c12', fontweight='bold')

    # One legend for the lines of both axes.
    ax.legend(handles=lines, loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)


def _panel_pipeline(ax, data: dict, fallback_blocks: list[tuple[float, float]]) -> None:
    """Command before the clamp, after the clamp and after the slew-rate limit."""
    t = data["times"]
    ax.plot(t, data["dbg_total_before_clamp"], color='lightcoral', lw=1,
            alpha=0.5, label='raw strategy before_clamp')
    ax.plot(t, data["dbg_total_after_clamp"], color='#e67e22', lw=1.2,
            linestyle='--', alpha=0.7, label='strategy after_clamp')
    ax.plot(t, data["dbg_total_after_slew"], color='black', lw=2,
            label='strategy after_slew', alpha=0.9)
    ax.plot(t, data["torques"], color='#2c3e50', lw=1.5,
            linestyle=':', label='final ffb_constant_force', alpha=0.9)
    ax.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax.set_ylabel('FFB command/counts', fontweight='bold')
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)

    # Only older recordings contain fallback rows. Strong red, because this is the main panel for them.
    for t_start, t_end in fallback_blocks:
        ax.axvspan(t_start, t_end, color='red', alpha=0.25)


_BUDGET_COLORS = {
    "Centering": "#2ecc71",
    "Damping":   "#3498db",
    "Friction":  "#9b59b6",
    "Lateral":   "#e74c3c",
}


def _panel_torque_budget(ax, data: dict) -> None:
    """Signed share of each torque term in the sum of all absolute terms, as stacked areas."""
    centering, damping = data["dbg_centering_torque"], data["dbg_damping_torque"]
    friction, lateral = data["dbg_friction_torque"], data["dbg_lateral_torque"]
    eps = 1e-9  # avoids a division by zero when all terms are 0

    terms = [
        ("Centering", centering),
        ("Damping",   damping),
        ("Friction",  friction),
        ("Lateral",   lateral),
    ]

    # Normalise each term to share of total absolute budget.
    pos_shares: list[tuple[str, list[float]]] = []
    neg_shares: list[tuple[str, list[float]]] = []
    totals = [
        abs(c) + abs(d) + abs(f) + abs(l_) + eps
        for c, d, f, l_ in zip(centering, damping, friction, lateral)
    ]
    for name, series in terms:
        pos = [(v / tot) if v > 0 else 0.0 for v, tot in zip(series, totals)]
        neg = [(v / tot) if v < 0 else 0.0 for v, tot in zip(series, totals)]
        pos_shares.append((name, pos))
        neg_shares.append((name, neg))

    colors = [_BUDGET_COLORS[name] for name, _ in pos_shares]
    ax.stackplot(
        data["times"], *[s for _, s in pos_shares],
        colors=colors,
        labels=[name for name, _ in pos_shares],
        alpha=0.85, linewidth=0,
    )
    ax.stackplot(
        data["times"], *[s for _, s in neg_shares],
        colors=colors, alpha=0.85, linewidth=0,
    )

    ax.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax.axhline(1, color='gray', linewidth=0.5, linestyle='--', alpha=0.6)
    ax.axhline(-1, color='gray', linewidth=0.5, linestyle='--', alpha=0.6)
    ax.set_ylim(-1.05, 1.05)
    ax.set_yticks([-1.0, -0.5, 0.0, 0.5, 1.0])
    ax.set_yticklabels(['-100%', '-50%', '0%', '50%', '100%'])
    ax.set_ylabel('Torque budget (%)', fontweight='bold')
    ax.set_xlabel('Time (s)', fontweight='bold', fontsize=12)
    ax.legend(loc='upper left', ncol=4, fontsize=8)
    ax.grid(True, alpha=0.3)


# =================================================================
# CSV Reader
# =================================================================

_FEEL_DBG_FLOAT = (
    "dbg_speed_factor", "dbg_kp", "dbg_kd", "dbg_angle_soft",
    "dbg_centering_torque", "dbg_damping_torque",
    "dbg_friction_torque", "dbg_lateral_torque",
    "dbg_total_before_clamp", "dbg_total_after_clamp",
    "dbg_total_after_slew",
)

_SCHEMA = TelemetrySchema(
    tool_name="plot_steering_feel",
    collect_present_columns=True,
    required_columns=(
        COL.TIME, COL.STATE, COL.SIM_TARGET_ANGLE, COL.REAL_WHEEL_ANGLE,
        COL.REAL_WHEEL_VELOCITY,
        (COL.FFB_CONSTANT_FORCE, LEGACY_FFB_CONSTANT_FORCE),
    ),
    columns=(
        ColumnSpec("sim_angles", (COL.SIM_TARGET_ANGLE,)),
        ColumnSpec("real_angles", (COL.REAL_WHEEL_ANGLE,)),
        ColumnSpec("velocities", (COL.REAL_WHEEL_VELOCITY,)),
        ColumnSpec("torques", (COL.FFB_CONSTANT_FORCE, LEGACY_FFB_CONSTANT_FORCE)),
        ColumnSpec(
            "vehicle_speeds",
            (COL.SIM_VEHICLE_SPEED, "vehicle_speed", "speed", "sim_speed"),
            fallback=NAN,
        ),
        ColumnSpec("vehicle_ay", (COL.SIM_VEHICLE_AY,)),
        ColumnSpec("blend_is_blending", (COL.BLEND_IS_BLENDING,), kind="int"),
    )
    # Debug terms default to 0.0 when absent.
    + tuple(ColumnSpec(col, (col,)) for col in _FEEL_DBG_FLOAT)
    + (ColumnSpec("dbg_fallback_active", ("dbg_fallback_active",), kind="int"),),
)


def _read_csv(filepath: str) -> dict | None:
    """Read the telemetry CSV and extract base + ``dbg_*`` columns."""
    return load_telemetry(filepath, _SCHEMA)


# =================================================================
# Parameters derived from the logged values
# =================================================================

def _extract_params_from_csv(data: dict) -> str:
    """Return the text box with the parameters derived from the logged values."""
    kp_vals = [v for v in data["dbg_kp"] if v > 0]
    kd_vals = [v for v in data["dbg_kd"] if v > 0]
    sf_vals = [v for v in data["dbg_speed_factor"] if v > 0]
    centering = data["dbg_centering_torque"]
    lateral = data["dbg_lateral_torque"]
    friction = data["dbg_friction_torque"]
    fallbacks = sum(data["dbg_fallback_active"])

    lines = [
        "SCHEDULED_STEERING_FEEL",
        "=" * 28,
        "",
        "--- Scheduled Gains ---",
        f"  Kp range: {min(kp_vals):.1f} - {max(kp_vals):.1f}" if kp_vals else "  Kp: n/a",
        f"  Kd range: {min(kd_vals):.1f} - {max(kd_vals):.1f}" if kd_vals else "  Kd: n/a",
        "",
        "--- Speed Factor ---",
        f"  range: {min(sf_vals):.3f} - {max(sf_vals):.3f}" if sf_vals else "  range: n/a",
        "",
        "--- Torque Stats ---",
        f"  Centering: [{min(centering):.0f}, {max(centering):.0f}]",
        f"  Friction:  [{min(friction):.0f}, {max(friction):.0f}]",
        f"  Lateral:   [{min(lateral):.0f}, {max(lateral):.0f}]",
        "",
        f"  Lateral active: {'YES' if any(v != 0 for v in lateral) else 'NO'}",
        f"  Fallback frames: {fallbacks}",
        "",
        "--- Observed ---",
        f"  Total frames: {len(data['times'])}",
        f"  Duration: {data['times'][-1] - data['times'][0]:.1f}s" if data['times'] else "",
    ]

    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
