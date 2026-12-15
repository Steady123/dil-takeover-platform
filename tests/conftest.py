"""Shared test fixtures and helper functions for all test modules."""
import pytest

from config.run_profile.algorithm_configs import (
    PIDConfig,
    ScheduledSteeringFeelConfig,
    ThresholdDetectorConfig,
)
from config.run_profile.safety_configs import WatchdogConfig
from core.context import ControlLoopContext
from core.enums import SystemState
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel
from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel
from domain.orchestration.steering_orchestrator import SteeringOrchestrator


@pytest.fixture
def automated_context() -> ControlLoopContext:
    """Context in the AUTOMATED_DRIVING state (after the grace period)."""
    ctx = ControlLoopContext()
    ctx.flags.system_state = SystemState.AUTOMATED_DRIVING
    ctx.sim.status = 1
    ctx.sim.is_active = True
    return ctx


@pytest.fixture
def settled_router():
    """Return (router, context) with the StateMachine already settled in AUTOMATED_DRIVING."""
    # Short debounce: the tests count 3 cycles until HARD or SOFT_ACCEL latches.
    detector = ThresholdTakeoverModel(cfg=ThresholdDetectorConfig(
        startup_grace_cycles=0,
        hard_enter_cycles=3,
        hard_exit_cycles=10,
        soft_enter_cycles=3,
        soft_exit_cycles=5,
    ))
    router = SteeringOrchestrator(
        takeover_strategy=detector,
        auto_control_strategy=PidAngleController(cfg=PIDConfig()),
        steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
    )
    context = ControlLoopContext()

    # Settle: INIT -> AUTOMATED_DRIVING (sim ready from cycle 1)
    for _ in range(3):
        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.accelerator = 0.0
        context.pedals.brake = 0.0
        router.step(context)

    assert context.flags.system_state == SystemState.AUTOMATED_DRIVING
    return router, context


@pytest.fixture
def fast_watchdog_config() -> WatchdogConfig:
    """WatchdogConfig with low thresholds for fast tests."""
    return WatchdogConfig(
        enabled=True,
        loop_overrun_max_cycles=3,
        stale_sim_max_cycles=3,
        endstop_buffer_deg=120.0,
        endstop_max_cycles=3,
        stall_max_cycles=3,
        stall_torque_threshold=15000.0,
        mismatch_max_cycles=3,
        mismatch_torque_threshold=3000.0,
        mismatch_velocity_threshold=30.0,
        runaway_max_cycles=3,
        stuck_fault_max_cycles=3,
    )
