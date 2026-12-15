"""Tests for artefact rotation, logger resets and final flushes."""
from __future__ import annotations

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


def test_rotate_preserves_buffers_when_flush_fails(
    _isolate_runs_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed flush must not silently drop buffered telemetry."""
    writer = RunArtefactWriter(_carmaker_profile())
    dl = DataLogger()
    el = EventLogger()
    _log_one_frame(dl)
    el.log("manual", "x")

    # Force the underlying CSV write to raise so finalize() returns False.
    def _boom(*_args, **_kwargs):
        raise OSError("disk full (simulated)")

    monkeypatch.setattr(DataLogger, "save_to_csv", _boom)

    finalised = writer.rotate(dl, el)

    # Flush failed -> rotate() reports no run dir was written...
    assert finalised is None
    # ...buffers are preserved so the data has another chance to land...
    assert dl.frame_count == 1
    assert len(el.events) == 1
    # ...and the cached run dir is kept so the next attempt targets
    # the same allocated directory (no need to spin up a fresh one).
    assert writer.run_dir is not None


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
