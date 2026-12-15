"""Golden runs: the control behavior per cycle stays as recorded in the reference file."""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from config.hardware_config import HardwareConfig
from config.run_profile import RunProfile
from config.run_profile.orchestration_configs import BlendingConfig, OrchestratorConfig, ReEngageConfig
from core.context import ControlLoopContext
from core.enums import ButtonAction, CarMakerSimStatus, SafetyFault, SystemState, TakeoverLevel
from core.results import ControlCommand
from domain.algorithms.base import BaseControlStrategy, BaseTakeoverDetector
from domain.orchestration.steering_orchestrator import SteeringOrchestrator
from tests.application._golden_shared import (
    RECORD_COMMAND,
    REFERENCE_FILE,
    SCENARIOS,
    ScriptedSession,
    row_differences,
    run_scenario,
)
from tools.analysis import compute_kpis


@pytest.fixture(autouse=True)
def _no_leftovers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Write below tmp_path only and restore what ``build()`` and the run directory change globally."""
    monkeypatch.chdir(tmp_path)
    hardware_setup = HardwareConfig.HARDWARE_SETUP
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    HardwareConfig.configure_setup(hardware_setup)
    for handler in [h for h in root.handlers if h not in handlers]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)


# =================================================================
# Comparison with the reference
# =================================================================

@pytest.mark.parametrize("scenario", SCENARIOS)
def test_run_matches_reference(scenario: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reference = json.loads(REFERENCE_FILE.read_text(encoding="utf-8"))[scenario]
    run = run_scenario(scenario, monkeypatch)

    hint = f"Control behavior changed. Only if this is intended: {RECORD_COMMAND}"
    assert run["states"] == reference["states"], hint
    assert run["events"] == reference["events"], hint
    differences = row_differences(reference, run["rows"])
    summary = [hint, f"{len(differences)} differences, the first ones:", *differences[:15]]
    assert not differences, "\n".join(summary)
    assert not list(tmp_path.iterdir()), "a golden run must not write files"


# =================================================================
# Order inside SteeringOrchestrator.step()
# =================================================================

class _Recorder(BaseTakeoverDetector, BaseControlStrategy):
    """Record the state and the setpoint that a strategy sees, and raise a takeover on request."""

    def __init__(self) -> None:
        self.state: SystemState | None = None
        self.setpoint_deg: float | None = None
        self.takeover = False

    def _record(self, context: ControlLoopContext) -> None:
        self.state = context.flags.system_state
        self.setpoint_deg = context.sim.effective_target_angle

    def evaluate(self, context: ControlLoopContext) -> None:
        self._record(context)
        context.flags.takeover_detected = self.takeover
        context.flags.takeover_level = TakeoverLevel.HARD if self.takeover else TakeoverLevel.NONE

    def calculate(self, context: ControlLoopContext) -> ControlCommand:
        self._record(context)
        return ControlCommand()

    def reset_state(self) -> None:
        pass


def test_detector_sees_setpoint_of_old_state_and_command_uses_new_state() -> None:
    """A re-engage ramps the setpoint from the wheel angle to the live target."""
    wheel_deg, live_target_deg = 10.0, 30.0
    detector, auto_control, steering_feel = _Recorder(), _Recorder(), _Recorder()
    orchestrator = SteeringOrchestrator(
        takeover_strategy=detector,
        auto_control_strategy=auto_control,
        steering_feel_strategy=steering_feel,
        blending=BlendingConfig(re_engage_setpoint_ramp_time_s=1.0),
        re_engage=ReEngageConfig(grace_cycles=0, validation_cycles=100),
        orchestrator=OrchestratorConfig(post_init_state=SystemState.MANUAL_DRIVING),
        button_action_map={1: ButtonAction.TOGGLE_AUTOPILOT},
    )
    context = ControlLoopContext()

    def step(*, button: bool = False, takeover: bool = False) -> None:
        context.reset_flags()
        context.sim.status = CarMakerSimStatus.RUNNING.value
        context.sim.is_active = True
        context.sim.target_angle = live_target_deg
        context.wheel.angle = wheel_deg
        context.buttons.states = {1: button}
        detector.takeover = takeover
        orchestrator.step(context)

    step()
    assert context.flags.system_state == SystemState.MANUAL_DRIVING

    # MANUAL_DRIVING -> RE_ENGAGING: the command is shaped without a delay of one cycle.
    step(button=True)
    assert (detector.state, detector.setpoint_deg) == (SystemState.MANUAL_DRIVING, live_target_deg)
    assert auto_control.state == SystemState.RE_ENGAGING
    assert wheel_deg < auto_control.setpoint_deg < live_target_deg

    # RE_ENGAGING: the detector sees the setpoint that the wheel followed so far. The
    # command advances towards the live target, which the preview must not have replaced.
    for _ in range(20):
        previous_setpoint_deg = auto_control.setpoint_deg
        step()
        assert detector.state == auto_control.state == SystemState.RE_ENGAGING
        assert detector.setpoint_deg == pytest.approx(previous_setpoint_deg)
        assert previous_setpoint_deg < auto_control.setpoint_deg < live_target_deg

    # RE_ENGAGING -> MANUAL_DRIVING: the detector still sees the shaped setpoint,
    # the command already uses the live target.
    last_setpoint_deg = auto_control.setpoint_deg
    step(takeover=True)
    assert detector.state == SystemState.RE_ENGAGING
    assert detector.setpoint_deg == pytest.approx(last_setpoint_deg)
    assert (steering_feel.state, steering_feel.setpoint_deg) == (SystemState.MANUAL_DRIVING, live_target_deg)


# =================================================================
# Watchdog inside ControlLoop.step(), which no golden run triggers
# =================================================================

def test_watchdog_fault_cuts_the_torque_in_the_same_cycle(monkeypatch: pytest.MonkeyPatch) -> None:
    session = ScriptedSession(SCENARIOS["re_engage_without_grace"](), monkeypatch)  # sine, wheel under load
    context = session.components.context
    for _ in range(150):
        command = session.step()
    monkeypatch.setattr(session.components.simulator, "update_context", lambda _context: None)  # frozen

    for _ in range(session.components.profile.watchdog.stale_sim_max_cycles + 1):
        previous_force = command.ffb.constant_force
        command = session.step()
        if context.flags.safety_fault:
            break

    assert context.flags.safety_reason == SafetyFault.STALE_SIMULATOR
    assert context.flags.system_state == SystemState.AUTOMATED_DRIVING
    assert previous_force != 0
    assert command.ffb.constant_force == 0

    session.step()
    assert context.flags.system_state == SystemState.FAULT


# =================================================================
# From the profile to the KPIs
# =================================================================

def test_run_directory_of_a_session_gives_kpis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = ScriptedSession(RunProfile(), monkeypatch, write_run_dir=True)
    for _ in range(1000):  # brake takeover after 4.09 s, re-engage after 8.00 s
        session.step()
    session.loop.shutdown()

    (run_dir,) = (tmp_path / "runs").iterdir()
    assert compute_kpis.main([str(run_dir)]) == 0

    kpis = json.loads((run_dir / "kpis.json").read_text(encoding="utf-8"))
    assert kpis["source"]["telemetry_rows"] == 1000
    assert kpis["takeover"]["reasons"] == {"BRAKE_PEDAL": 1}
    assert kpis["takeover"]["unfinished"] == 0
    assert kpis["takeover"]["mean_duration_s"] == pytest.approx(3.91, abs=0.02)
    assert (kpis["re_engage"]["attempts"], kpis["re_engage"]["successes"]) == (1, 1)
