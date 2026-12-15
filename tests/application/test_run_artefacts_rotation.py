"""Tests for artefact rotation, logger resets and final flushes."""
from __future__ import annotations

import csv
import errno
import stat
from pathlib import Path

import pytest

from application.run_artefacts import RunArtefactWriter
from config.run_profile import RunProfile
from config.run_profile.backends import SimulatorBackend, WheelBackend
from core.context import ControlLoopContext
from core.enums import SystemState
from core.results import ControlCommand
from infrastructure.telemetry.data_logger import DataLogger
from infrastructure.telemetry.event_logger import EventLogger
from infrastructure.telemetry.run_manager import DEFAULT_RUNS_ROOT
from infrastructure.telemetry.run_schema import RUN_METADATA_FILE


def _log_one_frame(dl: DataLogger) -> None:
    """Append a single frame using a default context + command."""
    ctx = ControlLoopContext()
    ctx.flags.system_state = SystemState.MANUAL_DRIVING
    cmd = ControlCommand()
    dl.log_frame(ctx, cmd)


# =================================================================
# DataLogger.reset
# =================================================================

def test_data_logger_reset_clears_buffer_and_counter() -> None:
    dl = DataLogger()
    for _ in range(3):
        _log_one_frame(dl)
    assert dl.frame_count == 3
    assert len(dl.data_buffer) == 3

    dl.reset()

    assert dl.frame_count == 0
    assert dl.data_buffer == []
    assert dl._prev_state is None
    assert dl._prev_takeover is False


def test_data_logger_reset_on_fresh_instance_is_noop() -> None:
    dl = DataLogger()
    dl.reset()  # must not raise
    assert dl.frame_count == 0
    assert dl.data_buffer == []


def test_data_logger_reset_then_log_again_increments_from_zero() -> None:
    dl = DataLogger()
    _log_one_frame(dl)
    dl.reset()
    _log_one_frame(dl)
    assert dl.frame_count == 1


# =================================================================
# EventLogger.reset
# =================================================================

def test_event_logger_reset_clears_buffer_and_markers() -> None:
    el = EventLogger()
    el.log("test_event", "a")
    el.log("test_event", "b")
    el._prev_state = SystemState.AUTOMATED_DRIVING
    el._prev_takeover = True
    el._prev_safety_fault = True
    el._prev_takeover_reason = "FORCE"
    assert len(el.events) == 2

    el.reset()

    assert el.events == []
    assert el._prev_state is None
    assert el._prev_takeover is False
    assert el._prev_safety_fault is False
    assert el._prev_takeover_reason == "NONE"


def test_event_logger_reset_on_fresh_instance_is_noop() -> None:
    el = EventLogger()
    el.reset()  # must not raise
    assert el.events == []


# =================================================================
# RunArtefactWriter.rotate
# =================================================================

def _carmaker_profile() -> RunProfile:
    return RunProfile(
        wheel=WheelBackend.MOCK,
        simulator=SimulatorBackend.CARMAKER,
    )


@pytest.fixture(autouse=True)
def _isolate_runs_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect the default ``runs/`` root into the per-test tmp_path."""
    monkeypatch.chdir(tmp_path)
    runs_root = tmp_path / DEFAULT_RUNS_ROOT
    return runs_root


def test_rotate_no_buffered_frames_creates_no_dir(_isolate_runs_root: Path) -> None:
    writer = RunArtefactWriter(_carmaker_profile())
    dl = DataLogger()
    el = EventLogger()

    finalised = writer.rotate(dl, el)

    assert finalised is None
    # No run dirs created -- lazy allocation policy preserved.
    assert not _isolate_runs_root.exists() or list(_isolate_runs_root.iterdir()) == []


def test_rotate_flushes_then_resets_buffers(_isolate_runs_root: Path) -> None:
    writer = RunArtefactWriter(_carmaker_profile())
    dl = DataLogger()
    el = EventLogger()
    _log_one_frame(dl)
    el.log("manual", "x")

    finalised = writer.rotate(dl, el)

    assert finalised is not None
    assert finalised.is_dir()
    assert (finalised / "telemetry.csv").is_file()
    assert (finalised / "events.csv").is_file()
    assert (finalised / RUN_METADATA_FILE).is_file()
    assert (finalised / "profile.json").is_file()

    # Buffers were cleared and the writer re-armed for a fresh dir.
    assert dl.frame_count == 0
    assert dl.data_buffer == []
    assert el.events == []
    assert writer.run_dir is None
    assert writer.final_path is None


def test_two_rotations_produce_two_distinct_run_dirs(
    _isolate_runs_root: Path,
) -> None:
    writer = RunArtefactWriter(_carmaker_profile())
    dl = DataLogger()
    el = EventLogger()

    _log_one_frame(dl)
    first = writer.rotate(dl, el)

    _log_one_frame(dl)
    second = writer.rotate(dl, el)

    assert first is not None and second is not None
    assert first != second
    assert first.is_dir() and second.is_dir()


def test_finalize_after_rotate_creates_new_dir(_isolate_runs_root: Path) -> None:
    """Rotation must not break the orderly-shutdown finalize() path."""
    writer = RunArtefactWriter(_carmaker_profile())
    dl = DataLogger()
    el = EventLogger()

    _log_one_frame(dl)
    first = writer.rotate(dl, el)

    _log_one_frame(dl)
    writer.finalize(dl, el)
    second = writer.run_dir

    assert second is not None
    assert second != first
    assert (second / "telemetry.csv").is_file()


def test_finalize_returns_true_on_success(_isolate_runs_root: Path) -> None:
    writer = RunArtefactWriter(_carmaker_profile())
    dl = DataLogger()
    el = EventLogger()
    _log_one_frame(dl)

    assert writer.finalize(dl, el) is True


def test_finalize_returns_true_when_nothing_to_flush(
    _isolate_runs_root: Path,
) -> None:
    """Empty-buffer finalise is a successful no-op."""
    writer = RunArtefactWriter(_carmaker_profile())
    assert writer.finalize(DataLogger(), EventLogger()) is True


def _fill_disk_for(monkeypatch: pytest.MonkeyPatch, column: str) -> None:
    """Make the CSV that has ``column`` run out of disk space after one row."""

    class _FullDiskWriter(csv.DictWriter):
        def writerows(self, rows):
            if column in self.fieldnames:
                super().writerows(rows[:1])
                raise OSError(errno.ENOSPC, "No space left on device")
            super().writerows(rows)

    monkeypatch.setattr(csv, "DictWriter", _FullDiskWriter)


def _is_read_only(path: Path) -> bool:
    return not path.stat().st_mode & stat.S_IWUSR


def _read_rows(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


@pytest.mark.parametrize(
    ("failing_column", "failing_file"), [("state", "telemetry.csv"), ("kind", "events.csv")],
)
def test_full_disk_keeps_the_run_and_the_next_rotation_saves_it(
    _isolate_runs_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failing_column: str,
    failing_file: str,
) -> None:
    """A failed write must neither drop buffered rows nor block the next attempt."""
    writer = RunArtefactWriter(_carmaker_profile())
    dl = DataLogger()
    el = EventLogger()
    for _ in range(3):
        _log_one_frame(dl)
    el.log("manual", "a")
    el.log("manual", "b")

    with monkeypatch.context() as full_disk:
        _fill_disk_for(full_disk, failing_column)
        assert writer.rotate(dl, el) is None

    run_dir = writer.run_dir
    assert run_dir is not None
    assert (dl.frame_count, len(dl.data_buffer), len(el.events)) == (3, 3, 2)
    assert not (run_dir / failing_file).exists()
    assert str(run_dir / f"{failing_file}.tmp") in caplog.text
    assert "3 frames and 2 events" in caplog.text

    # Recording continues in the same buffers until the next attempt.
    _log_one_frame(dl)
    el.log("manual", "c")
    assert writer.rotate(dl, el) == run_dir

    telemetry = _read_rows(run_dir / "telemetry.csv")
    events = _read_rows(run_dir / "events.csv")
    assert [row["frame"] for row in telemetry] == ["0", "1", "2", "3"]
    assert [row["details"] for row in events] == ["a", "b", "c"]
    assert _is_read_only(run_dir / "telemetry.csv")
    assert _is_read_only(run_dir / "events.csv")
    assert not list(run_dir.glob("*.tmp"))
    assert list(_isolate_runs_root.iterdir()) == [run_dir]
    assert (dl.frame_count, el.events) == (0, [])


def test_failed_retry_keeps_the_complete_file_of_the_first_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Telemetry saved, events failed: the retry must not damage the saved telemetry."""
    writer = RunArtefactWriter(_carmaker_profile())
    dl = DataLogger()
    el = EventLogger()
    for _ in range(3):
        _log_one_frame(dl)
    el.log("manual", "a")

    with monkeypatch.context() as full_disk:
        _fill_disk_for(full_disk, "kind")
        assert writer.rotate(dl, el) is None
    telemetry_path = writer.final_path
    assert telemetry_path is not None
    assert not _is_read_only(telemetry_path)
    first_attempt = telemetry_path.read_bytes()
    assert len(_read_rows(telemetry_path)) == 3

    _log_one_frame(dl)
    with monkeypatch.context() as full_disk:
        _fill_disk_for(full_disk, "state")
        assert writer.rotate(dl, el) is None
    assert telemetry_path.read_bytes() == first_attempt
    assert not _is_read_only(telemetry_path)

    _log_one_frame(dl)
    assert writer.rotate(dl, el) == telemetry_path.parent
    assert [row["frame"] for row in _read_rows(telemetry_path)] == ["0", "1", "2", "3", "4"]
    assert _is_read_only(telemetry_path)
    assert _is_read_only(telemetry_path.parent / "events.csv")
    assert not list(telemetry_path.parent.glob("*.tmp"))


def test_full_disk_at_shutdown_does_not_stop_the_teardown(monkeypatch: pytest.MonkeyPatch) -> None:
    """The simulator is shut down after the artefacts, so a write error must not escape."""
    from application.app_builder import build
    from application.control_loop import ControlLoop
    from tools._run_paths import TelemetryNotFoundError, resolve_telemetry_csv

    components = build(RunProfile())
    loop = ControlLoop(components)
    for _ in range(3):
        _log_one_frame(components.logger)
    simulator_shutdowns: list[bool] = []
    monkeypatch.setattr(components.simulator, "shutdown", lambda: simulator_shutdowns.append(True))
    _fill_disk_for(monkeypatch, "state")

    assert loop._artefacts.rotate(components.logger, loop._event_logger) is None
    loop.shutdown()

    assert simulator_shutdowns == [True]
    # The events are small and may still fit, so they are written all the same.
    run_dir = loop._artefacts.run_dir
    assert (run_dir / "events.csv").is_file()
    # The row that fitted stays in a file that no tool takes for a recording.
    assert len(_read_rows(run_dir / "telemetry.csv.tmp")) == 1
    assert not (run_dir / "telemetry.csv").exists()
    with pytest.raises(TelemetryNotFoundError):
        resolve_telemetry_csv(None)
    assert components.logger.frame_count == 3


# =================================================================
# Shared clock of telemetry.csv and events.csv
# =================================================================

def test_event_and_telemetry_times_share_one_clock(monkeypatch) -> None:
    """Times must match although the loggers are created at different moments."""
    import time

    from application.app_builder import build
    from application.control_loop import ControlLoop
    from application.control_loop_runtime import ControlLoopRuntime
    from config.run_profile import RunProfile

    now = [100.0]
    monkeypatch.setattr(time, "perf_counter", lambda: now[0])
    profile = RunProfile()
    components = build(profile)
    now[0] += 0.4  # start-up work between the two loggers
    runtime = ControlLoopRuntime.for_profile(profile)
    loop = ControlLoop(components, runtime=runtime)

    now[0] += 1.0
    _log_one_frame(components.logger)
    runtime.event_logger.log("state_change", frame=0)

    assert components.logger.data_buffer[0]["time"] == runtime.event_logger.events[0]["time"] == 1.4
    del loop


def test_rotation_keeps_the_shared_clock(monkeypatch, tmp_path) -> None:
    """After a rotation both files start again with the same origin."""
    import time

    from config.run_profile import RunProfile

    ticks = iter(range(1000))
    monkeypatch.setattr(time, "perf_counter", lambda: float(next(ticks)))
    data_logger, event_logger = DataLogger(), EventLogger()
    writer = RunArtefactWriter(RunProfile())

    writer.rotate(data_logger, event_logger)

    assert event_logger._start_time == data_logger.start_time
