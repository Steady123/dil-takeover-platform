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

_PID_DEBUG_COLUMNS = (
    "dbg_error_angle", "dbg_p_term", "dbg_i_term",
    "dbg_d_term_raw", "dbg_d_term", "dbg_d_fade",
    "dbg_ff_vel_term", "dbg_ff_friction_term",
    "dbg_raw_output", "dbg_clamped_output",
    "dbg_integral_error", "dbg_is_saturated",
    "dbg_rate_limited", "dbg_zero_cross_fired",
    "dbg_cond_int_active",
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

    has_debug = any(col in data["_present_columns"] for col in _PID_DEBUG_COLUMNS)
    if not has_debug:
        print("WARNING: No PID dbg_* columns found.")
        print("Ensure AUTOMATED_DRIVING was active.")
        return 0

    t = data["times"]
    state_blocks = _compute_state_blocks(t, data["states"])
    fault_active_blocks = _compute_fault_active_blocks(data)

    # --- 6 Panels with side column for phase portrait ---
    fig = plt.figure(figsize=(18, 22))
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

    # Right column: phase portrait alongside Panel 1 (angle); others invisible
    ax_phase = fig.add_subplot(gs[0, 1])
    for _r in range(1, 6):
        fig.add_subplot(gs[_r, 1]).set_visible(False)

    axes = [ax_angle, ax_vel, ax_pid, ax_dterm, ax_integral, ax_pipeline]

    # Hide x-tick labels on all time panels except the last
    for ax in axes[:-1]:
        plt.setp(ax.get_xticklabels(), visible=False)

    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title('PidAngleController - Debug Analysis')

    for ax in axes:
        _apply_state_background(ax, state_blocks)
        _apply_fault_active_spans(ax, fault_active_blocks)

    # =============================================================
    # Panel 1: steering angle tracking + PID error
    # =============================================================
    ax_angle.plot(t, data["sim_angles"], 'b--', label='Sim Effective Target', alpha=0.7, lw=1.5)
    if _has_finite_nonzero_series(data["fault_original_target_deg"]):
        ax_angle.plot(t, data["fault_original_target_deg"], color='#7f8c8d',
                      lw=1.0, linestyle=':', alpha=0.8,
                      label='Fault original target')
    if _has_finite_nonzero_series(data["fault_faulty_target_deg"]):
        ax_angle.plot(t, data["fault_faulty_target_deg"], color=FAULT_ACTIVE_COLOR,
                      lw=1.4, linestyle=':', alpha=0.9,
                      label='Faulty target')
    ax_angle.plot(t, data["real_angles"], 'k-', label='Physical Wheel', lw=2)
    ax_angle.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax_angle.set_ylabel('Angle (deg)', fontweight='bold')
    ax_angle.legend(loc='upper left', fontsize=8)
    ax_angle.grid(True, alpha=0.3)

    ax_err = ax_angle.twinx()
    ax_err.plot(t, data["dbg_error_angle"], color='red', lw=1, alpha=0.5,
                label='Error (deg)')
    ax_err.fill_between(t, data["dbg_error_angle"], alpha=0.06, color='red')
    ax_err.set_ylabel('Error (deg)', color='red', fontweight='bold')
    ax_err.legend(loc='upper right', fontsize=8)

    # Phase portrait in the right side panel
    _render_phase_portrait(ax_phase, t, data["dbg_error_angle"], data["states"])

    # =============================================================
    # Panel 2: wheel velocity + acceleration
    # =============================================================
    ax_vel.plot(t, data["sim_velocities"], 'b--', label='Effective Target Vel', alpha=0.7, lw=1.5)
    ax_vel.plot(t, data["real_velocities"], color='darkorange', lw=2,
                label='Wheel Vel (deg/s)')
    ax_vel.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax_vel.set_ylabel('Velocity (deg/s)', fontweight='bold')
    ax_vel.legend(loc='upper left', fontsize=8)
    ax_vel.grid(True, alpha=0.3)

    ax_accel = ax_vel.twinx()
    ax_accel.plot(t, data["real_accels"], color='#9b59b6', lw=1, alpha=0.4,
                  label='Wheel Accel (deg/s²)')
    ax_accel.set_ylabel('Accel (deg/s²)', color='#9b59b6', fontweight='bold')
    ax_accel.legend(loc='upper right', fontsize=8)

    # =============================================================
    # Panel 3: PID decomposition
    # =============================================================
    ax_pid.plot(t, data["dbg_p_term"], color='#2ecc71', lw=1.5,
                label='P', alpha=0.9)
    ax_pid.plot(t, data["dbg_i_term"], color='#e67e22', lw=1.5,
                label='I', alpha=0.9)
    ax_pid.plot(t, data["dbg_d_term"], color='#3498db', lw=1.5,
                label='D (faded)', alpha=0.9)
    ax_pid.plot(t, data["dbg_ff_vel_term"], color='#9b59b6', lw=1,
                linestyle=':', label='FF_vel', alpha=0.7)
    ax_pid.plot(t, data["dbg_ff_friction_term"], color='#e74c3c', lw=1,
                linestyle=':', label='FF_friction', alpha=0.7)
    ax_pid.plot(t, data["dbg_clamped_output"], color='black', lw=2.0,
                label='raw strategy output (clamped)', alpha=0.85)
    ax_pid.plot(t, data["torques"], color='#2c3e50', lw=1.4,
                linestyle='--', label='final ffb_constant_force', alpha=0.9)
    ax_pid.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax_pid.fill_between(t, data["dbg_p_term"], alpha=0.06, color='#2ecc71')
    ax_pid.set_ylabel('FFB command/counts', fontweight='bold')
    ax_pid.legend(loc='upper left', ncol=3, fontsize=8)
    ax_pid.grid(True, alpha=0.3)

    # =============================================================
    # Panel 4: D-Term Detail (raw vs. faded + fade factor)
    # =============================================================
    ax_dterm.plot(t, data["dbg_d_term_raw"], color='lightcoral', lw=1.2,
                  alpha=0.6, label='D_raw (before fade)')
    ax_dterm.plot(t, data["dbg_d_term"], color='#3498db', lw=2,
                  label='D (after fade)', alpha=0.9)
    ax_dterm.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax_dterm.set_ylabel('D-Term (FFB counts)', fontweight='bold')
    ax_dterm.legend(loc='upper left', fontsize=8)
    ax_dterm.grid(True, alpha=0.3)

    ax_fade = ax_dterm.twinx()
    ax_fade.plot(t, data["dbg_d_fade"], color='#f39c12', lw=1.2,
                 linestyle='--', label='d_fade (0-1)', alpha=0.7)
    ax_fade.set_ylim(-0.05, 1.15)
    ax_fade.set_ylabel('d_fade factor', color='#f39c12', fontweight='bold')
    ax_fade.legend(loc='upper right', fontsize=8)

    # =============================================================
    # Panel 5: Integral-Zustand
    # =============================================================
    ax_integral.plot(t, data["dbg_integral_error"], color='#e67e22', lw=2,
                     label='integral_error', alpha=0.9)
    ax_integral.fill_between(t, data["dbg_integral_error"], alpha=0.08, color='#e67e22')
    ax_integral.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax_integral.set_ylabel('Integral Error', color='#e67e22', fontweight='bold')
    ax_integral.legend(loc='upper left', fontsize=8)
    ax_integral.grid(True, alpha=0.3)

    # Cond-Int active/inactive als gruene/rote Baender (beide Zustaende)
    ci_active = _compute_bool_blocks(t, data["dbg_cond_int_active"])
    ci_inactive = _compute_bool_blocks(
        t, [not v for v in data["dbg_cond_int_active"]])
    for t_start, t_end in ci_active:
        ax_integral.axvspan(t_start, t_end, color='#2ecc71', alpha=0.06, lw=0)
    for t_start, t_end in ci_inactive:
        ax_integral.axvspan(t_start, t_end, color='#e74c3c', alpha=0.10, lw=0)

    # Zero-Cross als vertikale Linien (ueber gesamte y-Range sichtbar)
    zc_added = False
    for i in range(len(t)):
        if data["dbg_zero_cross_fired"][i]:
            label = 'Zero-Cross Reset' if not zc_added else None
            ax_integral.axvline(
                t[i], color='red', lw=1, linestyle=':', alpha=0.7, label=label,
            )
            zc_added = True

    # Legende (dummy patches fuer die Baender)
    from matplotlib.patches import Patch as _IntPatch
    int_handles, int_labels = ax_integral.get_legend_handles_labels()
    int_handles.extend([
        _IntPatch(color='#2ecc71', alpha=0.2, label='cond_int active'),
        _IntPatch(color='#e74c3c', alpha=0.3, label='cond_int off'),
    ])
    int_labels.extend(['cond_int active', 'cond_int off'])
    ax_integral.legend(handles=int_handles, labels=int_labels,
                       loc='upper left', fontsize=8)

    # =============================================================
    # Panel 6: Output Pipeline (raw -> clamped)
    # =============================================================
    ax_pipeline.plot(t, data["dbg_raw_output"], color='lightcoral', lw=1,
                     alpha=0.5, label='raw strategy output')
    ax_pipeline.plot(t, data["dbg_clamped_output"], color='black', lw=2,
                     label='strategy output after clamp', alpha=0.9)
    ax_pipeline.plot(t, data["torques"], color='#2c3e50', lw=1.5,
                     linestyle='--', label='final ffb_constant_force', alpha=0.9)
    ax_pipeline.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax_pipeline.set_ylabel('FFB command/counts', fontweight='bold')
    ax_pipeline.set_xlabel('Time (s)', fontweight='bold')
    ax_pipeline.legend(loc='upper left', fontsize=8)
    ax_pipeline.grid(True, alpha=0.3)

    # Rate-Limit Phasen hervorheben
    rl_blocks = _compute_bool_blocks(t, data["dbg_rate_limited"])
    for t_start, t_end in rl_blocks:
        ax_pipeline.axvspan(t_start, t_end, color='#e74c3c', alpha=0.15)

    # Saturation Phasen hervorheben
    sat_blocks = _compute_bool_blocks(t, data["dbg_is_saturated"])
    for t_start, t_end in sat_blocks:
        ax_pipeline.axvspan(t_start, t_end, color='#f39c12', alpha=0.12)
    for t_start, t_end in _compute_bool_blocks(t, data["blend_is_blending"]):
        ax_pipeline.axvspan(t_start, t_end, color='#3498db', alpha=0.10)

    # =============================================================
    # Parameter-Textbox
    # =============================================================
    param_text = _extract_stats(data)
    if param_text:
        fig.text(
            0.96, 0.55, param_text,
            transform=fig.transFigure,
            fontsize=7, fontfamily='monospace',
            verticalalignment='center', horizontalalignment='right',
            bbox=dict(boxstyle='round,pad=0.5', facecolor='#f0f0f0',
                      edgecolor='#cccccc', alpha=0.9),
        )

    # =============================================================
    # Global Legend
    # =============================================================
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
# Statistik-Extraktion
# =================================================================

def _extract_stats(data: dict) -> str:
    """Extrahiert Regler-Statistiken aus den geloggten Werten."""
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

# Local _compute_state_blocks/_compute_bool_blocks/_apply_state_background/
# _safe_float now live in tools.plots._common (imported at module top).


# =================================================================
# Phase-portrait inset (error vs. error_dot)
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


def _render_phase_portrait(ax, times: list, errors: list,
                           states: list) -> None:
    """Render error versus error-rate phase portrait for AUTO samples."""
    if len(times) < 3 or len(errors) < 3:
        ax.set_visible(False)
        return

    auto_t: list = []
    auto_e: list = []
    for t_i, e_i, s_i in zip(times, errors, states):
        if s_i == "AUTOMATED_DRIVING":
            auto_t.append(t_i)
            auto_e.append(e_i)

    if len(auto_t) < 3:
        auto_t, auto_e = list(times), list(errors)
        if len(auto_t) < 3:
            ax.set_visible(False)
            return

    de_dt = _compute_error_dot(auto_t, auto_e)

    # Density scatter instead of a connected line: with thousands of
    # noisy samples a line collapses into unreadable spaghetti, while
    # translucent dots reveal where the error/error-rate mass sits.
    ax.scatter(auto_e, de_dt, s=3, color='#444', alpha=0.18,
               edgecolors='none', rasterized=True)
    ax.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    ax.axvline(0, color='gray', linewidth=0.5, linestyle='--')
    ax.set_xlabel('err (deg)', fontsize=8)
    ax.set_ylabel('deg/dt (deg/s)', fontsize=8)
    ax.set_title('Phase portrait (AUTO frames)', fontsize=9)
    ax.tick_params(axis='both', labelsize=7)
    ax.grid(True, alpha=0.3)


# =================================================================
# Saturation summary panel (badge + thin boolean strip)
# =================================================================

def _saturation_badge_color(percent: float) -> str:
    """Ampel-Farbe fuer einen Saturations-/Rate-Limit-Prozentsatz."""
    if percent < 5.0:
        return '#2ecc71'   # green -- healthy
    if percent < 20.0:
        return '#f39c12'   # amber -- watch
    return '#e74c3c'       # red   -- under-tuned


def _render_saturation_summary(ax, times: list,
                               sat_flags: list, rl_flags: list) -> None:
    """Render Panel 7 as a %-badge summary plus a thin boolean strip."""
    total = len(times)
    sat_count = sum(sat_flags)
    rl_count = sum(rl_flags)
    sat_pct = (100.0 * sat_count / total) if total else 0.0
    rl_pct = (100.0 * rl_count / total) if total else 0.0

    ax.set_xlim(times[0] if times else 0.0, times[-1] if times else 1.0)
    ax.set_ylim(-0.05, 1.30)
    ax.set_yticks([])
    ax.set_ylabel('Saturation', fontweight='bold')
    ax.set_xlabel('Time (s)', fontweight='bold', fontsize=12)
    ax.grid(True, axis='x', alpha=0.3)

    # Boolean strip along the bottom 25 % of the panel so the "where" is
    # still inspectable. Each flag lives in its own horizontal lane.
    def _draw_flag_blocks(flags, ymin, ymax, color):
        block_start = None
        for i, flag in enumerate(flags):
            if flag and block_start is None:
                block_start = i
            elif not flag and block_start is not None:
                ax.axvspan(
                    times[block_start], times[i],
                    ymin=ymin, ymax=ymax,
                    color=color, alpha=0.9, lw=0,
                )
                block_start = None

        if block_start is not None:
            ax.axvspan(
                times[block_start], times[len(flags) - 1],
                ymin=ymin, ymax=ymax,
                color=color, alpha=0.9, lw=0,
            )

    if times:
        _draw_flag_blocks(sat_flags, 0.00, 0.12, '#f39c12')
        _draw_flag_blocks(rl_flags, 0.13, 0.25, '#e74c3c')
    ax.text(0.01, 0.05, 'sat', transform=ax.transAxes,
            fontsize=7, color='#7a5200', va='bottom')
    ax.text(0.01, 0.18, 'r-lim', transform=ax.transAxes,
            fontsize=7, color='#7a1b1b', va='bottom')

    # Badges (large, monospace, colour-coded).
    sat_color = _saturation_badge_color(sat_pct)
    rl_color = _saturation_badge_color(rl_pct)
    ax.text(
        0.25, 0.70, f'Saturated\n{sat_pct:5.1f} %',
        transform=ax.transAxes, fontsize=13, fontfamily='monospace',
        ha='center', va='center', fontweight='bold',
        bbox=dict(boxstyle='round,pad=0.5', facecolor=sat_color,
                  edgecolor='#333333', alpha=0.85),
    )
    ax.text(
        0.60, 0.70, f'Rate-Limited\n{rl_pct:5.1f} %',
        transform=ax.transAxes, fontsize=13, fontfamily='monospace',
        ha='center', va='center', fontweight='bold',
        bbox=dict(boxstyle='round,pad=0.5', facecolor=rl_color,
                  edgecolor='#333333', alpha=0.85),
    )
    ax.text(
        0.88, 0.70,
        'green <5 %\namber <20 %\nred >=20 %',
        transform=ax.transAxes, fontsize=6, fontfamily='monospace',
        ha='center', va='center',
        bbox=dict(boxstyle='round,pad=0.3', facecolor='#f0f0f0',
                  edgecolor='#cccccc', alpha=0.8),
    )



if __name__ == "__main__":
    raise SystemExit(main())
