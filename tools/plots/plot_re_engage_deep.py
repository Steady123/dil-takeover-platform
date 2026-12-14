"""Cross-episode overlay of every re-engage attempt.

Usage: ``python tools/plots/plot_re_engage_deep.py [RUN_DIR|CSV] [--out out.png]``.
Panels show progress overlays, trajectory alpha overlays, rejection counts,
and episode durations.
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
from tools.plots._common import (
    apply_standard_figure_layout,
    interactive_show,
)
from tools.plots._loader import (
    COL,
    ColumnSpec,
    TelemetrySchema,
    load_telemetry,
)

# Resolution of the normalised time axis (sample count for resampled
# overlay curves). 200 points is plenty given typical episode lengths
# of 0.5-3 s at 100 Hz.
_NORMALISED_AXIS_RESOLUTION = 200

# Colorblind-safe outcome palette (Okabe-Ito): success = bluish green,
# rejected = vermillion, in-progress = orange. Red/green pairs are
# avoided so deutan/protan viewers can still separate the outcomes.
_SUCCESS_COLOR = '#009E73'
_SUCCESS_EDGE = '#00543e'
_REJECTED_COLOR = '#D55E00'
_REJECTED_EDGE = '#7a3600'
_IN_PROGRESS_COLOR = '#E69F00'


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
            "plot_re_engage_deep: no active frames in telemetry CSV "
            "(file is empty or only INIT/IDLE rows remain after filtering); "
            "nothing to plot.",
            file=sys.stderr,
        )
        return 0

    episodes = _segment_episodes(data)
    if not episodes:
        print(
            "plot_re_engage_deep: no re-engage episodes detected in this run.",
            file=sys.stderr,
        )
        return 0

    fig = build_figure(data, episodes)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.out, dpi=120)
        plt.close(fig)
        print(f"plot_re_engage_deep: wrote {args.out}")
    else:
        interactive_show(fig)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Overlay every re-engage episode in one telemetry run on a "
            "normalised time axis. With no PATH argument the most recently "
            "modified runs/*/telemetry.csv is used."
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
# Episode segmentation
# =================================================================

def _segment_episodes(data: dict) -> list[dict]:
    """Return one dict per re-engage episode found in ``data``."""
    episodes: list[dict] = []
    states = data["states"]
    times = data["times"]
    flanks = data["event_re_engage_start"]
    rejections = data["re_engage_rejections"]

    n = len(states)
    i = 0
    while i < n:
        if not flanks[i]:
            i += 1
            continue
        start = i
        # Walk forward while still in RE_ENGAGING.
        j = start
        while j < n and states[j] == "RE_ENGAGING":
            j += 1
        end = j - 1 if j > start else start
        # Determine outcome: success, in-progress (EOF), or rejected.
        in_progress = j >= n  # run ended while still RE_ENGAGING
        if in_progress:
            success = False
            next_state = states[end]
        else:
            next_state = states[j]
            success = next_state == "AUTOMATED_DRIVING"
        rej = "IN_PROGRESS" if in_progress else "NONE"
        if not in_progress:
            # Pick the strongest rejection reason inside the window.
            for k in range(start, end + 1):
                r = rejections[k]
                if r and r != "NONE":
                    rej = r
        duration = max(0.0, times[end] - times[start])
        episodes.append({
            "start_idx": start, "end_idx": end,
            "success": success, "rejection": rej,
            "duration_s": duration,
            "in_progress": in_progress,
        })
        i = max(end + 1, start + 1)
    return episodes


# =================================================================
# Figure builder
# =================================================================

def build_figure(data: dict, episodes: list[dict]) -> plt.Figure:
    """Render the overlay dashboard and return the figure."""
    fig, axes = plt.subplots(2, 2, figsize=(15, 10))
    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title(
            "Re-Engage Deep - Cross-Episode Overlay",
        )

    (ax_progress, ax_alpha), (ax_rejections, ax_durations) = axes

    success_count = sum(1 for ep in episodes if ep["success"])
    in_progress_count = sum(1 for ep in episodes if ep.get("in_progress"))
    failure_count = len(episodes) - success_count - in_progress_count

    _panel_progress_overlay(ax_progress, data, episodes)
    _panel_alpha_overlay(ax_alpha, data, episodes)
    _panel_rejections(ax_rejections, episodes, data["_has_re_engage_rejection"])
    _panel_durations(ax_durations, episodes)

    legend_patches = [
        Patch(color=_SUCCESS_COLOR, alpha=0.7, label=f'success ({success_count})'),
        Patch(color=_REJECTED_COLOR, alpha=0.7, label=f'rejected ({failure_count})'),
    ]
    if in_progress_count:
        legend_patches.append(
            Patch(color=_IN_PROGRESS_COLOR, alpha=0.7, label=f'in-progress ({in_progress_count})')
        )
    apply_standard_figure_layout(
        fig,
        title=f"Re-Engage Deep - {len(episodes)} episode(s)",
        legend_handles=legend_patches,
    )
    return fig


# =================================================================
# Panels
# =================================================================

def _panel_progress_overlay(ax, data: dict, episodes: list[dict]) -> None:
    ax.set_title("re_engage_progress (normalised time)", fontweight='bold')
    _plot_overlay(ax, data["re_engage_progress"], episodes)
    ax.set_xlabel("normalised episode time (0..1)")
    ax.set_ylabel("re_engage_progress")
    ax.set_ylim(-0.05, 1.1)
    ax.grid(True, alpha=0.3)


def _panel_alpha_overlay(ax, data: dict, episodes: list[dict]) -> None:
    ax.set_title("blend_alpha (normalised time)", fontweight='bold')
    if not data["_has_blend_alpha"]:
        _empty_axes(ax, "blend_alpha column not present in telemetry")
        return
    _plot_overlay(ax, data["blend_alpha"], episodes)
    ax.set_xlabel("normalised episode time (0..1)")
    ax.set_ylabel("blend_alpha")
    ax.set_ylim(-0.05, 1.1)
    ax.grid(True, alpha=0.3)


def _plot_overlay(ax, signal: list[float], episodes: list[dict]) -> None:
    grid = np.linspace(0.0, 1.0, _NORMALISED_AXIS_RESOLUTION)
    for ep in episodes:
        s, e = ep["start_idx"], ep["end_idx"]
        if e <= s:
            continue
        seg = signal[s:e + 1]
        x_local = np.linspace(0.0, 1.0, len(seg))
        y_resampled = np.interp(grid, x_local, seg)
        if ep["success"]:
            color = _SUCCESS_COLOR
        elif ep.get("in_progress"):
            color = _IN_PROGRESS_COLOR
        else:
            color = _REJECTED_COLOR
        ax.plot(grid, y_resampled, color=color, alpha=0.45, lw=1.2)


def _panel_rejections(ax, episodes: list[dict], has_rejection_col: bool) -> None:
    ax.set_title("Rejection reasons (per episode)", fontweight='bold')

    if not has_rejection_col:
        _empty_axes(ax, "re_engage_rejection column not present in telemetry")
        return

    counts: dict[str, int] = {}
    for ep in episodes:
        if ep["success"] or ep.get("in_progress"):
            continue
        reason = ep["rejection"] or "UNKNOWN"
        counts[reason] = counts.get(reason, 0) + 1

    if not counts:
        _empty_axes(ax, "no rejected episodes")
        return

    reasons = sorted(counts.keys())
    values = [counts[r] for r in reasons]
    ax.barh(reasons, values, color=_REJECTED_COLOR, edgecolor=_REJECTED_EDGE, alpha=0.85)
    for i, v in enumerate(values):
        ax.text(v, i, f" {v}", va='center', fontsize=9)
    ax.set_xlabel("rejected episodes")
    ax.grid(True, axis='x', alpha=0.3)


def _panel_durations(ax, episodes: list[dict]) -> None:
    ax.set_title("Episode durations (success vs. rejected)",
                 fontweight='bold')
    successes = [ep["duration_s"] for ep in episodes if ep["success"]]
    failures = [ep["duration_s"] for ep in episodes if not ep["success"]]
    if not successes and not failures:
        _empty_axes(ax, "no episodes")
        return

    all_durations = successes + failures
    upper = max(all_durations) if all_durations else 1.0
    bins = np.linspace(0.0, max(upper, 0.5), 12)
    if successes:
        ax.hist(successes, bins=bins, color=_SUCCESS_COLOR, alpha=0.7,
                edgecolor=_SUCCESS_EDGE, label=f'success ({len(successes)})')
    if failures:
        ax.hist(failures, bins=bins, color=_REJECTED_COLOR, alpha=0.7,
                edgecolor=_REJECTED_EDGE, label=f'rejected ({len(failures)})')
    ax.set_xlabel("episode duration (s)")
    ax.set_ylabel("episode count")
    ax.legend(loc='upper right', fontsize=8)
    ax.grid(True, alpha=0.3)


# =================================================================
# CSV / helpers
# =================================================================

_SCHEMA = TelemetrySchema(
    tool_name="plot_re_engage_deep",
    presence_flags=(
        ("_has_blend_alpha", COL.BLEND_ALPHA),
        ("_has_re_engage_rejection", COL.RE_ENGAGE_REJECTION),
    ),
    columns=(
        ColumnSpec("re_engage_progress", (COL.RE_ENGAGE_PROGRESS,)),
        ColumnSpec("re_engage_rejections", (COL.RE_ENGAGE_REJECTION,), kind="str"),
        ColumnSpec("blend_alpha", (COL.BLEND_ALPHA,)),
        ColumnSpec("event_re_engage_start", (COL.EVENT_RE_ENGAGE_START,), kind="int"),
    ),
)


def _read_csv(filepath: str) -> dict | None:
    """Load the telemetry columns the overlay panels need."""
    return load_telemetry(filepath, _SCHEMA)


def _empty_axes(ax, message: str) -> None:
    ax.text(0.5, 0.5, message, ha='center', va='center',
            transform=ax.transAxes, color='#888', fontsize=11, style='italic')
    ax.set_xticks([])
    ax.set_yticks([])


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
