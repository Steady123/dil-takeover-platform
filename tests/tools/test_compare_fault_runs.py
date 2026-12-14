"""Tests for tools/analysis/compare_fault_runs.py."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from tools.analysis.compare_fault_runs import collect_fault_runs, plot_comparison, write_comparison_csv


def _make_run(parent: Path, name: str, kpis_fault: dict, profile: dict | None = None) -> Path:
    run_dir = parent / name
    run_dir.mkdir()
    kpis = {
        "fault_response": kpis_fault,
        "source": {"run_dir": str(run_dir), "telemetry_rows": 100, "event_rows": 5},
    }
    (run_dir / "kpis.json").write_text(json.dumps(kpis), encoding="utf-8")
    if profile is not None:
        (run_dir / "profile.json").write_text(json.dumps(profile), encoding="utf-8")
    return run_dir


def test_collect_and_write_csv(tmp_path: Path) -> None:
    """Three synthetic runs produce a correct fault_comparison.csv."""
    runs_root = tmp_path / "runs"
    runs_root.mkdir()

    _make_run(runs_root, "run_a", {
        "fault_detected": True, "fault_mode": "ANGLE_OFFSET",
        "reaction_time_onset_to_takeover_s": 1.5,
        "peak_lateral_deviation_m": 0.8,
        "smoothness_score": 0.35,
    }, {"fault_injection": {"steering": {"warning_triangle_enabled": True}}})

    _make_run(runs_root, "run_b", {
        "fault_detected": True, "fault_mode": "ANGLE_OFFSET",
        "reaction_time_onset_to_takeover_s": 2.0,
        "peak_lateral_deviation_m": 1.2,
        "smoothness_score": 0.55,
    }, {"fault_injection": {"steering": {"warning_triangle_enabled": False}}})

    _make_run(runs_root, "run_c", {
        "fault_detected": True, "fault_mode": "DRIVER_OVERRIDE",
        "reaction_time_onset_to_takeover_s": 1.0,
        "peak_lateral_deviation_m": 0.4,
        "smoothness_score": 0.2,
    }, {"fault_injection": {"steering": {"warning_triangle_enabled": True}}})

    results = collect_fault_runs(runs_root)
    assert len(results) == 3

    csv_path = tmp_path / "fault_comparison.csv"
    write_comparison_csv(results, csv_path)
    assert csv_path.exists()

    with csv_path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
    assert len(rows) == 3
    assert "run_dir" in reader.fieldnames
    assert "smoothness_score" in reader.fieldnames


def test_plot_comparison_creates_figure(tmp_path: Path) -> None:
    """plot_comparison creates a PNG without errors."""
    results = [
        {"run_dir": "run_a", "warning_triangle_enabled": "True",
         "reaction_time_onset_to_takeover_s": 1.5,
         "peak_lateral_deviation_m": 0.8, "smoothness_score": 0.35},
        {"run_dir": "run_b", "warning_triangle_enabled": "False",
         "reaction_time_onset_to_takeover_s": 2.0,
         "peak_lateral_deviation_m": 1.2, "smoothness_score": 0.55},
        {"run_dir": "run_c", "warning_triangle_enabled": "True",
         "reaction_time_onset_to_takeover_s": 1.0,
         "peak_lateral_deviation_m": 0.4, "smoothness_score": 0.2},
    ]
    out_path = tmp_path / "comparison.png"
    result = plot_comparison(results, out_path)
    assert result == out_path
    assert out_path.exists()
    assert out_path.stat().st_size > 0


def test_skips_non_fault_runs(tmp_path: Path) -> None:
    """Runs without fault_detected are excluded from results."""
    runs_root = tmp_path / "runs2"
    runs_root.mkdir()

    _make_run(runs_root, "no_fault", {"fault_detected": False})
    _make_run(runs_root, "has_fault", {
        "fault_detected": True, "fault_mode": "ANGLE_OFFSET",
        "reaction_time_onset_to_takeover_s": 1.5,
        "smoothness_score": 0.3,
    })

    results = collect_fault_runs(runs_root)
    assert len(results) == 1
    assert results[0]["run_dir"] == "has_fault"
