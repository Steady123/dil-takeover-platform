"""Fault-response 7-panel figure for a single fault-injection episode.

CLI: ``python tools/plots/plot_fault_response.py [RUN_DIR|CSV] [--out out.png]``
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

sys.path.append(str(Path(__file__).resolve().parents[2]))

from tools._data_helpers import (  # noqa: E402
    align_event_times,
    compute_ttc_series,
    compute_ttlc_series,
    read_csv_rows,
)
from tools.plots._common import (  # noqa: E402
    apply_state_background,
    compute_state_blocks,
    safe_legend,
)

# =====================================================================
# CSV helpers
# =====================================================================


def _col_float(rows: list[dict[str, str]], key: str) -> list[float | None]:
    out: list[float | None] = []
    for row in rows:
        val = row.get(key)
        if val is None or val == "":
            out.append(None)
        else:
            try:
                out.append(float(val))
            except ValueError:
                out.append(None)
    return out


def _finite_pairs(xs, ys):
    """Zip two float|None lists into (t, v) arrays dropping None."""
    tx, ty = [], []
    for x, y in zip(xs, ys):
        if x is not None and y is not None:
            tx.append(x)
            ty.append(y)
    return np.array(tx), np.array(ty)


# =====================================================================
# Event parsing
# =====================================================================


def _load_events(path: Path, telemetry_rows: list[dict[str, str]]) -> dict[str, float | None]:
    """Load key event times from events.csv on the time axis of the telemetry."""
    markers: dict[str, float | None] = {
        "fault_start": None,
        "fault_end": None,
        "warning_shown": None,
        "takeover_start": None,
    }
    if not path.exists():
        return markers
    for ev in align_event_times(read_csv_rows(path), telemetry_rows):
        kind = ev.get("kind")
        t_str = ev.get("time")
        if not t_str:
            continue
        try:
            t = float(t_str)
        except ValueError:
            continue
        if kind == "fault_injection_start" and markers["fault_start"] is None:
            markers["fault_start"] = t
        elif kind == "fault_injection_end" and markers["fault_end"] is None:
            markers["fault_end"] = t
        elif kind == "fault_warning_shown" and markers["warning_shown"] is None:
            markers["warning_shown"] = t
        elif kind == "takeover_start" and markers["fault_start"] is not None and markers["takeover_start"] is None:
            markers["takeover_start"] = t
    return markers


def _load_kpis(run_dir: Path) -> dict | None:
    kpi_path = run_dir / "kpis.json"
    if not kpi_path.exists():
        return None
    try:
        return json.loads(kpi_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


# =====================================================================
# Plotting
# =====================================================================

_FAULT_COLOR = "#c1121f"
_WARNING_COLOR = "#f4a261"
_TAKEOVER_COLOR = "#2a9d8f"
_RECOVERY_COLOR = "#6a5acd"
_REACTION_COLOR = "#e76f51"

# Threshold for detecting driver corrective torque (Nm).
_DRIVER_TORQUE_REACTION_NM = 0.5


def _add_markers(ax, markers: dict[str, float | None]) -> None:
    """Add vertical event markers to an axes."""
    styles = [
        ("fault_start", _FAULT_COLOR, "--", "Fault Start"),
        ("fault_end", _FAULT_COLOR, ":", "Fault End"),
        ("warning_shown", _WARNING_COLOR, "-.", "Warning"),
        ("takeover_start", _TAKEOVER_COLOR, "--", "Takeover"),
    ]
    for key, color, ls, label in styles:
        t = markers.get(key)
        if t is not None:
            ax.axvline(t, color=color, linestyle=ls, linewidth=1, alpha=0.8, label=label)


def _legend_if_any(ax, loc: str) -> None:
    """Add a legend only when the axes has labelled artists."""
    safe_legend(ax, loc=loc, fontsize=8)


def _annotate_peak(ax, x: float, y: float, text: str, color: str) -> None:
    """Annotate a peak with a small offset so the label is never clipped."""
    ax.annotate(
        text, xy=(x, y), xytext=(6, -2), textcoords="offset points",
        fontsize=8, color=color, va="top", clip_on=False,
        bbox=dict(boxstyle="round,pad=0.2", facecolor="white",
                  edgecolor=color, alpha=0.75),
    )


def _no_data_placeholder(ax, message: str) -> None:
    """Show a friendly note when a panel's telemetry columns are absent."""
    ax.text(0.5, 0.5, message, transform=ax.transAxes,
            ha="center", va="center", color="#888",
            fontsize=10, style="italic")


def plot_fault_response(run_dir: Path, out_path: Path | None = None) -> Path:
    """Generate the 7-panel fault-response figure.

    Returns the path to the saved figure.
    """
    telemetry_path = run_dir / "telemetry.csv"
    events_path = run_dir / "events.csv"

    rows = read_csv_rows(telemetry_path)
    markers = _load_events(events_path, rows)
    kpis = _load_kpis(run_dir)

    times = _col_float(rows, "time")

    # Panel data extraction
    target_angle = _col_float(rows, "sim_effective_target_angle")
    target_angle_raw = _col_float(rows, "sim_target_angle_raw")
    actual_angle = _col_float(rows, "real_wheel_angle")
    wheel_vel = _col_float(rows, "real_wheel_velocity")
    pedal_brake = _col_float(rows, "pedal_brake")
    ffb_constant = _col_float(rows, "ffb_constant_force")
    steering_torque = _col_float(rows, "sim_steering_torque_nm")
    vehicle_ay = _col_float(rows, "sim_vehicle_ay")
    lateral_dev = _col_float(rows, "sim_lateral_deviation_m")
    vehicle_ax = _col_float(rows, "sim_vehicle_ax")

    # Detect driver reaction point (first corrective torque after fault onset)
    driver_reaction_time: float | None = None
    fault_start = markers.get("fault_start")
    if fault_start is not None:
        for t_val, trq_val in zip(times, steering_torque):
            if t_val is None or trq_val is None:
                continue
            if t_val < fault_start:
                continue
            if abs(trq_val) > _DRIVER_TORQUE_REACTION_NM:
                driver_reaction_time = t_val
                break

    fig, axes = plt.subplots(7, 1, figsize=(14, 21), sharex=True)
    fig.suptitle("Fault-Response Analysis", fontsize=14, fontweight="bold")

    # Shared state-coloured background for visual consistency with the
    # other plotters (manual/auto/override phases at a glance).
    state_times: list[float] = []
    state_names: list[str] = []
    for row, t_val in zip(rows, times):
        if t_val is None:
            continue
        state_times.append(t_val)
        state_names.append(str(row.get("state") or ""))
    state_blocks = compute_state_blocks(state_times, state_names)
    for panel in axes:
        apply_state_background(panel, state_blocks, alpha=0.08)

    def _add_reaction_marker(ax):
        """Add a vertical line at the driver reaction point."""
        if driver_reaction_time is not None:
            ax.axvline(
                driver_reaction_time, color=_REACTION_COLOR,
                linestyle="-", linewidth=1.2, alpha=0.9, label="Driver Reaction",
            )

    # --- Panel 1: Steering angles ---
    ax = axes[0]
    t_arr, v = _finite_pairs(times, target_angle_raw)
    if len(t_arr):
        ax.plot(t_arr, v, label="Original Target", alpha=0.6)
    t_arr, v = _finite_pairs(times, target_angle)
    if len(t_arr):
        ax.plot(t_arr, v, label="Effective Target", linewidth=1.5)
    t_arr, v = _finite_pairs(times, actual_angle)
    if len(t_arr):
        ax.plot(t_arr, v, label="Actual Wheel Angle", linewidth=1.2)
    _add_markers(ax, markers)
    _add_reaction_marker(ax)
    ax.set_ylabel("Angle (°)")
    ax.set_title("Steering Angles")
    _legend_if_any(ax, "upper right")
    ax.grid(True, alpha=0.3)

    # --- Panel 2: Angle error ---
    ax = axes[1]
    errors: list[float | None] = []
    for ta, aa in zip(target_angle, actual_angle):
        if ta is not None and aa is not None:
            errors.append(abs(ta - aa))
        else:
            errors.append(None)
    t_arr, v = _finite_pairs(times, errors)
    if len(t_arr):
        ax.plot(t_arr, v, color="red", linewidth=1.2)
        peak_idx = int(np.argmax(v))
        _annotate_peak(ax, t_arr[peak_idx], v[peak_idx],
                       f"Peak: {v[peak_idx]:.1f}°", "red")
        ax.margins(y=0.12)
    else:
        _no_data_placeholder(ax, "no angle-error data (target/wheel columns missing)")
    # Shade fault window
    fs, fe = markers.get("fault_start"), markers.get("fault_end")
    if fs is not None:
        fe_val = fe if fe is not None else (float(t_arr[-1]) if len(t_arr) else fs)
        ax.axvspan(fs, fe_val, color=_FAULT_COLOR, alpha=0.1)
    _add_markers(ax, markers)
    _add_reaction_marker(ax)
    ax.set_ylabel("|Error| (°)")
    ax.set_title("Angle Error")
    ax.grid(True, alpha=0.3)

    # --- Panel 3: Driver inputs ---
    ax = axes[2]
    t_arr, v = _finite_pairs(times, wheel_vel)
    has_wheel_vel = bool(len(t_arr))
    if has_wheel_vel:
        ax.plot(t_arr, v, label="Wheel Velocity (°/s)", linewidth=1)
    ax2 = ax.twinx()
    t_arr, v = _finite_pairs(times, pedal_brake)
    has_brake = bool(len(t_arr))
    if has_brake:
        ax2.plot(t_arr, v, label="Brake Pedal", color="orange", linewidth=1)
        ax2.set_ylabel("Brake (0-1)")
    _add_markers(ax, markers)
    _add_reaction_marker(ax)
    ax.set_ylabel("Wheel Vel (°/s)")
    ax.set_title("Driver Inputs")
    _legend_if_any(ax, "upper left")
    _legend_if_any(ax2, "upper right")
    if not has_wheel_vel and not has_brake:
        _no_data_placeholder(ax, "no driver-input data (wheel velocity / brake columns missing)")
    ax.grid(True, alpha=0.3)

    # --- Panel 4: Torques ---
    ax = axes[3]
    t_arr, v = _finite_pairs(times, ffb_constant)
    has_torque_data = bool(len(t_arr))
    if has_torque_data:
        ax.plot(t_arr, v, label="FFB Constant Force", linewidth=1)
    t_arr, v = _finite_pairs(times, steering_torque)
    if len(t_arr):
        has_torque_data = True
        ax.plot(t_arr, v, label="Steering Torque (Nm)", linewidth=1.2, color="purple")
        peak_idx = int(np.argmax(np.abs(v)))
        _annotate_peak(ax, t_arr[peak_idx], v[peak_idx],
                       f"Peak: {v[peak_idx]:.1f} Nm", "purple")
    if not has_torque_data:
        _no_data_placeholder(ax, "no torque data (FFB / steering torque columns missing)")
    _add_markers(ax, markers)
    _add_reaction_marker(ax)
    ax.set_ylabel("Force / Torque")
    ax.set_title("Torques")
    _legend_if_any(ax, "upper right")
    ax.grid(True, alpha=0.3)

    # --- Panel 5: Lateral dynamics ---
    ax = axes[4]
    t_arr, v = _finite_pairs(times, vehicle_ay)
    has_lateral_data = bool(len(t_arr))
    if has_lateral_data:
        ax.plot(t_arr, v, label="Lateral Accel (m/s²)", linewidth=1, color="blue")
        ax.set_ylabel("ay (m/s²)", color="blue")
    ax3 = ax.twinx()
    t_arr, v = _finite_pairs(times, lateral_dev)
    if len(t_arr):
        has_lateral_data = True
        ax3.plot(t_arr, v, label="Lateral Deviation (m)", linewidth=1.2, color="green")
        peak_idx = int(np.argmax(np.abs(v)))
        _annotate_peak(ax3, t_arr[peak_idx], v[peak_idx],
                       f"Peak: {v[peak_idx]:.3f} m", "green")
        ax3.set_ylabel("Deviation (m)", color="green")
    if not has_lateral_data:
        _no_data_placeholder(ax, "no lateral-dynamics data (ay / lateral deviation columns missing)")
    _add_markers(ax, markers)
    _add_reaction_marker(ax)
    ax.set_title("Lateral Dynamics")
    _legend_if_any(ax, "upper left")
    _legend_if_any(ax3, "upper right")
    ax.grid(True, alpha=0.3)

    # --- Panel 6: Longitudinal dynamics ---
    ax = axes[5]
    t_arr, v = _finite_pairs(times, vehicle_ax)
    if len(t_arr):
        ax.plot(t_arr, v, label="Longitudinal Accel (m/s²)", linewidth=1, color="navy")
        # Annotate peak |ax|
        peak_idx = int(np.argmax(np.abs(v)))
        _annotate_peak(ax, t_arr[peak_idx], v[peak_idx],
                       f"Peak |ax|: {abs(v[peak_idx]):.2f} m/s²", "navy")
        # Derive jerk
        if len(t_arr) > 1:
            dt = np.diff(t_arr)
            dv = np.diff(v)
            eps = 1e-9
            jerk = np.where(dt > eps, dv / np.maximum(dt, eps), 0.0)
            t_jerk = t_arr[1:]
            ax4 = ax.twinx()
            ax4.plot(t_jerk, jerk, label="Jerk (m/s³)", linewidth=0.8, color="crimson", alpha=0.7)
            ax4.set_ylabel("Jerk (m/s³)", color="crimson")
            peak_j_idx = int(np.argmax(np.abs(jerk)))
            _annotate_peak(ax4, t_jerk[peak_j_idx], jerk[peak_j_idx],
                           f"Peak: {jerk[peak_j_idx]:.1f} m/s³", "crimson")
            _legend_if_any(ax4, "upper right")
    else:
        _no_data_placeholder(ax, "no longitudinal data (sim_vehicle_ax column missing)")
    _add_markers(ax, markers)
    _add_reaction_marker(ax)
    ax.set_ylabel("ax (m/s²)")
    ax.set_title("Longitudinal Dynamics")
    _legend_if_any(ax, "upper left")
    ax.grid(True, alpha=0.3)

    # --- Panel 7: TTLC / TTC ---
    ax = axes[6]
    ttlc_values = compute_ttlc_series(rows)
    ttc_values = compute_ttc_series(rows)

    t_arr, v = _finite_pairs(times, ttlc_values)
    has_ttx_data = bool(len(t_arr))
    if len(t_arr):
        ax.plot(t_arr, v, label="TTLC (s)", linewidth=1.2, color="darkorange")
        # Annotate min TTLC
        min_idx = int(np.argmin(v))
        _annotate_peak(ax, t_arr[min_idx], v[min_idx],
                       f"Min TTLC: {v[min_idx]:.2f} s", "darkorange")

    t_arr2, v2 = _finite_pairs(times, ttc_values)
    if len(t_arr2):
        has_ttx_data = True
        ax.plot(t_arr2, v2, label="TTC (s)", linewidth=1.2, color="teal")
        min_idx2 = int(np.argmin(v2))
        _annotate_peak(ax, t_arr2[min_idx2], v2[min_idx2],
                       f"Min TTC: {v2[min_idx2]:.2f} s", "teal")

    # Danger thresholds
    ax.axhline(1.5, color="darkorange", linestyle=":", linewidth=0.8, alpha=0.7, label="TTLC danger (1.5 s)")
    ax.axhline(2.0, color="teal", linestyle=":", linewidth=0.8, alpha=0.7, label="TTC danger (2.0 s)")
    if not has_ttx_data:
        _no_data_placeholder(ax, "no TTLC/TTC data (lateral deviation / lead-distance columns missing)")

    _add_markers(ax, markers)
    _add_reaction_marker(ax)
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Time (s)")
    ax.set_title("Time-To-Lane-Crossing / Time-To-Collision")
    _legend_if_any(ax, "upper right")
    ax.grid(True, alpha=0.3)
    # Cap y-axis to keep the plot readable when TTLC/TTC are very large
    ax.set_ylim(bottom=0, top=min(20.0, ax.get_ylim()[1]) if ax.get_ylim()[1] > 0 else 20.0)

    # Annotate KPIs if available
    if kpis:
        info_lines = []
        fr = kpis.get("fault_response", {})
        if fr.get("reaction_time_onset_to_takeover_s") is not None:
            info_lines.append(f"Reaction (onset→takeover): {fr['reaction_time_onset_to_takeover_s']:.3f} s")
        if fr.get("smoothness_score") is not None:
            info_lines.append(f"Smoothness: {fr['smoothness_score']:.4f}")
        iq = kpis.get("intervention", {})
        if iq.get("peak_driver_torque_nm") is not None:
            info_lines.append(f"Peak Torque: {iq['peak_driver_torque_nm']:.2f} Nm")
        if iq.get("min_ttlc_s") is not None:
            info_lines.append(f"Min TTLC: {iq['min_ttlc_s']:.2f} s")
        if iq.get("min_ttc_s") is not None:
            info_lines.append(f"Min TTC: {iq['min_ttc_s']:.2f} s")
        if info_lines:
            fig.text(0.02, 0.01, "  |  ".join(info_lines), fontsize=9, va="bottom")

    plt.tight_layout(rect=[0, 0.03, 1, 0.97])

    if out_path is None:
        out_path = run_dir / "fault_response.png"
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


# =====================================================================
# CLI
# =====================================================================


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a 7-panel fault-response figure for one run.",
    )
    parser.add_argument(
        "run_dir", type=Path, nargs="?", default=None,
        help="Run directory (or telemetry CSV path).",
    )
    parser.add_argument("--out", type=Path, default=None, help="Output PNG path.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(argv) if argv is not None else sys.argv[1:])
    run_dir = args.run_dir
    if run_dir is None:
        print("plot_fault_response: no run directory specified", file=sys.stderr)
        return 2
    if run_dir.is_file():
        run_dir = run_dir.parent
    if not run_dir.is_dir():
        print(f"plot_fault_response: not a directory: {run_dir}", file=sys.stderr)
        return 2

    out = plot_fault_response(run_dir, args.out)
    print(f"plot_fault_response: saved → {out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
