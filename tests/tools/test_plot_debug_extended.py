"""Extended debug plotter, tabbed, and scenario degradation tests."""
from tests.tools._plot_debug_shared import (
    _FIELDS,
    Path,
    _make_run,
    _row,
    _write_events_csv,
    csv,
    math,
    plot_driver_dynamics,
    plot_ffb_analysis,
    plot_kpi_dashboard,
    plot_re_engage_deep,
    plot_scenario_auto,
    plot_scenario_manual,
    plot_tabbed,
    pytest,
)


@pytest.mark.parametrize("module,filename", [
    (plot_kpi_dashboard, "kpi_dashboard.png"),
    (plot_driver_dynamics, "driver_dynamics.png"),
    (plot_ffb_analysis, "ffb_analysis.png"),
    (plot_re_engage_deep, "re_engage_deep.png"),
    (plot_scenario_auto, "scenario_auto.png"),
    (plot_scenario_manual, "scenario_manual.png"),
])
def test_new_plotter_writes_png(tmp_path: Path, module, filename: str) -> None:
    """Each new plotter renders to a non-empty PNG with exit code 0."""
    run_dir = _make_run(tmp_path)
    _write_events_csv(run_dir)
    out = tmp_path / "out" / filename
    rc = module.main([str(run_dir), "--out", str(out)])
    assert rc == 0, f"{module.__name__} returned {rc}"
    assert out.is_file(), f"{module.__name__} did not write {out}"
    assert out.stat().st_size > 0


def test_driver_dynamics_manual_panels_show_commanded_force(tmp_path: Path) -> None:
    """Panels 3 and 6 plot ``ffb_constant_force`` of the manual states only."""
    csv_path = tmp_path / "telemetry.csv"
    rows = [
        _row(0.00, real_wheel_angle=9.0, ffb_constant_force=900.0),
        _row(0.01, state="MANUAL_DRIVING", real_wheel_angle=1.0, ffb_constant_force=-250.0),
        _row(0.02, state="DRIVER_OVERRIDE", real_wheel_angle=2.0, ffb_constant_force=400.0),
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    fig = plot_driver_dynamics.build_figure(plot_driver_dynamics._read_csv(str(csv_path)))
    scatter_ax, density_ax = fig.axes[2], fig.axes[5]

    assert scatter_ax.collections[0].get_offsets().tolist() == [[1.0, -250.0], [2.0, 400.0]]
    assert density_ax.images[0].get_extent() == [1.0, 2.0, -250.0, 400.0]
    plot_driver_dynamics.plt.close(fig)


def test_plot_scenario_manual_reads_gear_selector_columns(tmp_path: Path) -> None:
    """Manual-scenario parser keeps selector state and shift debug for plotting."""
    run_dir = _make_run(tmp_path)

    data = plot_scenario_manual._read_csv(str(run_dir / "telemetry.csv"))

    assert data is not None
    assert data["gear_current"] == [1.0]
    assert data["gear_cmd"] == [1.0]
    assert data["gear_requested"] == [1.0]
    assert data["gear_accepted"] == [1.0]
    assert data["gear_blocked"] == [0.0]


def test_plot_scenario_manual_maps_all_selector_positions() -> None:
    """Selector values map to compact P/R/N/D plot positions; unknowns stay hidden."""
    assert plot_scenario_manual._gear_position(-9) == 0.0
    assert plot_scenario_manual._gear_position(-1) == 1.0
    assert plot_scenario_manual._gear_position(0) == 2.0
    assert plot_scenario_manual._gear_position(1) == 3.0
    assert math.isnan(plot_scenario_manual._gear_position(""))
    assert math.isnan(plot_scenario_manual._gear_position(99))


def test_plot_scenario_manual_parses_sparse_gear_columns(tmp_path: Path) -> None:
    """Empty selector-command cells remain NaN while current gear values parse."""
    run_dir = tmp_path / "manual_sparse_gear"
    run_dir.mkdir()
    fields = [
        "time", "state", "sim_selector_ctrl", "sim_selector_cmd",
        "dbg_gear_shift_requested", "dbg_gear_shift_accepted",
        "dbg_gear_shift_blocked",
    ]
    rows = [
        {
            "time": 0.0,
            "state": "MANUAL_DRIVING",
            "sim_selector_ctrl": selector,
            "sim_selector_cmd": "" if selector == -9 else selector,
            "dbg_gear_shift_requested": selector,
            "dbg_gear_shift_accepted": int(selector == 1),
            "dbg_gear_shift_blocked": int(selector == -1),
        }
        for selector in (-9, -1, 0, 1)
    ]
    with (run_dir / "telemetry.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    data = plot_scenario_manual._read_csv(str(run_dir / "telemetry.csv"))

    assert data is not None
    assert data["gear_current"] == [-9.0, -1.0, 0.0, 1.0]
    assert math.isnan(data["gear_cmd"][0])
    assert data["gear_cmd"][1:] == [-1.0, 0.0, 1.0]
    assert data["gear_requested"] == [-9.0, -1.0, 0.0, 1.0]
    assert data["gear_accepted"] == [0.0, 0.0, 0.0, 1.0]
    assert data["gear_blocked"] == [0.0, 1.0, 0.0, 0.0]


@pytest.mark.parametrize("module", [
    plot_kpi_dashboard, plot_driver_dynamics,
    plot_ffb_analysis, plot_re_engage_deep,
    plot_scenario_auto, plot_scenario_manual,
])
def test_new_plotter_returns_error_on_missing_csv(
    tmp_path: Path, module, capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing CSV -> non-zero exit and a friendly error message."""
    missing = tmp_path / "does_not_exist"
    rc = module.main([str(missing), "--out", str(tmp_path / "x.png")])
    assert rc == 1
    err = capsys.readouterr().err
    assert "telemetry" in err.lower()


def test_plot_re_engage_deep_no_episodes_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    """Run with no re-engage flanks -> exit 0 with a friendly notice."""
    run_dir = tmp_path / "no_episodes"
    run_dir.mkdir()
    rows = [
        _row(0.00, sim_target_angle=1.0, real_wheel_angle=0.5),
        _row(0.01, sim_target_angle=1.0, real_wheel_angle=0.6),
    ]
    with (run_dir / "telemetry.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    rc = plot_re_engage_deep.main([str(run_dir), "--out", str(tmp_path / "x.png")])
    assert rc == 0
    assert "no re-engage episodes" in capsys.readouterr().err.lower()


def test_plot_kpi_dashboard_handles_missing_events(tmp_path: Path) -> None:
    """KPI dashboard renders even without events.csv."""
    run_dir = _make_run(tmp_path)
    out = tmp_path / "out" / "kpi.png"
    rc = plot_kpi_dashboard.main([str(run_dir), "--out", str(out)])
    assert rc == 0
    assert out.is_file() and out.stat().st_size > 0


# ---------------------------------------------------------------------------
# Tabbed launcher (Approach B - MATLAB-style tabbed window)
# ---------------------------------------------------------------------------

def test_plot_tabbed_build_tabs_collects_one_figure_per_plotter(
    tmp_path: Path,
) -> None:
    """Every plotter contributes at least one tab for a healthy run."""
    run_dir = _make_run(tmp_path)
    _write_events_csv(run_dir)
    csv_path = run_dir / "telemetry.csv"

    tabs = plot_tabbed.build_tabs(csv_path)
    try:
        labels = [label for label, _, _ in tabs]
        # Each of the nine plotters configured in plot_tabbed._PLOTTERS
        # should appear at least once. ``plot_takeover_detected`` may
        # produce extra "ep<n>" tabs when the fixture contains episodes;
        # check the prefixes instead of an exact match.
        for expected in (
            "Overview", "Steering Control", "Steering Feel",
            "Loop Health", "KPI Dashboard", "Driver Dynamics",
            "Scenario (Auto)", "Scenario (Manual)",
            "FFB Analysis", "Re-Engage Deep",
        ):
            assert any(label == expected for label in labels), labels
        # Takeover label may be exact or "Takeover ep1".
        assert any(label.startswith("Takeover") for label in labels)
        # At least one tab carries an actual matplotlib Figure.
        assert any(fig is not None for _, fig, _ in tabs)
        # Viewing a run must not add files to the recording.
        assert "Fault Response" in labels
        assert not (run_dir / "fault_response.png").exists()
    finally:
        # Free every figure created during the test to keep pyplot
        # state clean for the rest of the suite.
        plot_tabbed.plt.close('all')


def test_plot_tabbed_returns_error_on_missing_csv(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing CSV path -> non-zero exit and a friendly error."""
    missing = tmp_path / "does_not_exist"
    rc = plot_tabbed.main([str(missing)])
    assert rc == 1
    assert "telemetry" in capsys.readouterr().err.lower()



# ---------------------------------------------------------------------------
# Scenario plotters: degenerate-input & graceful-degradation coverage
# ---------------------------------------------------------------------------

def _make_single_state_run(
    tmp_path: Path,
    state: str,
    name: str = "single_state",
    *,
    drop_columns: tuple[str, ...] = (),
) -> Path:
    """Write a tiny telemetry.csv where every active row has ``state``."""
    run_dir = tmp_path / name
    run_dir.mkdir()
    fields = [f for f in _FIELDS if f not in drop_columns]
    rows = [
        _row(0.00 + i * 0.01, state=state,
             sim_target_angle=1.0 + 0.1 * i,
             sim_effective_target_angle=1.0 + 0.1 * i,
             real_wheel_angle=1.0 + 0.1 * i + 0.05,
             sim_target_velocity=2.0,
             sim_effective_target_velocity=2.0,
             real_wheel_velocity=1.95,
             pedal_accelerator=0.3,
             pedal_brake=0.0)
        for i in range(6)
    ]
    # Drop the requested columns entirely (simulates older CSVs that
    # lack newer schema additions).
    for r in rows:
        for col in drop_columns:
            r.pop(col, None)
    with (run_dir / "telemetry.csv").open(
        "w", newline="", encoding="utf-8",
    ) as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return run_dir


def test_plot_scenario_auto_no_auto_frames_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    """Manual-only run -> the auto plotter exits 0 with a friendly notice."""
    run_dir = _make_single_state_run(tmp_path, "MANUAL_DRIVING",
                                     name="manual_only")
    rc = plot_scenario_auto.main(
        [str(run_dir), "--out", str(tmp_path / "x.png")],
    )
    assert rc == 0
    err = capsys.readouterr().err.lower()
    assert "automated_driving" in err


def test_plot_scenario_manual_no_manual_frames_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    """Auto-only run -> the manual plotter exits 0 with a friendly notice."""
    run_dir = _make_single_state_run(tmp_path, "AUTOMATED_DRIVING",
                                     name="auto_only")
    rc = plot_scenario_manual.main(
        [str(run_dir), "--out", str(tmp_path / "x.png")],
    )
    assert rc == 0
    err = capsys.readouterr().err.lower()
    assert "manual_driving" in err or "driver_override" in err


def test_plot_scenario_auto_handles_missing_lateral_column(
    tmp_path: Path,
) -> None:
    """Drop ``sim_vehicle_ay`` from the CSV -> plotter still produces a PNG."""
    run_dir = _make_single_state_run(
        tmp_path, "AUTOMATED_DRIVING", name="no_ay",
        drop_columns=("sim_vehicle_ay",),
    )
    out = tmp_path / "out" / "scenario_auto.png"
    rc = plot_scenario_auto.main([str(run_dir), "--out", str(out)])
    assert rc == 0
    assert out.is_file() and out.stat().st_size > 0


def test_plot_scenario_manual_handles_missing_pedal_columns(
    tmp_path: Path,
) -> None:
    """Drop pedal columns -> manual plotter still produces a PNG."""
    run_dir = _make_single_state_run(
        tmp_path, "MANUAL_DRIVING", name="no_pedals",
        drop_columns=("pedal_accelerator", "pedal_brake"),
    )
    out = tmp_path / "out" / "scenario_manual.png"
    rc = plot_scenario_manual.main([str(run_dir), "--out", str(out)])
    assert rc == 0
    assert out.is_file() and out.stat().st_size > 0

