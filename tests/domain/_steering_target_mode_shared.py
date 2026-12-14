"""Tests for SteeringTargetMode: effective target computation and re-engage checks."""
import pytest

from config.run_profile import BlendingConfig, OrchestratorConfig, ReEngageConfig
from config.run_profile.algorithm_configs import PIDConfig, ScheduledSteeringFeelConfig
from config.run_profile.backends import SteeringTargetMode
from config.run_profile.orchestration_configs import StateDwellConfig
from core.context import ControlLoopContext
from core.enums import ButtonAction, ReEngageRejection, SystemState
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel
from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel
from domain.orchestration.steering_orchestrator import SteeringOrchestrator

# =================================================================
# Helpers
# =================================================================

_BTN_TOGGLE = 99
_TEST_ACTION_MAP = {_BTN_TOGGLE: ButtonAction.TOGGLE_AUTOPILOT}


def _make_router(mode: SteeringTargetMode, limit: float = 60.0) -> tuple[SteeringOrchestrator, ControlLoopContext]:
    """Returns (router, context) pre-warmed to AUTOMATED_DRIVING."""
    detector = ThresholdTakeoverModel(
        startup_grace_cycles=0,
        max_angle_error_abs_deg=9999.0,  # disable angle-based takeover for mode tests
        max_angle_error_deg=9999.0,
        max_vel_error_deg_s=9999.0,
        hard_enter_cycles=1,
        hard_exit_cycles=1,
        soft_enter_cycles=1,
        soft_exit_cycles=1,
    )
    router = SteeringOrchestrator(
        takeover_strategy=detector,
        auto_control_strategy=PidAngleController(cfg=PIDConfig()),
        steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
        blending=BlendingConfig(auto_entry_setpoint_max_rate_deg_s=0.0),  # legacy unshaped AUTO entry; this test is not about the entry ramp
        re_engage=ReEngageConfig(
            validation_cycles=5,
            max_angle_error_deg=45.0,
            max_wheel_center_deviation_deg=9999.0,  # not under test here
            grace_cycles=0,
        ),
        dwell=StateDwellConfig(
            min_override_dwell_cycles=0,
            min_manual_dwell_cycles=0,
        ),
        orchestrator=OrchestratorConfig(
            target_mode=mode,
            target_angle_limit_deg=limit,
        ),
        button_action_map=_TEST_ACTION_MAP,
    )
    context = ControlLoopContext()

    # Warm up to AUTOMATED_DRIVING
    for _ in range(3):
        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        router.step(context)

    assert context.flags.system_state == SystemState.AUTOMATED_DRIVING
    return router, context


def _step(router, context, **kw):
    context.reset_flags()
    context.sim.status = kw.get("sim_status", 1)
    context.sim.is_active = kw.get("sim_active", True)
    context.sim.target_angle = kw.get("target_angle", 0.0)
    context.sim.target_velocity = kw.get("target_velocity", 0.0)
    context.wheel.angle = kw.get("wheel_angle", 0.0)
    context.wheel.velocity = kw.get("wheel_velocity", 0.0)
    action = kw.get("action", ButtonAction.NONE)
    context.buttons.states = {_BTN_TOGGLE: True} if action == ButtonAction.TOGGLE_AUTOPILOT else {}
    return router.step(context)


# =================================================================
# 1. SteeringTargetMapper: effective value computation
# =================================================================
