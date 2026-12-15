"""Tests for the command-line runner shared by the plotters."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from tools.plots import _common  # noqa: E402
from tools.plots._common import run_plotter  # noqa: E402
from tools.plots._loader import ColumnSpec, TelemetrySchema  # noqa: E402

_SCHEMA = TelemetrySchema(tool_name="plot_test", columns=(ColumnSpec("speed"),))


def _write_run(run_dir: Path, *rows: str) -> Path:
    run_dir.mkdir()
    (run_dir / "telemetry.csv").write_text("\n".join(("time,state,speed", *rows)), encoding="utf-8")
    return run_dir


def _run(argv: list[str], build_figure=lambda data: plt.figure(), schema=_SCHEMA, **kwargs) -> int:
    return run_plotter(argv, schema=schema, build_figure=build_figure, description="Test.", **kwargs)


def test_saves_active_frames_and_creates_the_output_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    run_dir = _write_run(tmp_path / "run", "0.0,IDLE,1", "0.1,MANUAL_DRIVING,2")
    out = tmp_path / "new" / "x.png"
    seen: list[dict] = []
    before = plt.get_fignums()

    rc = _run([str(run_dir), "--out", str(out)], lambda data: seen.append(data) or plt.figure())

    assert rc == 0
    assert seen[0]["speed"] == [2.0]
    assert out.stat().st_size > 0
    assert capsys.readouterr().out == f"plot_test: wrote {out}\n"
    assert plt.get_fignums() == before


def test_shows_the_figure_without_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = _write_run(tmp_path / "run", "0.1,MANUAL_DRIVING,2")
    shown: list[plt.Figure] = []
    monkeypatch.setattr(_common, "interactive_show", shown.append)

    assert _run([str(run_dir)]) == 0

    assert len(shown) == 1
    plt.close(shown[0])


def test_extra_inputs_become_keyword_arguments(tmp_path: Path) -> None:
    run_dir = _write_run(tmp_path / "run", "0.1,MANUAL_DRIVING,2")
    seen: list[str] = []

    rc = _run(
        [str(run_dir)],
        lambda data, run_name: seen.append(run_name),
        extra_inputs=lambda csv_path: {"run_name": csv_path.parent.name},
    )

    assert rc == 0
    assert seen == ["run"]


def test_no_figure_writes_no_file_and_exits_zero(tmp_path: Path) -> None:
    run_dir = _write_run(tmp_path / "run", "0.1,MANUAL_DRIVING,2")
    out = tmp_path / "x.png"

    assert _run([str(run_dir), "--out", str(out)], lambda data: None) == 0
    assert not out.exists()


@pytest.mark.parametrize(("states", "expected"), [
    (None, "no active frames"),
    (frozenset({"MANUAL_DRIVING", "DRIVER_OVERRIDE"}), "no DRIVER_OVERRIDE / MANUAL_DRIVING frames"),
])
def test_run_without_matching_frames_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], states, expected: str,
) -> None:
    run_dir = _write_run(tmp_path / "run", "0.0,IDLE,1")
    schema = TelemetrySchema(tool_name="plot_test", columns=(), include_states=states)

    assert _run([str(run_dir)], lambda data: pytest.fail("must not draw"), schema) == 0
    assert f"plot_test: {expected}" in capsys.readouterr().err


def test_missing_required_column_exits_one(tmp_path: Path) -> None:
    run_dir = _write_run(tmp_path / "run", "0.1,MANUAL_DRIVING,2")
    schema = TelemetrySchema(tool_name="plot_test", columns=(), required_columns=("absent",))

    assert _run([str(run_dir)], schema=schema) == 1
