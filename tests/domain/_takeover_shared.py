"""Soft/Hard Takeover Detection Tests.

Deterministisch: Context wird direkt gesetzt, kein Timing noetig.
"""
import pytest

from config.run_profile import ManeuverType
from config.run_profile.algorithm_configs import (
    PIDConfig,
    ScheduledSteeringFeelConfig,
    ThresholdDetectorConfig,
)
from core.context import ControlLoopContext
from core.enums import SystemState, TakeoverLevel
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel
from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel
from domain.orchestration.steering_orchestrator import SteeringOrchestrator
from infrastructure.hardware.mock import MockPedalConfig, MockWheel
from infrastructure.simulator.carmaker.mock import MockCarMakerParametric

# =================================================================
# Helper
# =================================================================

def _make_detector(**kwargs) -> ThresholdTakeoverModel:
    """Build a detector that reacts in the first cycle (no grace period, no debounce).

    All other parameters have the defaults of ``ThresholdDetectorConfig``;
    *kwargs* override any of them.
    """
    defaults = dict(
        startup_grace_cycles=0,
        hard_enter_cycles=1,
        hard_exit_cycles=1,
        soft_enter_cycles=1,
        soft_exit_cycles=1,
    )
    defaults.update(kwargs)
    return ThresholdTakeoverModel(cfg=ThresholdDetectorConfig(**defaults))


def _trigger_hard_takeover(router: SteeringOrchestrator, context: ControlLoopContext) -> None:
    """Run 3 brake cycles to latch HARD takeover and enter DRIVER_OVERRIDE.

    ``settled_router`` sets ``hard_enter_cycles=3``.
    """
    for _ in range(3):
        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.brake = 0.50
        context.pedals.accelerator = 0.0
        router.step(context)
    assert context.flags.system_state == SystemState.DRIVER_OVERRIDE


# =================================================================
# Unit-Tests: ThresholdTakeoverModel Schwellwerte
# =================================================================
