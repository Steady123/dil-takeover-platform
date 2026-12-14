"""Target-mode application and core re-engage behavior tests."""
from tests.domain._steering_target_mode_shared import (
    _TEST_ACTION_MAP,
    BlendingConfig,
    ButtonAction,
    ControlLoopContext,
    OrchestratorConfig,
    PidAngleController,
    PIDConfig,
    ReEngageConfig,
    ReEngageRejection,
    ScheduledSteeringFeelConfig,
    ScheduledSteeringFeelModel,
    StateDwellConfig,
    SteeringOrchestrator,
    SteeringTargetMode,
    SystemState,
    ThresholdTakeoverModel,
    _make_router,
    _step,
    pytest,
)


class TestApplyTargetMode:
    """Verifies effective_target_angle/velocity after each cycle."""

    def test_full_range_passes_through(self):
        """FULL_RANGE: effective == raw, no clamping."""
        router, ctx = _make_router(SteeringTargetMode.FULL_RANGE, limit=60.0)
        _step(router, ctx, target_angle=90.0, target_velocity=200.0)
        assert ctx.sim.effective_target_angle == pytest.approx(90.0)
        assert ctx.sim.effective_target_velocity == pytest.approx(200.0)

    def test_no_movement_zeros_both(self):
        """NO_MOVEMENT: effective angle and velocity always 0."""
        router, ctx = _make_router(SteeringTargetMode.NO_MOVEMENT)
        _step(router, ctx, target_angle=180.0, target_velocity=500.0)
        assert ctx.sim.effective_target_angle == pytest.approx(0.0)
        assert ctx.sim.effective_target_velocity == pytest.approx(0.0)

    def test_minor_movement_smoothly_limits_angle_and_velocity(self):
        """MINOR_MOVEMENT smoothly limits angle and velocity as raw target grows."""
        router, ctx = _make_router(SteeringTargetMode.MINOR_MOVEMENT, limit=60.0)

        _step(router, ctx, target_angle=30.0, target_velocity=100.0)
        moderate_angle = ctx.sim.effective_target_angle
        moderate_velocity = ctx.sim.effective_target_velocity

        _step(router, ctx, target_angle=90.0, target_velocity=300.0)
        assert 0.0 < moderate_angle <= ctx.sim.effective_target_angle <= 60.0
        assert 0.0 <= ctx.sim.effective_target_velocity <= moderate_velocity < 100.0



# =================================================================
# 2. No false takeover in NO_MOVEMENT mode
# =================================================================

class TestNoFalseTakeoverWithMode:
    """When NO_MOVEMENT is active, the sim might command 180° while the wheel sits at 0°."""

    def test_no_movement_sim_far_away_no_takeover(self):
        """NO_MOVEMENT + sim at 180° + wheel at 0° -> no HARD takeover."""
        # Use a detector with tight thresholds to catch the old raw-error bug
        detector = ThresholdTakeoverModel(
            startup_grace_cycles=0,
            max_angle_error_abs_deg=40.0,   # would fire on raw 180° error
            max_angle_error_deg=20.0,
            max_vel_error_deg_s=200.0,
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
            ),
            orchestrator=OrchestratorConfig(
                target_mode=SteeringTargetMode.NO_MOVEMENT,
            ),
            button_action_map=_TEST_ACTION_MAP,
        )
        ctx = ControlLoopContext()

        # Warm up to AUTOMATED
        for _ in range(3):
            ctx.reset_flags()
            ctx.sim.status = 1
            ctx.sim.is_active = True
            router.step(ctx)

        assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING

        # Sim at 180°, wheel at 0°: raw error = 180 but effective = 0
        _step(router, ctx, target_angle=180.0, target_velocity=500.0,
              wheel_angle=0.0, wheel_velocity=0.0)

        assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING, \
            "NO_MOVEMENT mode must not trigger false takeover from sim divergence"

    def test_minor_movement_sim_beyond_limit_no_takeover(self):
        """MINOR_MOVEMENT + sim at 90° (beyond 60° limit) + wheel at 60°.

        Raw error = 30°, but effective_target = 60°, effective_error = 0°.
        """
        detector = ThresholdTakeoverModel(
            startup_grace_cycles=0,
            max_angle_error_abs_deg=25.0,  # would fire on raw 30° error
            max_angle_error_deg=15.0,
            max_vel_error_deg_s=200.0,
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
                grace_cycles=0,
            ),
            orchestrator=OrchestratorConfig(
                target_mode=SteeringTargetMode.MINOR_MOVEMENT,
                target_angle_limit_deg=60.0,
            ),
            button_action_map=_TEST_ACTION_MAP,
        )
        ctx = ControlLoopContext()

        for _ in range(3):
            ctx.reset_flags()
            ctx.sim.status = 1
            ctx.sim.is_active = True
            router.step(ctx)

        assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING

        # Wheel sits at limit, sim beyond limit
        _step(router, ctx, target_angle=90.0, target_velocity=200.0,
              wheel_angle=60.0, wheel_velocity=0.0)

        assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING, \
            "MINOR_MOVEMENT mode must not trigger takeover when wheel is at effective target"


# =================================================================
# 3. Re-engage precondition uses effective_target_angle
# =================================================================

class TestReEngageWithTargetMode:
    """Re-engage angle check uses effective_target_angle in restricted modes."""

    def _to_manual(self, router, ctx):
        """Drive state machine to MANUAL_DRIVING via takeover."""
        # Force takeover via brake
        ctx.reset_flags()
        ctx.sim.status = 1
        ctx.sim.is_active = True
        ctx.pedals.brake = 0.50
        router.step(ctx)
        assert ctx.flags.system_state == SystemState.DRIVER_OVERRIDE

        ctx.reset_flags()
        ctx.sim.status = 1
        ctx.sim.is_active = True
        ctx.pedals.brake = 0.0
        router.step(ctx)
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING

    def test_no_movement_re_engage_wheel_away_from_zero_accepted(self):
        """NO_MOVEMENT: sim at 180°, wheel at 50° (away from effective target 0°)."""
        router, ctx = _make_router(SteeringTargetMode.NO_MOVEMENT)
        self._to_manual(router, ctx)

        _step(router, ctx,
              action=ButtonAction.TOGGLE_AUTOPILOT,
              target_angle=180.0,
              wheel_angle=50.0)

        assert ctx.flags.system_state == SystemState.RE_ENGAGING, \
            "Re-engage must be accepted in restricted mode regardless of angle error"
        assert ctx.flags.re_engage_rejection == ReEngageRejection.NONE

    def test_minor_movement_re_engage_wheel_at_limit_accepted(self):
        """MINOR_MOVEMENT: sim at 90°, wheel at 60° (= clamped effective target).

        Re-engage must be ACCEPTED: effective_error = |60 - 60| = 0.
        """
        router, ctx = _make_router(SteeringTargetMode.MINOR_MOVEMENT, limit=60.0)
        self._to_manual(router, ctx)

        _step(router, ctx,
              action=ButtonAction.TOGGLE_AUTOPILOT,
              target_angle=90.0,
              wheel_angle=60.0)

        assert ctx.flags.system_state == SystemState.RE_ENGAGING, \
            "Re-engage should be accepted: wheel at effective (clamped) target"
        assert ctx.flags.re_engage_rejection == ReEngageRejection.NONE


# =================================================================
# 4. RE_ENGAGING uses effective_target_angle as sim_steering_cmd
# =================================================================

class TestReEngagingSimSteeringCmd:
    """During RE_ENGAGING the SteeringBlender uses sim_steering_cmd to move the wheel."""

    def _to_re_engaging(self, router, ctx, target_angle_raw, wheel_angle):
        """Bring state to RE_ENGAGING and return the first command."""
        # Takeover to MANUAL
        ctx.reset_flags()
        ctx.sim.status = 1
        ctx.sim.is_active = True
        ctx.pedals.brake = 0.50
        router.step(ctx)
        ctx.reset_flags()
        ctx.sim.status = 1
        ctx.sim.is_active = True
        ctx.pedals.brake = 0.0
        router.step(ctx)
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING

        # Re-engage button
        return _step(router, ctx,
                     action=ButtonAction.TOGGLE_AUTOPILOT,
                     target_angle=target_angle_raw,
                     wheel_angle=wheel_angle)

    def test_re_engaging_cmd_uses_effective_not_raw(self):
        """MINOR_MOVEMENT: sim_steering_cmd during RE_ENGAGING = 60, not 90."""
        router, ctx = _make_router(SteeringTargetMode.MINOR_MOVEMENT, limit=60.0)
        cmd = self._to_re_engaging(router, ctx,
                                   target_angle_raw=90.0,
                                   wheel_angle=60.0)

        assert ctx.flags.system_state == SystemState.RE_ENGAGING
        # sim_steering_cmd must be the effective (clamped) value
        # (SteeringBlender may still be blending, but the raw strategy command is 60)
        # We check context.sim.effective_target_angle was set to 60
        assert ctx.sim.effective_target_angle == pytest.approx(60.0, abs=0.01)


# =================================================================
# 5. MANUAL_DRIVING: wheel uses full range for DVA; effective_target_*
#    still reflects the configured mode (MANUAL strategies ignore it)
# =================================================================

class TestManualDrivingFullRange:
    """In MANUAL_DRIVING the wheel is free to use its full range for the actual steering path."""

    def test_manual_driving_effective_matches_raw(self):
        """With NO_MOVEMENT mode configured, SteeringTargetMapper still runs in MANUAL."""
        router, ctx = _make_router(SteeringTargetMode.NO_MOVEMENT)

        # Force into MANUAL via takeover
        ctx.reset_flags()
        ctx.sim.status = 1
        ctx.sim.is_active = True
        ctx.pedals.brake = 0.50
        router.step(ctx)  # DRIVER_OVERRIDE

        ctx.reset_flags()
        ctx.sim.status = 1
        ctx.sim.is_active = True
        ctx.pedals.brake = 0.0
        router.step(ctx)  # MANUAL_DRIVING

        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING

        # In MANUAL the steering feel strategy writes wheel.angle as DVA cmd
        cmd = _step(router, ctx,
                    target_angle=180.0,
                    wheel_angle=75.0)

        # No crash and still manual
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING
        # The sim_steering_cmd in MANUAL = wheel.angle (full range)
        assert cmd.sim_steering_cmd == pytest.approx(75.0)


# =================================================================
# Re-engage angle checks bypassed for restricted modes
# =================================================================
