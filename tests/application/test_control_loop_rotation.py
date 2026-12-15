"""Integration tests for state-machine run-directory rotation."""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from application.app_builder import SessionComponents
from application.control_loop import ControlLoop
from config.run_profile import RunProfile
from config.run_profile.algorithm_configs import (
    PIDConfig,
    ScheduledSteeringFeelConfig,
    ThresholdDetectorConfig,
)
from config.run_profile.backends import SimulatorBackend, WheelBackend
from core.context import ControlLoopContext
from core.enums import CarMakerSimStatus
from core.results import ControlCommand
from domain.algorithms.steering_control.pid_angle_controller import (
    PidAngleController,
)
from domain.algorithms.steering_feel.scheduled_steering_feel_model import (
    ScheduledSteeringFeelModel,
)
from domain.algorithms.takeover_detection.threshold_takeover_model import (
    ThresholdTakeoverModel,
)
from domain.orchestration.steering_orchestrator import SteeringOrchestrator
from infrastructure.hardware.mock import MockWheel
from infrastructure.safety.watchdog import SafetyWatchdog
from infrastructure.simulator.base_sim import BaseSimulator
from infrastructure.telemetry.data_logger import DataLogger
from infrastructure.telemetry.run_manager import DEFAULT_RUNS_ROOT


class _StubSimulator(BaseSimulator):
    """Stub simulator with test-driven status samples."""

    def __init__(self, status_seq: list[int]) -> None:
        if not status_seq:
            raise ValueError("status_seq must contain at least one entry")
        self.status_seq = list(status_seq)
        self._idx = 0

    def update_context(self, context: ControlLoopContext) -> None:
        idx = min(self._idx, len(self.status_seq) - 1)
        status = self.status_seq[idx]
        context.sim.status = status
        context.sim.is_active = True
        self._idx += 1

    def apply_command(self, command: ControlCommand) -> None:
        return None

    def shutdown(self) -> None:
        return None


def _build_components(status_seq: list[int]) -> SessionComponents:
    wheel = MockWheel(sine_test_mode=False)
    wheel.wake_up_sensors()
    orchestrator = SteeringOrchestrator(
        takeover_strategy=ThresholdTakeoverModel(cfg=ThresholdDetectorConfig(startup_grace_cycles=0)),
        auto_control_strategy=PidAngleController(cfg=PIDConfig()),
        steering_feel_strategy=ScheduledSteeringFeelModel(
            cfg=ScheduledSteeringFeelConfig()
        ),
    )
    profile = RunProfile(
        wheel=WheelBackend.MOCK,
        # The stub uses CarMaker status values to drive state changes; rotation
        # itself is state-machine driven and backend-independent.
        simulator=SimulatorBackend.CARMAKER,
    )
    return SessionComponents(
        wheel=wheel,
        simulator=_StubSimulator(status_seq),
        orchestrator=orchestrator,
        context=ControlLoopContext(),
        logger=DataLogger(),
        profile=profile,
        watchdog=SafetyWatchdog(),
    )


def _drive_steps(loop: ControlLoop, count: int) -> None:
    for _ in range(count):
        loop._timer.tick_start()
        loop.step()
        loop._timer.tick_end()


def _row_count(csv_path: Path) -> int:
    with csv_path.open() as fh:
        return sum(1 for _ in csv.DictReader(fh))


def _list_run_dirs(runs_root: Path) -> list[Path]:
    if not runs_root.is_dir():
        return []
    return sorted(p for p in runs_root.iterdir() if p.is_dir())


def test_rotation_carmaker_running_idle_running_yields_two_run_dirs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[RUNNING x2, IDLE x2, RUNNING x2] -> two run dirs, 2 frames each.

    IDLE (status=-2) causes the state machine to go AUTOMATED -> IDLE.
    The subsequent RUNNING (status=1) brings it back to AUTOMATED, which
    is the IDLE->AUTOMATED transition that triggers rotation.
    """
    monkeypatch.chdir(tmp_path)

    R = CarMakerSimStatus.RUNNING.value
    I = CarMakerSimStatus.IDLE.value
    components = _build_components([R, R, I, I, R, R])
    loop = ControlLoop(components)

    _drive_steps(loop, 6)
    loop.shutdown()

    run_dirs = _list_run_dirs(tmp_path / DEFAULT_RUNS_ROOT)
    assert len(run_dirs) == 2

    # Each run dir gets exactly the active frames we logged (2),
    # and is paired with a profile snapshot + an events CSV.
    for run_dir in run_dirs:
        assert (run_dir / "profile.json").is_file()
        assert (run_dir / "events.csv").is_file()
        telemetry = run_dir / "telemetry.csv"
        assert telemetry.is_file()
        assert _row_count(telemetry) == 2


def test_no_rotation_when_status_stays_running(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A continuous RUNNING session produces a single run dir."""
    monkeypatch.chdir(tmp_path)

    R = CarMakerSimStatus.RUNNING.value
    components = _build_components([R] * 5)
    loop = ControlLoop(components)

    _drive_steps(loop, 5)
    loop.shutdown()

    run_dirs = _list_run_dirs(tmp_path / DEFAULT_RUNS_ROOT)
    assert len(run_dirs) == 1
    assert _row_count(run_dirs[0] / "telemetry.csv") == 5


def test_init_done_frames_are_logged(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A CarMaker session that reaches INIT_DONE but not RUNNING is logged."""
    monkeypatch.chdir(tmp_path)

    D = CarMakerSimStatus.INIT_DONE.value
    components = _build_components([D] * 3)
    loop = ControlLoop(components)

    _drive_steps(loop, 3)
    loop.shutdown()

    run_dirs = _list_run_dirs(tmp_path / DEFAULT_RUNS_ROOT)
    assert len(run_dirs) == 1
    assert _row_count(run_dirs[0] / "telemetry.csv") == 3


def test_rotation_carmaker_idle_init_done_yields_new_run_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[RUNNING x2, IDLE x2, INIT_DONE x2] -> two run dirs."""
    monkeypatch.chdir(tmp_path)

    R = CarMakerSimStatus.RUNNING.value
    I = CarMakerSimStatus.IDLE.value
    D = CarMakerSimStatus.INIT_DONE.value
    components = _build_components([R, R, I, I, D, D])
    loop = ControlLoop(components)

    _drive_steps(loop, 6)
    loop.shutdown()

    run_dirs = _list_run_dirs(tmp_path / DEFAULT_RUNS_ROOT)
    assert len(run_dirs) == 2
    assert [_row_count(run_dir / "telemetry.csv") for run_dir in run_dirs] == [2, 2]


def test_paused_resume_rotates_when_state_machine_enters_idle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PAUSED -> INIT_DONE/RUNNING rotates because the state machine enters IDLE."""
    monkeypatch.chdir(tmp_path)

    R = CarMakerSimStatus.RUNNING.value
    P = CarMakerSimStatus.PAUSED.value
    D = CarMakerSimStatus.INIT_DONE.value
    components = _build_components([R, R, P, P, D, R])
    loop = ControlLoop(components)

    _drive_steps(loop, 6)
    loop.shutdown()

    run_dirs = _list_run_dirs(tmp_path / DEFAULT_RUNS_ROOT)
    assert len(run_dirs) == 2
    assert [_row_count(run_dir / "telemetry.csv") for run_dir in run_dirs] == [2, 2]


def test_idle_frames_are_dropped_before_init_done(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INIT/IDLE frames are skipped before active telemetry starts."""
    monkeypatch.chdir(tmp_path)

    I = CarMakerSimStatus.IDLE.value
    D = CarMakerSimStatus.INIT_DONE.value
    components = _build_components([I, I, D])
    loop = ControlLoop(components)

    _drive_steps(loop, 3)
    loop.shutdown()

    run_dirs = _list_run_dirs(tmp_path / DEFAULT_RUNS_ROOT)
    assert len(run_dirs) == 1
    assert _row_count(run_dirs[0] / "telemetry.csv") == 1


def test_idle_only_session_creates_no_run_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If CarMaker never leaves IDLE, no runs/ entry is created."""
    monkeypatch.chdir(tmp_path)

    I = CarMakerSimStatus.IDLE.value
    components = _build_components([I] * 4)
    loop = ControlLoop(components)

    _drive_steps(loop, 4)
    loop.shutdown()

    runs_root = tmp_path / DEFAULT_RUNS_ROOT
    assert _list_run_dirs(runs_root) == []


def test_first_idle_to_running_transition_does_not_emit_spurious_rotation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    """First IDLE-to-running transition should not emit a rotation message."""
    monkeypatch.chdir(tmp_path)

    I = CarMakerSimStatus.IDLE.value
    R = CarMakerSimStatus.RUNNING.value
    components = _build_components([I, I, R, R])
    loop = ControlLoop(components)

    _drive_steps(loop, 4)
    loop.shutdown()

    # Exactly one run dir with the two active frames.
    run_dirs = _list_run_dirs(tmp_path / DEFAULT_RUNS_ROOT)
    assert len(run_dirs) == 1
    assert _row_count(run_dirs[0] / "telemetry.csv") == 2

    # No spurious "session start" or "session boundary" console output.
    captured = capsys.readouterr()
    assert "session start" not in captured.out
    assert "session boundary" not in captured.out
