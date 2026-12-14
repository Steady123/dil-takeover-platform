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

    profile_snapshot = _load_profile_snapshot(filepath)

    # --- 1. Read the Data ---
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

    # --- 2. Derive extra signals ---
    # Error is measured against the *effective* setpoint (the value the PID
    # actually tracks after SteeringTargetMode clamping), not the raw CM angle.
    # This gives correct error numbers for NO_MOVEMENT (setpoint=0) and
    # MINOR_MOVEMENT (setpoint=clamped value).
    data["error_angles"] = [
        s - r for s, r in zip(data["effective_angles"], data["real_angles"])
    ]

    # Detect whether the effective signals differ from the filtered CM signals.
    # When target mode is FULL_RANGE they are identical; for NO_MOVEMENT /
    # MINOR_MOVEMENT they diverge, triggering the extra plot lines.
    # Use math.isclose to avoid spurious line additions caused by floating-point
    # rounding noise (rel_tol=1e-9, abs_tol=1e-6 deg covers sub-microdegree noise).
    has_effective_ang = any(
        not math.isclose(e, f, rel_tol=1e-9, abs_tol=1e-6)
        for e, f in zip(data["effective_angles"], data["sim_angles"])
    )
    has_effective_vel = any(
        not math.isclose(e, f, rel_tol=1e-9, abs_tol=1e-6)
        for e, f in zip(data["effective_velocity"], data["sim_velocity"])
    )

    state_blocks = _compute_state_blocks(data["times"], data["states"])
    hard_takeover_events = _compute_hard_takeover_events(data)
    soft_blocks = _compute_soft_blocks(data["times"], data["takeover_levels"])
    safety_events = _compute_safety_events(data)
    fault_active_blocks = _compute_fault_active_blocks(data)

    # Keep the lateral panel optional so old telemetry CSVs still open.
    has_lateral = any(v != 0.0 for v in data["vehicle_ay"])

    # --- 3. Setup the Plot Dashboard ---
    num_panels = 7 if has_lateral else 6
    ratios = [2.5, 1.5, 2, 2, 2, 1.5, 1.5] if has_lateral else [2.5, 1.5, 2, 2, 2, 1.5]

    fig = plt.figure(figsize=(16, 18 if has_lateral else 16))
    gs = fig.add_gridspec(
        num_panels, 2,
        height_ratios=ratios,
        width_ratios=[3, 1],
    )

    ax_angle  = fig.add_subplot(gs[0, 0])
    ax_error  = fig.add_subplot(gs[1, 0], sharex=ax_angle)
    ax_vel    = fig.add_subplot(gs[2, 0], sharex=ax_angle)
    ax_torque = fig.add_subplot(gs[3, 0], sharex=ax_angle)
    ax_pedals = fig.add_subplot(gs[4, 0], sharex=ax_angle)
    if has_lateral:
        ax_lateral = fig.add_subplot(gs[5, 0], sharex=ax_angle)
        ax_events  = fig.add_subplot(gs[6, 0], sharex=ax_angle)
    else:
        ax_lateral = None
        ax_events  = fig.add_subplot(gs[5, 0], sharex=ax_angle)

    # Right column: histogram alongside Panel 2 (error); all others invisible
    ax_hist = fig.add_subplot(gs[1, 1])
    for _r in [0] + list(range(2, num_panels)):
        fig.add_subplot(gs[_r, 1]).set_visible(False)

    if has_lateral:
        axes = [ax_angle, ax_error, ax_vel, ax_torque, ax_pedals, ax_lateral, ax_events]
    else:
        axes = [ax_angle, ax_error, ax_vel, ax_torque, ax_pedals, ax_events]

    # Hide x-tick labels on all time panels except the last
    for ax in axes[:-1]:
        plt.setp(ax.get_xticklabels(), visible=False)

    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title('Steer-by-Wire Telemetry Analysis')

    all_axes = axes

    # --- Helper for all panels ---
    def apply_all(ax):
        _apply_state_background(ax, state_blocks)
        _apply_soft_highlight(ax, soft_blocks)
        _apply_takeover_lines(ax, hard_takeover_events)
        _apply_fault_active_spans(ax, fault_active_blocks)

    for ax in all_axes:
        apply_all(ax)

    t = data["times"]

    # --- Panel 1: Angle ---
    has_raw_ang = any(
        r != f for r, f in zip(data["sim_angles_raw"], data["sim_angles"])
    )
    if has_raw_ang:
        ax_angle.plot(t, data["sim_angles_raw"], color='lightcoral', lw=1,
                      alpha=0.35, label='Sim Target (raw CM)')
    ax_angle.plot(t, data["sim_angles"], 'b--', label='Sim Target (filtered, CM)', alpha=0.8, lw=2)
    if has_effective_ang:
        ax_angle.plot(t, data["effective_angles"], color='darkorange', lw=2,
                      linestyle='-.', alpha=0.9, label='Sim Target (effective/limited)')
    if _has_finite_nonzero_series(data["fault_original_target_deg"]):
        ax_angle.plot(t, data["fault_original_target_deg"], color='#7f8c8d',
                      lw=1.0, linestyle=':', alpha=0.8,
                      label='Fault original target')
    if _has_finite_nonzero_series(data["fault_faulty_target_deg"]):
        ax_angle.plot(t, data["fault_faulty_target_deg"], color=FAULT_ACTIVE_COLOR,
                      lw=1.4, linestyle=':', alpha=0.9,
                      label='Faulty target')
    ax_angle.plot(t, data["real_angles"], 'k-', label='Physical Wheel', lw=2)
    ax_angle.set_ylabel('Angle (deg)', fontweight='bold')
    ax_angle.legend(loc='upper left', fontsize=8)
    ax_angle.grid(True)

    # --- Panel 2: Tracking Error (state-aware alpha + histogram inset) ---
    # Error = effective_target_angle - real_angle.
    _plot_state_aware_error(ax_error, t, data["error_angles"], state_blocks)
    ax_error.fill_between(t, data["error_angles"], alpha=0.10, color='purple')
    ax_error.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax_error.set_ylabel('Error to eff. target (deg)', color='purple', fontweight='bold')
    ax_error.legend(loc='upper right', fontsize=8)
    ax_error.grid(True)
    _render_error_histogram(ax_hist, data["error_angles"], data["states"])

    # --- Panel 3: Velocity ---
    has_raw_vel = any(
        r != f for r, f in zip(data["sim_velocity_raw"], data["sim_velocity"])
    )
    if has_raw_vel:
        ax_vel.plot(t, data["sim_velocity_raw"], color='lightcoral', lw=1,
                    alpha=0.35, label='Target Vel (raw CM)')
    ax_vel.plot(t, data["sim_velocity"], 'b--', label='Target Vel (filtered, CM)', alpha=0.8, lw=1.5)
    if has_effective_vel:
        ax_vel.plot(t, data["effective_velocity"], color='#2ca02c', lw=2,
                    linestyle='-.', alpha=0.9, label='Target Vel (effective/limited)')
    ax_vel.plot(t, data["velocities"], color='darkorange', label='Real Vel', lw=2)
    ax_vel.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax_vel.set_ylabel('Velocity (deg/s)', fontweight='bold')
    ax_vel.legend(loc='upper right', fontsize=8)
    ax_vel.grid(True)

    # --- Panel 4: Torque ---
    ax_torque.plot(t, data["torques"], 'g-', label='Final ffb_constant_force', lw=2)
    ax_torque.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax_torque.set_ylabel('FFB command (counts)', fontweight='bold')
    # Lower-right keeps the legend clear of the TAKEOVER annotations,
    # which are always pinned near the top of this panel.
    ax_torque.legend(loc='lower right', fontsize=8)
    ax_torque.grid(True)

    # Annotate hard takeover events above the panel so the labels never
    # cover the legend or the torque trace itself.
    if hard_takeover_events:
        t_min = data["times"][0] if data["times"] else 0.0
        t_max = data["times"][-1] if data["times"] else 1.0
        t_span = max(t_max - t_min, 1e-9)
        for t_event, reason in hard_takeover_events:
            ax_torque.axvline(t_event, color='red', lw=1.2, linestyle=':',
                              alpha=0.9)
            ha = 'left' if (t_event - t_min) / t_span <= 0.5 else 'right'
            ax_torque.annotate(
                f'TAKEOVER: {reason}',
                xy=(t_event, 1.0), xycoords=('data', 'axes fraction'),
                xytext=(2 if ha == 'left' else -2, 3),
                textcoords='offset points',
                ha=ha, va='bottom',
                color='red', fontweight='bold', fontsize=8,
                bbox=dict(facecolor='white', alpha=0.8, edgecolor='red'),
            )
    for t_start, t_end in _compute_bool_blocks(data["times"], data["blend_is_blending"]):
        ax_torque.axvspan(t_start, t_end, color='#3498db', alpha=0.10, lw=0)

    # --- Panel 5: Pedals & Soft-Accel ---
    ax_pedals.plot(t, data["pedal_gas"], color='#2ecc71', label='Accelerator', lw=2)
    ax_pedals.plot(t, data["pedal_brake"], color='#e74c3c', label='Brake', lw=2)
    ax_pedals.plot(t, data["soft_intensities"], color='#f39c12', label='Soft-Accel Intensity',
                   lw=1.5, linestyle='--', alpha=0.8)
    ax_pedals.fill_between(t, data["soft_intensities"], alpha=0.10, color='#f39c12')

    if any(v > 0.0 for v in data["accel_overrides"]):
        ax_pedals.plot(t, data["accel_overrides"], color='#9b59b6', label='sim_accel_override',
                       lw=1.5, linestyle=':', alpha=0.7)

    ax_pedals.set_ylim(-0.05, 1.10)
    ax_pedals.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax_pedals.axhline(1, color='gray', linewidth=0.5, linestyle='--', alpha=0.5)
    ax_pedals.set_ylabel('Pedal / Intensity (0-1)', fontweight='bold')
    ax_pedals.legend(loc='upper left', ncol=2, fontsize=9)
    ax_pedals.grid(True)

    # --- Panel 6: Lateral Dynamics (Phase H) ---
    if ax_lateral is not None:
        ax_lat_ay = ax_lateral
        ax_lat_yaw = ax_lat_ay.twinx()

        ln1 = ax_lat_ay.plot(t, data["vehicle_ay"], color='#e74c3c', lw=2,
                             label='Lateral Accel (m/s²)', alpha=0.9)
        ax_lat_ay.fill_between(t, data["vehicle_ay"], alpha=0.10, color='#e74c3c')
        ax_lat_ay.axhline(0, color='gray', linewidth=0.8, linestyle='--')
        ax_lat_ay.set_ylabel('Lateral Accel (m/s²)', color='#e74c3c', fontweight='bold')

        ln2 = ax_lat_yaw.plot(t, data["yaw_rates"], color='#3498db', lw=1.5,
                              linestyle='--', label='Yaw Rate (deg/s)', alpha=0.7)
        ax_lat_yaw.set_ylabel('Yaw Rate (deg/s)', color='#3498db', fontweight='bold')

        # Kombinierte Legende
        lns = ln1 + ln2
        labs = [l.get_label() for l in lns]
        ax_lat_ay.legend(lns, labs, loc='upper left', fontsize=9)
        ax_lat_ay.grid(True)

    # --- Panel 7: Re-Engage & Safety Events ---
    ax_events.plot(t, data["re_engage_progress"], color='#6a5acd', label='Re-Engage Progress',
                   lw=2, alpha=0.9)
    ax_events.fill_between(t, data["re_engage_progress"], alpha=0.15, color='#6a5acd')

    # Safety Faults als rote Marker
    ax_events.plot(t, data["safety_faults"], color='#e63946', label='Safety Fault',
                   lw=1.5, linestyle='-', alpha=0.8)
    if data.get("_has_fault_steering"):
        ax_fault = ax_events.twinx()
        ax_fault.plot(t, data["fault_progress"], color=FAULT_ACTIVE_COLOR,
                       label='Fault progress', lw=1.2, linestyle=':', alpha=0.8)
        ax_fault.step(t, data["fault_active"], color=FAULT_ACTIVE_COLOR,
                      label='Fault active', lw=1.0, linestyle='--', alpha=0.7,
                      where='post')
        ax_fault.set_ylim(-0.05, 1.10)
        ax_fault.set_ylabel('Fault progress / active', color=FAULT_ACTIVE_COLOR, fontweight='bold')
        ax_fault.tick_params(axis='y', labelcolor=FAULT_ACTIVE_COLOR)
        ax_fault.legend(loc='upper right', fontsize=8)

    # Safety-Events annotieren
    for t_event, reason in safety_events:
        ax_events.annotate(
            f'⚠ {reason}',
            xy=(t_event, 1.0),
            xytext=(t_event + 0.2, 0.8),
            color='#e63946', fontweight='bold', fontsize=8,
            bbox=dict(facecolor='white', alpha=0.8, edgecolor='#e63946'),
            arrowprops=dict(arrowstyle='->', color='#e63946', lw=1.2),
        )

    # Re-Engage Rejection annotieren
    for t_event, reason in _compute_rejection_events(data):
        ax_events.annotate(
            f'✗ {reason}',
            xy=(t_event, 0.0),
            xytext=(t_event + 0.2, 0.3),
            color='#6a5acd', fontweight='bold', fontsize=8,
            bbox=dict(facecolor='white', alpha=0.8, edgecolor='#6a5acd'),
            arrowprops=dict(arrowstyle='->', color='#6a5acd', lw=1.2),
        )

    ax_events.set_ylim(-0.05, 1.10)
    ax_events.axhline(0, color='gray', linewidth=0.8, linestyle='--')
    ax_events.axhline(1, color='gray', linewidth=0.5, linestyle='--', alpha=0.5)
    ax_events.set_ylabel('Events (0-1)', fontweight='bold')
    ax_events.set_xlabel('Time (s)', fontweight='bold', fontsize=12)
    ax_events.legend(loc='upper left', ncol=2, fontsize=9)
    ax_events.grid(True)

    # --- 4. Global Legend ---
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
    _render_profile_summary_box(fig, profile_snapshot, data)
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

def _apply_state_background(ax, state_blocks: list) -> None:
    """Zeichnet State-Phasen als Hintergrundfarben (alpha=0.15)."""
    from tools.plots._common import apply_state_background
    apply_state_background(ax, state_blocks, alpha=0.15)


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
