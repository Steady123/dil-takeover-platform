"""Re-engage state-machine, disengage, and centering tests."""
from tests.domain._re_engage_shared import (
    _TEST_ACTION_MAP,
    ButtonAction,
    ControlLoopContext,
    PidAngleController,
    PIDConfig,
    ReEngageConfig,
    ReEngageRejection,
    ScheduledSteeringFeelConfig,
    ScheduledSteeringFeelModel,
    StateDwellConfig,
    StateMachine,
    StateMachineConfig,
    SteeringOrchestrator,
    SteeringTargetMode,
    SystemState,
    ThresholdTakeoverModel,
    _run_cycle,
    pytest,
)


class TestStateMachineReEngage:
    """Direkte Unit-Tests der StateMachine Re-Engage Logik."""

    def test_emergency_stop_during_re_engaging(self):
        """EMERGENCY_STOP waehrend RE_ENGAGING -> FAULT."""
        sm = StateMachine(StateMachineConfig(
            target_mode=SteeringTargetMode.FULL_RANGE,
            post_init_state=SystemState.AUTOMATED_DRIVING,
            re_engage=ReEngageConfig(validation_cycles=10),
        ))
        sm.current_state = SystemState.RE_ENGAGING

        ctx = ControlLoopContext()
        ctx.sim.status = 1
        ctx.sim.is_active = True
        ctx.flags.requested_action = ButtonAction.EMERGENCY_STOP
        sm.update(ctx)

        assert ctx.flags.system_state == SystemState.FAULT

    def test_zero_validation_cycles_instant_engage(self):
        """0 Validierungszyklen -> sofort AUTOMATED nach Eintritt."""
        sm = StateMachine(StateMachineConfig(
            target_mode=SteeringTargetMode.FULL_RANGE,
            post_init_state=SystemState.AUTOMATED_DRIVING,
            re_engage=ReEngageConfig(
                validation_cycles=0,
                max_angle_error_deg=90.0,
                release_check_cycles=0,  # instant engage needs no release check
            ),
        ))
        sm.current_state = SystemState.MANUAL_DRIVING

        ctx = ControlLoopContext()
        ctx.sim.status = 1
        ctx.sim.is_active = True
        ctx.flags.requested_action = ButtonAction.TOGGLE_AUTOPILOT
        sm.update(ctx)

        assert ctx.flags.system_state == SystemState.RE_ENGAGING

        # Naechster Zyklus: Sofort AUTOMATED (0 Zyklen = sofort fertig)
        ctx.flags.requested_action = ButtonAction.NONE
        sm.update(ctx)

        assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING


# =================================================================
# Disengage: AUTOMATED -> MANUAL via Toggle-Button
# =================================================================

class TestDisengageAutopilot:
    """Toggle-Button im AUTOMATED_DRIVING: Sanfter Uebergang zu MANUAL."""

    @staticmethod
    def _make_automated_router():
        """Erzeugt einen Router der bereits in AUTOMATED_DRIVING ist."""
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
                release_check_cycles=0,  # validation timing only
            ),
            button_action_map=_TEST_ACTION_MAP,
        )
        context = ControlLoopContext()

        # Einpendeln in AUTOMATED
        for _ in range(3):
            context.reset_flags()
            context.sim.status = 1
            context.sim.is_active = True
            router.step(context)

        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING
        return router, context

    def test_disengage_from_automated(self):
        """Toggle-Button in AUTOMATED -> DRIVER_OVERRIDE -> MANUAL."""
        router, context = self._make_automated_router()

        # Button druecken -> DRIVER_OVERRIDE
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0, target_angle=0.0)
        assert context.flags.system_state == SystemState.DRIVER_OVERRIDE

        # Naechster Zyklus ohne Button -> MANUAL
        _run_cycle(router, context,
                   wheel_angle=0.0, target_angle=0.0)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING

    def test_disengage_ignored_in_manual(self):
        """Toggle-Button in MANUAL ohne Sim -> bleibt MANUAL (kein Re-Engage)."""
        router, context = self._make_automated_router()

        # Erst zu MANUAL bringen
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT)
        _run_cycle(router, context)  # -> MANUAL
        assert context.flags.system_state == SystemState.MANUAL_DRIVING

        # Sim deaktivieren damit Re-Engage fehlschlaegt
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   sim_active=False, sim_status=1)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING

    def test_disengage_ignored_in_override(self):
        """Toggle-Button in DRIVER_OVERRIDE hat keinen Disengage-Effekt."""
        router, context = self._make_automated_router()

        # Physischer Takeover -> OVERRIDE
        _run_cycle(router, context, brake=0.50)
        assert context.flags.system_state == SystemState.DRIVER_OVERRIDE

        # Naechster Zyklus: Detektor inaktiv in OVERRIDE
        # -> Ebene 2: takeover_detected=False -> MANUAL_DRIVING
        # -> Button wird nicht mehr ausgewertet (1 Wechsel pro update)
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   brake=0.50)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING

    def test_toggle_full_cycle(self):
        """Vollstaendiger Toggle-Zyklus: AUTOMATED -> MANUAL -> AUTOMATED."""
        router, context = self._make_automated_router()

        # 1. Disengage: AUTOMATED -> OVERRIDE -> MANUAL
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT)
        assert context.flags.system_state == SystemState.DRIVER_OVERRIDE

        _run_cycle(router, context)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING

        # 2. Re-Engage: MANUAL -> RE_ENGAGING -> AUTOMATED
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0, target_angle=0.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING

        for _ in range(5):
            _run_cycle(router, context,
                       wheel_angle=0.0, target_angle=0.0)

        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING

    def test_disengage_triggers_torque_blending(self):
        """Disengage geht ueber DRIVER_OVERRIDE -> TorqueBlender blendet."""
        router, context = self._make_automated_router()

        # Button -> DRIVER_OVERRIDE (gleiche Transition wie Takeover)
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT)

        # TorqueBlender erkennt Transition AUTOMATED -> DRIVER_OVERRIDE
        # und blendet. Wir pruefen indirekt: State ist OVERRIDE.
        assert context.flags.system_state == SystemState.DRIVER_OVERRIDE


# =================================================================
# Center-Proximity Check (SDL2_WHEEL_NOT_CENTERED)
# =================================================================

class TestReEngageCenterCheck:
    """Entry-gate: HW wheel must be within ±max_wheel_center_deviation_deg."""

    @pytest.fixture
    def center_router(self):
        """Router in MANUAL_DRIVING with center deviation limit of 45 deg."""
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
            re_engage=ReEngageConfig(
                validation_cycles=5,
                max_angle_error_deg=180.0,   # large, so only center check fires
                max_wheel_center_deviation_deg=45.0,
                grace_cycles=0,
            ),
            dwell=StateDwellConfig(
                min_override_dwell_cycles=0,
                min_manual_dwell_cycles=0,
            ),
            button_action_map=_TEST_ACTION_MAP,
        )
        context = ControlLoopContext()

        # Drive to AUTOMATED_DRIVING
        for _ in range(3):
            context.reset_flags()
            context.sim.status = 1
            context.sim.is_active = True
            router.step(context)
        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING

        # Hard takeover -> OVERRIDE -> MANUAL
        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.brake = 0.50
        router.step(context)
        assert context.flags.system_state == SystemState.DRIVER_OVERRIDE

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.brake = 0.0
        router.step(context)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING

        return router, context

    def test_wheel_at_center_accepted(self, center_router):
        """Wheel at 0 deg -> accepted."""
        router, context = center_router
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING
        assert context.flags.re_engage_rejection == ReEngageRejection.NONE

    def test_wheel_just_within_limit_accepted(self, center_router):
        """Wheel exactly at 45.0 deg -> accepted (boundary inclusive)."""
        router, context = center_router
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=45.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING

    def test_wheel_just_over_limit_rejected(self, center_router):
        """Wheel at 45.1 deg (just above limit) -> rejected."""
        router, context = center_router
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=45.1)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING
        assert context.flags.re_engage_rejection == ReEngageRejection.SDL2_WHEEL_NOT_CENTERED

    def test_wheel_far_positive_rejected(self, center_router):
        """Wheel far to the left (positive) -> rejected."""
        router, context = center_router
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=120.0)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING
        assert context.flags.re_engage_rejection == ReEngageRejection.SDL2_WHEEL_NOT_CENTERED

    def test_wheel_negative_just_within_limit_accepted(self, center_router):
        """Wheel at -45.0 deg -> accepted (symmetric, negative side)."""
        router, context = center_router
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=-45.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING

    def test_wheel_negative_just_over_limit_rejected(self, center_router):
        """Wheel at -45.1 deg -> rejected."""
        router, context = center_router
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=-45.1)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING
        assert context.flags.re_engage_rejection == ReEngageRejection.SDL2_WHEEL_NOT_CENTERED

    def test_center_check_not_an_abort_condition(self, center_router):
        """Center check is entry-gate only: drifting during RE_ENGAGING does not abort."""
        router, context = center_router

        # Enter RE_ENGAGING with wheel at center
        _run_cycle(router, context,
                   action=ButtonAction.TOGGLE_AUTOPILOT,
                   wheel_angle=0.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING

        # Wheel drifts beyond center limit during validation (does NOT abort)
        _run_cycle(router, context, wheel_angle=50.0, target_angle=50.0)
        assert context.flags.system_state == SystemState.RE_ENGAGING
