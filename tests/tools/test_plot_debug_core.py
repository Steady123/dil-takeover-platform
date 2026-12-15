"""Resolver and core debug-plot smoke tests."""
from tests.tools._plot_debug_shared import (
    Path,
    TelemetryNotFoundError,
    _make_loop_health_run,
    _make_run,
    _make_run_without_fault_columns,
    _write_events_csv,
    fault_steering_summary_lines,
    json,
    os,
    plot_ffb_analysis,
    plot_general_view,
    plot_kpi_dashboard,
    plot_loop_health,
    plot_scenario_auto,
    plot_steering_control,
    plot_steering_feel,
    plot_takeover_detected,
    pytest,
    resolve_telemetry_csv,
    time,
)
from tools.plots._common import load_run_metadata_snapshot


def test_resolver_explicit_file(tmp_path: Path) -> None:
    run_dir = _make_run(tmp_path)
    csv_path = run_dir / "telemetry.csv"
    assert resolve_telemetry_csv(str(csv_path)) == csv_path.resolve()


def test_resolver_directory(tmp_path: Path) -> None:
    run_dir = _make_run(tmp_path)
    assert resolve_telemetry_csv(str(run_dir)) == (run_dir / "telemetry.csv").resolve()


def test_resolver_auto_discovers_newest(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs"
    runs_root.mkdir()
    older = _make_run(runs_root, "20260101_000000__SDL2_CARMAKER")
    newer = _make_run(runs_root, "20260102_000000__SDL2_CARMAKER")
    # Force older mtime.
    older_csv = older / "telemetry.csv"
    newer_csv = newer / "telemetry.csv"
    now = time.time()
    os.utime(older_csv, (now - 100, now - 100))
    os.utime(newer_csv, (now, now))

    resolved = resolve_telemetry_csv(None, runs_root=runs_root)
    assert resolved == newer_csv.resolve()


def test_resolver_missing_directory_raises(tmp_path: Path) -> None:
    empty = tmp_path / "empty_run"
    empty.mkdir()
    with pytest.raises(TelemetryNotFoundError) as exc:
        resolve_telemetry_csv(str(empty))
    assert "telemetry.csv" in str(exc.value)
    assert "runs/" in str(exc.value)


def test_resolver_no_runs_raises(tmp_path: Path) -> None:
    runs_root = tmp_path / "no_runs"
    with pytest.raises(TelemetryNotFoundError):
        resolve_telemetry_csv(None, runs_root=runs_root)


# ---------------------------------------------------------------------------
# Plotter smoke tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("module,filename", [
    (plot_general_view, "general_view.png"),
    (plot_steering_control, "steering_control.png"),
    (plot_steering_feel, "steering_feel.png"),
])
def test_plotter_writes_png(tmp_path: Path, module, filename: str) -> None:
    run_dir = _make_run(tmp_path)
    out = tmp_path / "out" / filename
    rc = module.main([str(run_dir), "--out", str(out)])
    assert rc == 0, f"{module.__name__} returned {rc}"
    assert out.is_file(), f"{module.__name__} did not write {out}"
    assert out.stat().st_size > 0


def test_plot_general_view_reads_fault_injection_columns(tmp_path: Path) -> None:
    """Overview parser keeps steering fault telemetry available for plotting."""
    run_dir = _make_run(tmp_path)
    data = plot_general_view._read_csv(str(run_dir / "telemetry.csv"))
    assert data is not None
    assert data["_has_fault_steering"] is True
    assert sum(data["fault_active"]) == 1
    assert data["fault_mode"][1] == "DRIVER_OVERRIDE"
    assert data["fault_takeover_reason"][1] == "FAULT_INJECTION_DRIVER_OVERRIDE"
    assert max(data["fault_delta_deg"]) == pytest.approx(10.0)


def test_fault_summary_includes_driver_override_mode(tmp_path: Path) -> None:
    """Fault summaries surface the selected mode and emitted takeover reason."""
    run_dir = _make_run(tmp_path)
    data = plot_general_view._read_csv(str(run_dir / "telemetry.csv"))
    profile = json.loads((run_dir / "profile.json").read_text(encoding="utf-8"))

    lines = fault_steering_summary_lines(profile, data)
    text = "\n".join(lines)

    assert "mode: DRIVER_OVERRIDE" in text
    assert "observed_mode: DRIVER_OVERRIDE" in text
    assert "override_frames: 1" in text
    assert "takeover_reason: FAULT_INJECTION_DRIVER_OVERRIDE" in text


def test_plot_general_view_skips_summary_box_without_profile_or_fault_data() -> None:
    """No profile summary box is rendered for legacy runs without fault telemetry."""
    fig = plot_general_view.plt.figure()
    try:
        plot_general_view._render_profile_summary_box(fig, None, {"_has_fault_steering": False})
        assert not fig.texts
    finally:
        plot_general_view.plt.close(fig)


@pytest.mark.parametrize("lateral_accel, has_lateral", [(0.0, False), (1.0, True)])
def test_plot_general_view_shows_lateral_panel_only_with_data(
    tmp_path: Path, lateral_accel: float, has_lateral: bool,
) -> None:
    """The lateral panel needs recorded data; only the last panel shows the time."""
    data = plot_general_view._read_csv(str(_make_run(tmp_path) / "telemetry.csv"))
    data["vehicle_ay"] = [lateral_accel] * len(data["times"])
    fig = plot_general_view.build_figure(data)
    try:
        assert any(ax.get_ylabel() == "Yaw Rate (deg/s)" for ax in fig.axes) is has_lateral
        assert [ax.get_ylabel() for ax in fig.axes if ax.get_xlabel() == "Time (s)"] == ["Events (0-1)"]
    finally:
        plot_general_view.plt.close(fig)


def test_plot_general_view_fault_only_summary_omits_profile_placeholders() -> None:
    """Fault-only telemetry renders a compact fault summary without RunProfile placeholders."""
    fig = plot_general_view.plt.figure()
    try:
        plot_general_view._render_profile_summary_box(fig, None, {"_has_fault_steering": True})
        assert len(fig.texts) == 1
        text = fig.texts[0].get_text()
        assert "RunProfile" not in text
        assert "STEERING FAULT INJECTION" in text
    finally:
        plot_general_view.plt.close(fig)


def test_plotters_handle_missing_fault_injection_columns(tmp_path: Path) -> None:
    """Relevant plotters still render legacy telemetry without fault columns."""
    run_dir = _make_run_without_fault_columns(tmp_path)
    _write_events_csv(run_dir)
    for module, filename in (
        (plot_general_view, "general_view.png"),
        (plot_steering_control, "steering_control.png"),
        (plot_kpi_dashboard, "kpi_dashboard.png"),
        (plot_scenario_auto, "scenario_auto.png"),
        (plot_ffb_analysis, "ffb_analysis.png"),
        (plot_takeover_detected, "takeover.pdf"),
    ):
        out = tmp_path / "out" / f"legacy_{filename}"
        rc = module.main([str(run_dir), "--out", str(out)])
        assert rc == 0, f"{module.__name__} returned {rc}"
        assert out.is_file() and out.stat().st_size > 0



@pytest.mark.parametrize("module", [
    plot_general_view, plot_steering_control, plot_steering_feel,
    plot_takeover_detected, plot_loop_health,
])
def test_plotter_returns_error_on_missing_csv(
    tmp_path: Path, module, capsys: pytest.CaptureFixture[str],
) -> None:
    missing = tmp_path / "does_not_exist"
    suffix = ".pdf" if module is plot_takeover_detected else ".png"
    rc = module.main([str(missing), "--out", str(tmp_path / f"x{suffix}")])
    assert rc == 1
    err = capsys.readouterr().err
    assert "telemetry" in err.lower()


# ---------------------------------------------------------------------------
# plot_takeover_detected.py
# ---------------------------------------------------------------------------

def test_plot_takeover_detected_writes_pdf(tmp_path: Path) -> None:
    """One multi-page PDF is produced when --out has a .pdf suffix."""
    run_dir = _make_run(tmp_path)
    out = tmp_path / "out" / "takeover.pdf"
    rc = plot_takeover_detected.main([str(run_dir), "--out", str(out)])
    assert rc == 0
    assert out.is_file() and out.stat().st_size > 0


def test_plot_loop_health_writes_png(tmp_path: Path) -> None:
    """Full-feature CSV produces a non-empty PNG and exit code 0."""
    run_dir = _make_loop_health_run(tmp_path)
    out = tmp_path / "out" / "loop_health.png"
    rc = plot_loop_health.main([str(run_dir), "--out", str(out)])
    assert rc == 0
    assert out.is_file() and out.stat().st_size > 0


def test_plot_loop_health_reads_latency_columns(tmp_path: Path) -> None:
    """New latency telemetry columns are parsed and kept available for plotting."""
    run_dir = _make_loop_health_run(tmp_path)
    data = plot_loop_health._read_csv(str(run_dir / "telemetry.csv"))
    assert data is not None
    assert "sim_cmd_queue_age_ms" in data["_present_columns"]
    assert "sim_snapshot_age_at_cmd_ms" in data["_present_columns"]
    assert data["sim_cmd_queue_age_ms"] == [0.5] * 5
    assert data["sim_snapshot_age_at_cmd_ms"] == [5.5] * 5


def test_plot_loop_health_uses_run_rate_for_metadata_and_budgets(
    tmp_path: Path,
) -> None:
    run_dir = _make_loop_health_run(tmp_path)
    metadata = {"target_loop_hz": 200}
    (run_dir / "run_metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    loaded_metadata = load_run_metadata_snapshot(run_dir / "telemetry.csv")

    assert loaded_metadata == metadata
    assert plot_loop_health._target_loop_hz_from_metadata(loaded_metadata) == 200.0

    profile = {"watchdog": {"loop_overrun_max_cycles": 5, "stale_sim_max_cycles": 50}}
    budgets, source = plot_loop_health._watchdog_budgets_from_profile(profile, loop_hz=200)
    assert budgets["wd_loop_overrun_count"] == ("LOOP_OVERRUN", 10)
    assert budgets["wd_stale_sim_count"] == ("STALE_SIM", 100)
    assert budgets["wd_runaway_count"] == ("RUNAWAY", 40)
    assert "200 Hz" in source


def test_plot_loop_health_uses_reference_rate_for_legacy_metadata() -> None:
    assert (
        plot_loop_health._target_loop_hz_from_metadata(None)
        == plot_loop_health.SystemConfig.REFERENCE_LOOP_HZ
    )


def test_plot_loop_health_uses_telemetry_rate_without_run_metadata() -> None:
    telemetry = {
        "_present_columns": {"target_loop_hz"},
        "target_loop_hz": [500.0, 500.0],
    }

    assert plot_loop_health._target_loop_hz_from_metadata(None, telemetry) == 500.0


def test_plot_loop_health_time_axes_share_x_but_histogram_is_independent() -> None:
    """Interactive zoom/pan is synced for time panels but not for the histogram."""
    fig, axes = plot_loop_health._make_axes(has_ffbq=True)
    try:
        ax_period, ax_hist, ax_miss, ax_sim, ax_wd, ax_ffbq = axes
        shared = ax_period.get_shared_x_axes()
        for ax in (ax_miss, ax_sim, ax_wd, ax_ffbq):
            assert shared.joined(ax_period, ax)
        assert not shared.joined(ax_period, ax_hist)
    finally:
        plot_loop_health.plt.close(fig)


@pytest.mark.parametrize("has_ffbq, last_panel", [
    (True, "FFB updates"),
    (False, "Budget remaining (%)"),
])
def test_plot_loop_health_labels_time_on_last_panel(
    tmp_path: Path, has_ffbq: bool, last_panel: str,
) -> None:
    """The force-feedback panel is optional; the lowest panel carries the time label."""
    data = plot_loop_health._read_csv(str(_make_loop_health_run(tmp_path) / "telemetry.csv"))
    if not has_ffbq:
        data["_present_columns"] -= {"ffbq_updates"}
    fig = plot_loop_health.build_figure(data, loop_hz=100.0)
    try:
        assert [ax.get_ylabel() for ax in fig.axes if ax.get_xlabel() == "Time (s)"] == [last_panel]
        assert any(ax.get_ylabel() == "FFB updates" for ax in fig.axes) is has_ffbq
    finally:
        plot_loop_health.plt.close(fig)


def test_plot_loop_health_stats_include_latency_when_present(tmp_path: Path) -> None:
    """The side summary exposes p95/max for new latency telemetry."""
    run_dir = _make_loop_health_run(tmp_path)
    data = plot_loop_health._read_csv(str(run_dir / "telemetry.csv"))
    assert data is not None
    dt_ms = [v * 1000.0 for v in data["dt_raw"]]
    stats = plot_loop_health._build_stats_text(
        data=data,
        dt_ms=dt_ms,
        jitter_ms=[0.0] * len(dt_ms),
        target_dt_ms=10.0,
        target_loop_hz=100.0,
        sim_age_ms=data["sim_age_ms"],
        has_ffbq=True,
        watchdog_budgets=plot_loop_health._WD_BUDGETS,
        watchdog_source="test",
    )
    assert "cmd q p95/max" in stats
    assert "snap@cmd p95/max" in stats



# ---------------------------------------------------------------------------
# New plotters: KPI dashboard, driver dynamics, FFB analysis, re-engage deep
# ---------------------------------------------------------------------------
