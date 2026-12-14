"""SURT task distraction analyzer.

Usage:
  python tools/surt_task/analyze_surt.py <path_to_csv> [options]

Options:
  --window N          Rolling window size in trials for distraction score (default: 5)
  --max-rt N          Ceiling RT in ms used for speed normalisation (default: 3000)
  --no-show           Save the plot but do not open the interactive window
"""

import argparse
import csv
import glob
import os
import statistics
import sys

import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec

# ---------------------------------------------------------------------------
# I/O
# ---------------------------------------------------------------------------

def load_csv(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows


def parse_rows(rows):
    """Return a list of structured trial dicts plus aggregate stats."""
    trials = []
    for r in rows:
        timeout = r["Timeout"].strip().lower() == "true"
        correct = r["Correct"].strip().lower() == "true"

        try:
            rt = float(r["ResponseTime_ms"]) if r["ResponseTime_ms"].strip() not in ("", "null") else None
        except (ValueError, KeyError):
            rt = None

        try:
            trial_num = int(r["Trial"])
        except (ValueError, KeyError):
            trial_num = len(trials) + 1

        trials.append({
            "trial":       trial_num,
            "timeout":     timeout,
            "correct":     correct,
            "wrong_click": not timeout and not correct,
            "rt_ms":       rt,
        })

    total       = len(trials)
    hits        = sum(1 for t in trials if t["correct"])
    timeouts    = sum(1 for t in trials if t["timeout"])
    wrong_click = sum(1 for t in trials if t["wrong_click"])
    rt_ms       = [t["rt_ms"] for t in trials if t["rt_ms"] is not None]

    return trials, total, hits, timeouts, wrong_click, rt_ms


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def distraction_score(accuracy, mean_rt, max_rt=3000):
    """Return a 0-100 distraction score; higher = more distracted.

    Higher means less focused on driving.
    Distracted subjects perform BETTER on the secondary task:
      - higher accuracy (fewer misses)
      - faster reaction time
    Both components are weighted equally.
    """
    if accuracy is None or mean_rt is None:
        return None
    speed = max(0.0, 1.0 - (mean_rt / max_rt))
    return round(((accuracy + speed) / 2) * 100, 1)


def rolling_distraction(trials, window, max_rt=3000):
    """Compute a per-trial rolling distraction score centred on each trial.

    Returns parallel lists: trial_numbers, scores (None where window is incomplete).
    """
    n = len(trials)
    half = window // 2
    scores = []
    for i in range(n):
        lo = max(0, i - half)
        hi = min(n, i + half + 1)
        chunk = trials[lo:hi]
        chunk_hits   = sum(1 for t in chunk if t["correct"])
        chunk_total  = len(chunk)
        chunk_rt     = [t["rt_ms"] for t in chunk if t["rt_ms"] is not None]
        acc  = chunk_hits / chunk_total if chunk_total else None
        mrt  = statistics.mean(chunk_rt) if chunk_rt else None
        scores.append(distraction_score(acc, mrt, max_rt))
    return [t["trial"] for t in trials], scores


def interpret(score):
    if score >= 75:
        return "HIGH distraction  - subject was likely NOT focused on driving"
    elif score >= 50:
        return "MODERATE distraction - divided attention, partial driving focus"
    else:
        return "LOW distraction    - subject appears focused on driving"


# ---------------------------------------------------------------------------
# Console output
# ---------------------------------------------------------------------------

def print_summary(path, total, hits, timeouts, wrong_click, rt_ms, score):
    sep = "-" * 44
    print(sep)
    print("  SURT Distraction Analysis")
    print(f"  File : {os.path.basename(path)}")
    print(sep)
    print(f"  Total trials     : {total}")
    print(f"  Hits (correct)   : {hits}")
    print(f"  Timeouts (missed): {timeouts}")
    print(f"  Wrong clicks     : {wrong_click}")
    accuracy = hits / total if total else 0
    print(f"  Accuracy         : {accuracy * 100:.1f}%")
    print(sep)
    if rt_ms:
        print(f"  Mean  RT         : {statistics.mean(rt_ms):.0f} ms")
        print(f"  Median RT        : {statistics.median(rt_ms):.0f} ms")
        if len(rt_ms) > 1:
            print(f"  Std-dev RT       : {statistics.stdev(rt_ms):.0f} ms")
        print(f"  Min RT           : {min(rt_ms):.0f} ms")
        print(f"  Max RT           : {max(rt_ms):.0f} ms")
    else:
        print("  No valid reaction times recorded.")
    print(sep)
    if score is not None:
        print(f"  Distraction Score: {score} / 100")
        print(f"  Verdict          : {interpret(score)}")
    print(sep)


# ---------------------------------------------------------------------------
# Plot
# ---------------------------------------------------------------------------

def plot_results(trials, trial_nums, roll_scores, path, window, max_rt, show):
    participant = os.path.splitext(os.path.basename(path))[0]

    # --- data series ---
    hit_trials   = [t["trial"] for t in trials if t["correct"]]
    hit_rt       = [t["rt_ms"] for t in trials if t["correct"]]
    miss_trials  = [t["trial"] for t in trials if t["timeout"] or t["wrong_click"]]
    timeout_tr   = [t["trial"] for t in trials if t["timeout"]]
    wrong_tr     = [t["trial"] for t in trials if t["wrong_click"]]

    fig = plt.figure(figsize=(13, 9))
    fig.patch.set_facecolor("#ffffff")
    gs  = GridSpec(3, 1, figure=fig, hspace=0.55)

    ax_rt    = fig.add_subplot(gs[0])
    ax_miss  = fig.add_subplot(gs[1], sharex=ax_rt)
    ax_score = fig.add_subplot(gs[2], sharex=ax_rt)

    panel_colors = {
        ax_rt: "#fff9e8",
        ax_miss: "#f7fff2",
        ax_score: "#f8f7ff",
    }
    for ax in (ax_rt, ax_miss, ax_score):
        ax.set_facecolor(panel_colors[ax])
        ax.tick_params(colors="#333333", labelsize=9)
        for spine in ax.spines.values():
            spine.set_edgecolor("#cccccc")
        ax.yaxis.label.set_color("#222222")
        ax.xaxis.label.set_color("#222222")
        ax.title.set_color("#222222")
        ax.grid(axis="y", color="#dddddd", linewidth=0.8, linestyle="--")

    all_trials = [t["trial"] for t in trials]

    # ---- Panel 1: Reaction Time ----
    ax_rt.set_title("Reaction Time per Trial", fontsize=11, pad=6)
    if hit_trials:
        ax_rt.bar(hit_trials, hit_rt, color="#4fc3f7", width=0.7, label="Hit RT", zorder=3)
        mean_rt_val = statistics.mean(hit_rt)
        ax_rt.axhline(mean_rt_val, color="#ff8f00", linewidth=1.5,
                      linestyle="--", label=f"Mean {mean_rt_val:.0f} ms", zorder=4)
    # shade timeout positions
    for tr in timeout_tr:
        ax_rt.axvspan(tr - 0.5, tr + 0.5, color="#ef5350", alpha=0.25, zorder=1)
    for tr in wrong_tr:
        ax_rt.axvspan(tr - 0.5, tr + 0.5, color="#ffa726", alpha=0.25, zorder=1)
    ax_rt.set_ylabel("RT (ms)")
    ax_rt.set_ylim(bottom=0)
    ax_rt.legend(fontsize=8, framealpha=0.9, labelcolor="#333333",
                 facecolor="#ffffff", edgecolor="#cccccc")

    # ---- Panel 2: Miss / Error events ----
    ax_miss.set_title("Missed Trials (Timeout / Wrong Click)", fontsize=11, pad=6)
    ax_miss.scatter(timeout_tr, [1.1] * len(timeout_tr),
                    marker="x", color="#ef5350", s=80, linewidths=2,
                    zorder=4, label=f"Timeout ({len(timeout_tr)})")
    ax_miss.scatter(wrong_tr,   [0.9] * len(wrong_tr),
                    marker="^", color="#ffa726", s=60,
                    zorder=4, label=f"Wrong click ({len(wrong_tr)})")
    ax_miss.set_ylim(0.5, 1.5)
    ax_miss.set_yticks([])
    ax_miss.set_xlim(min(all_trials) - 0.5, max(all_trials) + 0.5)
    ax_miss.legend(fontsize=8, framealpha=0.9, labelcolor="#333333",
                   facecolor="#ffffff", edgecolor="#cccccc")
    if not miss_trials:
        ax_miss.text(0.5, 1.0, "No misses recorded", transform=ax_miss.transAxes,
                     ha="center", va="center", color="#666666", fontsize=9)

    # ---- Panel 3: Rolling Distraction Score ----
    ax_score.set_title(f"Rolling Distraction Score  (window = {window} trials)", fontsize=11, pad=6)
    valid_mask = [(i, s) for i, s in zip(trial_nums, roll_scores) if s is not None]
    if valid_mask:
        vx, vy = zip(*valid_mask)
        # colour the line by zone
        ax_score.axhspan(75, 100, color="#ef5350", alpha=0.18, zorder=1)
        ax_score.axhspan(50,  75, color="#ffa726", alpha=0.18, zorder=1)
        ax_score.axhspan(0,   50, color="#66bb6a", alpha=0.18, zorder=1)
        ax_score.plot(vx, vy, color="#8e24aa", linewidth=2, zorder=3, marker="o",
                      markersize=4, label="Distraction score")
        ax_score.axhline(75, color="#ef5350", linewidth=0.8, linestyle=":")
        ax_score.axhline(50, color="#ffa726", linewidth=0.8, linestyle=":")
    ax_score.set_ylim(0, 100)
    ax_score.set_ylabel("Score (0-100)")
    ax_score.set_xlabel("Trial #")
    # legend labels for zones
    patches = [
        mpatches.Patch(color="#ef5350", alpha=0.6, label="High distraction"),
        mpatches.Patch(color="#ffa726", alpha=0.6, label="Moderate distraction"),
        mpatches.Patch(color="#66bb6a", alpha=0.6, label="Low distraction"),
    ]
    ax_score.legend(handles=patches, fontsize=8, framealpha=0.9, labelcolor="#333333",
                    facecolor="#ffffff", edgecolor="#cccccc")

    fig.suptitle(f"SURT Analysis  |  {participant}", fontsize=13,
                 color="#222222", y=0.98)

    out_png = os.path.splitext(path)[0] + "_analysis.png"
    plt.savefig(out_png, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
    print(f"  Plot saved : {out_png}")
    if show:
        plt.show()
    plt.close()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="SURT Distraction Analyzer")
    parser.add_argument("csv", nargs="?", help="Path to CSV result file")
    parser.add_argument("--window",  type=int,   default=5,
                        help="Rolling window size in trials (default: 5)")
    parser.add_argument("--max-rt",  type=float, default=3000,
                        help="RT ceiling for speed normalisation in ms (default: 3000)")
    parser.add_argument("--no-show", action="store_true",
                        help="Save plot without opening the interactive window")
    args = parser.parse_args()

    if args.csv:
        path = args.csv
    else:
        csvs = glob.glob("*.csv")
        if not csvs:
            print("No CSV file found. Pass the file path as an argument.")
            sys.exit(1)
        path = csvs[0]

    if not os.path.isfile(path):
        print(f"File not found: {path}")
        sys.exit(1)

    rows   = load_csv(path)
    trials, total, hits, timeouts, wrong_click, rt_ms = parse_rows(rows)

    accuracy = hits / total if total else 0
    mean_rt  = statistics.mean(rt_ms) if rt_ms else None
    score    = distraction_score(accuracy, mean_rt, args.max_rt) if mean_rt is not None else None

    print_summary(path, total, hits, timeouts, wrong_click, rt_ms, score)

    trial_nums, roll_scores = rolling_distraction(trials, args.window, args.max_rt)
    plot_results(trials, trial_nums, roll_scores, path,
                 window=args.window, max_rt=args.max_rt, show=not args.no_show)


if __name__ == "__main__":
    main()
