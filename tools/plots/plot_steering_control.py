"""PID steering-control debug dashboard.

Usage: ``python tools/plots/plot_steering_control.py [RUN_DIR|CSV] [--out out.png]``.
Panels show setpoint tracking, wheel dynamics, PID terms, D-term fade,
integrator state, and output pipeline flags.
"""
import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Patch

sys.path.append(str(Path(__file__).resolve().parents[2]))

from tools._run_paths import TelemetryNotFoundError, resolve_telemetry_csv  # noqa: E402
from tools.plots._common import (  # noqa: E402
    FAULT_ACTIVE_COLOR,
    FAULT_ACTIVE_LABEL,
    INACTIVE_STATES,
    STATE_COLORS,
    apply_fault_active_spans as _apply_fault_active_spans,
    apply_standard_figure_layout as _apply_standard_figure_layout,
    apply_state_background as _apply_state_background,
    compute_bool_blocks as _compute_bool_blocks,
    compute_fault_active_blocks as _compute_fault_active_blocks,
    compute_state_blocks as _compute_state_blocks,
    fault_steering_summary_lines as _fault_steering_summary_lines,
    has_finite_nonzero_series as _has_finite_nonzero_series,
    interactive_show,
)
from tools.plots._loader import (  # noqa: E402
    COL,
    LEGACY_FFB_CONSTANT_FORCE,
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
            "plot_steering_control: telemetry CSV is empty or contains no "
            "active frames after filtering (for example, only INIT/IDLE rows "
            "are present); nothing to plot.",
            file=sys.stderr,
        )
        return 0

    has_debug = any(col in data["_present_columns"] for col in _PID_DBG_FLOAT + _PID_DBG_INT)
    if not has_debug:
        print("WARNING: No PID dbg_* columns found.")
        print("Ensure AUTOMATED_DRIVING was active.")
        return 0

    fig = build_figure(data)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.out, dpi=120)
        plt.close(fig)
        print(f"plot_steering_control: wrote {args.out}")
    else:
        interactive_show(fig)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Plot PidAngleController debug terms. With no PATH argument the "
            "most recently modified runs/*/telemetry.csv is used."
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
    """Return the figure with six time panels and the phase portrait. Needs at least one row."""
    state_blocks = _compute_state_blocks(data["times"], data["states"])
    fault_active_blocks = _compute_fault_active_blocks(data)

    fig = plt.figure(figsize=(18, 22))
    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title('PidAngleController - Debug Analysis')
    gs = fig.add_gridspec(
        6, 2,
        height_ratios=[2, 2, 3, 2, 2, 2],
        width_ratios=[3, 1],
    )

    ax_angle    = fig.add_subplot(gs[0, 0])
    ax_vel      = fig.add_subplot(gs[1, 0], sharex=ax_angle)
    ax_pid      = fig.add_subplot(gs[2, 0], sharex=ax_angle)
    ax_dterm    = fig.add_subplot(gs[3, 0], sharex=ax_angle)
    ax_integral = fig.add_subplot(gs[4, 0], sharex=ax_angle)
    ax_pipeline = fig.add_subplot(gs[5, 0], sharex=ax_angle)
    # Right column: only the phase portrait next to the angle panel.
    ax_phase    = fig.add_subplot(gs[0, 1])

    time_axes = [ax_angle, ax_vel, ax_pid, ax_dterm, ax_integral, ax_pipeline]
    for ax in time_axes:
        _apply_state_background(ax, state_blocks)
        _apply_fault_active_spans(ax, fault_active_blocks)
    # Only the bottom time panel shows x-tick labels.
    for ax in time_axes[:-1]:
        plt.setp(ax.get_xticklabels(), visible=False)

    _panel_angle(ax_angle, data)
    _panel_phase_portrait(ax_phase, data)
    _panel_velocity(ax_vel, data)
    _panel_pid_terms(ax_pid, data)
    _panel_d_term(ax_dterm, data)
    _panel_integral(ax_integral, data)
    _panel_pipeline(ax_pipeline, data)

    fig.text(
        0.96, 0.55, _extract_stats(data),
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
    legend_patches.append(Patch(color='#f39c12', alpha=0.2, label='SATURATED'))
    legend_patches.append(Patch(color='#e74c3c', alpha=0.2, label='RATE_LIMITED'))
    legend_patches.append(Patch(color='#e74c3c', alpha=0.1, label='COND_INT off'))
    legend_patches.append(Patch(color='#3498db', alpha=0.1, label='BLENDING'))
    if fault_active_blocks:
        legend_patches.append(Patch(color=FAULT_ACTIVE_COLOR, alpha=0.25, label=FAULT_ACTIVE_LABEL))
    _apply_standard_figure_layout(
        fig,
        title='PidAngleController - Controller Analysis',
        legend_handles=legend_patches,
    )
    return fig


# =================================================================
# Panels
# =================================================================

def _panel_angle(ax, data: dict) -> None:
    """Steering-angle tracking, with the controller error on the right axis."""
    t = data["times"]
    ax.plot(t, data["sim_angles"], 'b--', label='Sim Effective Target', alpha=0.7, lw=1.5)
    if _has_finite_nonzero_series(data["fault_original_target_deg"]):
        ax.plot(t, data["fault_original_target_deg"], color='#7f8c8d',
                lw=1.0, linestyle=':', alpha=0.8, label='Fault original target')
    if _has_finite_nonzero_series(data["fault_faulty_target_deg"]):
        ax.plot(t, data["fault_faulty_target_deg"], color=FAULT_ACTIVE_COLOR,
                lw=1.4, linestyle=':', alpha=0.9, label='Faulty target')
    ax.plot(t, data["real_angles"], 'k-', label='Physical Wheel', lw=2)
    ax.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax.set_ylabel('Angle (deg)', fontweight='bold')
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)

    ax_err = ax.twinx()
    ax_err.plot(t, data["dbg_error_angle"], color='red', lw=1, alpha=0.5,
                label='Error (deg)')
    ax_err.fill_between(t, data["dbg_error_angle"], alpha=0.06, color='red')
    ax_err.set_ylabel('Error (deg)', color='red', fontweight='bold')
    ax_err.legend(loc='upper right', fontsize=8)


def _panel_phase_portrait(ax, data: dict) -> None:
    """Error versus error rate, from the AUTOMATED_DRIVING rows if there are enough."""
    times, errors = data["times"], data["dbg_error_angle"]
    if len(times) < 3:
        ax.set_visible(False)
        return

    auto_rows = [
        (t, e) for t, e, state in zip(times, errors, data["states"])
        if state == "AUTOMATED_DRIVING"
    ]
    if len(auto_rows) >= 3:
        times, errors = zip(*auto_rows)

    # Density scatter instead of a connected line: with thousands of
    # noisy samples a line collapses into unreadable spaghetti, while
    # translucent dots reveal where the error/error-rate mass sits.
    ax.scatter(errors, _compute_error_dot(times, errors), s=3, color='#444', alpha=0.18,
               edgecolors='none', rasterized=True)
    ax.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax.axvline(0, color='gray', linewidth=0.5, linestyle='--')
    ax.set_xlabel('err (deg)', fontsize=8)
    ax.set_ylabel('deg/dt (deg/s)', fontsize=8)
    ax.set_title('Phase portrait (AUTO frames)', fontsize=9)
    ax.tick_params(axis='both', labelsize=7)
    ax.grid(True, alpha=0.3)


def _panel_velocity(ax, data: dict) -> None:
    """Target and wheel velocity, with the wheel acceleration on the right axis."""
    t = data["times"]
    ax.plot(t, data["sim_velocities"], 'b--', label='Effective Target Vel', alpha=0.7, lw=1.5)
    ax.plot(t, data["real_velocities"], color='darkorange', lw=2,
            label='Wheel Vel (deg/s)')
    ax.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax.set_ylabel('Velocity (deg/s)', fontweight='bold')
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)

    ax_accel = ax.twinx()
    ax_accel.plot(t, data["real_accels"], color='#9b59b6', lw=1, alpha=0.4,
                  label='Wheel Accel (deg/s²)')
    ax_accel.set_ylabel('Accel (deg/s²)', color='#9b59b6', fontweight='bold')
    ax_accel.legend(loc='upper right', fontsize=8)


def _panel_pid_terms(ax, data: dict) -> None:
    """P, I, D and feed-forward terms with the resulting command."""
    t = data["times"]
    ax.plot(t, data["dbg_p_term"], color='#2ecc71', lw=1.5, label='P', alpha=0.9)
    ax.plot(t, data["dbg_i_term"], color='#e67e22', lw=1.5, label='I', alpha=0.9)
    ax.plot(t, data["dbg_d_term"], color='#3498db', lw=1.5, label='D (faded)', alpha=0.9)
    ax.plot(t, data["dbg_ff_vel_term"], color='#9b59b6', lw=1,
            linestyle=':', label='FF_vel', alpha=0.7)
    ax.plot(t, data["dbg_ff_friction_term"], color='#e74c3c', lw=1,
            linestyle=':', label='FF_friction', alpha=0.7)
    ax.plot(t, data["dbg_clamped_output"], color='black', lw=2.0,
            label='raw strategy output (clamped)', alpha=0.85)
    ax.plot(t, data["torques"], color='#2c3e50', lw=1.4,
            linestyle='--', label='final ffb_constant_force', alpha=0.9)
    ax.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax.fill_between(t, data["dbg_p_term"], alpha=0.06, color='#2ecc71')
    ax.set_ylabel('FFB command/counts', fontweight='bold')
    ax.legend(loc='upper left', ncol=3, fontsize=8)
    ax.grid(True, alpha=0.3)


def _panel_d_term(ax, data: dict) -> None:
    """D term before and after fading, with the fade factor on the right axis."""
    t = data["times"]
    ax.plot(t, data["dbg_d_term_raw"], color='lightcoral', lw=1.2,
            alpha=0.6, label='D_raw (before fade)')
    ax.plot(t, data["dbg_d_term"], color='#3498db', lw=2,
            label='D (after fade)', alpha=0.9)
    ax.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax.set_ylabel('D-Term (FFB counts)', fontweight='bold')
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)

    ax_fade = ax.twinx()
    ax_fade.plot(t, data["dbg_d_fade"], color='#f39c12', lw=1.2,
                 linestyle='--', label='d_fade (0-1)', alpha=0.7)
    ax_fade.set_ylim(-0.05, 1.15)
    ax_fade.set_ylabel('d_fade factor', color='#f39c12', fontweight='bold')
    ax_fade.legend(loc='upper right', fontsize=8)


def _panel_integral(ax, data: dict) -> None:
    """Integral error with the conditional-integration state and zero-cross resets."""
    t = data["times"]
    ax.plot(t, data["dbg_integral_error"], color='#e67e22', lw=2,
            label='integral_error', alpha=0.9)
    ax.fill_between(t, data["dbg_integral_error"], alpha=0.08, color='#e67e22')
    ax.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax.set_ylabel('Integral Error', color='#e67e22', fontweight='bold')
    ax.grid(True, alpha=0.3)

    # Green/red bands: conditional integration active/off.
    cond_int_active = data["dbg_cond_int_active"]
    for t_start, t_end in _compute_bool_blocks(t, cond_int_active):
        ax.axvspan(t_start, t_end, color='#2ecc71', alpha=0.06, lw=0)
    for t_start, t_end in _compute_bool_blocks(t, [not v for v in cond_int_active]):
        ax.axvspan(t_start, t_end, color='#e74c3c', alpha=0.10, lw=0)

    # Vertical lines stay visible over the whole y range. Only the first one gets a legend entry.
    label = 'Zero-Cross Reset'
    for t_i, fired in zip(t, data["dbg_zero_cross_fired"]):
        if fired:
            ax.axvline(t_i, color='red', lw=1, linestyle=':', alpha=0.7, label=label)
            label = None

    # The bands carry no label; add matching patches to the legend.
    handles, _ = ax.get_legend_handles_labels()
    handles.append(Patch(color='#2ecc71', alpha=0.2, label='cond_int active'))
    handles.append(Patch(color='#e74c3c', alpha=0.3, label='cond_int off'))
    ax.legend(handles=handles, loc='upper left', fontsize=8)


def _panel_pipeline(ax, data: dict) -> None:
    """Controller output before and after the clamp, and the final command."""
    t = data["times"]
    ax.plot(t, data["dbg_raw_output"], color='lightcoral', lw=1,
            alpha=0.5, label='raw strategy output')
    ax.plot(t, data["dbg_clamped_output"], color='black', lw=2,
            label='strategy output after clamp', alpha=0.9)
    ax.plot(t, data["torques"], color='#2c3e50', lw=1.5,
            linestyle='--', label='final ffb_constant_force', alpha=0.9)
    ax.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax.set_ylabel('FFB command/counts', fontweight='bold')
    ax.set_xlabel('Time (s)', fontweight='bold')
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)

    # Bands for rate limit, saturation and blending; the figure legend explains the colours.
    for key, color, alpha in (
        ("dbg_rate_limited", '#e74c3c', 0.15),
        ("dbg_is_saturated", '#f39c12', 0.12),
        ("blend_is_blending", '#3498db', 0.10),
    ):
        for t_start, t_end in _compute_bool_blocks(t, data[key]):
            ax.axvspan(t_start, t_end, color=color, alpha=alpha)


# =================================================================
# CSV Reader
# =================================================================

_PID_DBG_FLOAT = (
    "dbg_error_angle", "dbg_p_term", "dbg_i_term",
    "dbg_d_term_raw", "dbg_d_term", "dbg_d_fade",
    "dbg_ff_vel_term", "dbg_ff_friction_term",
    "dbg_raw_output", "dbg_clamped_output", "dbg_integral_error",
)
_PID_DBG_INT = (
    "dbg_is_saturated", "dbg_rate_limited",
    "dbg_zero_cross_fired", "dbg_cond_int_active",
)

_SCHEMA = TelemetrySchema(
    tool_name="plot_steering_control",
    include_fault_steering=True,
    collect_present_columns=True,
    required_columns=(
        COL.TIME, COL.STATE,
        (COL.SIM_EFFECTIVE_TARGET_ANGLE, COL.SIM_TARGET_ANGLE),
        COL.REAL_WHEEL_ANGLE,
        (COL.SIM_EFFECTIVE_TARGET_VELOCITY, COL.SIM_TARGET_VELOCITY),
        COL.REAL_WHEEL_VELOCITY,
    ),
    columns=(
        ColumnSpec(
            "sim_angles", (COL.SIM_EFFECTIVE_TARGET_ANGLE, COL.SIM_TARGET_ANGLE)
        ),
        ColumnSpec("real_angles", (COL.REAL_WHEEL_ANGLE,)),
        ColumnSpec(
            "sim_velocities",
            (COL.SIM_EFFECTIVE_TARGET_VELOCITY, COL.SIM_TARGET_VELOCITY),
        ),
        ColumnSpec("real_velocities", (COL.REAL_WHEEL_VELOCITY,)),
        ColumnSpec("real_accels", (COL.REAL_WHEEL_ACCELERATION,)),
        ColumnSpec("torques", (COL.FFB_CONSTANT_FORCE, LEGACY_FFB_CONSTANT_FORCE)),
        ColumnSpec("blend_is_blending", (COL.BLEND_IS_BLENDING,), kind="int"),
    )
    # PID debug terms (fallback 0.0 for frames without PID).
    + tuple(ColumnSpec(col, (col,)) for col in _PID_DBG_FLOAT)
    + tuple(ColumnSpec(col, (col,), kind="int") for col in _PID_DBG_INT),
)


def _read_csv(filepath: str) -> dict | None:
    """Read the telemetry CSV and extract the PID ``dbg_*`` columns."""
    return load_telemetry(filepath, _SCHEMA)


# =================================================================
# Statistics
# =================================================================

def _extract_stats(data: dict) -> str:
    """Return the text box with controller statistics from the logged values."""
    errors = [v for v in data["dbg_error_angle"] if v != 0.0]
    p_vals = [v for v in data["dbg_p_term"] if v != 0.0]
    i_vals = data["dbg_integral_error"]
    sat_frames = sum(data["dbg_is_saturated"])
    rl_frames = sum(data["dbg_rate_limited"])
    zc_count = sum(data["dbg_zero_cross_fired"])
    ci_off = sum(1 for v in data["dbg_cond_int_active"] if not v)
    total = len(data["times"])

    lines = [
        "PidAngleController Debug",
        "=" * 28,
        "",
        "--- Tracking Error ---",
        f"  max |error|: {max(abs(e) for e in errors):.2f} deg" if errors else "  n/a",
        f"  mean |error|: {sum(abs(e) for e in errors)/len(errors):.2f} deg" if errors else "",
        f"  RMS error: {(sum(e**2 for e in errors)/len(errors))**0.5:.2f} deg" if errors else "",
        "",
        "--- PID Terms ---",
        f"  P range: [{min(p_vals):.0f}, {max(p_vals):.0f}]" if p_vals else "  P: n/a",
        f"  I accum: [{min(i_vals):.1f}, {max(i_vals):.1f}]",
        f"  D fade active: {'YES' if any(v < 0.95 for v in data['dbg_d_fade']) else 'NO'}",
        "",
        "--- Events ---",
        f"  Saturation: {sat_frames} frames ({100*sat_frames/total:.1f}%)" if total else "",
        f"  Rate-Limited: {rl_frames} frames ({100*rl_frames/total:.1f}%)" if total else "",
        f"  Zero-Cross: {zc_count}x",
        f"  Cond-Int off: {ci_off} frames ({100*ci_off/total:.1f}%)" if total else "",
    ]
    fault_lines = _fault_steering_summary_lines(data=data)
    if fault_lines:
        lines.extend(["", *fault_lines])
    lines.extend([
        "",
        "--- Run Info ---",
        f"  Total frames: {total}",
        f"  Duration: {data['times'][-1] - data['times'][0]:.1f}s" if data['times'] else "",
    ])

    return "\n".join(lines)


# =================================================================
# Helpers
# =================================================================

def _moving_average(values: list, window: int = 3) -> list:
    """Small moving-average smoother used to de-noise finite differences."""
    if window <= 1 or len(values) < window:
        return list(values)
    half = window // 2
    out = []
    for i in range(len(values)):
        lo = max(0, i - half)
        hi = min(len(values), i + half + 1)
        seg = values[lo:hi]
        out.append(sum(seg) / len(seg))
    return out


def _compute_error_dot(times: list, errors: list) -> list:
    """Finite-difference derivative of the error signal (noisy safe)."""
    n = len(times)
    if n < 2:
        return [0.0] * n
    raw = [0.0]
    for i in range(1, n):
        dt = times[i] - times[i - 1]
        raw.append((errors[i] - errors[i - 1]) / dt if dt > 0 else 0.0)
    return _moving_average(raw, window=3)


if __name__ == "__main__":
    raise SystemExit(main())
