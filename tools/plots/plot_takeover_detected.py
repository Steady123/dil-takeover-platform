"""Episode-sliced inspector for driver takeovers.

Usage: ``python tools/plots/plot_takeover_detected.py [RUN_DIR|CSV] [--out out.pdf|out.png]``.
Each figure shows one takeover/soft-accel episode with angle, velocity,
pedals, FFB, thresholds, and re-engage context; omit ``--out`` for interactive
windows, use PDF for one multi-page file, or another suffix for per-episode files.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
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
    compute_state_blocks as _compute_state_blocks,
    interactive_show,
    load_profile_snapshot as _load_profile_snapshot,
)
from tools.plots._loader import (  # noqa: E402
    COL,
    LEGACY_FFB_CONSTANT_FORCE,
    NAN,
    ColumnSpec,
    TelemetrySchema,
    load_telemetry,
)

# Colour per takeover level, used in the waterfall and annotations.
_LEVEL_COLORS = {
    "HARD":       "#e63946",
    "SOFT_ACCEL": "#f4a261",
    "NONE":       "#bdbdbd",
}

# Per-episode pad in seconds (context window before the takeover entry
# and after the re-engage event). Configurable via --pad-s.
_DEFAULT_PAD_S = 2.0


# =================================================================
# Entry point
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

    profile_snapshot = _load_profile_snapshot(filepath)
    thresholds = _extract_thresholds(profile_snapshot)

    data = _read_csv(filepath)
    if data is None:
        return 1

    if not data["times"]:
        print(
            "plot_takeover_detected: no active frames in telemetry CSV "
            "(empty or only INIT/IDLE rows present); nothing to plot.",
            file=sys.stderr,
        )
        return 0

    episodes = _segment_episodes(data, pad_s=args.pad_s)
    if not episodes:
        print("plot_takeover_detected: no takeover events or soft-accel episodes found in this run.")
        return 0

    print(f"plot_takeover_detected: found {len(episodes)} takeover/soft-accel episode(s).")

    pdf = None
    png_template: Path | None = None
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        if args.out.suffix.lower() == ".pdf":
            pdf = PdfPages(str(args.out))
        else:
            png_template = args.out

    try:
        for index, episode in enumerate(episodes, start=1):
            fig = _render_episode_figure(
                episode_index=index,
                episode=episode,
                episodes=episodes,
                data=data,
                thresholds=thresholds,
                profile_snapshot=profile_snapshot,
            )
            if pdf is not None:
                pdf.savefig(fig)
                plt.close(fig)
            elif png_template is not None:
                out_path = png_template.with_name(
                    f"{png_template.stem}_ep{index}{png_template.suffix}"
                )
                fig.savefig(out_path, dpi=120)
                plt.close(fig)
                print(f"plot_takeover_detected: wrote {out_path}")
            else:
                interactive_show(fig)
    finally:
        if pdf is not None:
            pdf.close()
            print(f"plot_takeover_detected: wrote {args.out}")

    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Plot one figure per detected takeover episode. With no PATH "
            "argument the most recently modified runs/*/telemetry.csv is used."
        ),
    )
    parser.add_argument(
        "path", nargs="?", default=None,
        help="Run directory (containing telemetry.csv) or CSV file path.",
    )
    parser.add_argument(
        "--out", type=Path, default=None,
        help=(
            "Save figures instead of opening interactive windows. "
            "A .pdf path produces one multi-page PDF; any other suffix "
            "(typically .png) produces per-episode files named "
            "<stem>_ep{N}<suffix>."
        ),
    )
    parser.add_argument(
        "--pad-s", type=float, default=_DEFAULT_PAD_S,
        help=(
            "Context margin in seconds added before the takeover entry "
            "and after the re-engage event. Default: %(default)s s."
        ),
    )
    return parser.parse_args(argv)


# =================================================================
# CSV reader (graceful: every optional column tolerates absence)
# =================================================================

# Columns that must exist for the plotter to run at all.
_REQUIRED_COLUMNS = ("time", "state")

# Optional numeric columns: missing -> NaN per row, missing entirely ->
# all-NaN list with the same length as ``times``.
_OPTIONAL_FLOAT_COLUMNS = (
    "sim_target_angle", "real_wheel_angle",
    "sim_target_velocity", "real_wheel_velocity",
    "sim_effective_target_angle", "sim_effective_target_velocity",
    "pedal_accelerator", "pedal_brake",
    "sim_accel_override", "soft_accel_intensity",
    "ffb_constant_force",
    "re_engage_progress",
    "to_torque_est",
    "to_hard_enter", "to_hard_exit",
    "to_soft_enter", "to_soft_exit",
    "blend_alpha",
)

# Optional integer/bool columns: missing -> 0.
_OPTIONAL_INT_COLUMNS = (
    "event_takeover_start", "event_re_engage_start",
    "takeover_flag", "takeover_suppressed_by_grace",
    "to_hard_latched", "to_soft_latched",
    "to_raw_is_hard", "to_raw_is_soft",
    "blend_is_blending",
)

# Optional string columns: missing -> "NONE".
_OPTIONAL_STR_COLUMNS = (
    "takeover_level", "takeover_reason", "re_engage_rejection",
)


_SCHEMA = TelemetrySchema(
    tool_name="plot_takeover_detected",
    include_fault_steering=True,
    required_columns=_REQUIRED_COLUMNS,
    columns=tuple(
        ColumnSpec(
            col,
            (COL.FFB_CONSTANT_FORCE, LEGACY_FFB_CONSTANT_FORCE)
            if col == COL.FFB_CONSTANT_FORCE
            else (col,),
            fallback=NAN,
        )
        for col in _OPTIONAL_FLOAT_COLUMNS
    )
    + tuple(ColumnSpec(col, (col,), kind="int") for col in _OPTIONAL_INT_COLUMNS)
    + tuple(ColumnSpec(col, (col,), kind="str") for col in _OPTIONAL_STR_COLUMNS),
)


def _read_csv(filepath) -> dict | None:
    """Stream the telemetry CSV into a column-oriented dict."""
    data = load_telemetry(filepath, _SCHEMA)
    if data is None:
        return None

    # Derived signals: signed angle/velocity error (replicating what the
    # detector internally compares against its thresholds). NaN-safe via
    # the per-row helper.
    effective_angle = _series_with_fallback(
        data["sim_effective_target_angle"], data["sim_target_angle"],
    )
    effective_velocity = _series_with_fallback(
        data["sim_effective_target_velocity"], data["sim_target_velocity"],
    )
    data["angle_error"] = [
        _diff(s, r) for s, r in zip(effective_angle, data["real_wheel_angle"])
    ]
    data["velocity_error_deg_s"] = [
        _diff(s, r) for s, r in zip(effective_velocity, data["real_wheel_velocity"])
    ]
    return data


# _safe_float / _safe_int are imported from tools.plots._common.


def _diff(a: float, b: float) -> float:
    if math.isnan(a) or math.isnan(b):
        return float("nan")
    return a - b


def _series_with_fallback(primary: list[float], fallback: list[float]) -> list[float]:
    return [fb if math.isnan(v) else v for v, fb in zip(primary, fallback)]


# =================================================================
# Episode segmentation
# =================================================================

def _segment_episodes(data: dict, pad_s: float) -> list[dict]:
    """Build the list of takeover episodes."""
    times = data["times"]
    n = len(times)
    if n == 0:
        return []

    hard_starts = [i for i, v in enumerate(data["event_takeover_start"]) if v]
    soft_blocks = _soft_accel_blocks(data)
    if not hard_starts and not soft_blocks:
        return []

    reengages = [i for i, v in enumerate(data["event_re_engage_start"]) if v]

    episodes: list[dict] = []
    for start_idx in hard_starts:
        # Re-engage that ends this episode = first re-engage strictly
        # after the entry event but before the next takeover start.
        next_candidates = [idx for idx in hard_starts if idx > start_idx]
        next_start = next_candidates[0] if next_candidates else n
        re_idx: int | None = None
        for r in reengages:
            if start_idx < r < next_start:
                re_idx = r
                break

        episode_end = _hard_episode_end(data, re_idx, next_start)

        t_event = times[start_idx]
        t_re = times[re_idx] if re_idx is not None else None

        i_start = _index_at_or_before(times, t_event - pad_s)
        i_end_anchor = times[episode_end]
        i_end = _index_at_or_after(times, i_end_anchor + pad_s)

        body_start = start_idx
        body_end = episode_end
        peak_abs_angle = _peak_abs(data["angle_error"], body_start, body_end)
        peak_torque = _peak_abs(data["to_torque_est"], body_start, body_end)

        override_duration = max(0.0, times[episode_end] - t_event)

        re_outcome = _re_engage_outcome(
            data, body_start=body_start, body_end=body_end, re_idx=re_idx,
        )

        episodes.append({
            "index": 0,
            "kind": "takeover",
            "i_start": i_start,
            "i_end": i_end,
            "i_event": start_idx,
            "i_body_end": episode_end,
            "i_reengage": re_idx,
            "t_event": t_event,
            "t_reengage": t_re,
            "level": data["takeover_level"][start_idx],
            "reason": data["takeover_reason"][start_idx],
            "suppressed": bool(data["takeover_suppressed_by_grace"][start_idx]),
            "override_duration_s": override_duration,
            "re_engage_outcome": re_outcome,
            "peak_abs_angle_error": peak_abs_angle,
            "peak_torque_est": peak_torque,
        })
    hard_ranges = [(ep["i_event"], ep["i_body_end"]) for ep in episodes]
    for soft_start, soft_end in soft_blocks:
        if any(not (soft_end < lo or soft_start > hi) for lo, hi in hard_ranges):
            continue
        t_event = times[soft_start]
        i_start = _index_at_or_before(times, t_event - pad_s)
        i_end = _index_at_or_after(times, times[soft_end] + pad_s)
        episodes.append({
            "index": 0,
            "kind": "soft_accel",
            "i_start": i_start,
            "i_end": i_end,
            "i_event": soft_start,
            "i_body_end": soft_end,
            "i_reengage": None,
            "t_event": t_event,
            "t_reengage": None,
            "level": "SOFT_ACCEL",
            "reason": "SOFT_ACCEL",
            "suppressed": False,
            "override_duration_s": max(0.0, times[soft_end] - t_event),
            "re_engage_outcome": "n/a (soft-accel)",
            "peak_abs_angle_error": _peak_abs(data["angle_error"], soft_start, soft_end),
            "peak_torque_est": _peak_abs(data["to_torque_est"], soft_start, soft_end),
        })
    episodes.sort(key=lambda ep: ep["t_event"])
    for ordinal, ep in enumerate(episodes, start=1):
        ep["index"] = ordinal
    return episodes


def _hard_episode_end(data: dict, re_idx: int | None, next_start: int) -> int:
    if re_idx is None:
        return min(next_start, len(data["times"])) - 1
    limit = min(next_start, len(data["times"]))
    end = limit - 1
    for j in range(re_idx + 1, limit):
        rejection = data["re_engage_rejection"][j]
        if rejection and rejection != "NONE":
            return j
        if data["states"][j] == "AUTOMATED_DRIVING":
            return j
    return end


def _soft_accel_blocks(data: dict) -> list[tuple[int, int]]:
    flags = [
        level == "SOFT_ACCEL" or (not math.isnan(intensity) and intensity > 0.0)
        for level, intensity in zip(data["takeover_level"], data["soft_accel_intensity"])
    ]
    blocks: list[tuple[int, int]] = []
    start: int | None = None
    for i, flag in enumerate(flags):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            blocks.append((start, i - 1))
            start = None
    if start is not None:
        blocks.append((start, len(flags) - 1))
    return blocks


def _index_at_or_before(times: list[float], target: float) -> int:
    """Largest index i with ``times[i] <= target`` (clamped to 0)."""
    last = 0
    for i, t in enumerate(times):
        if t <= target:
            last = i
        else:
            break
    return last


def _index_at_or_after(times: list[float], target: float) -> int:
    """Smallest index i with ``times[i] >= target`` (clamped to last)."""
    for i, t in enumerate(times):
        if t >= target:
            return i
    return len(times) - 1


def _peak_abs(values: list[float], start: int, end: int) -> float:
    peak = 0.0
    for v in values[start:end + 1]:
        if math.isnan(v):
            continue
        a = abs(v)
        if a > peak:
            peak = a
    return peak


def _re_engage_outcome(
    data: dict, body_start: int, body_end: int, re_idx: int | None,
) -> str:
    """Summarise what happened at re-engage."""
    if re_idx is None:
        return "none attempted"

    # Look for a non-NONE rejection in [body_start .. body_end].
    for rej in data["re_engage_rejection"][body_start:body_end + 1]:
        if rej and rej != "NONE":
            return rej

    for state in data["states"][re_idx:body_end + 1]:
        if state == "AUTOMATED_DRIVING":
            return "SUCCESS"
    return "IN_PROGRESS"


# =================================================================
# Per-episode rendering
# =================================================================

def _render_episode_figure(
    episode_index: int,
    episode: dict,
    episodes: list[dict],
    data: dict,
    thresholds: dict,
    profile_snapshot: dict | None,
) -> plt.Figure:
    i_start = episode["i_start"]
    i_end = episode["i_end"]
    sl = slice(i_start, i_end + 1)
    t = data["times"][sl]

    fig, axes = plt.subplots(7, 1, figsize=(16, 22), sharex=False,
                             gridspec_kw={'height_ratios':
                                          [1.5, 2.5, 2, 2.5, 2, 2, 1.2]})
    (ax_state, ax_angle, ax_vel, ax_torque,
     ax_pedal, ax_blend, ax_waterfall) = axes

    # ``fig.canvas.manager`` is ``None`` on the Agg backend used when
    # ``--out`` is set; only attempt the cosmetic window-title call on
    # interactive backends.
    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title(
            f"Takeover Episode {episode_index} / {len(episodes)}"
        )
    title_kind = "Soft-accel Episode" if episode["kind"] == "soft_accel" else "Takeover Episode"
    suptitle_text = (
        f"{title_kind} {episode_index} of {len(episodes)} – "
        f"level={episode['level']}  reason={episode['reason']}"
    )

    state_blocks = _compute_state_blocks(t, data["states"][sl])
    fault_blocks = _compute_bool_blocks(t, data["fault_active"][sl])

    # Apply state background to the time-aligned panels (1..6) only.
    for ax in (ax_state, ax_angle, ax_vel, ax_torque, ax_pedal, ax_blend):
        _apply_state_background(ax, state_blocks)
        _apply_fault_active_spans(ax, fault_blocks)
        if t:
            ax.set_xlim(t[0], t[-1])

    _render_state_panel(ax_state, t, data, sl, episode)
    _render_angle_panel(ax_angle, t, data, sl, thresholds)
    _render_velocity_panel(ax_vel, t, data, sl, thresholds)
    _render_torque_panel(ax_torque, t, data, sl, thresholds)
    _render_pedal_panel(ax_pedal, t, data, sl, thresholds)
    _render_blend_panel(ax_blend, t, data, sl, episode)
    _render_waterfall_panel(ax_waterfall, episodes, episode_index)

    ax_blend.set_xlabel('Time (s)', fontweight='bold')

    # Per-episode statistics text box (right side).
    stats_text = _episode_stats_text(episode, data)
    fig.text(
        0.995, 0.55, stats_text,
        transform=fig.transFigure,
        fontsize=8, fontfamily='monospace',
        verticalalignment='center', horizontalalignment='right',
        bbox=dict(boxstyle='round,pad=0.5', facecolor='#f0f0f0',
                  edgecolor='#cccccc', alpha=0.9),
    )

    # Profile snapshot box (top-right, identical style to siblings).
    _render_profile_summary_box(fig, profile_snapshot)

    legend_patches = [Patch(color=c, alpha=0.4, label=s)
                      for s, c in STATE_COLORS.items()
                      if s not in INACTIVE_STATES]
    if fault_blocks:
        legend_patches.append(Patch(color=FAULT_ACTIVE_COLOR, alpha=0.25, label=FAULT_ACTIVE_LABEL))
    _apply_standard_figure_layout(
        fig,
        title=suptitle_text,
        legend_handles=legend_patches,
        right=0.82,
    )

    return fig


# ---- Panel 1: State timeline ------------------------------------

def _render_state_panel(ax, t, data, sl, episode) -> None:
    ax.set_yticks([])
    ax.set_ylabel('State', fontweight='bold')
    ax.set_title('System state & takeover entry', fontsize=10, loc='left')

    if not t:
        return

    # Vertical guides at the entry and re-engage events.
    t_event = episode["t_event"]
    if t[0] <= t_event <= t[-1]:
        ax.axvline(t_event, color=_LEVEL_COLORS.get(episode["level"], "#333333"),
                   lw=2, alpha=0.9)
        entry_label = "SOFT-ACCEL" if episode["kind"] == "soft_accel" else "ENTRY"
        ax.text(t_event, 0.5, f"  {entry_label} ({episode['level']})",
                transform=ax.get_xaxis_transform(),
                fontsize=8, fontweight='bold',
                color=_LEVEL_COLORS.get(episode["level"], "#333333"),
                verticalalignment='center')

    if episode["t_reengage"] is not None and t[0] <= episode["t_reengage"] <= t[-1]:
        ax.axvline(episode["t_reengage"], color="#6a5acd", lw=2,
                   alpha=0.9, linestyle='--')
        ax.text(episode["t_reengage"], 0.85, "  RE-ENGAGE",
                transform=ax.get_xaxis_transform(),
                fontsize=8, color="#6a5acd",
                verticalalignment='center')

    # Grace badge.
    if episode["suppressed"]:
        ax.text(0.01, 0.5, "GRACE-SUPPRESSED",
                transform=ax.transAxes,
                fontsize=8, fontweight='bold', color='white',
                verticalalignment='center',
                bbox=dict(boxstyle='round,pad=0.3', facecolor='#e63946',
                          edgecolor='none', alpha=0.85))

    ax.grid(True, alpha=0.2, axis='x')


# ---- Panel 2: Angle conflict ------------------------------------

def _render_angle_panel(ax, t, data, sl, thresholds) -> None:
    angle_err = data["angle_error"][sl]
    abs_err = [abs(v) if not math.isnan(v) else float('nan') for v in angle_err]

    ax.plot(t, angle_err, color='#1f77b4', lw=1.4,
            label='effective angle conflict (signed)')
    ax.plot(t, abs_err, color='#1a1a2e', lw=1.0, alpha=0.7,
            linestyle='--', label='|angle_error|')
    ax.axhline(0, color='gray', lw=0.5, linestyle='--')

    th_signed = thresholds.get("max_angle_error_deg")
    th_abs = thresholds.get("max_angle_error_abs_deg")
    if th_signed is not None:
        ax.axhline(th_signed, color='#e67e22', lw=1.0, linestyle=':',
                   alpha=0.8, label=f'max_angle_error_deg={th_signed}')
        ax.axhline(-th_signed, color='#e67e22', lw=1.0, linestyle=':',
                   alpha=0.8)
    if th_abs is not None:
        ax.axhline(th_abs, color='#e63946', lw=1.0, linestyle=':',
                   alpha=0.8, label=f'max_angle_error_abs_deg={th_abs}')

    ax.set_ylabel('Angle error (deg)', fontweight='bold')
    ax.set_title('Steering-angle conflict vs. effective target & debounce',
                 fontsize=10, loc='left')
    ax.legend(loc='upper left', fontsize=7, ncol=2)
    ax.grid(True, alpha=0.3)

    # Secondary axis: HARD enter/exit debounce counters.
    enter_vals = data["to_hard_enter"][sl]
    exit_vals = data["to_hard_exit"][sl]
    if any(not math.isnan(v) and v != 0 for v in enter_vals + exit_vals):
        ax2 = ax.twinx()
        ax2.fill_between(t, 0, enter_vals, color='#e63946', alpha=0.18,
                         step='post', label='to_hard_enter')
        ax2.fill_between(t, 0, exit_vals, color='#2a9d8f', alpha=0.18,
                         step='post', label='to_hard_exit')
        ax2.set_ylabel('Debounce counters', color='#666666', fontsize=8)
        ax2.legend(loc='upper right', fontsize=7)


# ---- Panel 3: Velocity conflict ---------------------------------

def _render_velocity_panel(ax, t, data, sl, thresholds) -> None:
    vel_err = data["velocity_error_deg_s"][sl]
    ax.plot(t, vel_err, color='darkorange', lw=1.4,
            label='effective velocity conflict')
    ax.axhline(0, color='gray', lw=0.5, linestyle='--')

    th_vel = thresholds.get("max_vel_error_deg_s")
    if th_vel is not None:
        ax.axhline(th_vel, color='#e63946', lw=1.0, linestyle=':',
                   alpha=0.8, label=f'max_vel_error_deg_s={th_vel}')
        ax.axhline(-th_vel, color='#e63946', lw=1.0, linestyle=':',
                   alpha=0.8)

    ax.set_ylabel('Velocity error (deg/s)', fontweight='bold')
    ax.set_title('Velocity conflict vs. effective target & raw HARD/SOFT strip',
                 fontsize=10, loc='left')
    ax.legend(loc='upper left', fontsize=7)
    ax.grid(True, alpha=0.3)

    # Boolean strip at the bottom (using axes-fraction y for layout).
    raw_hard = data["to_raw_is_hard"][sl]
    raw_soft = data["to_raw_is_soft"][sl]
    if any(raw_hard) or any(raw_soft):
        # Anchor a thin secondary axis under the panel using twinx.
        ax2 = ax.twinx()
        ax2.set_ylim(0, 1)
        ax2.set_yticks([])
        # Render HARD/SOFT markers in a single vectorized scatter call
        # per channel instead of one artist per sample, so cost scales
        # with active samples rather than total telemetry length.
        hard_times = [t_i for t_i, is_hard in zip(t, raw_hard) if is_hard]
        soft_times = [t_i for t_i, is_soft in zip(t, raw_soft) if is_soft]
        if hard_times:
            ax2.scatter(hard_times, [0.85] * len(hard_times),
                        marker='|', color='#e63946', s=64)
        if soft_times:
            ax2.scatter(soft_times, [0.65] * len(soft_times),
                        marker='|', color='#f4a261', s=64)
        ax2.text(1.005, 0.85, 'HARD', transform=ax2.transAxes,
                 color='#e63946', fontsize=7, verticalalignment='center')
        ax2.text(1.005, 0.65, 'SOFT', transform=ax2.transAxes,
                 color='#f4a261', fontsize=7, verticalalignment='center')


# ---- Panel 4: Torque estimate -----------------------------------

def _render_torque_panel(ax, t, data, sl, thresholds) -> None:
    torque = data["to_torque_est"][sl]

    # Background bands for HARD/SOFT latches.
    hard_blocks = _compute_bool_blocks(t, data["to_hard_latched"][sl])
    soft_blocks = _compute_bool_blocks(t, data["to_soft_latched"][sl])
    for t0, t1 in soft_blocks:
        ax.axvspan(t0, t1, color='#f4a261', alpha=0.18, lw=0)
    for t0, t1 in hard_blocks:
        ax.axvspan(t0, t1, color='#e63946', alpha=0.20, lw=0)

    ax.plot(t, torque, color='#9b59b6', lw=1.6, label='to_torque_est')
    ax.axhline(0, color='gray', lw=0.5, linestyle='--')

    th_torque = thresholds.get("torque_hard_threshold")
    if th_torque is not None and th_torque > 0:
        ax.axhline(th_torque, color='#e63946', lw=1.0, linestyle=':',
                   alpha=0.8, label=f'torque_hard_threshold={th_torque}')
        ax.axhline(-th_torque, color='#e63946', lw=1.0, linestyle=':',
                   alpha=0.8)

    ax.set_ylabel('Torque estimate', fontweight='bold')
    ax.set_title('TorqueEstimator output & latch bands (red=HARD, orange=SOFT)',
                 fontsize=10, loc='left')
    ax.legend(loc='upper left', fontsize=7)
    ax.grid(True, alpha=0.3)


# ---- Panel 5: Pedal channels ------------------------------------

def _render_pedal_panel(ax, t, data, sl, thresholds) -> None:
    accel = data["pedal_accelerator"][sl]
    brake = data["pedal_brake"][sl]
    sim_override = data["sim_accel_override"][sl]

    ax.plot(t, accel, color='#2ecc71', lw=1.5, label='pedal_accelerator')
    if any(not math.isnan(v) and v != 0 for v in sim_override):
        ax.plot(t, sim_override, color='#27ae60', lw=1.0,
                linestyle='--', alpha=0.7, label='sim_accel_override')
    ax.plot(t, brake, color='#e74c3c', lw=1.5, label='pedal_brake')

    th_soft = thresholds.get("soft_accel_threshold")
    th_hard = thresholds.get("hard_accel_threshold")
    th_brake = thresholds.get("brake_takeover_threshold")
    if th_soft is not None:
        ax.axhline(th_soft, color='#f4a261', lw=0.8, linestyle=':',
                   alpha=0.8, label=f'soft_accel={th_soft}')
    if th_hard is not None:
        ax.axhline(th_hard, color='#e63946', lw=0.8, linestyle=':',
                   alpha=0.8, label=f'hard_accel={th_hard}')
    if th_brake is not None:
        ax.axhline(th_brake, color='#c0392b', lw=0.8, linestyle='-.',
                   alpha=0.7, label=f'brake_takeover={th_brake}')

    ax.set_ylabel('Pedal (0-1)', fontweight='bold')
    ax.set_ylim(-0.05, 1.10)
    ax.set_title('Pedal channels vs. detector thresholds',
                 fontsize=10, loc='left')
    ax.legend(loc='upper left', fontsize=7, ncol=3)
    ax.grid(True, alpha=0.3)


# ---- Panel 6: Blending / re-engage ------------------------------

def _render_blend_panel(ax, t, data, sl, episode) -> None:
    progress = data["re_engage_progress"][sl]
    blend_alpha = data["blend_alpha"][sl]
    blend_is_blending = data["blend_is_blending"][sl]

    has_progress = any(not math.isnan(v) and v > 0 for v in progress)
    has_blend = any(not math.isnan(v) and v > 0 for v in blend_alpha)

    if has_progress:
        ax.plot(t, progress, color='#6a5acd', lw=2.0,
                label='re_engage_progress')
    if has_blend:
        ax.plot(t, blend_alpha, color='#3498db', lw=1.2,
                linestyle='--', alpha=0.8, label='blend_alpha')
    for t0, t1 in _compute_bool_blocks(t, blend_is_blending):
        ax.axvspan(t0, t1, color='#3498db', alpha=0.12, lw=0)

    ax.set_ylabel('Progress / alpha (0-1)', fontweight='bold')
    ax.set_ylim(-0.05, 1.15)
    ax.set_title('Blending & re-engage progress', fontsize=10, loc='left')
    ax.grid(True, alpha=0.3)
    if has_progress or has_blend:
        ax.legend(loc='upper left', fontsize=7)

    # Vertical line at re-engage start, with rejection annotation if any.
    if episode["t_reengage"] is not None and t and t[0] <= episode["t_reengage"] <= t[-1]:
        ax.axvline(episode["t_reengage"], color='#6a5acd', lw=1.5,
                   linestyle='--', alpha=0.9)
    outcome = episode["re_engage_outcome"]
    if outcome not in ("SUCCESS", "none attempted"):
        ax.text(0.99, 0.95, f"re-engage: {outcome}",
                transform=ax.transAxes,
                fontsize=9, fontweight='bold',
                color='white', verticalalignment='top',
                horizontalalignment='right',
                bbox=dict(boxstyle='round,pad=0.3', facecolor='#e63946',
                          edgecolor='none', alpha=0.85))


# ---- Panel 7: Cross-episode waterfall ---------------------------

def _render_waterfall_panel(ax, episodes: list[dict], current_index: int) -> None:
    ax.set_title('All takeover / soft-accel episodes in this run',
                 fontsize=10, loc='left')
    ax.set_xlabel('Episode body duration (s)', fontweight='bold')
    ax.grid(True, axis='x', alpha=0.3)

    if not episodes:
        ax.text(0.5, 0.5, 'no episodes', transform=ax.transAxes,
                ha='center', va='center')
        return

    y_pos = list(range(len(episodes)))
    durations = [ep["override_duration_s"] for ep in episodes]
    colors = [_LEVEL_COLORS.get(ep["level"], "#bdbdbd") for ep in episodes]

    # Highlight the current episode with a thicker edge.
    edges = ['black' if ep["index"] == current_index else 'none'
             for ep in episodes]
    linewidths = [2.0 if ep["index"] == current_index else 0.0
                  for ep in episodes]

    ax.barh(y_pos, durations, color=colors, edgecolor=edges,
            linewidth=linewidths, alpha=0.85)

    # Short tick labels avoid clipping at the figure's left margin; the
    # takeover reason rides along with the duration annotation instead.
    labels = [f"#{ep['index']} {ep['level']}" for ep in episodes]
    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels, fontsize=7)
    ax.invert_yaxis()

    # Headroom so the trailing duration label of the longest bar is not
    # clipped at the right axes edge.
    max_dur = max(durations) if durations else 0.0
    if max_dur > 0.0:
        ax.set_xlim(0.0, max_dur * 1.25)
    for y, d, ep in zip(y_pos, durations, episodes):
        ax.text(d, y, f" {d:.2f} s ({ep['reason']})", va='center', fontsize=7)


# =================================================================
# Per-episode stats text box
# =================================================================

def _episode_stats_text(episode: dict, data: dict | None = None) -> str:
    lines = [
        f"Episode #{episode['index']}",
        "=" * 28,
        "",
        f"  level:        {episode['level']}",
        f"  reason:       {episode['reason']}",
        f"  t_event:      {episode['t_event']:.3f} s",
    ]
    if episode["t_reengage"] is not None:
        lines.append(f"  t_re-engage:  {episode['t_reengage']:.3f} s")
    else:
        lines.append("  t_re-engage:  -")
    lines += [
        f"  duration:     {episode['override_duration_s']:.3f} s",
        f"  re-engage:    {episode['re_engage_outcome']}",
        "",
        "--- Peaks ---",
        f"  |angle_error|: {episode['peak_abs_angle_error']:.2f} deg",
        f"  |to_torque|:   {episode['peak_torque_est']:.2f}",
        "",
        f"  grace-suppressed: {'YES' if episode['suppressed'] else 'no'}",
    ]
    if data is not None and data.get("_has_fault_steering"):
        lines.extend(["", *_episode_fault_lines(episode, data)])
    return "\n".join(lines)


def _episode_fault_lines(episode: dict, data: dict) -> list[str]:
    """Return per-episode steering fault-injection overlap details."""
    start = episode["i_event"]
    end = episode["i_body_end"] + 1
    active = data["fault_active"][start:end]
    delta = data["fault_delta_deg"][start:end]
    modes = data.get("fault_mode", [])[start:end]
    reasons = data.get("fault_takeover_reason", [])[start:end]
    times = data["times"][start:end]
    active_times = [t for t, flag in zip(times, active) if flag]
    active_delta = []
    for value, flag in zip(delta, active):
        if not flag:
            continue
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(numeric):
            active_delta.append(abs(numeric))
    first_active = active_times[0] if active_times else None
    lines = [
        "--- Steering fault ---",
        f"  overlap:      {'YES' if active_times else 'no'}",
        f"  max |delta|:  {max(active_delta, default=0.0):.1f} deg",
    ]
    active_modes = _unique_active_strings(modes, active, skip={"UNKNOWN"})
    if active_modes:
        lines.append(f"  mode:         {', '.join(active_modes)}")
    active_reasons = _unique_active_strings(reasons, active, skip={"NONE", "UNKNOWN"})
    if active_reasons:
        lines.append(f"  reason:       {', '.join(active_reasons)}")
    if first_active is not None:
        lines.append(f"  fault→event:  {episode['t_event'] - first_active:.3f} s")
    else:
        lines.append("  fault→event:  -")
    return lines


def _unique_active_strings(values: list, active: list, *, skip: set[str]) -> list[str]:
    """Return unique string values for active fault samples."""
    unique: list[str] = []
    seen: set[str] = set()
    for value, flag in zip(values, active):
        if not flag:
            continue
        text = str(value).strip()
        if not text or text in skip or text in seen:
            continue
        seen.add(text)
        unique.append(text)
    return unique


# =================================================================
# Profile snapshot loading & summary box
# =================================================================

# _load_profile_snapshot is imported from tools.plots._common.


def _extract_thresholds(profile: dict | None) -> dict:
    """Pull the takeover-detector thresholds from ``profile.json``."""
    if not isinstance(profile, dict):
        return {}
    block = profile.get("takeover")
    if not isinstance(block, dict):
        return {}
    keys = (
        "max_angle_error_deg",
        "max_angle_error_abs_deg",
        "max_vel_error_deg_s",
        "soft_accel_threshold",
        "hard_accel_threshold",
        "brake_takeover_threshold",
        "torque_hard_threshold",
    )
    out: dict[str, float] = {}
    for k in keys:
        v = block.get(k)
        if isinstance(v, int | float):
            out[k] = float(v)
    return out


def _profile_summary_lines(profile: dict) -> list[str]:
    def _get(path: str, default: str = "?"):
        cur = profile
        for key in path.split("."):
            if not isinstance(cur, dict) or key not in cur:
                return default
            cur = cur[key]
        return cur

    lines = [
        "RunProfile",
        "=" * 22,
        f"  wheel:       {_get('wheel')}",
        f"  simulator:   {_get('simulator')}",
        f"  takeover:    {_get('takeover_strategy')}",
        f"  steering:    {_get('steering_model')}",
    ]
    block = profile.get("takeover")
    if isinstance(block, dict):
        lines.append("")
        lines.append("--- Takeover thresholds ---")
        for k in (
            "max_angle_error_deg", "max_angle_error_abs_deg",
            "max_vel_error_deg_s",
            "soft_accel_threshold", "hard_accel_threshold",
            "brake_takeover_threshold", "torque_hard_threshold",
        ):
            v = block.get(k)
            if v is not None:
                lines.append(f"  {k}: {v}")
    return lines


def _render_profile_summary_box(fig, profile: dict | None) -> None:
    if not profile:
        return
    text = "\n".join(_profile_summary_lines(profile))
    fig.text(
        0.995, 0.995, text,
        transform=fig.transFigure,
        fontsize=7, fontfamily="monospace",
        verticalalignment="top", horizontalalignment="right",
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#f0f0f0",
                  edgecolor="#cccccc", alpha=0.9),
    )


# =================================================================
# Background helpers (state and bool blocks)
# =================================================================

# _compute_state_blocks/_compute_bool_blocks/_apply_state_background now
# live in tools.plots._common (imported at module top).


# =================================================================
# CLI entry
# =================================================================

if __name__ == "__main__":
    raise SystemExit(main())
