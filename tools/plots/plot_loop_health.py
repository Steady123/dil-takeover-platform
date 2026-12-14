"""Control-loop timing and system-health regression chart.

Usage: ``python tools/plots/plot_loop_health.py [RUN_DIR|CSV] [--out out.png]``.
Panels show loop period, period histogram, deadline misses, simulator age,
watchdog counters, and optional FFB queue health.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Patch

sys.path.append(str(Path(__file__).resolve().parents[2]))

from config import SystemConfig  # noqa: E402
from config.carmaker_config import CarMakerConfig  # noqa: E402
from config.run_profile import WatchdogConfig  # noqa: E402
from tools._run_paths import TelemetryNotFoundError, resolve_telemetry_csv  # noqa: E402
from tools.plots._common import (  # noqa: E402
    INACTIVE_STATES,
    STATE_COLORS,
    apply_standard_figure_layout,
    apply_state_background,
    compute_state_blocks,
    interactive_show,
    load_profile_snapshot,
    load_run_metadata_snapshot,
)
from tools.plots._loader import (  # noqa: E402
    COL,
    ColumnSpec,
    TelemetrySchema,
    load_telemetry,
)

# =================================================================
# Watchdog budget configuration
# =================================================================
#
# Maps the ``wd_*_count`` columns produced by ``SafetyWatchdog.snapshot``
# onto their ``WatchdogConfig.*_max_cycles`` thresholds. The CSV does
# not store the active runtime config, so the plotter falls back to the
# dataclass defaults (and surfaces this caveat in the stats box).
_WD_DEFAULTS = WatchdogConfig()
_WD_BUDGETS: dict[str, tuple[str, int]] = {
    "wd_loop_overrun_count":  ("LOOP_OVERRUN",   _WD_DEFAULTS.loop_overrun_max_cycles),
    "wd_stale_sim_count":     ("STALE_SIM",      _WD_DEFAULTS.stale_sim_max_cycles),
    "wd_endstop_count":       ("ENDSTOP",        _WD_DEFAULTS.endstop_max_cycles),
    "wd_stall_count":         ("STALL",          _WD_DEFAULTS.stall_max_cycles),
    "wd_mismatch_count":      ("MISMATCH",       _WD_DEFAULTS.mismatch_max_cycles),
    "wd_runaway_count":       ("RUNAWAY",        _WD_DEFAULTS.runaway_max_cycles),
    "wd_stuck_fault_count":   ("STUCK_FAULT",    _WD_DEFAULTS.stuck_fault_max_cycles),
}

# Distinct, colour-blind-friendly palette for the seven watchdog checks.
_WD_COLORS = [
    "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728",
    "#9467bd", "#8c564b", "#17becf",
]

# CarMaker adapter stale-timeout, used as the "stale" reference line on
# the sim-age panel. Single source of truth lives in
# :data:`CarMakerConfig.STALE_TIMEOUT_S` so the adapter and plotter can
# never drift apart.
_SIM_STALE_TIMEOUT_MS = CarMakerConfig.STALE_TIMEOUT_S * 1000.0

_HEIGHT_RATIOS_WITH_FFBQ = [2, 1.6, 1.5, 1.6, 2, 1.2]
_HEIGHT_RATIOS_NO_FFBQ = [2, 1.6, 1.5, 1.6, 2]
_FIG_HEIGHT_WITH_FFBQ = 18
_FIG_HEIGHT_NO_FFBQ = 16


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

    data = _read_csv(filepath)
    if data is None:
        return 1
    try:
        run_metadata = load_run_metadata_snapshot(filepath)
        loop_hz = _target_loop_hz_from_metadata(run_metadata, data)
    except (OSError, ValueError) as exc:
        print(f"plot_loop_health: invalid run metadata: {exc}", file=sys.stderr)
        return 1

    profile_snapshot = load_profile_snapshot(filepath)
    watchdog_budgets, watchdog_source = _watchdog_budgets_from_profile(
        profile_snapshot,
        loop_hz=loop_hz,
    )

    if not data["times"]:
        print(
            "plot_loop_health: no active frames in telemetry CSV "
            "(file is empty or contains only INIT/IDLE rows); nothing to plot.",
            file=sys.stderr,
        )
        return 0

    # --- Derive auxiliary signals -------------------------------------
    target_dt_ms = 1000.0 / loop_hz
    dt_ms = [v * 1000.0 for v in data["dt_raw"]]
    window_frames = max(1, round(loop_hz))
    jitter_ms = _rolling_std(dt_ms, window=window_frames)  # 1 s window
    miss_per_cycle = _diff_clipped_to_01(data["loop_deadline_misses"])
    miss_rolling_pct = [
        100.0 * v for v in _rolling_mean(miss_per_cycle, window=window_frames)
    ]

    sim_age_ms = data["sim_age_ms"]
    if "sim_age_ms" not in data["_present_columns"]:
        # Fallback for runs that pre-date the ``sim_age_ms`` column:
        # derive age from ``sim_update_seq`` stagnation × dt. We rely on
        # column presence (not "all values are zero") so that a quiet
        # in-process run that legitimately reports ``0.0 ms`` is not
        # silently overwritten with the seq-derived approximation.
        sim_age_ms = _derive_sim_age_ms(
            data["sim_update_seq"], data["dt"], loop_hz=loop_hz,
        )

    has_ffbq = "ffbq_updates" in data["_present_columns"]

    state_blocks = compute_state_blocks(data["times"], data["states"])

    # --- Figure layout ------------------------------------------------
    fig, axes = _make_axes(has_ffbq)
    if has_ffbq:
        ax_period, ax_hist, ax_miss, ax_sim, ax_wd, ax_ffbq = axes
    else:
        ax_period, ax_hist, ax_miss, ax_sim, ax_wd = axes
        ax_ffbq = None

    try:
        manager = fig.canvas.manager
    except AttributeError:
        manager = None
    if manager is not None and hasattr(manager, "set_window_title"):
        manager.set_window_title("Loop Health - Timing & System Diagnostics")

    # Time-axis panels share x; histogram is independent.
    for ax in (ax_period, ax_miss, ax_sim, ax_wd):
        apply_state_background(ax, state_blocks)
    if ax_ffbq is not None:
        apply_state_background(ax_ffbq, state_blocks)

    # =============================================================
    # Panel 1: Loop period over time + jitter
    # =============================================================
    t = data["times"]
    ax_period.plot(t, dt_ms, color='#1f77b4', lw=0.8, label='dt_raw (ms)', alpha=0.85)
    ax_period.axhline(target_dt_ms, color='black', linewidth=1.0,
                      linestyle='--', label=f'target {target_dt_ms:.2f} ms')
    # Mark the cycles where the loop replaced the measured dt with the
    # nominal value (debugger pauses, scheduler hiccups).
    clamped_t = [t[i] for i, c in enumerate(data["dt_clamped"]) if c]
    clamped_y = [dt_ms[i] for i, c in enumerate(data["dt_clamped"]) if c]
    if clamped_t:
        ax_period.scatter(clamped_t, clamped_y, color='red', marker='x',
                          s=22, zorder=5, label=f'clamped ({len(clamped_t)})')
    ax_period.set_ylabel('Loop period (ms)', fontweight='bold')
    ax_period.legend(loc='upper left', fontsize=8)
    ax_period.grid(True, alpha=0.3)

    ax_jitter = ax_period.twinx()
    ax_jitter.plot(t, jitter_ms, color='#ff7f0e', lw=1.0, alpha=0.7,
                   label='jitter (1 s sd)')
    ax_jitter.set_ylabel('Jitter (ms)', color='#ff7f0e', fontweight='bold')
    ax_jitter.legend(loc='upper right', fontsize=8)

    # =============================================================
    # Panel 2: Loop-period histogram (side panel, independent x)
    # =============================================================
    if dt_ms:
        # Tight x-range: p01 .. p99 so outliers don't compress the bulk
        x_lo = _percentile(dt_ms, 1.0)
        x_hi = _percentile(dt_ms, 99.0)
        margin = max(0.1, (x_hi - x_lo) * 0.15)
        bins = 20

        ax_hist.hist(dt_ms, bins=bins,
                     range=(x_lo - margin, x_hi + margin),
                     color='#1f77b4', alpha=0.75,
                     edgecolor='#0b3d61', linewidth=0.5)
        p50 = _percentile(dt_ms, 50.0)
        p95 = _percentile(dt_ms, 95.0)
        p99 = _percentile(dt_ms, 99.0)
        ax_hist.axvline(target_dt_ms, color='black',  linestyle='--',
                        linewidth=1.0, label=f'target {target_dt_ms:.2f}')
        ax_hist.axvline(p50,          color='#2ca02c', linewidth=1.2,
                        label=f'p50 {p50:.2f}')
        ax_hist.axvline(p95,          color='#ff7f0e', linewidth=1.2,
                        label=f'p95 {p95:.2f}')
        ax_hist.axvline(p99,          color='#d62728', linewidth=1.2,
                        label=f'p99 {p99:.2f}')
        # Always linear scale — the tight x-range already removes the
        # outlier bars that previously forced a log scale.
        ax_hist.set_yscale('linear')
        ax_hist.set_xlim(x_lo - margin, x_hi + margin)
    ax_hist.set_xlabel('Loop period (ms)', fontweight='bold')
    ax_hist.set_ylabel('Frame count',      fontweight='bold')
    ax_hist.set_title('Loop-period histogram (p1\u2013p99)',
                      fontsize=9, fontweight='bold')
    ax_hist.legend(loc='upper right', fontsize=7)
    ax_hist.grid(True, alpha=0.3)

    # =============================================================
    # Panel 3: Deadline misses
    # =============================================================
    ax_miss.plot(t, miss_rolling_pct, color='#d62728', lw=1.2,
                 label='miss rate (1 s rolling)', alpha=0.9)
    ax_miss.axhline(1.0, color='#f39c12', linewidth=0.8,
                    linestyle=':', label='1 % warn')
    ax_miss.axhline(5.0, color='#e74c3c', linewidth=0.8,
                    linestyle=':', label='5 % crit')
    ax_miss.fill_between(t, miss_rolling_pct, alpha=0.15, color='#d62728')
    ax_miss.set_ylabel('Miss rate (%)', fontweight='bold')
    ax_miss.legend(loc='upper left', fontsize=8)
    ax_miss.grid(True, alpha=0.3)

    ax_miss_cum = ax_miss.twinx()
    ax_miss_cum.plot(t, data["loop_miss_rate_pct"], color='#7f7f7f',
                     lw=1.0, alpha=0.7, label='cumulative miss %')
    ax_miss_cum.set_ylabel('Cumulative (%)', color='#7f7f7f', fontweight='bold')
    ax_miss_cum.legend(loc='upper right', fontsize=8)

    # =============================================================
    # Panel 4: Sim-adapter freshness
    # =============================================================
    ax_sim.plot(t, sim_age_ms, color='#2ca02c', lw=1.0,
                label='sim_age_ms', alpha=0.9)
    has_cmd_latency = "sim_cmd_queue_age_ms" in data["_present_columns"]
    has_snapshot_latency = "sim_snapshot_age_at_cmd_ms" in data["_present_columns"]
    if has_cmd_latency:
        ax_sim.plot(t, data["sim_cmd_queue_age_ms"], color='#9467bd',
                    lw=0.9, alpha=0.85, label='cmd queue age')
    if has_snapshot_latency:
        ax_sim.plot(t, data["sim_snapshot_age_at_cmd_ms"], color='#ff7f0e',
                    lw=0.9, alpha=0.85, label='snapshot age @ cmd')
    ax_sim.axhline(_SIM_STALE_TIMEOUT_MS, color='red', linewidth=0.8,
                   linestyle='--',
                   label=f'stale > {_SIM_STALE_TIMEOUT_MS:.0f} ms')
    ax_sim.fill_between(t, sim_age_ms, alpha=0.10, color='#2ca02c')
    ax_sim.set_ylabel('Sim age (ms)', fontweight='bold')
    ax_sim.legend(loc='upper left', fontsize=8)
    ax_sim.grid(True, alpha=0.3)

    ax_active = ax_sim.twinx()
    ax_active.plot(t, data["sim_is_active"], color='#17becf', lw=1.0,
                   alpha=0.5, drawstyle='steps-post', label='sim_is_active')
    ax_active.set_ylim(-0.1, 1.5)
    ax_active.set_ylabel('is_active', color='#17becf', fontweight='bold')
    ax_active.legend(loc='upper right', fontsize=8)

    # =============================================================
    # Panel 5: Watchdog budget remaining
    # =============================================================
    for (col, (label, max_cycles)), color in zip(watchdog_budgets.items(), _WD_COLORS):
        if max_cycles <= 0:
            continue
        budget = [
            max(0.0, 100.0 * (1.0 - v / max_cycles)) for v in data[col]
        ]
        ax_wd.plot(t, budget, color=color, lw=1.0, alpha=0.85, label=label)
    ax_wd.axhline(0.0, color='red', linewidth=1.0, linestyle='--',
                  alpha=0.6, label='trigger')
    ax_wd.axhline(100.0, color='gray', linewidth=0.5, linestyle=':')
    ax_wd.set_ylim(-5, 110)
    ax_wd.set_ylabel('Budget remaining (%)', fontweight='bold')
    ax_wd.legend(loc='lower left', ncol=4, fontsize=7)
    ax_wd.grid(True, alpha=0.3)

    # =============================================================
    # Panel 6: FFB pipeline activity (optional)
    # =============================================================
    if ax_ffbq is not None:
        ax_ffbq.plot(t, data["ffbq_updates"], color='#9467bd', lw=0.8,
                     alpha=0.85, drawstyle='steps-post',
                     label='ffbq_updates / cycle')
        ax_ffbq.fill_between(t, data["ffbq_updates"], alpha=0.15,
                             color='#9467bd', step='post')
        ax_ffbq.set_ylim(-0.2, 5.5)
        ax_ffbq.set_ylabel('FFB updates', fontweight='bold')
        ax_ffbq.set_xlabel('Time (s)', fontweight='bold', fontsize=12)
        ax_ffbq.legend(loc='upper left', fontsize=8)
        ax_ffbq.grid(True, alpha=0.3)
    else:
        ax_wd.set_xlabel('Time (s)', fontweight='bold', fontsize=12)

    # =============================================================
    # Stats textbox
    # =============================================================
    stats_text = _build_stats_text(
        data=data, dt_ms=dt_ms, jitter_ms=jitter_ms,
        target_dt_ms=target_dt_ms, target_loop_hz=loop_hz,
        sim_age_ms=sim_age_ms,
        has_ffbq=has_ffbq,
        watchdog_budgets=watchdog_budgets,
        watchdog_source=watchdog_source,
    )
    fig.text(
        0.995, 0.5, stats_text,
        transform=fig.transFigure,
        fontsize=7, fontfamily='monospace',
        verticalalignment='center', horizontalalignment='right',
        bbox=dict(boxstyle='round,pad=0.5', facecolor='#f0f0f0',
                  edgecolor='#cccccc', alpha=0.9),
    )

    # Global state legend.
    legend_patches = [
        Patch(color=c, alpha=0.4, label=s)
        for s, c in STATE_COLORS.items() if s not in INACTIVE_STATES
    ]
    apply_standard_figure_layout(
        fig,
        title='Control-Loop Health - Timing & System Diagnostics',
        legend_handles=legend_patches,
        right=0.80,
    )

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.out, dpi=120)
        plt.close(fig)
        print(f"plot_loop_health: wrote {args.out}")
    else:
        interactive_show(fig)
    return 0


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Plot control-loop timing & system-health diagnostics. With no "
            "PATH argument the most recently modified runs/*/telemetry.csv "
            "is used."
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


def _make_axes(has_ffbq: bool):
    """Create the loop-health axes."""
    # Time-domain panels below row 0: miss, sim, wd = 3; + ffbq if present
    num_time_panels = 3 + (1 if has_ffbq else 0)
    fig_height = _FIG_HEIGHT_WITH_FFBQ if has_ffbq else _FIG_HEIGHT_NO_FFBQ

    # Row 0: period (left 2/3) + histogram (right 1/3)
    # Rows 1..n: full-width time-domain panels
    height_ratios = [2.2] + (
        [1.5, 1.6, 2.0, 1.2] if has_ffbq else [1.5, 1.6, 2.0]
    )

    fig = plt.figure(figsize=(16, fig_height))
    gs = fig.add_gridspec(
        nrows=1 + num_time_panels,
        ncols=2,
        height_ratios=height_ratios,
        width_ratios=[2, 1],
    )

    # Row 0: period | histogram
    ax_period = fig.add_subplot(gs[0, 0])
    ax_hist   = fig.add_subplot(gs[0, 1])          # independent x

    # Rows 1+: full-width (span both columns), shared x with ax_period
    ax_miss = fig.add_subplot(gs[1, :], sharex=ax_period)
    ax_sim  = fig.add_subplot(gs[2, :], sharex=ax_period)
    ax_wd   = fig.add_subplot(gs[3, :], sharex=ax_period)

    if has_ffbq:
        ax_ffbq = fig.add_subplot(gs[4, :], sharex=ax_period)
        axes = [ax_period, ax_hist, ax_miss, ax_sim, ax_wd, ax_ffbq]
        time_axes = [ax_period, ax_miss, ax_sim, ax_wd, ax_ffbq]
    else:
        axes = [ax_period, ax_hist, ax_miss, ax_sim, ax_wd]
        time_axes = [ax_period, ax_miss, ax_sim, ax_wd]

    # Hide x-tick labels on all shared-x panels except the last
    for ax in time_axes[:-1]:
        plt.setp(ax.get_xticklabels(), visible=False)

    return fig, axes


# =================================================================
# CSV reader
# =================================================================

_SCHEMA = TelemetrySchema(
    tool_name="plot_loop_health",
    collect_present_columns=True,
    columns=(
        ColumnSpec("dt", (COL.DT,)),
        ColumnSpec("dt_raw", (COL.DT_RAW, COL.DT)),
        ColumnSpec("dt_clamped", (COL.DT_CLAMPED,), kind="int"),
        ColumnSpec("target_loop_hz", (COL.TARGET_LOOP_HZ,)),
        ColumnSpec("loop_deadline_misses", (COL.LOOP_DEADLINE_MISSES,), kind="int"),
        ColumnSpec("loop_miss_rate_pct", (COL.LOOP_MISS_RATE_PCT,)),
        ColumnSpec("sim_age_ms", (COL.SIM_AGE_MS,)),
        ColumnSpec("sim_cmd_queue_age_ms", (COL.SIM_CMD_QUEUE_AGE_MS,)),
        ColumnSpec("sim_snapshot_age_at_cmd_ms", (COL.SIM_SNAPSHOT_AGE_AT_CMD_MS,)),
        ColumnSpec("sim_is_active", (COL.SIM_IS_ACTIVE,), kind="int"),
        ColumnSpec("sim_update_seq", (COL.SIM_UPDATE_SEQ,), kind="int"),
        ColumnSpec("ffbq_updates", (COL.FFBQ_UPDATES,), kind="int"),
    )
    + tuple(ColumnSpec(col, (col,), kind="int") for col in _WD_BUDGETS),
)


def _read_csv(filepath: str) -> dict | None:
    """Read the telemetry CSV and extract every loop-health column."""
    return load_telemetry(filepath, _SCHEMA)


def _target_loop_hz_from_metadata(
    metadata: dict | None,
    telemetry_data: dict | None = None,
) -> float:
    """Resolve and cross-check the rate in run metadata and telemetry."""
    metadata_hz = None
    if metadata is not None and "target_loop_hz" in metadata:
        metadata_hz = SystemConfig.resolve_loop_hz(metadata["target_loop_hz"])

    telemetry_hz = None
    if (
        telemetry_data is not None
        and COL.TARGET_LOOP_HZ in telemetry_data.get("_present_columns", set())
    ):
        rates = [
            SystemConfig.resolve_loop_hz(value)
            for value in telemetry_data["target_loop_hz"]
            if value not in (None, 0.0)
        ]
        if not rates:
            raise ValueError("telemetry target_loop_hz column has no positive values")
        telemetry_hz = rates[0]
        if any(not math.isclose(rate, telemetry_hz, rel_tol=1e-6) for rate in rates[1:]):
            raise ValueError("telemetry target_loop_hz changes within a run")

    if metadata_hz is not None and telemetry_hz is not None:
        if not math.isclose(metadata_hz, telemetry_hz, rel_tol=1e-6):
            raise ValueError(
                f"run metadata target_loop_hz ({metadata_hz:g}) does not match "
                f"telemetry ({telemetry_hz:g})"
            )
    if telemetry_hz is not None:
        return telemetry_hz
    if metadata_hz is not None:
        return metadata_hz
    return float(SystemConfig.REFERENCE_LOOP_HZ)


def _watchdog_budgets_from_profile(
    profile: dict | None,
    *,
    loop_hz: int | float | None = None,
) -> tuple[dict[str, tuple[str, int]], str]:
    """Return watchdog budget thresholds from profile.json or defaults."""
    rate = SystemConfig.resolve_loop_hz(
        SystemConfig.REFERENCE_LOOP_HZ if loop_hz is None else loop_hz
    )
    budgets = {
        column: (label, SystemConfig.scale_cycle_count(cycles, rate))
        for column, (label, cycles) in _WD_BUDGETS.items()
    }
    if not isinstance(profile, dict) or not isinstance(profile.get("watchdog"), dict):
        return budgets, "reference defaults (no profile)"
    block = profile["watchdog"]
    mapping = {
        "wd_loop_overrun_count": ("LOOP_OVERRUN", "loop_overrun_max_cycles"),
        "wd_stale_sim_count": ("STALE_SIM", "stale_sim_max_cycles"),
        "wd_endstop_count": ("ENDSTOP", "endstop_max_cycles"),
        "wd_stall_count": ("STALL", "stall_max_cycles"),
        "wd_mismatch_count": ("MISMATCH", "mismatch_max_cycles"),
        "wd_runaway_count": ("RUNAWAY", "runaway_max_cycles"),
        "wd_stuck_fault_count": ("STUCK_FAULT", "stuck_fault_max_cycles"),
    }
    for col, (label, key) in mapping.items():
        raw = block.get(key)
        try:
            value = SystemConfig.scale_cycle_count(int(raw), rate)
        except (TypeError, ValueError):
            continue
        budgets[col] = (label, value)
    return budgets, f"profile.json watchdog ({rate:g} Hz)"


# =================================================================
# Stats textbox
# =================================================================

def _build_stats_text(
    *,
    data: dict,
    dt_ms: list[float],
    jitter_ms: list[float],
    target_dt_ms: float,
    target_loop_hz: float,
    sim_age_ms: list[float],
    has_ffbq: bool,
    watchdog_budgets: dict[str, tuple[str, int]],
    watchdog_source: str,
) -> str:
    """Assemble the right-margin monospace summary."""
    n = len(data["times"])
    duration = data["times"][-1] - data["times"][0] if n >= 2 else 0.0
    miss_total = data["loop_deadline_misses"][-1] if data["loop_deadline_misses"] else 0
    miss_pct = data["loop_miss_rate_pct"][-1] if data["loop_miss_rate_pct"] else 0.0
    clamped = sum(data["dt_clamped"])

    p50 = _percentile(dt_ms, 50.0) if dt_ms else 0.0
    p95 = _percentile(dt_ms, 95.0) if dt_ms else 0.0
    p99 = _percentile(dt_ms, 99.0) if dt_ms else 0.0
    dt_min = min(dt_ms) if dt_ms else 0.0
    dt_max = max(dt_ms) if dt_ms else 0.0
    jitter_med = _percentile(jitter_ms, 50.0) if jitter_ms else 0.0
    jitter_p95 = _percentile(jitter_ms, 95.0) if jitter_ms else 0.0

    # Sim age stats: only meaningful when there is actually some non-zero data.
    sim_age_max = max(sim_age_ms) if sim_age_ms else 0.0
    sim_stale_frames = sum(1 for v in sim_age_ms if v > _SIM_STALE_TIMEOUT_MS)
    inactive_frames = sum(1 for v in data["sim_is_active"] if not v)
    has_cmd_latency = "sim_cmd_queue_age_ms" in data["_present_columns"]
    has_snapshot_latency = "sim_snapshot_age_at_cmd_ms" in data["_present_columns"]

    # Worst watchdog budget.
    worst_label = "—"
    worst_budget = 100.0
    for col, (label, max_cycles) in watchdog_budgets.items():
        if max_cycles <= 0 or not data[col]:
            continue
        peak = max(data[col])
        budget = max(0.0, 100.0 * (1.0 - peak / max_cycles))
        if budget < worst_budget:
            worst_budget = budget
            worst_label = label

    lines = [
        "Loop Health",
        "=" * 28,
        "",
        "--- Timing ---",
        f"  Frames:        {n}",
        f"  Duration:      {duration:.1f} s",
        f"  Target:        {target_dt_ms:.2f} ms ({target_loop_hz:g} Hz)",
        f"  dt p50/p95/p99: {p50:.2f} / {p95:.2f} / {p99:.2f} ms",
        f"  dt min/max:    {dt_min:.2f} / {dt_max:.2f} ms",
        f"  Jitter med/p95: {jitter_med:.2f} / {jitter_p95:.2f} ms",
        f"  Clamped dt:    {clamped} ({_pct(clamped, n):.1f}%)",
        "",
        "--- Deadlines ---",
        f"  Misses (total): {miss_total}",
        f"  Cumulative %:  {miss_pct:.2f}",
        "",
        "--- Sim adapter ---",
        f"  age max:       {sim_age_max:.1f} ms",
        f"  stale frames:  {sim_stale_frames} ({_pct(sim_stale_frames, n):.1f}%)",
        f"  inactive:      {inactive_frames} ({_pct(inactive_frames, n):.1f}%)",
    ]
    if has_cmd_latency:
        cmd_q = data["sim_cmd_queue_age_ms"]
        cmd_q_max = max(cmd_q) if cmd_q else 0.0
        lines.append(
            f"  cmd q p95/max: {_percentile(cmd_q, 95.0):.2f} / {cmd_q_max:.2f} ms"
        )
    if has_snapshot_latency:
        snap_age = data["sim_snapshot_age_at_cmd_ms"]
        snap_age_max = max(snap_age) if snap_age else 0.0
        lines.append(
            f"  snap@cmd p95/max: {_percentile(snap_age, 95.0):.2f} / {snap_age_max:.2f} ms"
        )
    lines.extend([
        "",
        f"--- Watchdog ({watchdog_source}) ---",
        f"  Min budget:    {worst_budget:.0f}% [{worst_label}]",
    ])

    if has_ffbq:
        ffbq = data["ffbq_updates"]
        avg = sum(ffbq) / len(ffbq) if ffbq else 0.0
        lines.extend([
            "",
            "--- FFB pipeline ---",
            f"  updates avg:   {avg:.2f} / cycle",
            f"  updates max:   {max(ffbq) if ffbq else 0}",
        ])
    else:
        lines.extend([
            "",
            "--- FFB pipeline ---",
            "  (no ffbq_* columns)",
        ])

    return "\n".join(lines)


# =================================================================
# Numeric helpers
# =================================================================

def _percentile(values: list[float], pct: float) -> float:
    """Return the ``pct`` percentile of ``values`` (linear interpolation)."""
    if not values:
        return 0.0
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def _rolling_mean(values: list[float], window: int) -> list[float]:
    """Centred rolling mean with edge clamping; ``window`` ≥ 1."""
    n = len(values)
    if window <= 1 or not values:
        return list(values)
    out: list[float] = [0.0] * n
    half = window // 2
    # Initialise the running sum over the first centred window.
    a = max(0, -half)
    b = min(n, -half + window)
    running = sum(values[a:b])
    width = b - a
    out[0] = running / width if width else 0.0
    for i in range(1, n):
        new_a = max(0, i - half)
        new_b = min(n, i - half + window)
        # Drop elements that fell off the left edge.
        while a < new_a:
            running -= values[a]
            a += 1
        # Add elements that entered on the right edge.
        while b < new_b:
            running += values[b]
            b += 1
        width = b - a
        out[i] = running / width if width else 0.0
    return out


def _rolling_std(values: list[float], window: int) -> list[float]:
    """Centred rolling stddev with edge clamping (population stddev)."""
    n = len(values)
    if window <= 1 or not values:
        return [0.0] * n
    out: list[float] = [0.0] * n
    half = window // 2
    a = max(0, -half)
    b = min(n, -half + window)
    running_sum = sum(values[a:b])
    running_sq = sum(v * v for v in values[a:b])
    width = b - a
    out[0] = _stddev(running_sum, running_sq, width)
    for i in range(1, n):
        new_a = max(0, i - half)
        new_b = min(n, i - half + window)
        while a < new_a:
            running_sum -= values[a]
            running_sq -= values[a] * values[a]
            a += 1
        while b < new_b:
            running_sum += values[b]
            running_sq += values[b] * values[b]
            b += 1
        out[i] = _stddev(running_sum, running_sq, b - a)
    return out


def _stddev(running_sum: float, running_sq: float, width: int) -> float:
    """Population stddev from running sums; ``width`` ≥ 2, else 0."""
    if width < 2:
        return 0.0
    mean = running_sum / width
    var = running_sq / width - mean * mean
    return var ** 0.5 if var > 0 else 0.0


def _diff_clipped_to_01(values: list[int]) -> list[int]:
    """Per-cycle diff of a monotonically non-decreasing counter, clipped to ``{0,1}``."""
    if not values:
        return []
    out = [0]
    for i in range(1, len(values)):
        delta = values[i] - values[i - 1]
        out.append(1 if delta > 0 else 0)
    return out


def _derive_sim_age_ms(
    seqs: list[int],
    dts: list[float],
    *,
    loop_hz: int | float | None = None,
) -> list[float]:
    """Derive ``sim_age_ms`` from ``sim_update_seq`` stagnation × ``dt``."""
    if not seqs:
        return []
    # Nominal loop period in seconds, used when a row's ``dt`` is missing
    # or non-positive (e.g. the first frame).
    rate = SystemConfig.resolve_loop_hz(
        SystemConfig.REFERENCE_LOOP_HZ if loop_hz is None else loop_hz
    )
    fallback_dt_s = 1.0 / rate
    out: list[float] = [0.0]
    age_s = 0.0
    prev_seq = seqs[0]
    for i in range(1, len(seqs)):
        if seqs[i] == prev_seq:
            age_s += dts[i] if dts[i] > 0 else fallback_dt_s
        else:
            age_s = 0.0
            prev_seq = seqs[i]
        out.append(age_s * 1000.0)
    return out


def _hist_counts(values: list[float], bins: int) -> list[int]:
    """Cheap histogram-count helper used to decide the y-scale."""
    if not values:
        return [0]
    lo = min(values)
    hi = max(values)
    if hi <= lo:
        return [len(values)]
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in values:
        idx = min(bins - 1, int((v - lo) / width))
        counts[idx] += 1
    return counts


def _pct(numerator: float, denominator: float) -> float:
    """Percentage helper that tolerates a zero denominator."""
    return 100.0 * numerator / denominator if denominator else 0.0


if __name__ == "__main__":
    raise SystemExit(main())
