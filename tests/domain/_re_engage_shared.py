"""Tests fuer Re-Engage: MANUAL -> RE_ENGAGING -> AUTOMATED."""
import pytest

from config.run_profile import ReEngageConfig
from config.run_profile.algorithm_configs import PIDConfig, ScheduledSteeringFeelConfig
from config.run_profile.backends import SteeringTargetMode
from config.run_profile.orchestration_configs import StateDwellConfig
from core.context import ControlLoopContext
from core.enums import (
    ButtonAction,
    ReEngageRejection,
    SystemState,
    TakeoverLevel,
)
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel
from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel
from domain.orchestration.state_machine import StateMachine, StateMachineConfig
from domain.orchestration.steering_orchestrator import SteeringOrchestrator

# =================================================================
# Konstanten fuer Test-Button-Mapping
# =================================================================

# Virtueller Button-Index fuer TOGGLE_AUTOPILOT in Tests
_BTN_TOGGLE = 99
_TEST_ACTION_MAP = {_BTN_TOGGLE: ButtonAction.TOGGLE_AUTOPILOT}


# =================================================================
# Fixtures
# =================================================================

@pytest.fixture
def manual_router():
    """Gibt (router, context) zurueck, mit StateMachine bereits in MANUAL_DRIVING."""
    detector = ThresholdTakeoverModel(
        startup_grace_cycles=0,
        max_angle_error_abs_deg=90.0,
        hard_enter_cycles=1,
        hard_exit_cycles=1,
        soft_enter_cycles=1,
        soft_exit_cycles=1,
    )
    router = SteeringOrchestrator(
        takeover_strategy=detector,
        auto_control_strategy=PidAngleController(cfg=PIDConfig()),
        steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
        re_engage=ReEngageConfig(
            validation_cycles=5,
            max_angle_error_deg=45.0,
            grace_cycles=0,
            release_check_cycles=0,  # validation timing only; see test_re_engage_release_check.py
        ),
        button_action_map=_TEST_ACTION_MAP,
    )
    context = ControlLoopContext()

    # Phase 1: Einpendeln in AUTOMATED
    for _ in range(3):
        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        router.step(context)

    assert context.flags.system_state == SystemState.AUTOMATED_DRIVING

    # Phase 2: Hard Takeover -> OVERRIDE
    context.reset_flags()
    context.sim.status = 1
    context.sim.is_active = True
    context.pedals.brake = 0.50
    router.step(context)
    assert context.flags.system_state == SystemState.DRIVER_OVERRIDE

    # Phase 3: Loslassen -> MANUAL
    context.reset_flags()
    context.sim.status = 1
    context.sim.is_active = True
    context.pedals.brake = 0.0
    router.step(context)
    assert context.flags.system_state == SystemState.MANUAL_DRIVING

    return router, context


def _run_cycle(router, context, **overrides):
    """Hilfsfunktion: Fuehrt einen Zyklus mit optionalen Overrides aus."""
    context.reset_flags()
    context.sim.status = overrides.get("sim_status", 1)
    context.sim.is_active = overrides.get("sim_active", True)
    context.sim.target_angle = overrides.get("target_angle", 0.0)
    context.wheel.angle = overrides.get("wheel_angle", 0.0)
    context.pedals.brake = overrides.get("brake", 0.0)
    context.pedals.accelerator = overrides.get("accel", 0.0)

    # Button-Action ueber physischen Button-Druck simulieren
    action = overrides.get("action", ButtonAction.NONE)
    if action == ButtonAction.TOGGLE_AUTOPILOT:
        context.buttons.states = {_BTN_TOGGLE: True}
    else:
        context.buttons.states = {}

    return router.step(context)


# =================================================================
# Happy Path: Erfolgreicher Re-Engage
# =================================================================
