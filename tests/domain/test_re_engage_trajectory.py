"""Tests for the smoothstep re-engage setpoint trajectory."""
from __future__ import annotations

import pytest

from config.run_profile.algorithm_configs import PIDConfig, ScheduledSteeringFeelConfig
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
from domain.orchestration.re_engage_setpoint_trajectory import ReEngageSetpointTrajectory
from domain.orchestration.steering_orchestrator import SteeringOrchestrator

# Same toggle-button mapping pattern as test_re_engage.py
_BTN_TOGGLE = 99
_TEST_ACTION_MAP = {_BTN_TOGGLE: ButtonAction.TOGGLE_AUTOPILOT}


def _build_orchestrator(ramp_time_s: float = 1.0) -> SteeringOrchestrator:
    """Build an orchestrator with the trajectory enabled for fast tests."""
    detector = ThresholdTakeoverModel(
        startup_grace_cycles=0,
        max_angle_error_abs_deg=200.0,
        hard_enter_cycles=1,
        hard_exit_cycles=1,
        soft_enter_cycles=1,
        soft_exit_cycles=1,
    )
    return SteeringOrchestrator(
        takeover_strategy=detector,
        auto_control_strategy=PidAngleController(cfg=PIDConfig()),
        steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
        blending=BlendingConfig(
            re_engage_setpoint_ramp_time_s=ramp_time_s,
            # Short test ramps exceed any realistic cap; the cap has its own tests.
            re_engage_setpoint_max_slew_deg_s=0.0,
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
        detector = ThresholdTakeoverModel(
            startup_grace_cycles=0,
            max_angle_error_abs_deg=200.0,
            hard_enter_cycles=1,
            hard_exit_cycles=1,
            soft_enter_cycles=1,
            soft_exit_cycles=1,
        )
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
                release_check_cycles=0,  # promotion right after validation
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


# =================================================================
# Slew cap: bounded setpoint rate even when the goal jumps late
# =================================================================

_DT = 0.01


def _unit_ctx(wheel_angle: float) -> ControlLoopContext:
    """Context with a fixed dt and the wheel held at ``wheel_angle`` (deg)."""
    ctx = ControlLoopContext()
    ctx.dt = _DT
    ctx.wheel.angle = wheel_angle
    return ctx


def _tick(
    trajectory: ReEngageSetpointTrajectory,
    ctx: ControlLoopContext,
    goal_deg: float,
    state: SystemState = SystemState.AUTOMATED_DRIVING,
    *,
    preview_only: bool = False,
) -> tuple[float, float]:
    """Feed one live goal sample and return the shaped (angle, velocity)."""
    ctx.sim.effective_target_angle = goal_deg
    ctx.sim.effective_target_velocity = 0.0
    trajectory.apply(state, ctx, preview_only=preview_only)
    return ctx.sim.effective_target_angle, ctx.sim.effective_target_velocity


def _activate_on_echo(
    trajectory: ReEngageSetpointTrajectory, ctx: ControlLoopContext, echo_cycles: int = 20,
) -> None:
    """Enter RE_ENGAGING while the goal only echoes the wheel (CarMaker DVA write)."""
    _tick(trajectory, ctx, ctx.wheel.angle, SystemState.MANUAL_DRIVING)
    for _ in range(echo_cycles):
        _tick(trajectory, ctx, ctx.wheel.angle, SystemState.RE_ENGAGING)
    assert trajectory.active


class TestReEngageSetpointSlewCap:
    """``max_slew_deg_s`` bounds the setpoint rate regardless of the goal."""

    def test_goal_jump_after_release_is_rate_limited(self):
        """A late goal jump (DVA release) moves the setpoint at most max_slew per second."""
        trajectory = ReEngageSetpointTrajectory(ramp_time_s=1.2, max_slew_deg_s=60.0)
        ctx = _unit_ctx(wheel_angle=20.0)
        _activate_on_echo(trajectory, ctx)

        prev_angle = ctx.sim.effective_target_angle
        max_step_deg = 0.0
        max_abs_velocity = 0.0
        for _ in range(400):
            angle, velocity = _tick(trajectory, ctx, goal_deg=-120.0)
            max_step_deg = max(max_step_deg, abs(angle - prev_angle))
            max_abs_velocity = max(max_abs_velocity, abs(velocity))
            prev_angle = angle

        assert max_step_deg <= 60.0 * _DT + 1e-9
        assert max_abs_velocity <= 60.0 + 1e-9

    def test_rate_limited_velocity_matches_applied_slew(self):
        """While the cap binds, the velocity feed-forward equals the applied slew rate."""
        trajectory = ReEngageSetpointTrajectory(ramp_time_s=1.2, max_slew_deg_s=60.0)
        ctx = _unit_ctx(wheel_angle=20.0)
        _activate_on_echo(trajectory, ctx)

        for _ in range(50):
            _, velocity = _tick(trajectory, ctx, goal_deg=-120.0)

        assert velocity == pytest.approx(-60.0)

    def test_rate_limited_setpoint_still_reaches_goal(self):
        """The capped setpoint converges to the live goal and then hands over."""
        trajectory = ReEngageSetpointTrajectory(ramp_time_s=1.2, max_slew_deg_s=60.0)
        ctx = _unit_ctx(wheel_angle=20.0)
        _activate_on_echo(trajectory, ctx)

        # 140 deg at 60 deg/s needs ~2.33 s; give it 3 s.
        for _ in range(300):
            angle, velocity = _tick(trajectory, ctx, goal_deg=-120.0)

        assert angle == pytest.approx(-120.0, abs=1e-6)
        assert velocity == pytest.approx(0.0, abs=1e-6)
        assert trajectory.active is False

    def test_nominal_ramp_is_unchanged_by_cap(self):
        """45 deg over 1.2 s peaks at ~56 deg/s, so a 60 deg/s cap must not bind."""
        capped = ReEngageSetpointTrajectory(ramp_time_s=1.2, max_slew_deg_s=60.0)
        uncapped = ReEngageSetpointTrajectory(ramp_time_s=1.2, max_slew_deg_s=0.0)
        ctx_capped = _unit_ctx(wheel_angle=45.0)
        ctx_uncapped = _unit_ctx(wheel_angle=45.0)
        _tick(capped, ctx_capped, 0.0, SystemState.MANUAL_DRIVING)
        _tick(uncapped, ctx_uncapped, 0.0, SystemState.MANUAL_DRIVING)

        for i in range(150):
            state = SystemState.RE_ENGAGING if i < 20 else SystemState.AUTOMATED_DRIVING
            a_capped, v_capped = _tick(capped, ctx_capped, 0.0, state)
            a_uncapped, v_uncapped = _tick(uncapped, ctx_uncapped, 0.0, state)
            assert a_capped == pytest.approx(a_uncapped, abs=1e-9)
            assert v_capped == pytest.approx(v_uncapped, abs=1e-9)

    def test_zero_cap_keeps_fixed_time_ramp(self):
        """max_slew_deg_s=0 disables the cap: the late jump is followed within ramp_time_s."""
        trajectory = ReEngageSetpointTrajectory(ramp_time_s=1.2, max_slew_deg_s=0.0)
        ctx = _unit_ctx(wheel_angle=20.0)
        _activate_on_echo(trajectory, ctx)

        prev_angle = ctx.sim.effective_target_angle
        angle, _ = _tick(trajectory, ctx, goal_deg=-120.0)

        assert abs(angle - prev_angle) > 60.0 * _DT

    def test_preview_respects_cap_and_is_idempotent(self):
        """Pass-1 preview shows the capped setpoint and leaves the state untouched."""
        trajectory = ReEngageSetpointTrajectory(ramp_time_s=1.2, max_slew_deg_s=60.0)
        ctx = _unit_ctx(wheel_angle=20.0)
        _activate_on_echo(trajectory, ctx)
        last_live_angle = ctx.sim.effective_target_angle

        previews = [_tick(trajectory, ctx, -120.0, preview_only=True)[0] for _ in range(3)]

        assert previews[0] == previews[1] == previews[2]
        assert abs(previews[0] - last_live_angle) <= 60.0 * _DT + 1e-9
        live_angle, _ = _tick(trajectory, ctx, goal_deg=-120.0)
        assert abs(live_angle - last_live_angle) <= 60.0 * _DT + 1e-9

    def test_default_blending_config_enables_cap(self):
        """The orchestrator wires the default 60 deg/s cap into the trajectory."""
        router = SteeringOrchestrator(
            takeover_strategy=None,
            auto_control_strategy=None,
            steering_feel_strategy=None,
            blending=BlendingConfig(),
        )
        assert BlendingConfig().re_engage_setpoint_max_slew_deg_s == pytest.approx(60.0)
        assert router.re_engage_trajectory.max_slew_deg_s == pytest.approx(60.0)


# =================================================================
# Auto-entry ramp (INIT/IDLE -> AUTOMATED_DRIVING)
# =================================================================


def _entry_trajectory(rate: float = 30.0, min_ramp: float = 1.0) -> ReEngageSetpointTrajectory:
    return ReEngageSetpointTrajectory(
        ramp_time_s=0.0,
        auto_entry_max_rate_deg_s=rate,
        auto_entry_min_ramp_time_s=min_ramp,
    )


def _entry_context(wheel_angle: float) -> ControlLoopContext:
    return _unit_ctx(wheel_angle)


def _apply(traj, state, ctx, goal, *, preview_only=False):
    """Apply one cycle with the live goal restored first, as the mapper does."""
    ctx.sim.effective_target_angle = goal
    ctx.sim.effective_target_velocity = 0.0
    traj.apply(state, ctx, preview_only=preview_only)


class TestAutoEntryRamp:

    def test_auto_entry_from_init_starts_at_wheel_angle(self):
        traj = _entry_trajectory()
        ctx = _entry_context(wheel_angle=30.0)
        _apply(traj, SystemState.INIT, ctx, goal=0.0)
        _apply(traj, SystemState.AUTOMATED_DRIVING, ctx, goal=0.0)

        assert ctx.sim.effective_target_angle == pytest.approx(30.0, abs=0.5)
        assert traj.episode_ramp_time_s == pytest.approx(1.5)  # 1.5 * 30 / 30

    def test_auto_entry_peak_rate_is_bounded(self):
        traj = _entry_trajectory()
        ctx = _entry_context(wheel_angle=30.0)
        _apply(traj, SystemState.INIT, ctx, goal=0.0)
        velocities = []
        for _ in range(150):
            _apply(traj, SystemState.AUTOMATED_DRIVING, ctx, goal=0.0)
            velocities.append(ctx.sim.effective_target_velocity)

        assert max(abs(v) for v in velocities) <= 30.0 + 1e-6
        assert max(abs(v) for v in velocities) >= 29.0
        assert ctx.sim.effective_target_angle == pytest.approx(0.0, abs=1e-6)

    def test_auto_entry_uses_min_ramp_time_for_small_offsets(self):
        traj = _entry_trajectory()
        ctx = _entry_context(wheel_angle=3.0)
        _apply(traj, SystemState.INIT, ctx, goal=0.0)
        for _ in range(50):
            _apply(traj, SystemState.AUTOMATED_DRIVING, ctx, goal=0.0)

        assert traj.episode_ramp_time_s == pytest.approx(1.0)
        assert ctx.sim.effective_target_angle == pytest.approx(1.5, abs=0.05)

    def test_auto_entry_from_idle_ramps_to_nonzero_goal(self):
        """Resume after a CarMaker pause in a curve: start at the wheel, not at 0."""
        traj = _entry_trajectory()
        ctx = _entry_context(wheel_angle=5.0)
        _apply(traj, SystemState.IDLE, ctx, goal=20.0)
        _apply(traj, SystemState.AUTOMATED_DRIVING, ctx, goal=20.0)

        assert ctx.sim.effective_target_angle == pytest.approx(5.0, abs=0.5)
        assert traj.active is True

    def test_auto_entry_disabled_when_rate_is_zero(self):
        traj = _entry_trajectory(rate=0.0)
        ctx = _entry_context(wheel_angle=30.0)
        _apply(traj, SystemState.INIT, ctx, goal=0.0)
        _apply(traj, SystemState.AUTOMATED_DRIVING, ctx, goal=0.0)

        assert ctx.sim.effective_target_angle == 0.0
        assert traj.active is False

    def test_preview_does_not_start_auto_entry_episode(self):
        traj = _entry_trajectory()
        ctx = _entry_context(wheel_angle=30.0)
        _apply(traj, SystemState.INIT, ctx, goal=0.0)
        _apply(traj, SystemState.AUTOMATED_DRIVING, ctx, goal=0.0, preview_only=True)

        assert ctx.sim.effective_target_angle == 0.0
        assert traj.active is False

    def test_no_auto_entry_ramp_for_manual_post_init_state(self):
        traj = _entry_trajectory()
        ctx = _entry_context(wheel_angle=30.0)
        _apply(traj, SystemState.INIT, ctx, goal=0.0)
        _apply(traj, SystemState.MANUAL_DRIVING, ctx, goal=0.0)

        assert traj.active is False

    @pytest.mark.parametrize(("rate", "expect_takeover"), [(30.0, False), (0.0, True)])
    def test_entry_ramp_prevents_immediate_abs_angle_takeover(self, rate, expect_takeover):
        """Wheel held at 30 deg on entry: no ABS_ANGLE take-over while the ramp runs."""
        router = SteeringOrchestrator(
            takeover_strategy=ThresholdTakeoverModel(
                startup_grace_cycles=0,
                hard_enter_cycles=1,
                hard_exit_cycles=1,
                soft_enter_cycles=1,
                soft_exit_cycles=1,
            ),
            auto_control_strategy=PidAngleController(cfg=PIDConfig()),
            steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
            blending=BlendingConfig(auto_entry_setpoint_max_rate_deg_s=rate),
            orchestrator=OrchestratorConfig(target_mode=SteeringTargetMode.FULL_RANGE),
        )
        ctx = ControlLoopContext()
        states = []
        for _ in range(20):
            ctx.reset_flags()
            ctx.sim.status = 1
            ctx.sim.is_active = True
            ctx.sim.target_angle = 0.0
            ctx.wheel.angle = 30.0
            router.step(ctx)
            states.append(ctx.flags.system_state)

        assert (SystemState.DRIVER_OVERRIDE in states) is expect_takeover
        if not expect_takeover:
            assert set(states) == {SystemState.AUTOMATED_DRIVING}

    def test_slew_cap_does_not_bind_on_auto_entry(self):
        """The 30 deg/s auto-entry ramp stays below the default 60 deg/s cap."""
        capped = ReEngageSetpointTrajectory(
            ramp_time_s=0.0, max_slew_deg_s=60.0, auto_entry_max_rate_deg_s=30.0,
        )
        uncapped = _entry_trajectory()
        ctx_capped = _entry_context(wheel_angle=30.0)
        ctx_uncapped = _entry_context(wheel_angle=30.0)
        _apply(capped, SystemState.INIT, ctx_capped, goal=0.0)
        _apply(uncapped, SystemState.INIT, ctx_uncapped, goal=0.0)
        for _ in range(200):
            _apply(capped, SystemState.AUTOMATED_DRIVING, ctx_capped, goal=0.0)
            _apply(uncapped, SystemState.AUTOMATED_DRIVING, ctx_uncapped, goal=0.0)
            assert ctx_capped.sim.effective_target_angle == pytest.approx(
                ctx_uncapped.sim.effective_target_angle, abs=1e-9)
        assert capped.active is False

    def test_slew_cap_limits_goal_jump_during_auto_entry(self):
        """A goal jump during the auto-entry ramp moves the setpoint at most max_slew per second."""
        traj = ReEngageSetpointTrajectory(
            ramp_time_s=0.0, max_slew_deg_s=60.0, auto_entry_max_rate_deg_s=30.0,
        )
        ctx = _entry_context(wheel_angle=10.0)
        _apply(traj, SystemState.INIT, ctx, goal=0.0)
        _apply(traj, SystemState.AUTOMATED_DRIVING, ctx, goal=0.0)
        prev = ctx.sim.effective_target_angle
        for _ in range(300):
            _apply(traj, SystemState.AUTOMATED_DRIVING, ctx, goal=-150.0)
            assert abs(ctx.sim.effective_target_angle - prev) <= 60.0 * _DT + 1e-9
            prev = ctx.sim.effective_target_angle
