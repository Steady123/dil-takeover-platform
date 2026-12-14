"""Generate focused matplotlib plots for one telemetry run."""
from __future__ import annotations

import argparse
import csv
import inspect
import sys
from collections.abc import Callable
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless rendering for CI / tools
import matplotlib.pyplot as plt  # noqa: E402  (import after backend select)

# =====================================================================
# CSV helpers (kept self-contained to avoid a tools-internal dep)
# =====================================================================

def _load_rows(path: Path) -> list[dict[str, str]]:
    """Return all CSV rows or an empty list if ``path`` is missing."""
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _column(rows: list[dict[str, str]], key: str) -> list[float | None]:
    """Extract one column as a list of floats (``None`` for empty cells)."""
    out: list[float | None] = []
    for row in rows:
        val = row.get(key)
        if val is None or val == "":
            out.append(None)
            continue
        try:
            out.append(float(val))
        except ValueError:
            out.append(None)
    return out


def _column_str(rows: list[dict[str, str]], key: str) -> list[str]:
    """Extract one column as strings, converting missing values to empty strings."""
    return [str(row.get(key) or "") for row in rows]


def _filter_pairs(
    times: list[float | None], values: list[float | None],
) -> tuple[list[float], list[float]]:
    """Drop ``(t, v)`` pairs where either side is missing."""
    xs: list[float] = []
    ys: list[float] = []
    for t, v in zip(times, values):
        if t is None or v is None:
            continue
        xs.append(t)
        ys.append(v)
    return xs, ys


_FAULT_ACTIVE_COLOR = "#c1121f"


def _fault_active_blocks(rows: list[dict[str, str]]) -> list[tuple[float, float]]:
    """Return active steering fault-injection blocks for focused plot_run figures."""
    times = _column(rows, "time")
    active = _column(rows, "dbg_fault_steering_active")
    blocks: list[tuple[float, float]] = []
    in_block = False
    start = 0.0
    for t, flag in zip(times, active):
        if t is None:
            continue
        is_active = bool(flag)
        if is_active and not in_block:
            in_block = True
            start = t
        elif not is_active and in_block:
            in_block = False
            blocks.append((start, t))
    if in_block:
        last = next((t for t in reversed(times) if t is not None), start)
        blocks.append((start, last))
    return blocks


def _shade_fault_active(axes, rows: list[dict[str, str]]) -> None:
    """Shade steering fault-injection windows on one or more axes."""
    blocks = _fault_active_blocks(rows)
    if not blocks:
        return
    label = _fault_active_label(rows)
    for ax in axes:
        labelled = False
        for t_start, t_end in blocks:
            ax.axvspan(
                t_start, t_end, color=_FAULT_ACTIVE_COLOR, alpha=0.18, lw=0,
                label=label if not labelled else None,
            )
            labelled = True


def _fault_active_label(rows: list[dict[str, str]]) -> str:
    """Return a compact legend label including the observed fault mode."""
    active = _column(rows, "dbg_fault_steering_active")
    modes = _column_str(rows, "dbg_fault_steering_mode")
    reasons = _column_str(rows, "dbg_fault_steering_takeover_reason")
    for flag, mode, reason in zip(active, modes, reasons):
        if not flag:
            continue
        if mode and mode != "UNKNOWN":
            if mode == "DRIVER_OVERRIDE" and reason and reason != "NONE":
                return f"STEERING FAULT ACTIVE ({mode}: {reason})"
            return f"STEERING FAULT ACTIVE ({mode})"
    return "STEERING FAULT ACTIVE"


# =====================================================================
# Plot subcommands
# =====================================================================

def _save(fig: plt.Figure, out_dir: Path, name: str, *, tight: bool = True) -> Path:
    """Save ``fig`` as PNG and close it; returns the destination path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{name}.png"
    if tight:
        fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def autonomy_tracking(rows: list[dict[str, str]], out_dir: Path) -> list[Path]:
    """Target vs. actual steering angle and tracking error during AUTO."""
    auto = [r for r in rows if r.get("state") == "AUTOMATED_DRIVING"]
    times = _column(auto, "time")
    target = _column(auto, "sim_effective_target_angle")
    actual = _column(auto, "real_wheel_angle")

    fig, (ax_top, ax_bot) = plt.subplots(2, 1, sharex=True, figsize=(10, 6))
    _shade_fault_active((ax_top, ax_bot), auto)

    xs_t, ys_t = _filter_pairs(times, target)
    xs_a, ys_a = _filter_pairs(times, actual)
    ax_top.plot(xs_t, ys_t, label="target", color="tab:blue")
    ax_top.plot(xs_a, ys_a, label="actual", color="tab:orange", alpha=0.85)
    ax_top.set_ylabel("angle [deg]")
    ax_top.set_title("Autonomy: target vs. actual steering angle (AUTO only)")
    ax_top.legend(loc="upper right")
    ax_top.grid(True, alpha=0.3)

    err = [
        (t, abs(tg - ac))
        for t, tg, ac in zip(times, target, actual)
        if t is not None and tg is not None and ac is not None
    ]
    if err:
        ax_bot.plot([e[0] for e in err], [e[1] for e in err], color="tab:red")
    ax_bot.set_xlabel("time [s]")
    ax_bot.set_ylabel("|error| [deg]")
    ax_bot.grid(True, alpha=0.3)

    return [_save(fig, out_dir, "autonomy_tracking")]


def takeover_sequence(rows: list[dict[str, str]], out_dir: Path) -> list[Path]:
    """Angle, torque, pedals and the takeover flag over the whole run."""
    times = _column(rows, "time")
    angle = _column(rows, "real_wheel_angle")
    sim_raw = _column(rows, "sim_target_angle")
    sim_eff = _column(rows, "sim_effective_target_angle")
    torque = _column(rows, "ffb_constant_force")
    accel = _column(rows, "pedal_accelerator")
    brake = _column(rows, "pedal_brake")
    flag = _column(rows, "takeover_flag")

    fig, axes = plt.subplots(3, 1, sharex=True, figsize=(10, 8))
    _shade_fault_active(axes, rows)

    xs_a, ys_a = _filter_pairs(times, angle)
    axes[0].plot(xs_a, ys_a, color="tab:blue", label="wheel angle", linewidth=1.4)
    xs_r, ys_r = _filter_pairs(times, sim_raw)
    if xs_r:
        axes[0].plot(xs_r, ys_r, color="tab:gray",
                     label="sim_target_angle (CM raw)", alpha=0.7, linewidth=1.0)
    xs_e, ys_e = _filter_pairs(times, sim_eff)
    if xs_e:
        axes[0].plot(xs_e, ys_e, color="tab:orange",
                     label="sim_effective_target_angle (PID setpoint)",
                     alpha=0.85, linewidth=1.0)
    axes[0].set_ylabel("angle [deg]")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend(loc="upper right")
    axes[0].set_title("Takeover overview")

    xs_t, ys_t = _filter_pairs(times, torque)
    axes[1].plot(xs_t, ys_t, color="tab:purple", label="constant_force")
    axes[1].set_ylabel("torque [counts]")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend(loc="upper right")

    xs_acc, ys_acc = _filter_pairs(times, accel)
    xs_brk, ys_brk = _filter_pairs(times, brake)
    xs_f, ys_f = _filter_pairs(times, flag)
    axes[2].plot(xs_acc, ys_acc, label="accel", color="tab:green")
    axes[2].plot(xs_brk, ys_brk, label="brake", color="tab:red")
    axes[2].plot(xs_f, ys_f, label="takeover_flag", color="black",
                 linestyle="--", linewidth=1.0)
    axes[2].set_xlabel("time [s]")
    axes[2].set_ylabel("pedal / flag")
    axes[2].grid(True, alpha=0.3)
    axes[2].legend(loc="upper right")

    return [_save(fig, out_dir, "takeover_sequence")]


def re_engage_sequence(rows: list[dict[str, str]], out_dir: Path) -> list[Path]:
    """Re-engage trajectory, blender alpha and PID error over the run."""
    times = _column(rows, "time")
    progress = _column(rows, "re_engage_progress")
    alpha = _column(rows, "blend_alpha")
    angle = _column(rows, "real_wheel_angle")
    sim_raw = _column(rows, "sim_target_angle")
    sim_eff = _column(rows, "sim_effective_target_angle")
    sim_eff_vel = _column(rows, "sim_effective_target_velocity")

    fig, axes = plt.subplots(3, 1, sharex=True, figsize=(10, 8))
    _shade_fault_active(axes, rows)

    # Top: angle trajectory.
    xs_w, ys_w = _filter_pairs(times, angle)
    axes[0].plot(xs_w, ys_w, label="real_wheel_angle",
                 color="tab:blue", linewidth=1.4)
    xs_r, ys_r = _filter_pairs(times, sim_raw)
    if xs_r:
        axes[0].plot(xs_r, ys_r, label="sim_target_angle (live goal)",
                     color="tab:gray", alpha=0.7, linewidth=1.0)
    xs_e, ys_e = _filter_pairs(times, sim_eff)
    if xs_e:
        axes[0].plot(xs_e, ys_e,
                     label="sim_effective_target_angle (PID setpoint = trajectory)",
                     color="tab:orange", linewidth=1.2)
    axes[0].set_ylabel("angle [deg]")
    axes[0].set_title("Re-engage: setpoint trajectory vs. wheel & live goal")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend(loc="upper right", fontsize=8)

    # Middle: progress + blender alpha.
    xs_p, ys_p = _filter_pairs(times, progress)
    xs_a, ys_a = _filter_pairs(times, alpha)
    axes[1].plot(xs_p, ys_p, label="re_engage_progress", color="tab:green")
    axes[1].plot(xs_a, ys_a, label="blender alpha", color="tab:orange")
    axes[1].set_ylabel("progress [0..1]")
    axes[1].set_ylim(-0.05, 1.05)
    axes[1].grid(True, alpha=0.3)
    axes[1].legend(loc="upper right", fontsize=8)

    # Bottom: PID error (effective - actual) + effective velocity FF.
    err = [
        (t, eff - ac)
        for t, eff, ac in zip(times, sim_eff, angle)
        if t is not None and eff is not None and ac is not None
    ]
    if err:
        axes[2].plot([e[0] for e in err], [e[1] for e in err],
                     color="tab:red", label="effective - actual (PID error)")
    axes[2].axhline(0, color="black", linewidth=0.5)
    axes[2].set_xlabel("time [s]")
    axes[2].set_ylabel("error [deg]")
    axes[2].grid(True, alpha=0.3)
    axes[2].legend(loc="upper left", fontsize=8)

    xs_v, ys_v = _filter_pairs(times, sim_eff_vel)
    if xs_v:
        ax_vel = axes[2].twinx()
        ax_vel.plot(xs_v, ys_v, color="tab:purple", alpha=0.6, linewidth=0.9,
                    label="effective_target_velocity")
        ax_vel.set_ylabel("vel [deg/s]", color="tab:purple")
        ax_vel.tick_params(axis="y", labelcolor="tab:purple")
        ax_vel.legend(loc="upper right", fontsize=8)

    return [_save(fig, out_dir, "re_engage_sequence")]


# =====================================================================
# Transitions: per-event zoomed plots
# =====================================================================

# State groups used for transition detection. Mirrors AUTO_STATES /
# MANUAL_STATES in core.enums but kept as plain strings so this
# tool stays import-free.
_AUTO_GROUP = {"AUTOMATED_DRIVING", "RE_ENGAGING"}
_MANUAL_GROUP = {"MANUAL_DRIVING", "DRIVER_OVERRIDE"}


def _detect_transition_events(
    times: list[float | None], states: list[str | None],
) -> list[tuple[str, float, str, str]]:
    """Detect every state transition we care about for the smoothing fixes."""
    events: list[tuple[str, float, str, str]] = []
    prev: str | None = None
    for t, s in zip(times, states):
        if s is None or t is None:
            continue
        if prev is None:
            prev = s
            continue
        if s == prev:
            continue
        if prev in _AUTO_GROUP and s in _MANUAL_GROUP:
            events.append(("auto_to_manual", t, prev, s))
        elif prev in _MANUAL_GROUP and s == "RE_ENGAGING":
            events.append(("manual_to_re_engage", t, prev, s))
        prev = s
    return events


def _slice_window(
    times: list[float | None],
    columns: dict[str, list[float | None]],
    t_event: float,
    *,
    pre_s: float,
    post_s: float,
) -> tuple[list[float], dict[str, list[float | None]]]:
    """Slice ``columns`` to the window ``[t_event - pre_s, t_event + post_s]``."""
    t_start = t_event - pre_s
    t_end = t_event + post_s
    sel_times: list[float] = []
    sel_idx: list[int] = []
    for i, t in enumerate(times):
        if t is None:
            continue
        if t_start <= t <= t_end:
            sel_times.append(t)
            sel_idx.append(i)
    sliced = {
        name: [col[i] for i in sel_idx] for name, col in columns.items()
    }
    return sel_times, sliced


def transitions(rows: list[dict[str, str]], out_dir: Path) -> list[Path]:
    """One PNG per AUTO<->MANUAL / MANUAL->RE_ENGAGING transition."""
    times = _column(rows, "time")
    states = [r.get("state") for r in rows]
    columns = {
        "real_wheel_angle": _column(rows, "real_wheel_angle"),
        "sim_target_angle": _column(rows, "sim_target_angle"),
        "sim_effective_target_angle": _column(rows, "sim_effective_target_angle"),
        "sim_effective_target_velocity": _column(rows, "sim_effective_target_velocity"),
        "blend_alpha": _column(rows, "blend_alpha"),
        "blend_is_blending": _column(rows, "blend_is_blending"),
        "re_engage_progress": _column(rows, "re_engage_progress"),
    }

    events = _detect_transition_events(times, states)
    if not events:
        # Still emit a tiny placeholder so the CLI tells the user what
        # happened, instead of failing silently.
        fig, ax = plt.subplots(figsize=(8, 3))
        ax.text(
            0.5,
            0.5,
            "No relevant transitions (AUTO<->MANUAL or "
            "MANUAL->RE_ENGAGING) found in this run.",
            ha="center",
            va="center",
            fontsize=12,
        )
        ax.set_axis_off()
        return [_save(fig, out_dir, "transitions_none")]

    paths: list[Path] = []
    pre_s, post_s = 1.5, 1.5
    for idx, (kind, t_event, prev_state, new_state) in enumerate(events):
        sel_times, sel = _slice_window(
            times, columns, t_event, pre_s=pre_s, post_s=post_s,
        )
        if not sel_times:
            continue

        fig, axes = plt.subplots(3, 1, sharex=True, figsize=(10, 8))
        title = (
            f"Transition #{idx} ({kind}): {prev_state} -> {new_state} "
            f"@ t={t_event:.3f}s"
        )

        # --- top: angles ------------------------------------------------
        wheel = sel["real_wheel_angle"]
        raw = sel["sim_target_angle"]
        eff = sel["sim_effective_target_angle"]

        xs_w, ys_w = _filter_pairs(sel_times, wheel)
        if xs_w:
            axes[0].plot(xs_w, ys_w, label="real_wheel_angle",
                         color="tab:blue", linewidth=1.5)
        xs_r, ys_r = _filter_pairs(sel_times, raw)
        if xs_r:
            axes[0].plot(xs_r, ys_r, label="sim_target_angle (CM raw)",
                         color="tab:gray", alpha=0.7, linewidth=1.0)
        xs_e, ys_e = _filter_pairs(sel_times, eff)
        if xs_e:
            axes[0].plot(xs_e, ys_e,
                         label="sim_effective_target_angle (PID setpoint)",
                         color="tab:orange", linewidth=1.2)
        axes[0].axvline(t_event, color="black", linewidth=0.8,
                        linestyle="--", alpha=0.7)
        axes[0].set_ylabel("angle [deg]")
        axes[0].set_title(title)
        axes[0].grid(True, alpha=0.3)
        axes[0].legend(loc="upper right", fontsize=8)

        # --- middle: PID error + blender alpha --------------------------
        err_pairs = [
            (t, e - a)
            for t, e, a in zip(sel_times, eff, wheel)
            if e is not None and a is not None
        ]
        if err_pairs:
            axes[1].plot([p[0] for p in err_pairs], [p[1] for p in err_pairs],
                         color="tab:red", label="effective - actual (PID error)")
        axes[1].axhline(0, color="black", linewidth=0.5)
        axes[1].axvline(t_event, color="black", linewidth=0.8,
                        linestyle="--", alpha=0.7)
        axes[1].set_ylabel("error [deg]")
        axes[1].grid(True, alpha=0.3)
        axes[1].legend(loc="upper left", fontsize=8)

        ax_alpha = axes[1].twinx()
        xs_al, ys_al = _filter_pairs(sel_times, sel["blend_alpha"])
        if xs_al:
            ax_alpha.plot(xs_al, ys_al, color="tab:orange", alpha=0.6,
                          linewidth=1.0, label="blend alpha")
        xs_pr, ys_pr = _filter_pairs(sel_times, sel["re_engage_progress"])
        if xs_pr:
            ax_alpha.plot(xs_pr, ys_pr, color="tab:green", alpha=0.6,
                          linewidth=1.0, linestyle=":",
                          label="re_engage_progress")
        ax_alpha.set_ylim(-0.05, 1.05)
        ax_alpha.set_ylabel("[0..1]")
        ax_alpha.legend(loc="upper right", fontsize=8)

        # --- bottom: effective_target_velocity (smoothstep derivative) --
        xs_v, ys_v = _filter_pairs(sel_times, sel["sim_effective_target_velocity"])
        if xs_v:
            axes[2].plot(xs_v, ys_v, color="tab:purple", linewidth=1.0,
                         label="sim_effective_target_velocity")
        axes[2].axhline(0, color="black", linewidth=0.5)
        axes[2].axvline(t_event, color="black", linewidth=0.8,
                        linestyle="--", alpha=0.7)
        axes[2].set_xlabel("time [s]")
        axes[2].set_ylabel("vel [deg/s]")
        axes[2].grid(True, alpha=0.3)
        if xs_v:
            axes[2].legend(loc="upper right", fontsize=8)

        ms = abs(int(round(t_event * 1000)))
        name = f"transition_{idx:02d}_{kind}_t{ms:07d}ms"
        paths.append(_save(fig, out_dir, name))

    return paths


def manual_feel_spectrum(rows: list[dict[str, str]], out_dir: Path) -> list[Path]:
    """Torque-vs-angle scatter for ``MANUAL_DRIVING`` / ``DRIVER_OVERRIDE``."""
    manual = [
        r for r in rows
        if r.get("state") in ("MANUAL_DRIVING", "DRIVER_OVERRIDE")
    ]
    angle = _column(manual, "real_wheel_angle")
    torque = _column(manual, "ffb_constant_force")
    pairs = [
        (a, t)
        for a, t in zip(angle, torque)
        if a is not None and t is not None
    ]

    fig, ax = plt.subplots(figsize=(8, 6))
    if pairs:
        ax.scatter([p[0] for p in pairs], [p[1] for p in pairs],
                   s=4, alpha=0.4, color="tab:blue")
    ax.axhline(0, color="black", linewidth=0.5)
    ax.axvline(0, color="black", linewidth=0.5)
    ax.set_xlabel("wheel angle [deg]")
    ax.set_ylabel("constant_force [counts]")
    ax.set_title("Manual feel: torque vs. wheel angle")
    ax.grid(True, alpha=0.3)

    return [_save(fig, out_dir, "manual_feel_spectrum")]


def scenario_auto(
    rows: list[dict[str, str]],
    out_dir: Path,
    *,
    run_dir: Path | None = None,
) -> list[Path]:
    """3x3 scenario-analysis dashboard for ``AUTOMATED_DRIVING`` frames."""
    from tools.plots import (
        _common as _plot_common,  # local: avoid heavy import at module load
        plot_scenario_auto as _scn,
    )

    data = {
        "times": [], "states": [],
        "vehicle_speed": [], "vehicle_ay": [],
        "effective_angles": [], "effective_velocity": [],
        "real_angles": [], "real_velocities": [],
        "real_acceleration": [], "real_jerk": [],
    }
    _populate_scenario_data(rows, data, _scn.TARGET_STATES,
                            include_pedals=False)
    if not data["times"]:
        return []
    profile = (
        _plot_common.load_profile_snapshot(run_dir / "telemetry.csv")
        if run_dir is not None else None
    )
    fig = _scn.build_figure(data, profile=profile)
    return [_save(fig, out_dir, "scenario_auto", tight=False)]


def scenario_manual(rows: list[dict[str, str]], out_dir: Path) -> list[Path]:
    """3x3 dashboard for manual-driving frames."""
    from tools.plots import plot_scenario_manual as _scn

    data = {
        "times": [], "states": [],
        "vehicle_speed": [],
        "effective_angles": [], "effective_velocity": [],
        "real_angles": [], "real_velocities": [],
        "real_acceleration": [], "real_jerk": [],
        "pedal_accel": [], "pedal_brake": [],
        "sim_accel_cmd": [], "sim_brake_cmd": [],
        "gear_current": [], "gear_cmd": [], "gear_requested": [],
        "gear_accepted": [], "gear_blocked": [],
    }
    _populate_scenario_data(rows, data, _scn.TARGET_STATES,
                            include_pedals=True)
    if not data["times"]:
        return []
    fig = _scn.build_figure(data)
    return [_save(fig, out_dir, "scenario_manual", tight=False)]


def _populate_scenario_data(
    rows: list[dict[str, str]],
    data: dict,
    target_states: frozenset[str],
    *,
    include_pedals: bool,
) -> None:
    """Fill ``data`` from ``rows`` matching the scenario plotters' schema."""
    def _f(row: dict, key: str) -> float:
        v = row.get(key)
        if v is None:
            return float("nan")  # column header truly missing
        if v == "":
            return 0.0
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    def _f_first(row: dict, *keys: str) -> float:
        """First key with a non-``None`` value; ``NaN`` if all missing."""
        for k in keys:
            if row.get(k) is not None:
                return _f(row, k)
        return float("nan")

    def _f_optional(row: dict, key: str) -> float:
        """Float conversion for optional sparse columns; missing/invalid stay NaN."""
        v = row.get(key)
        if v in (None, ""):
            return float("nan")
        try:
            return float(v)
        except (TypeError, ValueError):
            return float("nan")

    for row in rows:
        state = str(row.get("state", "")).split(".")[-1]
        if state not in target_states:
            continue
        data["times"].append(_f(row, "time"))
        data["states"].append(state)
        data["vehicle_speed"].append(_f(row, "sim_vehicle_speed"))
        if "vehicle_ay" in data:
            data["vehicle_ay"].append(_f(row, "sim_vehicle_ay"))
        data["effective_angles"].append(
            _f_first(row, "sim_effective_target_angle", "sim_target_angle")
        )
        data["effective_velocity"].append(
            _f_first(row, "sim_effective_target_velocity", "sim_target_velocity")
        )
        data["real_angles"].append(_f(row, "real_wheel_angle"))
        data["real_velocities"].append(_f(row, "real_wheel_velocity"))
        data["real_acceleration"].append(_f(row, "real_wheel_acceleration"))
        data["real_jerk"].append(_f(row, "real_wheel_jerk"))
        if include_pedals:
            data["pedal_accel"].append(_f(row, "pedal_accelerator"))
            data["pedal_brake"].append(_f(row, "pedal_brake"))
            data["sim_accel_cmd"].append(_f(row, "sim_accel_cmd"))
            data["sim_brake_cmd"].append(_f(row, "sim_brake_cmd"))
            if "gear_current" in data:
                data["gear_current"].append(_f_optional(row, "sim_selector_ctrl"))
                data["gear_cmd"].append(_f_optional(row, "sim_selector_cmd"))
                data["gear_requested"].append(_f_optional(row, "dbg_gear_shift_requested"))
                data["gear_accepted"].append(_f_optional(row, "dbg_gear_shift_accepted"))
                data["gear_blocked"].append(_f_optional(row, "dbg_gear_shift_blocked"))


# =====================================================================
# CLI
# =====================================================================

_COMMANDS: dict[str, Callable[[list[dict[str, str]], Path], list[Path]]] = {
    "autonomy_tracking": autonomy_tracking,
    "takeover_sequence": takeover_sequence,
    "re_engage_sequence": re_engage_sequence,
    "transitions": transitions,
    "manual_feel_spectrum": manual_feel_spectrum,
    "scenario_auto": scenario_auto,
    "scenario_manual": scenario_manual,
}


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render focused plots for one telemetry run.",
    )
    parser.add_argument("run_dir", type=Path,
                        help="Directory containing telemetry.csv.")
    parser.add_argument(
        "command", choices=list(_COMMANDS.keys()) + ["all"],
        help="Plot to render. 'all' runs every subcommand.",
    )
    parser.add_argument(
        "--out", type=Path, default=None,
        help="Output directory. Defaults to <run_dir>/plots/.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(argv) if argv is not None else sys.argv[1:])
    run_dir = args.run_dir
    if not run_dir.is_dir():
        print(f"plot_run: not a directory: {run_dir}", file=sys.stderr)
        return 2

    rows = _load_rows(run_dir / "telemetry.csv")
    if not rows:
        print(f"plot_run: telemetry.csv missing or empty in {run_dir}",
              file=sys.stderr)
        return 1

    out_dir = args.out or (run_dir / "plots")
    commands = list(_COMMANDS.keys()) if args.command == "all" else [args.command]
    for cmd in commands:
        fn = _COMMANDS[cmd]
        # ``run_dir`` is forwarded as a kwarg only to the commands whose
        # signature accepts it (currently ``scenario_auto``, which loads
        # ``profile.json`` to overlay safety thresholds). This keeps the
        # other commands' existing two-arg signatures untouched.
        params = inspect.signature(fn).parameters
        kwargs = {"run_dir": run_dir} if "run_dir" in params else {}
        for path in fn(rows, out_dir, **kwargs):
            print(f"plot_run: wrote {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
