"""Restricted-mode bypass and spurious-abort steering target-mode tests."""
from tests.domain._steering_target_mode_shared import (
    _TEST_ACTION_MAP,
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
)


class TestReEngageAngleBypassRestrictedMode:
    """Re-engage angle checks bypassed for restricted target modes."""

    def _to_manual(self, router, ctx):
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

    def test_no_movement_entry_accepted_any_wheel_angle(self):
        """NO_MOVEMENT: driver presses re-engage from 180° while effective target is 0°.

        Entry must succeed — angle check is bypassed.
        """
        router, ctx = _make_router(SteeringTargetMode.NO_MOVEMENT)
        self._to_manual(router, ctx)

        _step(router, ctx,
              action=ButtonAction.TOGGLE_AUTOPILOT,
              target_angle=180.0,
              wheel_angle=180.0)

        assert ctx.flags.system_state == SystemState.RE_ENGAGING
        assert ctx.flags.re_engage_rejection == ReEngageRejection.NONE

    def test_no_movement_abort_angle_too_large_not_triggered(self):
        """NO_MOVEMENT: during RE_ENGAGING the wheel is still far from effective target (0°)."""
        router, ctx = _make_router(SteeringTargetMode.NO_MOVEMENT)
        self._to_manual(router, ctx)

        # Start re-engage with large angle error
        _step(router, ctx,
              action=ButtonAction.TOGGLE_AUTOPILOT,
              target_angle=180.0,
              wheel_angle=180.0)
        assert ctx.flags.system_state == SystemState.RE_ENGAGING

        # Subsequent cycles with wheel still far from 0° must not cause
        # ANGLE_TOO_LARGE abort.
        for _ in range(5):
            _step(router, ctx,
                  target_angle=180.0,
                  wheel_angle=180.0)

        assert ctx.flags.re_engage_rejection != ReEngageRejection.ANGLE_TOO_LARGE

    def test_full_range_entry_angle_check_still_active(self):
        """FULL_RANGE: angle check must still reject entry when error is too large."""
        router, ctx = _make_router(SteeringTargetMode.FULL_RANGE)
        self._to_manual(router, ctx)

        _step(router, ctx,
              action=ButtonAction.TOGGLE_AUTOPILOT,
              target_angle=0.0,
              wheel_angle=60.0)   # 60° > default 45° threshold

        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING
        assert ctx.flags.re_engage_rejection == ReEngageRejection.ANGLE_TOO_LARGE

    def test_full_range_abort_angle_check_still_active(self):
        """FULL_RANGE: ANGLE_TOO_LARGE abort must still fire on angle drift.

        Triggered during RE_ENGAGING validation (after grace period).
        """
        # Use grace_cycles=0 so the abort check is active immediately.
        detector = ThresholdTakeoverModel(
            startup_grace_cycles=0,
            max_angle_error_abs_deg=9999.0,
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
            re_engage=ReEngageConfig(
                validation_cycles=10,
                max_angle_error_deg=45.0,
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
        ctx = ControlLoopContext()

        # Warm up to AUTOMATED
        for _ in range(3):
            ctx.reset_flags()
            ctx.sim.status = 1
            ctx.sim.is_active = True
            router.step(ctx)

        # Force to MANUAL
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

        # Start RE_ENGAGING with small error (accepted)
        _step(router, ctx,
              action=ButtonAction.TOGGLE_AUTOPILOT,
              target_angle=0.0, wheel_angle=0.0)
        assert ctx.flags.system_state == SystemState.RE_ENGAGING

        # Angle suddenly drifts beyond threshold (grace=0 -> abort active immediately)
        _step(router, ctx,
              target_angle=0.0, wheel_angle=50.0)

        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING
        assert ctx.flags.re_engage_rejection == ReEngageRejection.ANGLE_TOO_LARGE


# =================================================================
# Trajectory runs before detection so RE_ENGAGING
#    must not be aborted by a spurious ABS_ANGLE trigger in restricted modes
# =================================================================

class TestNoSpuriousAbortRestrictedModeReEngage:
    """The setpoint trajectory must be applied before takeover detection."""

    def _make_strict_router(
        self,
        mode: SteeringTargetMode,
        limit: float = 60.0,
        grace_cycles: int = 5,
        validation_cycles: int = 5,
    ) -> tuple[SteeringOrchestrator, ControlLoopContext]:
        """Router with tight angle thresholds to expose spurious ABS_ANGLE."""
        detector = ThresholdTakeoverModel(
            startup_grace_cycles=0,
            max_angle_error_abs_deg=15.0,   # tight: exceeded by any wheel/target gap > 15°
            max_angle_error_deg=20.0,
            max_vel_error_deg_s=9999.0,
            hard_enter_cycles=3,
            hard_exit_cycles=10,
            soft_enter_cycles=1,
            soft_exit_cycles=1,
        )
        router = SteeringOrchestrator(
            takeover_strategy=detector,
            auto_control_strategy=PidAngleController(cfg=PIDConfig()),
            steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
            re_engage=ReEngageConfig(
                validation_cycles=validation_cycles,
                max_angle_error_deg=9999.0,
                grace_cycles=grace_cycles,
            ),
            dwell=StateDwellConfig(
                min_override_dwell_cycles=1,
                min_manual_dwell_cycles=1,
            ),
            orchestrator=OrchestratorConfig(
                target_mode=mode,
                target_angle_limit_deg=limit,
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
        return router, ctx

    def _to_manual(self, router, ctx):
        """Drive to MANUAL_DRIVING via takeover."""
        for _ in range(3):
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

    def test_no_movement_re_engage_not_aborted_by_spurious_abs_angle(self):
        """NO_MOVEMENT: wheel at 30°, effective target = 0°, ABS threshold 15°."""
        router, ctx = self._make_strict_router(
            SteeringTargetMode.NO_MOVEMENT,
            grace_cycles=5,
            validation_cycles=5,
        )
        self._to_manual(router, ctx)

        # RE_ENGAGING button press; wheel held 30° from effective target (0°).
        _step(router, ctx,
              action=ButtonAction.TOGGLE_AUTOPILOT,
              target_angle=0.0,
              wheel_angle=30.0)
        assert ctx.flags.system_state == SystemState.RE_ENGAGING

        # Run exactly grace+validation cycles (max(grace,validation)=5 here).
        # If ABS_ANGLE fires and aborts RE_ENGAGING, the state would be
        # MANUAL_DRIVING, not AUTOMATED_DRIVING.
        for _ in range(5):
            _step(router, ctx, target_angle=0.0, wheel_angle=30.0)

        assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING, (
            "RE_ENGAGING must not be aborted by a spurious ABS_ANGLE false-positive; "
            f"got {ctx.flags.system_state}, rejection={ctx.flags.re_engage_rejection}"
        )

    def test_minor_movement_re_engage_not_aborted_by_spurious_abs_angle(self):
        """MINOR_MOVEMENT (limit=60°): sim at 90°, effective ≈ 54°, wheel at 0°."""
        router, ctx = self._make_strict_router(
            SteeringTargetMode.MINOR_MOVEMENT,
            limit=60.0,
            grace_cycles=5,
            validation_cycles=5,
        )
        self._to_manual(router, ctx)

        _step(router, ctx,
              action=ButtonAction.TOGGLE_AUTOPILOT,
              target_angle=90.0,
              wheel_angle=0.0)
        assert ctx.flags.system_state == SystemState.RE_ENGAGING

        for _ in range(5):
            _step(router, ctx, target_angle=90.0, wheel_angle=0.0)

        assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING, (
            "MINOR_MOVEMENT RE_ENGAGING must not be aborted by spurious ABS_ANGLE; "
            f"got {ctx.flags.system_state}, rejection={ctx.flags.re_engage_rejection}"
        )
