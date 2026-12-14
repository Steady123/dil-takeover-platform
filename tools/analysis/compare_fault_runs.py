"""Compare fault-response KPIs across multiple runs.

Aggregates ``kpis.json → fault_response`` into a summary CSV and
produces a comparison figure.

CLI: ``python -m tools.analysis.compare_fault_runs runs/ [--out comparison/] [--group-by warning_triangle_enabled]``
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

# =====================================================================
# Data collection
# =====================================================================


def _load_kpis(run_dir: Path) -> dict | None:
    kpi_path = run_dir / "kpis.json"
    if not kpi_path.exists():
        return None
    try:
        return json.loads(kpi_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _load_profile(run_dir: Path) -> dict:
    profile_path = run_dir / "profile.json"
    if not profile_path.exists():
        return {}
    try:
        return json.loads(profile_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _load_run_metadata(run_dir: Path) -> dict:
    """Load run_metadata.json for participant/condition labels."""
    meta_path = run_dir / "run_metadata.json"
    if not meta_path.exists():
        return {}
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def collect_fault_runs(runs_root: Path) -> list[dict]:
    """Gather fault_response KPIs from all sub-directories of *runs_root*."""
    results: list[dict] = []
    candidates = sorted(runs_root.iterdir()) if runs_root.is_dir() else []
    for entry in candidates:
        if not entry.is_dir():
            continue
        kpis = _load_kpis(entry)
        if kpis is None:
            continue
        fr = kpis.get("fault_response")
        if not isinstance(fr, dict) or not fr.get("fault_detected"):
            continue
        profile = _load_profile(entry)
        metadata = _load_run_metadata(entry)
        row: dict = {"run_dir": entry.name}
        # Extract participant/condition from run_metadata context
        ctx = metadata.get("context", {})
        row["participant_id"] = ctx.get("participant_id", "")
        row["condition"] = ctx.get("condition", "")
        # Flatten profile condition variables
        fault_cfg = profile.get("fault_injection", {}).get("steering", {})
        row["warning_triangle_enabled"] = fault_cfg.get("warning_triangle_enabled")
        # KPI fields
        for key, val in fr.items():
            row[key] = val
        results.append(row)
    return results


def write_comparison_csv(results: list[dict], out_path: Path) -> None:
    """Write a flat CSV with one row per run."""
    if not results:
        return
    fieldnames: list[str] = []
    for row in results:
        for k in row:
            if k not in fieldnames:
                fieldnames.append(k)
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)


def write_participant_table(results: list[dict], out_path: Path) -> None:
    """Write a per-participant reaction-time summary CSV."""
    if not results:
        return
    rows: list[dict] = []
    for r in results:
        pid = r.get("participant_id", "")
        cond = r.get("condition", "")
        rt_onset = r.get("reaction_time_onset_to_takeover_s")
        rt_input = r.get("reaction_time_onset_to_input_s")
        rows.append({
            "participant_id": pid,
            "condition": cond,
            "run_dir": r.get("run_dir", ""),
            "reaction_time_onset_to_takeover_s": rt_onset,
            "reaction_time_onset_to_input_s": rt_input,
            "peak_lateral_deviation_m": r.get("peak_lateral_deviation_m"),
            "smoothness_score": r.get("smoothness_score"),
        })
    fieldnames = list(rows[0].keys())
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_condition_summary(results: list[dict], out_path: Path) -> None:
    """Write condition-level statistical summary (mean, std, N)."""
    if not results:
        return
    # Group by condition
    groups: dict[str, list[dict]] = {}
    for r in results:
        cond = r.get("condition", "") or "unknown"
        groups.setdefault(cond, []).append(r)

    kpi_keys = [
        "reaction_time_onset_to_takeover_s",
        "reaction_time_onset_to_input_s",
        "peak_lateral_deviation_m",
        "peak_heading_error_rad",
        "min_tlc_s",
        "smoothness_score",
        "recovery_time_s",
    ]

    summary_rows: list[dict] = []
    for cond, group in sorted(groups.items()):
        row: dict = {"condition": cond, "N": len(group)}
        for key in kpi_keys:
            vals = [r[key] for r in group if r.get(key) is not None]
            if vals:
                mean = sum(vals) / len(vals)
                std = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5
                row[f"{key}_mean"] = round(mean, 4)
                row[f"{key}_std"] = round(std, 4)
            else:
                row[f"{key}_mean"] = None
                row[f"{key}_std"] = None
        summary_rows.append(row)

    if summary_rows:
        fieldnames = list(summary_rows[0].keys())
        with out_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(summary_rows)


# =====================================================================
# Comparison figure
# =====================================================================


def plot_comparison(results: list[dict], out_path: Path, group_by: str = "warning_triangle_enabled") -> Path:
    """Generate a 3-panel comparison figure."""
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    fig.suptitle("Fault-Response Comparison", fontsize=13, fontweight="bold")

    # Group data
    groups: dict[str, list[dict]] = {}
    for row in results:
        key = str(row.get(group_by, "unknown"))
        groups.setdefault(key, []).append(row)

    # Panel 1: Box plot of reaction times by group
    ax = axes[0]
    group_labels = sorted(groups.keys())
    reaction_data = []
    for label in group_labels:
        vals = [
            r["reaction_time_onset_to_takeover_s"]
            for r in groups[label]
            if r.get("reaction_time_onset_to_takeover_s") is not None
        ]
        reaction_data.append(vals)
    non_empty_pairs = [(lbl, d) for lbl, d in zip(group_labels, reaction_data) if d]
    if non_empty_pairs:
        filt_labels, filt_data = zip(*non_empty_pairs)
        ax.boxplot(filt_data, tick_labels=filt_labels)
    ax.set_title("Reaction Time by Condition")
    ax.set_ylabel("Time (s)")
    ax.set_xlabel(group_by)
    ax.grid(True, alpha=0.3)

    # Panel 2: Scatter — peak lateral deviation vs reaction time
    ax = axes[1]
    for label in group_labels:
        xs = [
            r.get("reaction_time_onset_to_takeover_s")
            for r in groups[label]
        ]
        ys = [r.get("peak_lateral_deviation_m") for r in groups[label]]
        x_clean, y_clean = [], []
        for x, y in zip(xs, ys):
            if x is not None and y is not None:
                x_clean.append(x)
                y_clean.append(y)
        if x_clean:
            ax.scatter(x_clean, y_clean, label=f"{group_by}={label}", alpha=0.7)
    ax.set_title("Peak Lat. Deviation vs Reaction Time")
    ax.set_xlabel("Reaction Time (s)")
    ax.set_ylabel("Peak Lateral Deviation (m)")
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3)

    # Panel 3: Bar — smoothness score
    ax = axes[2]
    run_names = [r["run_dir"] for r in results]
    scores = [r.get("smoothness_score") for r in results]
    valid_idx = [i for i, s in enumerate(scores) if s is not None]
    if valid_idx:
        bar_x = np.arange(len(valid_idx))
        bar_vals = [scores[i] for i in valid_idx]
        bar_labels = [run_names[i][:12] for i in valid_idx]
        ax.bar(bar_x, bar_vals, color="#2a9d8f", alpha=0.8)
        ax.set_xticks(bar_x)
        ax.set_xticklabels(bar_labels, rotation=45, ha="right", fontsize=7)
    ax.set_title("Smoothness Score")
    ax.set_ylabel("Score (0=perfect, 1=worst)")
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


# =====================================================================
# CLI
# =====================================================================


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare fault-response KPIs across multiple runs.",
    )
    parser.add_argument("runs_root", type=Path, help="Parent directory containing run folders.")
    parser.add_argument("--out", type=Path, default=None, help="Output directory for results.")
    parser.add_argument("--group-by", default="warning_triangle_enabled", help="Profile field to group by.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(argv) if argv is not None else sys.argv[1:])
    runs_root = args.runs_root
    if not runs_root.is_dir():
        print(f"compare_fault_runs: not a directory: {runs_root}", file=sys.stderr)
        return 2

    out_dir = args.out or (runs_root / "comparison")
    out_dir.mkdir(parents=True, exist_ok=True)

    results = collect_fault_runs(runs_root)
    if not results:
        print("compare_fault_runs: no fault runs found with kpis.json", file=sys.stderr)
        return 1

    csv_path = out_dir / "fault_comparison.csv"
    write_comparison_csv(results, csv_path)
    print(f"compare_fault_runs: wrote {csv_path} ({len(results)} runs)")

    participant_path = out_dir / "participant_reaction_times.csv"
    write_participant_table(results, participant_path)
    print(f"compare_fault_runs: wrote {participant_path}")

    summary_path = out_dir / "condition_summary.csv"
    write_condition_summary(results, summary_path)
    print(f"compare_fault_runs: wrote {summary_path}")

    fig_path = out_dir / "fault_comparison.png"
    plot_comparison(results, fig_path, group_by=args.group_by)
    print(f"compare_fault_runs: saved figure → {fig_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
