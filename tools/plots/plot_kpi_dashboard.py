"""Single-glance KPI summary for one run.

Usage: ``python tools/plots/plot_kpi_dashboard.py [RUN_DIR|CSV] [--out out.png]``.
Panels show tracking quality, takeovers, re-engage results, loop health,
state dwell, the active profile snapshot, intervention quality, the
tracking-error trend and the run state timeline.
"""
import argparse
import math
import statistics
import sys
from collections import deque
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator

sys.path.append(str(Path(__file__).resolve().parents[2]))

from tools._data_helpers import read_csv_rows  # noqa: E402
from tools._run_paths import TelemetryNotFoundError, resolve_telemetry_csv  # noqa: E402
from tools.plots._common import (  # noqa: E402
    INACTIVE_STATES,
    STATE_COLORS,
    apply_standard_figure_layout,
    compute_state_blocks,
    fault_steering_summary_lines,
    interactive_show,
    load_profile_snapshot,
)
from tools.plots._loader import (  # noqa: E402
    COL,
    ColumnSpec,
    TelemetrySchema,
    load_telemetry,
)

# Same green/amber/red bands the operator uses to triage runs by their
# autonomy tracking quality. Values are |angle error| in degrees, RMS.
_RMS_GREEN_DEG = 2.0
_RMS_AMBER_DEG = 4.0
_RMS_RED_CAP_DEG = 5.0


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
    events = read_csv_rows(Path(filepath).parent / "events.csv")
    profile_snapshot = load_profile_snapshot(filepath)

    if not data["times"]:
        print(
            "plot_kpi_dashboard: no active frames in telemetry CSV "
            "(file is empty or only INIT/IDLE rows remain after filtering); "
            "nothing to plot.",
            file=sys.stderr,
        )
        return 0

    fig = build_figure(data, events, profile_snapshot)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.out, dpi=120)
        plt.close(fig)
        print(f"plot_kpi_dashboard: wrote {args.out}")
    else:
        interactive_show(fig)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Render the KPI dashboard for one telemetry run. With no PATH "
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
# Figure builder (also used by the tabbed launcher)
# =================================================================

def build_figure(
    data: dict, events: list[dict], profile_snapshot: dict | None,
) -> plt.Figure:
    """Render the 3x3 dashboard and return the populated figure."""
    fig, axes = plt.subplots(3, 3, figsize=(18, 12))
    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title("KPI Dashboard - Run Summary")

    (ax_track, ax_takeover, ax_reengage), (ax_health, ax_dwell, ax_profile), (
        ax_interv, ax_trend, ax_timeline
    ) = axes

    _panel_tracking_gauge(ax_track, data)
    _panel_takeover(ax_takeover, events)
    _panel_reengage(ax_reengage, data, events)
    _panel_health(ax_health, data)
    _panel_state_dwell(ax_dwell, data)
    _panel_profile_box(ax_profile, profile_snapshot, data)
    _panel_intervention_quality(ax_interv, events, data)
    _panel_error_trend(ax_trend, data)
    _panel_state_timeline(ax_timeline, data)

    apply_standard_figure_layout(
        fig,
        title="Run KPI Dashboard - Autonomy Quality / Takeovers / Health / Intervention",
        # The state-dwell legend sits below its axes; raise the bottom
        # margin so it is not clipped by the figure edge.
        bottom=0.10,
    )
    return fig


# =================================================================
# Panel 1: Tracking-quality gauge
# =================================================================

def _panel_tracking_gauge(ax, data: dict) -> None:
    errors: list[float] = []
    for state, target, actual in zip(
        data["states"], data["effective_angles"], data["real_angles"],
    ):
        if state != "AUTOMATED_DRIVING":
            continue
        errors.append(abs(target - actual))

    ax.set_title("Autonomy Tracking Error (AUTO frames)", fontweight='bold')
    ax.set_facecolor("#fafafa")
    if not errors:
        ax.text(0.5, 0.5, "no AUTOMATED_DRIVING frames",
                ha='center', va='center', transform=ax.transAxes,
                color='#888', fontsize=11, style='italic')
        ax.set_xticks([])
        ax.set_yticks([])
        return

    rms = math.sqrt(sum(e * e for e in errors) / len(errors))
    mean_abs = sum(errors) / len(errors)
    max_abs = max(errors)
    p95 = _percentile(errors, 95.0)

    metrics = [
        ("RMS", rms),
        ("mean |e|", mean_abs),
        ("p95 |e|", p95),
        ("max |e|", max_abs),
    ]
    labels = [m[0] for m in metrics]
    values = [m[1] for m in metrics]
    colors = [_band_color_for_rms(v) for v in values]

    bars = ax.bar(labels, values, color=colors, edgecolor='#444', alpha=0.85)
    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2.0, val,
                f"{val:.2f}", ha='center', va='bottom', fontsize=9)

    # Reference bands.
    ax.axhline(_RMS_GREEN_DEG, color='#2ca02c', lw=0.8, ls='--',
               label=f'green ≤ {_RMS_GREEN_DEG} deg')
    ax.axhline(_RMS_AMBER_DEG, color='#f39c12', lw=0.8, ls='--',
               label=f'amber ≤ {_RMS_AMBER_DEG} deg')
    ax.set_ylabel("|angle error| (deg)")
    # 1.45x headroom keeps both the bar value labels and the
    # threshold-band legend clear of the tallest bar.
    ax.set_ylim(0, max(_RMS_RED_CAP_DEG, max_abs * 1.45))
    ax.legend(loc='upper right', fontsize=8)
    ax.grid(True, axis='y', alpha=0.3)

    badge = _band_label_for_rms(rms)
    ax.text(0.02, 0.95, f"Quality: {badge}", transform=ax.transAxes,
            ha='left', va='top', fontweight='bold',
            bbox=dict(boxstyle='round,pad=0.4',
                      facecolor=_band_color_for_rms(rms), alpha=0.7,
                      edgecolor='#444'))


def _band_color_for_rms(value: float) -> str:
    if value <= _RMS_GREEN_DEG:
        return "#2ca02c"
    if value <= _RMS_AMBER_DEG:
        return "#f39c12"
    return "#d62728"


def _band_label_for_rms(value: float) -> str:
    if value <= _RMS_GREEN_DEG:
        return "GREEN"
    if value <= _RMS_AMBER_DEG:
        return "AMBER"
    return "RED"


# =================================================================
# Panel 2: Takeover summary
# =================================================================

def _panel_takeover(ax, events: list[dict]) -> None:
    ax.set_title("Takeover Episodes", fontweight='bold')
    starts = [e for e in events if e.get("kind") == "takeover_start"]
    if not starts:
        _empty_axes(ax, "no takeover events")
        return

    reason_counts: dict[str, int] = {}
    for ev in starts:
        reason = ev.get("details") or "UNKNOWN"
        reason_counts[reason] = reason_counts.get(reason, 0) + 1

    durations: list[float] = []
    pending: float | None = None
    for ev in events:
        kind = ev.get("kind")
        t = _safe_float_or_none(ev.get("time"))
        if kind == "takeover_start" and t is not None:
            pending = t
        elif kind == "takeover_end" and pending is not None and t is not None:
            durations.append(t - pending)
            pending = None

    reasons = sorted(reason_counts.keys())
    counts = [reason_counts[r] for r in reasons]
    ax.barh(reasons, counts, color='#e63946', edgecolor='#7a1f25', alpha=0.85)
    for i, c in enumerate(counts):
        ax.text(c, i, f" {c}", va='center', fontsize=9)
    # Headroom so the count labels at the bar ends are never clipped.
    ax.set_xlim(0, max(counts) * 1.15)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_xlabel("episode count")
    ax.grid(True, axis='x', alpha=0.3)

    summary = f"total: {len(starts)}"
    if durations:
        mean_d = sum(durations) / len(durations)
        summary += f"\nmean: {mean_d:.2f} s\nmax: {max(durations):.2f} s"
    ax.text(0.98, 0.05, summary, transform=ax.transAxes,
            ha='right', va='bottom', fontsize=9,
            bbox=dict(boxstyle='round,pad=0.4',
                      facecolor='white', alpha=0.85, edgecolor='#888'))


# =================================================================
# Panel 3: Re-engage funnel
# =================================================================

def _panel_reengage(ax, data: dict, events: list[dict]) -> None:
    ax.set_title("Re-Engage Outcomes", fontweight='bold')
    attempts = sum(1 for e in events if e.get("kind") == "re_engage_start")

    successes = 0
    prev_state: str | None = None
    rejection_counts: dict[str, int] = {}
    prev_rej = "NONE"
    for state, rej in zip(data["states"], data["re_engage_rejections"]):
        if rej != prev_rej and rej not in (None, "", "NONE"):
            rejection_counts[rej] = rejection_counts.get(rej, 0) + 1
        prev_rej = rej or "NONE"
        if prev_state == "RE_ENGAGING" and state == "AUTOMATED_DRIVING":
            successes += 1
        prev_state = state

    if attempts == 0:
        _empty_axes(ax, "no re-engage attempts")
        return

    failures = max(0, attempts - successes)
    bar_labels = ["attempts", "successes", "failures"]
    bar_values = [attempts, successes, failures]
    bar_colors = ['#6a5acd', '#2ca02c', '#d62728']
    ax.bar(bar_labels, bar_values, color=bar_colors,
           edgecolor='#333', alpha=0.85)
    for i, v in enumerate(bar_values):
        ax.text(i, v, f" {v}", ha='center', va='bottom', fontsize=9)
    # Headroom so the count labels above the bars are never clipped.
    ax.set_ylim(0, max(bar_values) * 1.18)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_ylabel("count")
    ax.grid(True, axis='y', alpha=0.3)

    success_rate = 100.0 * successes / attempts
    ax.text(0.02, 0.95, f"success: {success_rate:.0f}%", transform=ax.transAxes,
            ha='left', va='top', fontweight='bold',
            bbox=dict(boxstyle='round,pad=0.4',
                      facecolor='#cfe9c0', alpha=0.85, edgecolor='#444'))

    if rejection_counts:
        top = sorted(
            rejection_counts.items(), key=lambda kv: kv[1], reverse=True,
        )[:4]
        text = "Rejections:\n" + "\n".join(f"  {k}: {v}" for k, v in top)
        ax.text(0.98, 0.95, text, transform=ax.transAxes,
                ha='right', va='top', fontsize=8, family='monospace',
                bbox=dict(boxstyle='round,pad=0.4',
                          facecolor='white', alpha=0.85, edgecolor='#888'))


# =================================================================
# Panel 4: System health
# =================================================================

def _panel_health(ax, data: dict) -> None:
    ax.set_title("Loop Health", fontweight='bold')
    times = data["times"]
    if not times:
        _empty_axes(ax, "no telemetry rows")
        return

    miss_rate = data["loop_miss_rate_pct"]
    cumulative = miss_rate[-1] if miss_rate else 0.0
    dt_clamped_frames = sum(1 for v in data["dt_clamped"] if v)
    clamped_pct = 100.0 * dt_clamped_frames / len(times)

    ax.plot(times, miss_rate, color='#d62728', lw=1.2, alpha=0.85,
            label='cumulative miss %')
    ax.fill_between(times, miss_rate, alpha=0.15, color='#d62728')
    ax.axhline(1.0, color='#f39c12', lw=0.8, ls=':', label='1 % warn')
    ax.axhline(5.0, color='#e74c3c', lw=0.8, ls=':', label='5 % crit')
    ax.set_xlabel("time (s)")
    ax.set_ylabel("miss rate (%)")
    ax.legend(loc='upper left', fontsize=8)
    ax.grid(True, alpha=0.3)

    summary = (
        f"frames: {len(times)}\n"
        f"cum miss: {cumulative:.2f} %\n"
        f"dt clamped: {dt_clamped_frames} ({clamped_pct:.1f} %)"
    )
    ax.text(0.98, 0.05, summary, transform=ax.transAxes,
            ha='right', va='bottom', fontsize=9, family='monospace',
            bbox=dict(boxstyle='round,pad=0.4',
                      facecolor='white', alpha=0.85, edgecolor='#888'))


# =================================================================
# Panel 5: State dwell
# =================================================================

def _panel_state_dwell(ax, data: dict) -> None:
    ax.set_title("State Dwell (active states only)", fontweight='bold')
    times = data["times"]
    states = data["states"]
    if not times or not states:
        _empty_axes(ax, "no telemetry rows")
        return

    dwell: dict[str, float] = {}
    for i in range(len(states) - 1):
        dt = max(0.0, times[i + 1] - times[i])
        dwell[states[i]] = dwell.get(states[i], 0.0) + dt
    # Last sample contributes an estimated one cycle (median dt to avoid
    # distortion from large gaps at the very end of the run).
    if states:
        if len(times) >= 2:
            diffs = [times[i + 1] - times[i] for i in range(len(times) - 1)
                     if times[i + 1] > times[i]]
            dt_last = statistics.median(diffs) if diffs else 0.01
        else:
            dt_last = 0.01
        dwell[states[-1]] = dwell.get(states[-1], 0.0) + dt_last

    total = sum(dwell.values())
    if total <= 0:
        _empty_axes(ax, "no dwell time")
        return

    # Stable order matching STATE_COLORS, skipping the INIT/IDLE
    # bookkeeping states that are filtered out upstream.
    ordered_states = [
        s for s in STATE_COLORS if s in dwell and s not in INACTIVE_STATES
    ]
    fractions = [100.0 * dwell[s] / total for s in ordered_states]

    left = 0.0
    for state, frac in zip(ordered_states, fractions):
        color = STATE_COLORS.get(state, '#cccccc')
        ax.barh([0], [frac], left=left, color=color, edgecolor='#333',
                alpha=0.85, label=f"{state} ({frac:.0f}%)")
        # Only label segments wide enough to hold the text -- narrow
        # neighbouring segments otherwise produce colliding labels.
        # The exact percentages remain readable in the legend below.
        if frac >= 8.0:
            ax.text(left + frac / 2.0, 0, f"{frac:.0f}%",
                    ha='center', va='center', fontsize=9, fontweight='bold')
        left += frac

    ax.set_xlim(0, 100)
    # Reserve blank space below the bar inside the axes so the legend
    # does not spill over the row-3 panel titles underneath.
    ax.set_ylim(-1.7, 0.6)
    ax.set_xlabel("fraction of active run time (%)")
    ax.set_yticks([])
    ax.legend(loc='lower center', ncol=min(3, len(ordered_states)),
              fontsize=8, frameon=False)
    ax.grid(True, axis='x', alpha=0.3)


# =================================================================
# Panel 6: Profile summary box
# =================================================================

def _panel_profile_box(ax, profile_snapshot: dict | None, data: dict | None = None) -> None:
    ax.set_title("RunProfile Snapshot", fontweight='bold')
    ax.axis('off')
    if not isinstance(profile_snapshot, dict):
        fault_lines = fault_steering_summary_lines(data=data)
        if fault_lines:
            ax.text(0.02, 0.98, "\n".join(fault_lines),
                    ha='left', va='top', transform=ax.transAxes,
                    family='monospace', fontsize=8,
                    bbox=dict(boxstyle='round,pad=0.4',
                              facecolor='#fafafa', alpha=1.0, edgecolor='#888'))
            return
        ax.text(0.5, 0.5, "profile.json not found",
                ha='center', va='center', transform=ax.transAxes,
                color='#888', fontsize=11, style='italic')
        return

    lines: list[str] = []
    for key in (
        "wheel", "simulator", "steering_model",
        "takeover_strategy", "auto_control_strategy",
    ):
        if key in profile_snapshot:
            lines.append(f"{key:>22}: {profile_snapshot[key]}")
    pid = profile_snapshot.get("pid")
    if isinstance(pid, dict):
        lines.append("")
        lines.append("PID:")
        for k, v in pid.items():
            lines.append(f"  {k:>4}: {v}")
    safety = profile_snapshot.get("takeover")
    if isinstance(safety, dict):
        lines.append("")
        lines.append("Takeover thresholds:")
        for k, v in list(safety.items())[:6]:
            lines.append(f"  {k}: {v}")
    fault_lines = fault_steering_summary_lines(profile_snapshot, data)
    if fault_lines:
        lines.append("")
        lines.extend(fault_lines)

    text = "\n".join(lines) if lines else "(no recognised keys)"
    ax.text(0.02, 0.98, text, transform=ax.transAxes,
            ha='left', va='top', family='monospace', fontsize=8,
            bbox=dict(boxstyle='round,pad=0.4',
                      facecolor='#fafafa', alpha=1.0, edgecolor='#888'))


# =================================================================
# Panel 7: Intervention Quality
# =================================================================

# Pass/fail thresholds for intervention-quality KPIs.
_IQ_THRESHOLDS = {
    "max_lateral_deviation_m": 1.5,       # m — exceeding half-lane is critical
    "min_ttlc_s": 1.5,          # s — below 1.5 s is dangerous
    "min_ttc_s": 2.0,           # s — below 2.0 s is dangerous
    "max_abs_ax_m_s2": 5.0,     # m/s² — above 0.5 g is uncomfortable
    "peak_driver_torque_nm": 8.0,      # Nm — high driver effort
    "driver_torque_reaction_time_s": 3.0,  # s — slow reaction
}


def _panel_intervention_quality(ax, events: list[dict], data: dict | None = None) -> None:
    """Display intervention-quality KPI thresholds.

    Shows the pass/fail threshold for each intervention-quality KPI and
    prompts the user to run ``compute_kpis.py`` for the actual values.
    Pass/fail coloring based on real KPI values is not yet implemented here.
    """
    ax.set_title("Intervention Quality", fontweight="bold")
    ax.axis("off")

    # Check if a fault was injected during the run: prefer the explicit
    # events.csv marker, but fall back to the steering fault-injection
    # debug telemetry so the panel also works for runs whose events.csv
    # is missing or does not carry fault markers.
    fault_detected = any(e.get("kind") == "fault_injection_start" for e in events)
    if not fault_detected and data is not None:
        fault_detected = bool(data.get("_has_fault_steering")) and any(
            bool(v) for v in data.get("fault_active", [])
        )

    if not fault_detected:
        ax.text(
            0.5, 0.5, "No fault injection detected",
            ha="center", va="center", transform=ax.transAxes,
            color="#888", fontsize=11, style="italic",
        )
        return

    # Display placeholder guidance — the actual KPI values come from kpis.json
    # which is generated by compute_kpis.py after the run.
    metrics = [
        ("Max Lateral Deviation", "max_lateral_deviation_m", "m", _IQ_THRESHOLDS["max_lateral_deviation_m"]),
        ("Min TTLC", "min_ttlc_s", "s", _IQ_THRESHOLDS["min_ttlc_s"]),
        ("Min TTC", "min_ttc_s", "s", _IQ_THRESHOLDS["min_ttc_s"]),
        ("Max |ax|", "max_abs_ax_m_s2", "m/s²", _IQ_THRESHOLDS["max_abs_ax_m_s2"]),
        ("Peak Driver Torque", "peak_driver_torque_nm", "Nm", _IQ_THRESHOLDS["peak_driver_torque_nm"]),
        ("Torque Reaction Time", "driver_torque_reaction_time_s", "s", _IQ_THRESHOLDS["driver_torque_reaction_time_s"]),
    ]

    lines = []
    lines.append("Thresholds (run compute_kpis.py for values):")
    lines.append("")
    for label, _key, unit, threshold in metrics:
        lines.append(f"  {label:<22} threshold: {threshold} {unit}")

    ax.text(
        0.05, 0.95, "\n".join(lines),
        ha="left", va="top", transform=ax.transAxes,
        family="monospace", fontsize=9,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#fafafa", alpha=1.0, edgecolor="#888"),
    )


# =================================================================
# Panel 8: Tracking-error trend (rolling RMS over time)
# =================================================================

def _panel_error_trend(ax, data: dict) -> None:
    """Rolling-RMS trend of the AUTO tracking error over the run.

    Complements the static gauge in Panel 1: a flat trace means stable
    tracking, a rising trace exposes drift / degradation as the run
    progresses (e.g. controller wind-up or scenario difficulty changes).
    """
    ax.set_title("Tracking Error Trend (rolling RMS)", fontweight='bold')
    times = data["times"]
    sq_errors: list[float | None] = [
        (target - actual) ** 2 if state == "AUTOMATED_DRIVING" else None
        for state, target, actual in zip(
            data["states"], data["effective_angles"], data["real_angles"],
        )
    ]
    if not any(v is not None for v in sq_errors):
        _empty_axes(ax, "no AUTOMATED_DRIVING frames")
        return

    window_s = 2.0
    rms_i: list[int] = []
    rms_t: list[float] = []
    rms_v: list[float] = []
    window: deque[tuple[float, float]] = deque()
    window_sum = 0.0
    for i, (t, sq) in enumerate(zip(times, sq_errors)):
        if sq is None:
            window.clear()
            window_sum = 0.0
            continue
        window.append((t, sq))
        window_sum += sq
        while window and window[0][0] < t - window_s:
            _, old_sq = window.popleft()
            window_sum -= old_sq
        rms_i.append(i)
        rms_t.append(t)
        rms_v.append(math.sqrt(window_sum / len(window)))
    # Break the trace at AUTO-segment boundaries so MANUAL/OVERRIDE gaps
    # render as gaps instead of misleading connecting lines.
    plot_t: list[float] = []
    plot_v: list[float] = []
    prev_i: int | None = None
    for i, t, v in zip(rms_i, rms_t, rms_v):
        if prev_i is not None and i - prev_i > 1:
            plot_t.append(float("nan"))
            plot_v.append(float("nan"))
        plot_t.append(t)
        plot_v.append(v)
        prev_i = i

    ax.plot(plot_t, plot_v, color="#5b8def", lw=1.2,
            label=f"RMS ({window_s:.0f} s window)")
    ax.axhline(_RMS_GREEN_DEG, color='#2ca02c', lw=0.8, ls='--',
               label=f'green ≤ {_RMS_GREEN_DEG} deg')
    ax.axhline(_RMS_AMBER_DEG, color='#f39c12', lw=0.8, ls='--',
               label=f'amber ≤ {_RMS_AMBER_DEG} deg')
    ax.set_xlabel("time (s)")
    ax.set_ylabel("rolling RMS |angle error| (deg)")
    ax.set_ylim(bottom=0)
    ax.legend(loc='upper right', fontsize=7)
    ax.grid(True, alpha=0.3)


# =================================================================
# Panel 9: Run state timeline
# =================================================================

def _panel_state_timeline(ax, data: dict) -> None:
    """Horizontal state strip: when each state was active during the run.

    The dwell panel shows *how much* time each state consumed; this strip
    shows *when*, so takeover/re-engage sequences are locatable at a
    glance without opening the time-series plotters.
    """
    ax.set_title("Run State Timeline", fontweight='bold')
    blocks = compute_state_blocks(data["times"], data["states"])
    if not blocks:
        _empty_axes(ax, "no active frames")
        return
    for state, t_start, t_end in blocks:
        ax.barh(0, t_end - t_start, left=t_start, height=0.6,
                color=STATE_COLORS.get(state, "#cccccc"), alpha=0.85)
    ax.set_xlim(data["times"][0], data["times"][-1])
    ax.set_ylim(-0.6, 0.6)
    ax.set_yticks([])
    ax.set_xlabel("time (s)")
    handles = [
        Patch(color=STATE_COLORS[s], alpha=0.85, label=s)
        for s in dict.fromkeys(b[0] for b in blocks)
        if s in STATE_COLORS
    ]
    if handles:
        ax.legend(handles=handles, loc='upper center',
                  bbox_to_anchor=(0.5, -0.25), ncol=min(4, len(handles)),
                  fontsize=7, frameon=False)
    ax.grid(True, axis='x', alpha=0.3)


# =================================================================
# CSV / helpers
# =================================================================

_SCHEMA = TelemetrySchema(
    tool_name="plot_kpi_dashboard",
    include_fault_steering=True,
    columns=(
        ColumnSpec(
            "effective_angles",
            (COL.SIM_EFFECTIVE_TARGET_ANGLE, COL.SIM_TARGET_ANGLE),
        ),
        ColumnSpec("real_angles", (COL.REAL_WHEEL_ANGLE,)),
        ColumnSpec("loop_miss_rate_pct", (COL.LOOP_MISS_RATE_PCT,)),
        ColumnSpec("dt_clamped", (COL.DT_CLAMPED,), kind="int"),
        ColumnSpec("re_engage_rejections", (COL.RE_ENGAGE_REJECTION,), kind="str"),
    ),
)


def _read_csv(filepath: str) -> dict | None:
    """Load the telemetry rows used by the dashboard panels."""
    return load_telemetry(filepath, _SCHEMA)


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return sorted_vals[int(k)]
    return sorted_vals[lo] * (hi - k) + sorted_vals[hi] * (k - lo)


def _safe_float_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _empty_axes(ax, message: str) -> None:
    ax.text(0.5, 0.5, message, ha='center', va='center',
            transform=ax.transAxes, color='#888', fontsize=11, style='italic')
    ax.set_xticks([])
    ax.set_yticks([])


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
