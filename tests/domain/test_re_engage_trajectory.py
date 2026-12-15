"""Tests for the smoothstep re-engage setpoint trajectory."""
from __future__ import annotations

import pytest

from config.run_profile.algorithm_configs import (
    PIDConfig,
    ScheduledSteeringFeelConfig,
    ThresholdDetectorConfig,
)
from config.run_profile.backends import SteeringTargetMode
from config.run_profile.orchestration_configs import (
    BlendingConfig,
    OrchestratorConfig,
    ReEngageConfig,
    StateDwellConfig,
)
from core.context import ControlLoopContext
from core.enums import ButtonAction, SystemState
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.algorithms.steering_feel.scheduled_steering_feel_model import (
    ScheduledSteeringFeelModel,
)
from domain.algorithms.takeover_detection.threshold_takeover_model import (
    ThresholdTakeoverModel,
)
from domain.orchestration.steering_orchestrator import SteeringOrchestrator

# Same toggle-button mapping pattern as test_re_engage.py
_BTN_TOGGLE = 99
_TEST_ACTION_MAP = {_BTN_TOGGLE: ButtonAction.TOGGLE_AUTOPILOT}


def _build_orchestrator(ramp_time_s: float = 1.0) -> SteeringOrchestrator:
    """Build an orchestrator with the trajectory enabled for fast tests."""
    detector = ThresholdTakeoverModel(cfg=ThresholdDetectorConfig(
        startup_grace_cycles=0,
        max_angle_error_abs_deg=200.0,
        hard_enter_cycles=1,
        hard_exit_cycles=1,
        soft_enter_cycles=1,
        soft_exit_cycles=1,
    ))
    return SteeringOrchestrator(
        takeover_strategy=detector,
        auto_control_strategy=PidAngleController(cfg=PIDConfig()),
        steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
        blending=BlendingConfig(
            re_engage_setpoint_ramp_time_s=ramp_time_s,
        ),
        re_engage=ReEngageConfig(
            validation_cycles=200,  # long enough to observe the full ramp
            max_angle_error_deg=180.0,
            max_wheel_center_deviation_deg=9999.0,  # not under test here
            grace_cycles=0,
        ),
        dwell=StateDwellConfig(
            min_override_dwell_cycles=0,
            min_manual_dwell_cycles=0,
        ),
        orchestrator=OrchestratorConfig(
            target_mode=SteeringTargetMode.FULL_RANGE,
        ),
        button_action_map=_TEST_ACTION_MAP,
    )


def _drive_to_manual(router: SteeringOrchestrator, wheel_angle: float) -> ControlLoopContext:
    """Cycle the orchestrator AUTO -> OVERRIDE -> MANUAL.

    The driver holds the wheel at ``wheel_angle`` throughout.
    """
    ctx = ControlLoopContext()
    ctx.wheel.angle = wheel_angle
    ctx.sim.target_angle = 0.0
    # Settle in AUTOMATED.
    for _ in range(3):
        ctx.reset_flags()
        ctx.sim.status = 1
        ctx.sim.is_active = True
        ctx.wheel.angle = wheel_angle
        router.step(ctx)
    assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING

    # Hard takeover via brake -> OVERRIDE.
    ctx.reset_flags()
    ctx.sim.status = 1
    ctx.sim.is_active = True
    ctx.wheel.angle = wheel_angle
    ctx.pedals.brake = 0.5
    router.step(ctx)
    assert ctx.flags.system_state == SystemState.DRIVER_OVERRIDE

    # Release -> MANUAL.
    ctx.reset_flags()
    ctx.sim.status = 1
    ctx.sim.is_active = True
    ctx.wheel.angle = wheel_angle
    ctx.pedals.brake = 0.0  # driver releases brake
    router.step(ctx)
    assert ctx.flags.system_state == SystemState.MANUAL_DRIVING
    return ctx


def _request_re_engage(router: SteeringOrchestrator, ctx: ControlLoopContext,
                       wheel_angle: float, target_angle: float) -> None:
    """Press the toggle button to enter RE_ENGAGING."""
    ctx.reset_flags()
    ctx.sim.status = 1
    ctx.sim.is_active = True
    ctx.wheel.angle = wheel_angle
    ctx.sim.target_angle = target_angle
    ctx.buttons.states = {_BTN_TOGGLE: True}
    router.step(ctx)


def _continue_re_engage(router: SteeringOrchestrator, ctx: ControlLoopContext,
                        wheel_angle: float, target_angle: float) -> None:
    """Run another cycle in RE_ENGAGING (button released)."""
    ctx.reset_flags()
    ctx.sim.status = 1
    ctx.sim.is_active = True
    ctx.wheel.angle = wheel_angle
    ctx.sim.target_angle = target_angle
    ctx.buttons.states = {}
    router.step(ctx)


class TestReEngageSetpointTrajectory:

    def test_first_re_engage_cycle_pid_error_is_bounded(self):
        """On first RE_ENGAGING cycle, |effective - wheel| stays tiny."""
        router = _build_orchestrator(ramp_time_s=1.0)
        ctx = _drive_to_manual(router, wheel_angle=100.0)

        _request_re_engage(router, ctx, wheel_angle=100.0, target_angle=0.0)

        assert ctx.flags.system_state == SystemState.RE_ENGAGING
        # The PID actually ran on this cycle. The published effective
        # target must be close to the wheel angle, NOT the raw target.
        assert ctx.sim.effective_target_angle == pytest.approx(100.0, abs=1.0)
        error = abs(ctx.sim.effective_target_angle - ctx.wheel.angle)
        assert error < 1.0, f"PID error too large on first RE cycle: {error}"

    def test_trajectory_velocity_ff_is_small_on_first_cycle(self):
        """Velocity FF stays small on the first RE_ENGAGING cycle."""
        router = _build_orchestrator(ramp_time_s=1.0)
        ctx = _drive_to_manual(router, wheel_angle=100.0)

        _request_re_engage(router, ctx, wheel_angle=100.0, target_angle=0.0)

        # Expected velocity ~ delta * s'(alpha) / T = -100 * (6*0.01*0.99) / 1.0
        # ≈ -5.94 deg/s. Bound at ±10 deg/s leaves margin for the single-cycle
        # alpha advancing slightly past 0.01 (validation_cycles is short).
        assert abs(ctx.sim.effective_target_velocity) < 10.0

    def test_trajectory_converges_to_live_goal(self):
        """After ramp_time_s the trajectory completes and effective == raw target."""
        router = _build_orchestrator(ramp_time_s=0.1)  # 10 cycles at dt=0.01
        ctx = _drive_to_manual(router, wheel_angle=50.0)

        _request_re_engage(router, ctx, wheel_angle=50.0, target_angle=10.0)

        # Drive enough cycles for the trajectory to complete.
        for _ in range(15):
            _continue_re_engage(router, ctx, wheel_angle=50.0, target_angle=10.0)

        # After the trajectory is done, the orchestrator must pass through
        # the live effective target unchanged.
        assert ctx.sim.effective_target_angle == pytest.approx(10.0, abs=1e-6)
        assert ctx.sim.effective_target_velocity == pytest.approx(0.0, abs=1e-6)

    def test_trajectory_tracks_moving_goal(self):
        """If CM moves during the ramp, the trajectory uses the live goal."""
        router = _build_orchestrator(ramp_time_s=0.1)
        ctx = _drive_to_manual(router, wheel_angle=0.0)

        _request_re_engage(router, ctx, wheel_angle=0.0, target_angle=0.0)
        # Move the CM target during the ramp.
        for _ in range(20):
            _continue_re_engage(router, ctx, wheel_angle=0.0, target_angle=30.0)

        # End state: ramp complete, effective tracks the live (30) target.
        assert ctx.sim.effective_target_angle == pytest.approx(30.0, abs=1e-6)

    def test_no_trajectory_when_ramp_time_is_zero(self):
        """ramp_time_s=0 disables trajectory: effective target equals raw target."""
        router = _build_orchestrator(ramp_time_s=0.0)
        ctx = _drive_to_manual(router, wheel_angle=100.0)

        _request_re_engage(router, ctx, wheel_angle=100.0, target_angle=0.0)

        # No trajectory -> effective target is the raw 0, error = 100 deg.
        assert ctx.sim.effective_target_angle == pytest.approx(0.0, abs=1e-6)

    def test_trajectory_continues_through_automated_promotion(self):
        """Trajectory keeps running after RE_ENGAGING -> AUTOMATED_DRIVING."""
        # 2 validation cycles (20 ms) but 0.5 s ramp (50 cycles).
        # The promotion to AUTOMATED_DRIVING happens long before alpha=1.
        detector = ThresholdTakeoverModel(cfg=ThresholdDetectorConfig(
            startup_grace_cycles=0,
            max_angle_error_abs_deg=200.0,
            hard_enter_cycles=1,
            hard_exit_cycles=1,
            soft_enter_cycles=1,
            soft_exit_cycles=1,
        ))
        router = SteeringOrchestrator(
            takeover_strategy=detector,
            auto_control_strategy=PidAngleController(cfg=PIDConfig()),
            steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
            blending=BlendingConfig(re_engage_setpoint_ramp_time_s=0.5),
            re_engage=ReEngageConfig(
                validation_cycles=2,
                max_angle_error_deg=180.0,
                max_wheel_center_deviation_deg=9999.0,  # not under test here
                grace_cycles=0,
            ),
            dwell=StateDwellConfig(
                min_override_dwell_cycles=0,
                min_manual_dwell_cycles=0,
            ),
            orchestrator=OrchestratorConfig(
                target_mode=SteeringTargetMode.FULL_RANGE,
            ),
            button_action_map=_TEST_ACTION_MAP,
        )

        ctx = _drive_to_manual(router, wheel_angle=80.0)
        _request_re_engage(router, ctx, wheel_angle=80.0, target_angle=0.0)
        assert ctx.flags.system_state == SystemState.RE_ENGAGING

        # Run validation_cycles-1 more RE_ENGAGING cycles so the next cycle promotes.
        for _ in range(1):
            _continue_re_engage(router, ctx, wheel_angle=80.0, target_angle=0.0)

        # Capture the trajectory value just before promotion.
        angle_before_promotion = ctx.sim.effective_target_angle

        # This cycle promotes RE_ENGAGING -> AUTOMATED_DRIVING.
        _continue_re_engage(router, ctx, wheel_angle=80.0, target_angle=0.0)
        assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING

        # effective_target_angle must NOT snap back to the raw target (0.0).
        # It should still be close to the pre-promotion smoothed value.
        assert ctx.sim.effective_target_angle > 1.0, (
            "effective_target_angle snapped to raw target on promotion; "
            f"got {ctx.sim.effective_target_angle:.3f}, expected near {angle_before_promotion:.3f}"
        )
        # And the trajectory must still be active.
        assert router.re_engage_trajectory.active is True

        # Continue in AUTOMATED_DRIVING: trajectory must keep advancing.
        prev_angle = ctx.sim.effective_target_angle
        for _ in range(5):
            _continue_re_engage(router, ctx, wheel_angle=80.0, target_angle=0.0)
        # The smoothstep moves toward the goal (0), so value should decrease.
        assert ctx.sim.effective_target_angle < prev_angle, (
            "trajectory must advance (decrease toward 0) during AUTOMATED_DRIVING"
        )

    def test_trajectory_resets_on_abort(self):
        """If the state machine aborts RE_ENGAGING, the trajectory deactivates."""
        router = _build_orchestrator(ramp_time_s=1.0)
        ctx = _drive_to_manual(router, wheel_angle=10.0)

        _request_re_engage(router, ctx, wheel_angle=10.0, target_angle=0.0)
        assert ctx.flags.system_state == SystemState.RE_ENGAGING
        assert router.re_engage_trajectory.active is True

        # Force takeover (heavy brake) -> abort to OVERRIDE/MANUAL.
        for _ in range(3):
            ctx.reset_flags()
            ctx.sim.status = 1
            ctx.sim.is_active = True
            ctx.wheel.angle = 10.0
            ctx.pedals.brake = 0.7
            router.step(ctx)

        assert ctx.flags.system_state != SystemState.RE_ENGAGING
        # Trajectory must have been cleared so a future RE_ENGAGING
        # captures a fresh handover angle.
        assert router.re_engage_trajectory.active is False
