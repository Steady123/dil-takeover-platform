"""Release-check phase at the end of RE_ENGAGING.

CarMaker reads and writes the same quantity ``DM.Steer.Ang``. While the
steering DVA write is active, the simulator target only echoes our own
command, so the real IPGDriver demand becomes visible only after the write
is released. The release-check phase releases the steering command for
``release_check_cycles`` cycles at the end of RE_ENGAGING and aborts to
MANUAL_DRIVING when the wheel is too far from the now visible target.
"""
from __future__ import annotations

from config.run_profile import ReEngageConfig, StateDwellConfig
from config.run_profile.algorithm_configs import PIDConfig, ScheduledSteeringFeelConfig
from config.run_profile.backends import SteeringTargetMode
from config.run_profile.orchestration_configs import OrchestratorConfig
from core.context import ControlLoopContext
from core.enums import ButtonAction, ReEngageRejection, SystemState
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel
from domain.orchestration.state_machine import StateMachine, StateMachineConfig
from domain.orchestration.steering_orchestrator import SteeringOrchestrator

_VALIDATION = 5
_RELEASE = 3


def _make_sm(
    *,
    release_check_cycles: int = _RELEASE,
    target_mode: SteeringTargetMode = SteeringTargetMode.FULL_RANGE,
) -> StateMachine:
    """StateMachine with a long grace period, so only the release check can abort."""
    return StateMachine(
        StateMachineConfig(
            target_mode=target_mode,
            post_init_state=SystemState.AUTOMATED_DRIVING,
            re_engage=ReEngageConfig(
                validation_cycles=_VALIDATION,
                max_angle_error_deg=45.0,
                max_wheel_center_deviation_deg=45.0,
                grace_cycles=100,
                release_check_cycles=release_check_cycles,
            ),
            dwell=StateDwellConfig(min_override_dwell_cycles=0, min_manual_dwell_cycles=0),
        )
    )


def _step(
    sm: StateMachine,
    ctx: ControlLoopContext,
    *,
    wheel: float = 0.0,
    target: float = 0.0,
    action: ButtonAction = ButtonAction.NONE,
) -> SystemState:
    """Run one state-machine cycle with the wheel and simulator target in deg."""
    ctx.reset_flags()
    ctx.sim.status = 1
    ctx.sim.is_active = True
    ctx.wheel.angle = wheel
    ctx.sim.target_angle = target
    ctx.flags.requested_action = action
    sm.update(ctx)
    return sm.current_state


def _enter_re_engaging(sm: StateMachine, ctx: ControlLoopContext, wheel: float = 20.0) -> None:
    """INIT -> AUTO -> OVERRIDE -> MANUAL -> RE_ENGAGING, the target echoing the wheel."""
    _step(sm, ctx)
    _step(sm, ctx, action=ButtonAction.TOGGLE_AUTOPILOT)
    _step(sm, ctx)
    assert sm.current_state == SystemState.MANUAL_DRIVING
    _step(sm, ctx, wheel=wheel, target=wheel, action=ButtonAction.TOGGLE_AUTOPILOT)
    assert sm.current_state == SystemState.RE_ENGAGING


class TestReleaseCheckTiming:

    def test_steering_stays_written_during_validation(self):
        sm, ctx = _make_sm(), ControlLoopContext()
        _enter_re_engaging(sm, ctx)
        assert sm.re_engage_steering_released is False

        for _ in range(_VALIDATION - 1):
            assert _step(sm, ctx, wheel=20.0, target=20.0) == SystemState.RE_ENGAGING
            assert sm.re_engage_steering_released is False

    def test_release_starts_when_validation_completes(self):
        sm, ctx = _make_sm(), ControlLoopContext()
        _enter_re_engaging(sm, ctx)

        for _ in range(_VALIDATION):
            _step(sm, ctx, wheel=20.0, target=20.0)

        assert sm.current_state == SystemState.RE_ENGAGING
        assert sm.re_engage_steering_released is True

    def test_automated_after_validation_plus_release_cycles(self):
        sm, ctx = _make_sm(), ControlLoopContext()
        _enter_re_engaging(sm, ctx)

        for _ in range(_VALIDATION + _RELEASE - 1):
            assert _step(sm, ctx, wheel=20.0, target=20.0) == SystemState.RE_ENGAGING
        assert _step(sm, ctx, wheel=20.0, target=20.0) == SystemState.AUTOMATED_DRIVING
        assert sm.re_engage_steering_released is False
        assert ctx.flags.re_engage_progress == 1.0

    def test_progress_rises_monotonically_and_completes_only_on_automated(self):
        sm, ctx = _make_sm(), ControlLoopContext()
        _enter_re_engaging(sm, ctx)

        progress = []
        while _step(sm, ctx, wheel=20.0, target=20.0) == SystemState.RE_ENGAGING:
            progress.append(ctx.flags.re_engage_progress)

        assert len(progress) == _VALIDATION + _RELEASE - 1
        assert progress == sorted(progress)
        assert max(progress) < 1.0
        assert ctx.flags.re_engage_progress == 1.0

    def test_zero_release_cycles_keeps_legacy_timing(self):
        sm, ctx = _make_sm(release_check_cycles=0), ControlLoopContext()
        _enter_re_engaging(sm, ctx)

        for _ in range(_VALIDATION - 1):
            _step(sm, ctx, wheel=20.0, target=20.0)
            assert sm.re_engage_steering_released is False
        assert _step(sm, ctx, wheel=20.0, target=20.0) == SystemState.AUTOMATED_DRIVING

    def test_restricted_modes_skip_release_phase(self):
        sm, ctx = _make_sm(target_mode=SteeringTargetMode.NO_MOVEMENT), ControlLoopContext()
        _enter_re_engaging(sm, ctx)

        for _ in range(_VALIDATION - 1):
            _step(sm, ctx, wheel=20.0, target=20.0)
            assert sm.re_engage_steering_released is False
        assert _step(sm, ctx, wheel=20.0, target=20.0) == SystemState.AUTOMATED_DRIVING


class TestReleaseCheckAbort:

    def _enter_release_phase(self, sm: StateMachine, ctx: ControlLoopContext) -> None:
        _enter_re_engaging(sm, ctx, wheel=20.0)
        for _ in range(_VALIDATION):
            _step(sm, ctx, wheel=20.0, target=20.0)
        assert sm.re_engage_steering_released is True

    def test_far_target_after_release_aborts_despite_grace(self):
        """IPGDriver demand 140 deg away from the wheel -> back to MANUAL_DRIVING."""
        sm, ctx = _make_sm(), ControlLoopContext()
        self._enter_release_phase(sm, ctx)

        state = _step(sm, ctx, wheel=20.0, target=-120.0)

        assert state == SystemState.MANUAL_DRIVING
        assert ctx.flags.re_engage_rejection == ReEngageRejection.ANGLE_TOO_LARGE
        assert ctx.flags.re_engage_progress == 0.0
        assert sm.re_engage_steering_released is False

    def test_far_target_on_last_release_cycle_still_aborts(self):
        sm, ctx = _make_sm(), ControlLoopContext()
        self._enter_release_phase(sm, ctx)
        for _ in range(_RELEASE - 1):
            _step(sm, ctx, wheel=20.0, target=20.0)

        assert _step(sm, ctx, wheel=20.0, target=-120.0) == SystemState.MANUAL_DRIVING

    def test_target_within_limit_after_release_completes(self):
        sm, ctx = _make_sm(), ControlLoopContext()
        self._enter_release_phase(sm, ctx)

        for _ in range(_RELEASE - 1):
            assert _step(sm, ctx, wheel=20.0, target=-10.0) == SystemState.RE_ENGAGING
        assert _step(sm, ctx, wheel=20.0, target=-10.0) == SystemState.AUTOMATED_DRIVING

    def test_far_target_before_release_stays_grace_protected(self):
        """Before the release the target is only an echo; grace semantics are unchanged."""
        sm, ctx = _make_sm(), ControlLoopContext()
        _enter_re_engaging(sm, ctx, wheel=20.0)

        for _ in range(_VALIDATION - 1):
            assert _step(sm, ctx, wheel=20.0, target=-120.0) == SystemState.RE_ENGAGING

    def test_restricted_modes_do_not_angle_check(self):
        sm, ctx = _make_sm(target_mode=SteeringTargetMode.NO_MOVEMENT), ControlLoopContext()
        _enter_re_engaging(sm, ctx, wheel=20.0)

        for _ in range(_VALIDATION - 1):
            _step(sm, ctx, wheel=20.0, target=-120.0)
        assert _step(sm, ctx, wheel=20.0, target=-120.0) == SystemState.AUTOMATED_DRIVING


# =================================================================
# Orchestrator: the steering command is released during the phase
# =================================================================

_BTN_TOGGLE = 99


def _build_router(release_check_cycles: int = _RELEASE) -> SteeringOrchestrator:
    return SteeringOrchestrator(
        takeover_strategy=None,
        auto_control_strategy=PidAngleController(cfg=PIDConfig()),
        steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
        re_engage=ReEngageConfig(
            validation_cycles=_VALIDATION,
            grace_cycles=100,
            release_check_cycles=release_check_cycles,
        ),
        dwell=StateDwellConfig(min_override_dwell_cycles=0, min_manual_dwell_cycles=0),
        orchestrator=OrchestratorConfig(target_mode=SteeringTargetMode.FULL_RANGE),
        button_action_map={_BTN_TOGGLE: ButtonAction.TOGGLE_AUTOPILOT},
    )


def _router_step(router: SteeringOrchestrator, ctx: ControlLoopContext, *, press: bool = False):
    ctx.reset_flags()
    ctx.sim.status = 1
    ctx.sim.is_active = True
    ctx.wheel.angle = 20.0
    ctx.sim.target_angle = 20.0
    ctx.sim.effective_target_angle = 20.0
    ctx.buttons.states = {_BTN_TOGGLE: True} if press else {}
    return router.step(ctx)


def _router_to_re_engaging(router: SteeringOrchestrator, ctx: ControlLoopContext) -> None:
    _router_step(router, ctx)
    _router_step(router, ctx, press=True)
    _router_step(router, ctx)
    _router_step(router, ctx)
    assert ctx.flags.system_state == SystemState.MANUAL_DRIVING
    _router_step(router, ctx, press=True)
    assert ctx.flags.system_state == SystemState.RE_ENGAGING


def test_orchestrator_writes_steering_until_release_then_stops():
    router, ctx = _build_router(), ControlLoopContext()
    _router_to_re_engaging(router, ctx)

    written = [_router_step(router, ctx).sim_steering_cmd for _ in range(_VALIDATION - 1)]
    released = [_router_step(router, ctx).sim_steering_cmd for _ in range(_RELEASE)]

    assert all(cmd is not None for cmd in written)
    assert all(cmd is None for cmd in released)
    assert ctx.flags.system_state == SystemState.RE_ENGAGING
    _router_step(router, ctx)
    assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING


def test_default_config_enables_release_check():
    assert ReEngageConfig().release_check_cycles == 20
