"""General telemetry dashboard for one run.

Usage: ``python tools/plots/plot_general_view.py [RUN_DIR|CSV] [--out out.png]``.
Panels show angle tracking, error, velocity, force feedback, pedals, events,
and lateral dynamics when those columns are present.
"""
import argparse
import math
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
    load_profile_snapshot as _load_profile_snapshot,
    plot_hist_with_stats,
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
            "plot_general_view: no active frames in telemetry CSV "
            "(file is empty or only INIT/IDLE rows remain after filtering); "
            "nothing to plot.",
            file=sys.stderr,
        )
        return 0

    fig = build_figure(data, profile=_load_profile_snapshot(filepath))

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.out, dpi=120)
        plt.close(fig)
        print(f"plot_general_view: wrote {args.out}")
    else:
        interactive_show(fig)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Plot a full telemetry run. With no PATH argument the most "
            "recently modified runs/*/telemetry.csv is used."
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
# Figure
# =================================================================

def build_figure(data: dict, *, profile: dict | None = None) -> plt.Figure:
    """Render the overview dashboard and return the figure.

    Args:
        data: Telemetry columns from ``_read_csv``, with at least one row.
        profile: Parsed ``profile.json`` for the summary box, if there is one.
    """
    t = data["times"]
    state_blocks = _compute_state_blocks(t, data["states"])
    soft_blocks = _compute_soft_blocks(t, data["takeover_levels"])
    hard_takeover_events = _compute_hard_takeover_events(data)
    fault_active_blocks = _compute_fault_active_blocks(data)

    # Keep the lateral panel optional so old telemetry CSVs still open.
    has_lateral = any(v != 0.0 for v in data["vehicle_ay"])
    fig, time_axes, ax_hist = _make_axes(has_lateral)
    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title('Steer-by-Wire Telemetry Analysis')

    for ax in time_axes.values():
        _apply_state_background(ax, state_blocks, alpha=0.15)
        _apply_soft_highlight(ax, soft_blocks)
        _apply_takeover_lines(ax, hard_takeover_events)
        _apply_fault_active_spans(ax, fault_active_blocks)

    _panel_angle(time_axes["angle"], data)
    _panel_error(time_axes["error"], ax_hist, data, state_blocks)
    _panel_velocity(time_axes["velocity"], data)
    _panel_torque(time_axes["torque"], data, hard_takeover_events)
    _panel_pedals(time_axes["pedals"], data)
    if has_lateral:
        _panel_lateral(time_axes["lateral"], data)
    _panel_events(time_axes["events"], data)

    legend_patches = [
        Patch(color=c, alpha=0.4, label=s)
        for s, c in STATE_COLORS.items() if s not in INACTIVE_STATES
    ]
    legend_patches.append(Patch(color='#ffd166', alpha=0.4, label='SOFT_ACCEL Phase'))
    legend_patches.append(Patch(color='#3498db', alpha=0.10, label='BLENDING'))
    if fault_active_blocks:
        legend_patches.append(Patch(color=FAULT_ACTIVE_COLOR, alpha=0.25, label=FAULT_ACTIVE_LABEL))
    _apply_standard_figure_layout(
        fig,
        title='Steer-by-Wire Dynamics & State Phases',
        legend_handles=legend_patches,
    )
    _render_profile_summary_box(fig, profile, data)
    return fig


def _make_axes(has_lateral: bool) -> tuple[plt.Figure, dict, plt.Axes]:
    """Return the figure, the time axes by panel name (top to bottom) and the histogram axes."""
    height_ratios = {"angle": 2.5, "error": 1.5, "velocity": 2, "torque": 2, "pedals": 2}
    if has_lateral:
        height_ratios["lateral"] = 1.5
    height_ratios["events"] = 1.5

    fig = plt.figure(figsize=(16, 18 if has_lateral else 16))
    gs = fig.add_gridspec(
        len(height_ratios), 2,
        height_ratios=list(height_ratios.values()),
        width_ratios=[3, 1],
    )
    time_axes: dict = {}
    for row, name in enumerate(height_ratios):
        # All panels share the time axis of the first one.
        time_axes[name] = fig.add_subplot(gs[row, 0], sharex=time_axes.get("angle"))
        if name != "events":
            # Only the last panel shows the time labels.
            plt.setp(time_axes[name].get_xticklabels(), visible=False)

    # The right column is empty except for the histogram next to the error panel.
    ax_hist = fig.add_subplot(gs[1, 1])
    return fig, time_axes, ax_hist


# =================================================================
# Panels
# =================================================================

def _differs(a: list[float], b: list[float]) -> bool:
    """Return whether two signals differ by more than floating-point rounding noise.

    Effective and filtered CM signals are identical when the target mode is
    FULL_RANGE; for NO_MOVEMENT / MINOR_MOVEMENT they diverge and get an extra line.
    """
    return any(
        not math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-6)
        for x, y in zip(a, b)
    )


def _panel_angle(ax, data: dict) -> None:
    """Steering angle: simulator targets, fault targets and wheel."""
    t = data["times"]
    if data["sim_angles_raw"] != data["sim_angles"]:
        ax.plot(t, data["sim_angles_raw"], color='lightcoral', lw=1,
                alpha=0.35, label='Sim Target (raw CM)')
    ax.plot(t, data["sim_angles"], 'b--', label='Sim Target (filtered, CM)', alpha=0.8, lw=2)
    if _differs(data["effective_angles"], data["sim_angles"]):
        ax.plot(t, data["effective_angles"], color='darkorange', lw=2,
                linestyle='-.', alpha=0.9, label='Sim Target (effective/limited)')
    if _has_finite_nonzero_series(data["fault_original_target_deg"]):
        ax.plot(t, data["fault_original_target_deg"], color='#7f8c8d',
                lw=1.0, linestyle=':', alpha=0.8,
                label='Fault original target')
    if _has_finite_nonzero_series(data["fault_faulty_target_deg"]):
        ax.plot(t, data["fault_faulty_target_deg"], color=FAULT_ACTIVE_COLOR,
                lw=1.4, linestyle=':', alpha=0.9,
                label='Faulty target')
    ax.plot(t, data["real_angles"], 'k-', label='Physical Wheel', lw=2)
    ax.set_ylabel('Angle (deg)', fontweight='bold')
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True)


def _panel_error(ax, ax_hist, data: dict, state_blocks: list) -> None:
    """Tracking error over time, with its histogram in ``ax_hist``."""
    t = data["times"]
    # Error is measured against the *effective* setpoint (the value the PID
    # actually tracks after SteeringTargetMode clamping), not the raw CM angle.
    # This gives correct error numbers for NO_MOVEMENT (setpoint=0) and
    # MINOR_MOVEMENT (setpoint=clamped value).
    errors = [s - r for s, r in zip(data["effective_angles"], data["real_angles"])]
    _plot_state_aware_error(ax, t, errors, state_blocks)
    ax.fill_between(t, errors, alpha=0.10, color='purple')
    ax.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax.set_ylabel('Error to eff. target (deg)', color='purple', fontweight='bold')
    ax.legend(loc='upper right', fontsize=8)
    ax.grid(True)
    _render_error_histogram(ax_hist, errors, data["states"])


def _panel_velocity(ax, data: dict) -> None:
    """Steering speed: targets and wheel."""
    t = data["times"]
    if data["sim_velocity_raw"] != data["sim_velocity"]:
        ax.plot(t, data["sim_velocity_raw"], color='lightcoral', lw=1,
                alpha=0.35, label='Target Vel (raw CM)')
    ax.plot(t, data["sim_velocity"], 'b--', label='Target Vel (filtered, CM)', alpha=0.8, lw=1.5)
    if _differs(data["effective_velocity"], data["sim_velocity"]):
        ax.plot(t, data["effective_velocity"], color='#2ca02c', lw=2,
                linestyle='-.', alpha=0.9, label='Target Vel (effective/limited)')
    ax.plot(t, data["velocities"], color='darkorange', label='Real Vel', lw=2)
    ax.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax.set_ylabel('Velocity (deg/s)', fontweight='bold')
    ax.legend(loc='upper right', fontsize=8)
    ax.grid(True)


def _panel_torque(ax, data: dict, hard_takeover_events: list[tuple]) -> None:
    """Force-feedback command with takeover reasons and blending phases."""
    t = data["times"]
    ax.plot(t, data["torques"], 'g-', label='Final ffb_constant_force', lw=2)
    ax.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax.set_ylabel('FFB command (counts)', fontweight='bold')
    # Lower-right keeps the legend clear of the TAKEOVER annotations,
    # which are always pinned near the top of this panel.
    ax.legend(loc='lower right', fontsize=8)
    ax.grid(True)

    # Annotate hard takeover events above the panel so the labels never
    # cover the legend or the torque trace itself.
    t_span = max(t[-1] - t[0], 1e-9)
    for t_event, reason in hard_takeover_events:
        ax.axvline(t_event, color='red', lw=1.2, linestyle=':', alpha=0.9)
        ha = 'left' if (t_event - t[0]) / t_span <= 0.5 else 'right'
        ax.annotate(
            f'TAKEOVER: {reason}',
            xy=(t_event, 1.0), xycoords=('data', 'axes fraction'),
            xytext=(2 if ha == 'left' else -2, 3),
            textcoords='offset points',
            ha=ha, va='bottom',
            color='red', fontweight='bold', fontsize=8,
            bbox=dict(facecolor='white', alpha=0.8, edgecolor='red'),
        )
    for t_start, t_end in _compute_bool_blocks(t, data["blend_is_blending"]):
        ax.axvspan(t_start, t_end, color='#3498db', alpha=0.10, lw=0)


def _panel_pedals(ax, data: dict) -> None:
    """Pedals and soft acceleration."""
    t = data["times"]
    ax.plot(t, data["pedal_gas"], color='#2ecc71', label='Accelerator', lw=2)
    ax.plot(t, data["pedal_brake"], color='#e74c3c', label='Brake', lw=2)
    ax.plot(t, data["soft_intensities"], color='#f39c12', label='Soft-Accel Intensity',
            lw=1.5, linestyle='--', alpha=0.8)
    ax.fill_between(t, data["soft_intensities"], alpha=0.10, color='#f39c12')

    if any(v > 0.0 for v in data["accel_overrides"]):
        ax.plot(t, data["accel_overrides"], color='#9b59b6', label='sim_accel_override',
                lw=1.5, linestyle=':', alpha=0.7)

    ax.set_ylim(-0.05, 1.10)
    ax.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax.axhline(1, color='gray', linewidth=0.5, linestyle='--', alpha=0.5)
    ax.set_ylabel('Pedal / Intensity (0-1)', fontweight='bold')
    ax.legend(loc='upper left', ncol=2, fontsize=9)
    ax.grid(True)


def _panel_lateral(ax, data: dict) -> None:
    """Lateral acceleration and yaw rate."""
    t = data["times"]
    ax_yaw = ax.twinx()

    lines = ax.plot(t, data["vehicle_ay"], color='#e74c3c', lw=2,
                    label='Lateral Accel (m/s²)', alpha=0.9)
    ax.fill_between(t, data["vehicle_ay"], alpha=0.10, color='#e74c3c')
    ax.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax.set_ylabel('Lateral Accel (m/s²)', color='#e74c3c', fontweight='bold')

    lines += ax_yaw.plot(t, data["yaw_rates"], color='#3498db', lw=1.5,
                         linestyle='--', label='Yaw Rate (deg/s)', alpha=0.7)
    ax_yaw.set_ylabel('Yaw Rate (deg/s)', color='#3498db', fontweight='bold')

    # One legend for both y-axes.
    ax.legend(lines, [line.get_label() for line in lines], loc='upper left', fontsize=9)
    ax.grid(True)


def _panel_events(ax, data: dict) -> None:
    """Re-engage progress, safety faults, rejected re-engages and the fault ramp."""
    t = data["times"]
    ax.plot(t, data["re_engage_progress"], color='#6a5acd', label='Re-Engage Progress',
            lw=2, alpha=0.9)
    ax.fill_between(t, data["re_engage_progress"], alpha=0.15, color='#6a5acd')
    ax.plot(t, data["safety_faults"], color='#e63946', label='Safety Fault',
            lw=1.5, linestyle='-', alpha=0.8)

    if data.get("_has_fault_steering"):
        ax_fault = ax.twinx()
        ax_fault.plot(t, data["fault_progress"], color=FAULT_ACTIVE_COLOR,
                      label='Fault progress', lw=1.2, linestyle=':', alpha=0.8)
        ax_fault.step(t, data["fault_active"], color=FAULT_ACTIVE_COLOR,
                      label='Fault active', lw=1.0, linestyle='--', alpha=0.7,
                      where='post')
        ax_fault.set_ylim(-0.05, 1.10)
        ax_fault.set_ylabel('Fault progress / active', color=FAULT_ACTIVE_COLOR, fontweight='bold')
        ax_fault.tick_params(axis='y', labelcolor=FAULT_ACTIVE_COLOR)
        ax_fault.legend(loc='upper right', fontsize=8)

    for t_event, reason in _compute_safety_events(data):
        _annotate_event(ax, t_event, f'⚠ {reason}', y=1.0, y_text=0.8, color='#e63946')
    for t_event, reason in _compute_rejection_events(data):
        _annotate_event(ax, t_event, f'✗ {reason}', y=0.0, y_text=0.3, color='#6a5acd')

    ax.set_ylim(-0.05, 1.10)
    ax.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax.axhline(1, color='gray', linewidth=0.5, linestyle='--', alpha=0.5)
    ax.set_ylabel('Events (0-1)', fontweight='bold')
    ax.set_xlabel('Time (s)', fontweight='bold', fontsize=12)
    ax.legend(loc='upper left', ncol=2, fontsize=9)
    ax.grid(True)


def _annotate_event(ax, t_event: float, text: str, *, y: float, y_text: float, color: str) -> None:
    """Label an event at height ``y`` with a boxed text and an arrow."""
    ax.annotate(
        text,
        xy=(t_event, y),
        xytext=(t_event + 0.2, y_text),
        color=color, fontweight='bold', fontsize=8,
        bbox=dict(facecolor='white', alpha=0.8, edgecolor=color),
        arrowprops=dict(arrowstyle='->', color=color, lw=1.2),
    )


# =================================================================
# CSV Reader
# =================================================================

_SCHEMA = TelemetrySchema(
    tool_name="plot_general_view",
    include_fault_steering=True,
    required_columns=(
        COL.TIME, COL.STATE, COL.SIM_TARGET_ANGLE, COL.SIM_TARGET_VELOCITY,
        COL.REAL_WHEEL_ANGLE, COL.REAL_WHEEL_VELOCITY,
        (COL.FFB_CONSTANT_FORCE, LEGACY_FFB_CONSTANT_FORCE),
    ),
    columns=(
        ColumnSpec("sim_angles", (COL.SIM_TARGET_ANGLE,)),
        ColumnSpec("sim_angles_raw", (COL.SIM_TARGET_ANGLE_RAW, COL.SIM_TARGET_ANGLE)),
        # effective_target_angle is the actual PID setpoint after
        # SteeringTargetMode clamping (NO_MOVEMENT→0, MINOR_MOVEMENT→clamped).
        # Fall back to the filtered angle for older CSVs that pre-date this column.
        ColumnSpec(
            "effective_angles",
            (COL.SIM_EFFECTIVE_TARGET_ANGLE, COL.SIM_TARGET_ANGLE),
        ),
        ColumnSpec("sim_velocity", (COL.SIM_TARGET_VELOCITY,)),
        ColumnSpec(
            "sim_velocity_raw",
            (COL.SIM_TARGET_VELOCITY_RAW, COL.SIM_TARGET_VELOCITY),
        ),
        # Same fallback pattern for the effective velocity column.
        ColumnSpec(
            "effective_velocity",
            (COL.SIM_EFFECTIVE_TARGET_VELOCITY, COL.SIM_TARGET_VELOCITY),
        ),
        ColumnSpec("real_angles", (COL.REAL_WHEEL_ANGLE,)),
        ColumnSpec("velocities", (COL.REAL_WHEEL_VELOCITY,)),
        ColumnSpec("torques", (COL.FFB_CONSTANT_FORCE, LEGACY_FFB_CONSTANT_FORCE)),
        ColumnSpec("takeovers", (COL.TAKEOVER_FLAG,), kind="int"),
        ColumnSpec("takeover_reasons", (COL.TAKEOVER_REASON,), kind="str"),
        ColumnSpec("takeover_levels", (COL.TAKEOVER_LEVEL,), kind="str"),
        ColumnSpec("pedal_gas", (COL.PEDAL_ACCELERATOR,)),
        ColumnSpec("pedal_brake", (COL.PEDAL_BRAKE,)),
        ColumnSpec("soft_intensities", (COL.SOFT_ACCEL_INTENSITY,)),
        ColumnSpec("accel_overrides", (COL.SIM_ACCEL_OVERRIDE,)),
        ColumnSpec("blend_is_blending", (COL.BLEND_IS_BLENDING,), kind="int"),
        ColumnSpec("re_engage_progress", (COL.RE_ENGAGE_PROGRESS,)),
        ColumnSpec("re_engage_rejections", (COL.RE_ENGAGE_REJECTION,), kind="str"),
        ColumnSpec("safety_faults", (COL.SAFETY_FAULT,), kind="int"),
        ColumnSpec("safety_reasons", (COL.SAFETY_REASON,), kind="str"),
        # Phase H: lateral dynamics with fallback for older CSV files.
        ColumnSpec("vehicle_ay", (COL.SIM_VEHICLE_AY,)),
        ColumnSpec("yaw_rates", (COL.SIM_YAW_RATE,)),
    ),
)


def _read_csv(filepath: str) -> dict | None:
    """Read the telemetry CSV and return every column as a dict of lists."""
    return load_telemetry(filepath, _SCHEMA)


# =================================================================
# Block/Event Computation
# =================================================================

# _compute_state_blocks is imported from tools.plots._common.


def _compute_hard_takeover_events(data: dict) -> list[tuple]:
    """Find all hard-takeover entry points (rising edge)."""
    events = []
    takeovers = data["takeovers"]
    for i, (flag, reason) in enumerate(zip(takeovers, data["takeover_reasons"])):
        if flag == 1 and (i == 0 or takeovers[i - 1] == 0):
            events.append((data["times"][i], reason))
    return events


def _compute_soft_blocks(times: list, levels: list) -> list[tuple]:
    """Compute SOFT_ACCEL phase blocks."""
    blocks = []
    in_soft = False
    soft_start = 0.0
    for i, lvl in enumerate(levels):
        if lvl == "SOFT_ACCEL" and not in_soft:
            in_soft = True
            soft_start = times[i]
        elif lvl != "SOFT_ACCEL" and in_soft:
            in_soft = False
            blocks.append((soft_start, times[i]))
    if in_soft:
        blocks.append((soft_start, times[-1]))
    return blocks


def _compute_safety_events(data: dict) -> list[tuple]:
    """Findet alle Safety-Fault-Einstiegspunkte (steigende Flanke)."""
    events = []
    faults = data["safety_faults"]
    for i in range(len(faults)):
        if faults[i] == 1 and (i == 0 or faults[i - 1] == 0):
            events.append((data["times"][i], data["safety_reasons"][i]))
    return events


def _compute_rejection_events(data: dict) -> list[tuple]:
    """Findet alle Re-Engage-Rejection-Events (Wechsel von NONE zu einem Grund)."""
    events = []
    rejections = data["re_engage_rejections"]
    for i in range(len(rejections)):
        if rejections[i] != "NONE" and (i == 0 or rejections[i - 1] == "NONE"):
            events.append((data["times"][i], rejections[i]))
    return events


# =================================================================
# Plot Helpers
# =================================================================

def _apply_soft_highlight(ax, soft_blocks: list) -> None:
    """Zeichnet SOFT_ACCEL Phasen als gelbes Overlay."""
    for t_start, t_end in soft_blocks:
        ax.axvspan(t_start, t_end, color='#ffd166', alpha=0.25, lw=0)


def _apply_takeover_lines(ax, hard_events: list) -> None:
    """Zeichnet vertikale Linien bei Hard-Takeover-Events."""
    for t_event, _ in hard_events:
        ax.axvline(x=t_event, color='red', linestyle=':', linewidth=1.5, alpha=0.7)


# =================================================================
# RunProfile snapshot loader & summary box
# =================================================================

# _load_profile_snapshot is imported from tools.plots._common.


def _profile_summary_lines(profile: dict, data: dict | None = None) -> list[str]:
    """Return short text lines summarising the run profile for the PNG."""
    def _get(path: str, default: str = "?"):
        cur = profile
        for key in path.split("."):
            if not isinstance(cur, dict):
                return default
            if key in cur:
                cur = cur[key]
                continue
            lowered = {k.lower(): k for k in cur}
            if key.lower() in lowered:
                cur = cur[lowered[key.lower()]]
                continue
            return default
        return cur

    def _ci_get(dct: dict, key: str, default=None):
        """Case-insensitive dict lookup."""
        if key in dct:
            return dct[key]
        lowered = {k.lower(): k for k in dct}
        match = lowered.get(key.lower())
        if match is None:
            return default
        return dct[match]

    def _find_section(candidate: str) -> dict | None:
        """Find a top-level profile section by key name."""
        if not isinstance(profile, dict):
            return None
        lowered = {k.lower(): k for k in profile}
        match = lowered.get(candidate.lower())
        if match is None:
            return None
        value = profile[match]
        if isinstance(value, dict):
            return value
        return None

    lines: list[str] = []
    if profile:
        lines = [
            "RunProfile",
            "=" * 22,
            f"  wheel:       {_get('wheel')}",
            f"  simulator:   {_get('simulator')}",
            f"  steering:    {_get('steering_model')}",
            f"  takeover:    {_get('takeover_strategy')}",
            f"  auto_ctrl:   {_get('auto_control_strategy')}",
            "",
            "--- STEERING_CONTROL ---",
            f"  kp={_get('pid.Kp')}  ki={_get('pid.Ki')}  kd={_get('pid.Kd')}",
            f"  target_mode: {_get('orchestrator.target_mode', _get('pid.target_mode'))}",
        ]

    model = str(_get("steering_model", "")).upper()
    feel_lines: list[str] = []

    if "SCHEDULED_STEERING_FEEL" in model:
        ssf = _find_section("scheduled_steering_feel")
        if isinstance(ssf, dict):
            feel_lines.append("--- SCHEDULED_STEERING_FEEL ---")
            field_order = [
                "spring_stiffness_low",
                "spring_stiffness_high",
                "damper_low",
                "damper_high",
                "friction_static",
                "friction_coulomb",
                "lateral_ff_gain",
                "total_max_force",
            ]
            for key in field_order:
                value = _ci_get(ssf, key, None)
                if value is not None:
                    feel_lines.append(f"  {key}: {value}")

    if feel_lines:
        lines.append("")
        lines.extend(feel_lines)

    fault_lines = _fault_steering_summary_lines(profile, data)
    if fault_lines:
        if lines:
            lines.append("")
        lines.extend(fault_lines)

    return lines


def _render_profile_summary_box(fig, profile: dict | None, data: dict | None = None) -> None:
    """Render a small top-right text box summarising the active profile."""
    has_fault_steering = bool(data and data.get("_has_fault_steering"))
    if not profile and not has_fault_steering:
        return
    lines = _profile_summary_lines(profile or {}, data)
    if not lines:
        return
    text = "\n".join(lines)
    fig.text(
        0.96, 0.55, text,
        transform=fig.transFigure,
        fontsize=7, fontfamily="monospace",
        verticalalignment="top", horizontalalignment="right",
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#f0f0f0",
                  edgecolor="#cccccc", alpha=0.9),
    )


# =================================================================
# Panel 2 helpers: state-aware trace + histogram inset
# =================================================================

# Alpha/linewidth per state for the tracking-error trace. Keys are the
# short state names produced by `raw_state.split('.')[-1]`.
_ERROR_STATE_STYLE = {
    "AUTOMATED_DRIVING": (0.90, 1.5),
    "RE_ENGAGING":       (0.50, 1.3),
    "MANUAL_DRIVING":    (0.20, 1.0),
    "DRIVER_OVERRIDE":   (0.20, 1.0),
    "INIT":              (0.10, 1.0),
    "IDLE":              (0.10, 1.0),
    "FAULT":             (0.10, 1.0),
}
_ERROR_STATE_DEFAULT = (0.35, 1.0)


def _plot_state_aware_error(ax, times: list, errors: list,
                            state_blocks: list) -> None:
    """Draw the tracking-error trace piecewise with per-state alpha."""
    if not times or not errors:
        return

    legend_added = False
    n = len(times)
    # Walk blocks in order; find the sample-range covered by each block.
    idx = 0
    for block_i, (state_name, t_start, t_end) in enumerate(state_blocks):
        # Advance idx to t_start.
        while idx < n and times[idx] < t_start:
            idx += 1
        start_idx = idx
        is_last_block = block_i == len(state_blocks) - 1
        if is_last_block:
            while idx < n and times[idx] <= t_end:
                idx += 1
        else:
            while idx < n and times[idx] < t_end:
                idx += 1
        end_idx = idx
        if end_idx <= start_idx:
            continue
        alpha, lw = _ERROR_STATE_STYLE.get(state_name, _ERROR_STATE_DEFAULT)
        label = "Tracking Error (alpha=state)" if not legend_added else None
        legend_added = True
        ax.plot(
            times[start_idx:end_idx], errors[start_idx:end_idx],
            color="purple", alpha=alpha, lw=lw, label=label,
        )


def _automated_errors(errors: list, states: list) -> list:
    """Return only the error samples recorded in AUTOMATED_DRIVING."""
    return [e for e, s in zip(errors, states) if s == "AUTOMATED_DRIVING"]


def _render_error_histogram(ax, errors: list, states: list) -> None:
    """Render the tracking-error histogram into ``ax`` (side panel)."""
    if not errors:
        return
    filtered = _automated_errors(errors, states)
    auto_filtered = bool(filtered)
    if not filtered:
        filtered = list(errors)
    if not filtered:
        return

    plot_hist_with_stats(
        ax, filtered,
        label="Error",
        units="\u00b0",
        percentiles=(50, 95, 99),
        color="purple",
        edgecolor="#4b0082",
        bins=30,
        show_zero_line=True,
    )

    # Re-apply the compact side-panel styling - the shared helper uses
    # the larger main-panel defaults intended for the dedicated scenario
    # figures.
    scope = "AUTO" if auto_filtered else "ALL"
    ax.set_title(f"Error histogram\n({scope}, eff. target)", fontsize=8,
                 fontweight="normal")
    ax.set_xlabel("error (\u00b0)", fontsize=8)
    ax.set_ylabel("count", fontsize=8)
    ax.tick_params(axis="both", labelsize=7)



if __name__ == "__main__":
    raise SystemExit(main())
