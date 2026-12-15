"""Shared matplotlib helpers for ``tools/plots/plot_*.py`` plotters.

The cohesive helper groups now live in focused submodules; this module
keeps the command-line runner and the histogram / numerical-derivative /
profile-loader helpers, and re-exports the submodule symbols so existing
``from tools.plots._common import X`` imports keep working unchanged.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING

# Re-exported from ``tools._data_helpers`` so callers can import these
# names from either ``tools.plots._common`` or ``tools._data_helpers``.
from tools._data_helpers import (  # noqa: F401  (intentional re-export)
    INACTIVE_STATES,
    filter_active_rows,
    filter_rows_by_state,
    normalize_state_cell,
)
from tools._run_paths import TelemetryNotFoundError, resolve_telemetry_csv
from tools.plots._fault_steering import (  # noqa: F401  (intentional re-export)
    FAULT_ACTIVE_COLOR,
    FAULT_ACTIVE_LABEL,
    FAULT_STEERING_COLUMN_MAP,
    append_fault_steering_row,
    apply_fault_active_spans,
    compute_fault_active_blocks,
    extract_fault_steering_profile,
    fault_steering_columns_present,
    fault_steering_observed_stats,
    fault_steering_summary_lines,
    has_finite_nonzero_series,
    init_fault_steering_data,
)
from tools.plots._layout import (  # noqa: F401  (intentional re-export)
    STANDARD_LAYOUT,
    apply_standard_figure_layout,
    apply_state_background,
    safe_legend,
)
from tools.plots._row_values import (  # noqa: F401  (intentional re-export)
    first_present,
    row_float,
    row_int,
    row_str,
    safe_float,
    safe_int,
    validate_required_columns,
)
from tools.plots._state_colors import (  # noqa: F401  (intentional re-export)
    STATE_COLORS,
    compute_bool_blocks,
    compute_state_blocks,
)

if TYPE_CHECKING:
    from matplotlib.figure import Figure

    from tools.plots._loader import TelemetrySchema

# =================================================================
# Command-line runner
# =================================================================

def run_plotter(
    argv: list[str] | None,
    *,
    schema: TelemetrySchema,
    build_figure: Callable[..., Figure | None],
    description: str,
    extra_inputs: Callable[[Path], dict] | None = None,
) -> int:
    """Run one plotter from the command line: load a run, draw it, save or show it.

    Args:
        argv: Command-line arguments without the program name. ``None`` uses ``sys.argv``.
        schema: Columns and states to load. Its ``tool_name`` starts every message.
        build_figure: Called with the loaded data. Returns the figure, or ``None`` after
            printing why there is nothing to plot.
        description: One sentence for ``--help``.
        extra_inputs: Called with the path of ``telemetry.csv``. Returns further keyword
            arguments for ``build_figure``, for example the profile of the run.

    Returns:
        Exit code: 1 if the telemetry cannot be loaded, otherwise 0, also without a figure.
    """
    # pyplot: as in interactive_show(). _loader: it imports this module itself.
    import matplotlib.pyplot as plt

    from tools.plots._loader import load_telemetry

    args = _parse_plotter_args(argv, description)
    if args.out is not None:
        plt.switch_backend("Agg")

    try:
        csv_path = resolve_telemetry_csv(args.path)
    except TelemetryNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    data = load_telemetry(csv_path, schema)
    if data is None:
        return 1

    if not data["times"]:
        wanted, reason = "active", "only INIT/IDLE rows remain after filtering"
        if schema.include_states is not None:
            wanted, reason = " / ".join(sorted(schema.include_states)), "the run never entered this state"
        print(
            f"{schema.tool_name}: no {wanted} frames in telemetry CSV "
            f"(file is empty or {reason}); nothing to plot.",
            file=sys.stderr,
        )
        return 0

    extra = extra_inputs(csv_path) if extra_inputs is not None else {}
    fig = build_figure(data, **extra)
    if fig is None:
        return 0

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.out, dpi=120)
        plt.close(fig)
        print(f"{schema.tool_name}: wrote {args.out}")
    else:
        interactive_show(fig)
    return 0


def _parse_plotter_args(argv: list[str] | None, description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            f"{description} With no PATH argument the most recently modified "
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


def empty_axes(ax, message: str) -> None:
    """Show ``message`` in the middle of a panel that has no data.

    This also removes the ticks of all panels that share an axis with ``ax``.
    """
    ax.text(0.5, 0.5, message, ha="center", va="center",
            transform=ax.transAxes, color="#888", fontsize=11, style="italic")
    ax.set_xticks([])
    ax.set_yticks([])


# =================================================================
# Profile snapshot loader
# =================================================================

def load_profile_snapshot(csv_path) -> dict | None:
    """Return parsed ``profile.json`` next to ``csv_path``, or ``None``."""
    try:
        candidate = Path(csv_path).parent / "profile.json"
        if not candidate.is_file():
            return None
        with candidate.open(encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def load_run_metadata_snapshot(csv_path) -> dict | None:
    """Return parsed ``run_metadata.json`` next to ``csv_path``, or ``None``."""
    candidate = Path(csv_path).parent / "run_metadata.json"
    if not candidate.is_file():
        return None
    with candidate.open(encoding="utf-8") as fh:
        metadata = json.load(fh)
    if not isinstance(metadata, dict):
        raise ValueError(f"{candidate}: run metadata must be a JSON object")
    return metadata


# =================================================================
# Histogram helper (shared by the scenario plotters)
# =================================================================

def _freedman_diaconis_bins(values: list[float]) -> int:
    """Return a sensible histogram bin count via Freedman-Diaconis."""
    n = len(values)
    if n < 2:
        return 1
    sorted_values = sorted(values)
    q1 = sorted_values[max(0, int(round(0.25 * (n - 1))))]
    q3 = sorted_values[min(n - 1, int(round(0.75 * (n - 1))))]
    iqr = q3 - q1
    data_range = sorted_values[-1] - sorted_values[0]
    if iqr <= 0.0 or data_range <= 0.0:
        return min(50, max(1, n))
    bin_width = 2.0 * iqr / (n ** (1.0 / 3.0))
    if bin_width <= 0.0:
        return min(50, max(1, n))
    bins = int(math.ceil(data_range / bin_width))
    return max(5, min(120, bins))


def plot_hist_with_stats(
    ax,
    values: Iterable[float],
    *,
    label: str,
    units: str = "",
    percentiles: tuple[int, ...] = (50, 95, 99),
    abs_for_percentiles: bool = True,
    color: str = "#5b8def",
    edgecolor: str | None = None,
    bins: int | None = None,
    show_zero_line: bool = True,
    annotation_loc: str = "upper right",
    extra_lines: list[tuple[float, str]] | None = None,
    title: str | None = None,
) -> dict:
    """Render a histogram with annotated mean / RMS / percentile markers."""
    samples = [float(v) for v in values if v is not None]
    if not samples:
        return {}

    n = len(samples)
    mean = sum(samples) / n
    rms = (sum(v * v for v in samples) / n) ** 0.5

    if abs_for_percentiles:
        sorted_for_pct = sorted(abs(v) for v in samples)
    else:
        sorted_for_pct = sorted(samples)

    def _pct(p: int) -> float:
        idx = max(0, min(n - 1, int(round(p / 100.0 * (n - 1)))))
        return sorted_for_pct[idx]

    pct_values = {f"p{p}": _pct(p) for p in percentiles}

    n_bins = bins if bins is not None else _freedman_diaconis_bins(samples)

    if edgecolor is None:
        edgecolor = "#3a3a3a"

    ax.hist(
        samples, bins=n_bins, color=color, alpha=0.65,
        edgecolor=edgecolor, linewidth=0.4,
    )

    if show_zero_line:
        ax.axvline(0.0, color="gray", linewidth=0.6, linestyle="--")

    # Mean (solid) and percentile markers (dashed). Symmetric metrics
    # get mirrored markers so the magnitude is visible on both sides.
    ax.axvline(mean, color="#222222", linewidth=1.0, linestyle="-",
               alpha=0.8)
    pct_palette = ["#f39c12", "#e67e22", "#d62728"]
    for i, p in enumerate(percentiles):
        c = pct_palette[i % len(pct_palette)]
        v = pct_values[f"p{p}"]
        if abs_for_percentiles:
            ax.axvline(v, color=c, linewidth=0.9, linestyle=":", alpha=0.9)
            if v > 0.0:
                ax.axvline(-v, color=c, linewidth=0.9, linestyle=":", alpha=0.9)
        else:
            ax.axvline(v, color=c, linewidth=0.9, linestyle=":", alpha=0.9)

    if extra_lines:
        for value, line_label in extra_lines:
            try:
                fv = float(value)
            except (TypeError, ValueError):
                continue
            ax.axvline(fv, color="#c0392b", linewidth=1.1, linestyle="--",
                       alpha=0.85, label=line_label)
            if fv > 0.0:
                ax.axvline(-fv, color="#c0392b", linewidth=1.1, linestyle="--",
                           alpha=0.85)
        ax.legend(loc="upper left", fontsize=7)

    ax.set_title(title if title is not None else label, fontweight="bold")
    if units:
        ax.set_xlabel(f"{label.lower()} ({units})")
    else:
        ax.set_xlabel(label.lower())
    ax.set_ylabel("count")
    ax.grid(True, alpha=0.3)

    unit_suffix = f" {units}" if units else ""
    pct_lines = "\n".join(
        f"p{p}={pct_values[f'p{p}']:.2f}{unit_suffix}" for p in percentiles
    )
    if abs_for_percentiles:
        max_line = (
            f"max|x|={max(abs(min(samples)), abs(max(samples))):.2f}"
            f"{unit_suffix}"
        )
    else:
        max_line = f"max={max(samples):.2f}{unit_suffix}"
    text = (
        f"n={n}\n"
        f"mean={mean:.2f}{unit_suffix}\n"
        f"RMS={rms:.2f}{unit_suffix}\n"
        f"{pct_lines}\n"
        f"{max_line}"
    )
    if annotation_loc == "upper right":
        ax.text(
            0.97, 0.95, text,
            transform=ax.transAxes, fontsize=7, fontfamily="monospace",
            ha="right", va="top",
            bbox=dict(boxstyle="round,pad=0.25", facecolor="white",
                      edgecolor="#aaaaaa", alpha=0.85),
        )
    else:
        ax.text(
            0.03, 0.95, text,
            transform=ax.transAxes, fontsize=7, fontfamily="monospace",
            ha="left", va="top",
            bbox=dict(boxstyle="round,pad=0.25", facecolor="white",
                      edgecolor="#aaaaaa", alpha=0.85),
        )

    stats: dict = {"mean": mean, "rms": rms,
                   "min": min(samples), "max": max(samples)}
    stats.update(pct_values)
    return stats


# =================================================================
# Numerical derivatives (longitudinal vehicle dynamics)
# =================================================================

def derive_longitudinal_accel_jerk(
    times: Iterable[float],
    speed_kmh: Iterable[float],
    *,
    smoothing_window: int = 5,
) -> tuple[list[float], list[float]]:
    """Derive longitudinal acceleration and jerk from a speed signal."""
    t = [float(x) for x in times]
    v_kmh = [float(x) for x in speed_kmh]
    n = len(t)
    if n < 2 or len(v_kmh) != n:
        return ([0.0] * n, [0.0] * n)

    v_mps = [x / 3.6 for x in v_kmh]

    def _smooth(values: list[float], window: int) -> list[float]:
        if window <= 1 or window > len(values):
            return list(values)
        if window % 2 == 0:
            window += 1
        half = window // 2
        out = list(values)
        for i in range(half, len(values) - half):
            out[i] = sum(values[i - half:i + half + 1]) / window
        return out

    v_smoothed = _smooth(v_mps, smoothing_window)

    accel = [0.0] * n
    for i in range(1, n - 1):
        dt = t[i + 1] - t[i - 1]
        if dt > 0.0:
            accel[i] = (v_smoothed[i + 1] - v_smoothed[i - 1]) / dt
    if n >= 2:
        accel[0] = accel[1] if n > 1 else 0.0
        accel[-1] = accel[-2] if n > 1 else 0.0

    accel_smoothed = _smooth(accel, smoothing_window)

    jerk = [0.0] * n
    for i in range(1, n - 1):
        dt = t[i + 1] - t[i - 1]
        if dt > 0.0:
            jerk[i] = (accel_smoothed[i + 1] - accel_smoothed[i - 1]) / dt
    if n >= 2:
        jerk[0] = jerk[1]
        jerk[-1] = jerk[-2]

    return accel_smoothed, jerk


# =================================================================
# Interactive show wrapper (Ctrl+C-safe, deterministic teardown)
# =================================================================

def interactive_show(fig=None) -> None:
    """Block on ``plt.show()`` while staying responsive to Ctrl+C."""
    # Imported lazily so the rest of this module stays cheap to import
    # in tests / headless contexts.
    import matplotlib.pyplot as plt

    target = fig if fig is not None else plt.gcf()
    timer = None
    try:
        # Wake the interpreter every 200 ms so KeyboardInterrupt is
        # delivered promptly even while the GUI mainloop is blocked.
        timer = target.canvas.new_timer(interval=200)
        timer.add_callback(lambda: None)
        timer.start()
    except Exception:  # noqa: BLE001 -- timer is convenience, never required
        timer = None

    try:
        plt.show()
    except KeyboardInterrupt:
        # Operator-initiated abort: swallow so the script exits 0
        # rather than dumping a traceback on the console.
        pass
    finally:
        if timer is not None:
            try:
                timer.stop()
            except Exception:  # noqa: BLE001
                pass
        # Close the specific figure when one was passed (so callers
        # using ``interactive_show`` inside a per-episode loop do not
        # accidentally trash the other still-open figures), otherwise
        # close every figure so the backend releases its widgets.
        try:
            plt.close(target if fig is not None else "all")
        except Exception:  # noqa: BLE001
            pass
