"""State-machine tests for post-init, pause transitions, and dwell gates."""
from __future__ import annotations

import pytest

from config.run_profile import ReEngageConfig, StateDwellConfig
from config.run_profile.algorithm_configs import (
    PIDConfig,
    ScheduledSteeringFeelConfig,
    ThresholdDetectorConfig,
)
from config.run_profile.backends import SteeringTargetMode
from config.run_profile.orchestration_configs import OrchestratorConfig
from core.context import ControlLoopContext
from core.enums import ButtonAction, CarMakerSimStatus, ReEngageRejection, SystemState
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel
from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel
from domain.orchestration.state_machine import StateMachine, StateMachineConfig
from domain.orchestration.steering_orchestrator import SteeringOrchestrator

_BTN_TOGGLE = 99
_TEST_ACTION_MAP = {_BTN_TOGGLE: ButtonAction.TOGGLE_AUTOPILOT}

# Single-cycle debounce for compact dwell-gate tests.
_SINGLE_CYCLE_DEBOUNCE = {
    "hard_enter_cycles": 1,
    "hard_exit_cycles": 1,
    "soft_enter_cycles": 1,
    "soft_exit_cycles": 1,
}


def _make_machine() -> StateMachine:
    """Create a default StateMachine for the pause-behaviour tests."""
    return StateMachine(
        StateMachineConfig(
            target_mode=SteeringTargetMode.FULL_RANGE,
            post_init_state=SystemState.AUTOMATED_DRIVING,
        )
    )


def _drive_to_state(machine: StateMachine, ctx: ControlLoopContext, target: SystemState) -> None:
    """Cycle ``machine`` until it reaches ``target`` (sanity bound)."""
    for _ in range(20):
        machine.update(ctx)
        if machine.current_state is target:
            return
    raise AssertionError(f"never reached {target}, last={machine.current_state}")


def _make_sm(post_init_state: SystemState = SystemState.AUTOMATED_DRIVING) -> StateMachine:
    """Create a bare StateMachine with the given post_init_state."""
    return StateMachine(
        StateMachineConfig(
            target_mode=SteeringTargetMode.FULL_RANGE,
            post_init_state=post_init_state,
            re_engage=ReEngageConfig(validation_cycles=5, grace_cycles=0),
            dwell=StateDwellConfig(min_override_dwell_cycles=0, min_manual_dwell_cycles=0),
        )
    )


def _step_sim_ready(sm: StateMachine, ctx: ControlLoopContext) -> None:
    """Run one cycle with the simulator ready (status = RUNNING / 1)."""
    ctx.reset_flags()
    ctx.sim.status = 1  # CarMakerSimStatus.RUNNING >= INIT_DONE
    ctx.sim.is_active = True
    sm.update(ctx)


def _step_sim_idle(sm: StateMachine, ctx: ControlLoopContext) -> None:
    """Run one cycle with the simulator not yet ready (status = IDLE / -2)."""
    ctx.reset_flags()
    ctx.sim.status = -2  # CarMakerSimStatus.IDLE
    ctx.sim.is_active = False
    sm.update(ctx)


def _build_router(min_override_dwell: int = 0, min_manual_dwell: int = 0) -> SteeringOrchestrator:
    """Erzeuge einen Router mit konfigurierbaren Dwell Gates."""
    return SteeringOrchestrator(
        takeover_strategy=ThresholdTakeoverModel(cfg=ThresholdDetectorConfig(
            startup_grace_cycles=0,
            max_angle_error_abs_deg=90.0,
            **_SINGLE_CYCLE_DEBOUNCE,
        )),
        auto_control_strategy=PidAngleController(cfg=PIDConfig()),
        steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
        re_engage=ReEngageConfig(
            validation_cycles=5,
            max_angle_error_deg=45.0,
            grace_cycles=0,
        ),
        dwell=StateDwellConfig(
            min_override_dwell_cycles=min_override_dwell,
            min_manual_dwell_cycles=min_manual_dwell,
        ),
        button_action_map=_TEST_ACTION_MAP,
    )


def _settle_to_automated(router: SteeringOrchestrator, context: ControlLoopContext) -> None:
    """Pendelt den Router in AUTOMATED_DRIVING ein."""
    for _ in range(3):
        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        router.step(context)
    assert context.flags.system_state == SystemState.AUTOMATED_DRIVING


def _step(router: SteeringOrchestrator, context: ControlLoopContext, **overrides) -> None:
    """Ein Zyklus mit definierten Inputs."""
    context.reset_flags()
    context.sim.status = overrides.get("sim_status", 1)
    context.sim.is_active = overrides.get("sim_active", True)
    context.pedals.brake = overrides.get("brake", 0.0)
    context.pedals.accelerator = overrides.get("accel", 0.0)
    action = overrides.get("action", ButtonAction.NONE)
    if action == ButtonAction.TOGGLE_AUTOPILOT:
        context.buttons.states[_BTN_TOGGLE] = True
    router.step(context)


class TestPausedState:
    """Unit tests verifying the CarMaker-pause behaviour after removal of PAUSED."""

    def test_pause_from_automated_falls_to_idle(self) -> None:
        """CarMaker pause while AUTOMATED_DRIVING -> IDLE."""
        machine = _make_machine()
        ctx = ControlLoopContext()
        ctx.sim.status = CarMakerSimStatus.RUNNING.value
        _drive_to_state(machine, ctx, SystemState.AUTOMATED_DRIVING)

        ctx.sim.status = CarMakerSimStatus.PAUSED.value
        machine.update(ctx)

        assert machine.current_state is SystemState.IDLE
        assert ctx.flags.system_state is SystemState.IDLE

    def test_resume_from_idle_returns_to_automated(self) -> None:
        """After pause-induced IDLE, simulator resume -> AUTOMATED_DRIVING automatically."""
        machine = _make_machine()
        ctx = ControlLoopContext()
        ctx.sim.status = CarMakerSimStatus.RUNNING.value
        _drive_to_state(machine, ctx, SystemState.AUTOMATED_DRIVING)

        ctx.sim.status = CarMakerSimStatus.PAUSED.value
        machine.update(ctx)
        assert machine.current_state is SystemState.IDLE

        ctx.sim.status = CarMakerSimStatus.RUNNING.value
        machine.update(ctx)
        assert machine.current_state is SystemState.AUTOMATED_DRIVING

    def test_pause_from_manual_also_falls_to_idle(self) -> None:
        """CarMaker pause while in MANUAL_DRIVING also falls back to IDLE."""
        machine = _make_machine()
        ctx = ControlLoopContext()
        machine.current_state = SystemState.MANUAL_DRIVING
        ctx.sim.status = CarMakerSimStatus.PAUSED.value

        machine.update(ctx)

        assert machine.current_state is SystemState.IDLE


class TestPostInitState:
    """Tests for the configurable post-INIT state."""

    def test_default_enters_automated(self) -> None:
        sm = _make_sm()
        ctx = ControlLoopContext()
        _step_sim_ready(sm, ctx)
        assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING

    def test_default_starts_in_init(self) -> None:
        sm = _make_sm()
        assert sm.current_state == SystemState.INIT

    def test_explicit_automated_enters_automated(self) -> None:
        sm = _make_sm(post_init_state=SystemState.AUTOMATED_DRIVING)
        ctx = ControlLoopContext()
        _step_sim_ready(sm, ctx)
        assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING

    def test_manual_on_first_sim_ready(self) -> None:
        sm = _make_sm(post_init_state=SystemState.MANUAL_DRIVING)
        ctx = ControlLoopContext()
        _step_sim_ready(sm, ctx)
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING
        assert sm.current_state == SystemState.MANUAL_DRIVING

    def test_manual_after_idle_phase(self) -> None:
        """Simulator goes IDLE first then becomes ready -> should still enter MANUAL."""
        sm = _make_sm(post_init_state=SystemState.MANUAL_DRIVING)
        ctx = ControlLoopContext()

        _step_sim_idle(sm, ctx)
        assert sm.current_state == SystemState.INIT

        _step_sim_ready(sm, ctx)
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING

    def test_sim_going_idle_after_manual_falls_back_to_idle(self) -> None:
        """Once in MANUAL_DRIVING and sim drops, fall back to IDLE."""
        sm = _make_sm(post_init_state=SystemState.MANUAL_DRIVING)
        ctx = ControlLoopContext()

        _step_sim_ready(sm, ctx)
        assert sm.current_state == SystemState.MANUAL_DRIVING

        _step_sim_idle(sm, ctx)
        assert sm.current_state == SystemState.IDLE

    def test_re_enter_manual_after_idle(self) -> None:
        """After falling back to IDLE, the next sim-ready cycle re-enters MANUAL."""
        sm = _make_sm(post_init_state=SystemState.MANUAL_DRIVING)
        ctx = ControlLoopContext()

        _step_sim_ready(sm, ctx)
        _step_sim_idle(sm, ctx)
        assert sm.current_state == SystemState.IDLE

        _step_sim_ready(sm, ctx)
        assert sm.current_state == SystemState.MANUAL_DRIVING

    def test_orchestrator_default_is_automated(self) -> None:
        router = SteeringOrchestrator(
            takeover_strategy=None,
            auto_control_strategy=PidAngleController(cfg=PIDConfig()),
            steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
        )
        ctx = ControlLoopContext()
        ctx.reset_flags()
        ctx.sim.status = 1
        ctx.sim.is_active = True
        router.step(ctx)
        assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING

    def test_orchestrator_manual_post_init(self) -> None:
        router = SteeringOrchestrator(
            takeover_strategy=None,
            auto_control_strategy=PidAngleController(cfg=PIDConfig()),
            steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
            orchestrator=OrchestratorConfig(post_init_state=SystemState.MANUAL_DRIVING),
        )
        ctx = ControlLoopContext()
        ctx.reset_flags()
        ctx.sim.status = 1
        ctx.sim.is_active = True
        router.step(ctx)
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING

    def test_invalid_state_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="post_init_state must be AUTOMATED_DRIVING or MANUAL_DRIVING"):
            _make_sm(post_init_state=SystemState.RE_ENGAGING)

    def test_fault_state_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="post_init_state must be AUTOMATED_DRIVING or MANUAL_DRIVING"):
            _make_sm(post_init_state=SystemState.FAULT)


class TestOverrideDwellGate:
    """Mindest-Verweildauer im DRIVER_OVERRIDE."""

    def test_zero_dwell_releases_immediately(self):
        """min_override_dwell_cycles=0 (default): sofortige Freigabe."""
        router = _build_router(min_override_dwell=0)
        ctx = ControlLoopContext()
        _settle_to_automated(router, ctx)

        _step(router, ctx, brake=0.50)
        assert ctx.flags.system_state == SystemState.DRIVER_OVERRIDE

        _step(router, ctx, brake=0.0)
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING

    def test_override_held_until_dwell_reached(self):
        """OVERRIDE bleibt aktiv bis min_override_dwell_cycles erreicht ist."""
        router = _build_router(min_override_dwell=5)
        ctx = ControlLoopContext()
        _settle_to_automated(router, ctx)

        _step(router, ctx, brake=0.50)
        assert ctx.flags.system_state == SystemState.DRIVER_OVERRIDE

        for _ in range(4):
            _step(router, ctx, brake=0.0)
            assert ctx.flags.system_state == SystemState.DRIVER_OVERRIDE

        _step(router, ctx, brake=0.0)
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING

    def test_dwell_counter_resets_on_state_exit(self):
        """Counter wird auf 0 gesetzt, sobald wir DRIVER_OVERRIDE verlassen."""
        sm = StateMachine(
            StateMachineConfig(
                target_mode=SteeringTargetMode.FULL_RANGE,
                post_init_state=SystemState.AUTOMATED_DRIVING,
                dwell=StateDwellConfig(min_override_dwell_cycles=3),
            )
        )
        ctx = ControlLoopContext()
        ctx.sim.status = 1
        ctx.sim.is_active = True

        sm.update(ctx)
        sm.update(ctx)
        assert sm.current_state == SystemState.AUTOMATED_DRIVING

        ctx.flags.takeover_detected = True
        sm.update(ctx)
        assert sm.current_state == SystemState.DRIVER_OVERRIDE

        ctx.flags.takeover_detected = False
        sm.update(ctx)
        sm.update(ctx)
        assert sm.current_state == SystemState.DRIVER_OVERRIDE

        sm.update(ctx)
        assert sm.current_state == SystemState.MANUAL_DRIVING
        assert sm._override_dwell_counter == 0


class TestManualDwellGate:
    """Mindest-Verweildauer im MANUAL_DRIVING vor Toggle-Press."""

    def test_default_zero_dwell_allows_immediate_toggle(self):
        """min_manual_dwell_cycles=0 (default): Toggle wirkt sofort."""
        router = _build_router(min_manual_dwell=0)
        ctx = ControlLoopContext()
        _settle_to_automated(router, ctx)

        _step(router, ctx, brake=0.50)
        _step(router, ctx, brake=0.0)
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING

        _step(router, ctx, action=ButtonAction.TOGGLE_AUTOPILOT)
        assert ctx.flags.system_state == SystemState.RE_ENGAGING
        assert ctx.flags.re_engage_rejection == ReEngageRejection.NONE

    def test_toggle_rejected_before_dwell(self):
        """Toggle-Press vor Dwell -> MIN_DWELL_NOT_REACHED, kein Wechsel."""
        router = _build_router(min_manual_dwell=10)
        ctx = ControlLoopContext()
        _settle_to_automated(router, ctx)

        _step(router, ctx, brake=0.50)
        _step(router, ctx, brake=0.0)
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING

        _step(router, ctx, action=ButtonAction.TOGGLE_AUTOPILOT)
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING
        assert ctx.flags.re_engage_rejection == ReEngageRejection.MIN_DWELL_NOT_REACHED

    def test_toggle_accepted_after_dwell(self):
        """Nach Ablauf des Dwell-Counters startet Toggle ein RE_ENGAGING."""
        router = _build_router(min_manual_dwell=5)
        ctx = ControlLoopContext()
        _settle_to_automated(router, ctx)

        _step(router, ctx, brake=0.50)
        _step(router, ctx, brake=0.0)

        for _ in range(4):
            _step(router, ctx)
        assert ctx.flags.system_state == SystemState.MANUAL_DRIVING

        _step(router, ctx, action=ButtonAction.TOGGLE_AUTOPILOT)
        assert ctx.flags.system_state == SystemState.RE_ENGAGING
        assert ctx.flags.re_engage_rejection == ReEngageRejection.NONE

    def test_rejection_does_not_change_state(self):
        """MIN_DWELL_NOT_REACHED setzt nur das Rejection-Flag, kein State-Wechsel."""
        router = _build_router(min_manual_dwell=10)
        ctx = ControlLoopContext()
        _settle_to_automated(router, ctx)

        _step(router, ctx, brake=0.50)
        _step(router, ctx, brake=0.0)

        prev_state = ctx.flags.system_state
        _step(router, ctx, action=ButtonAction.TOGGLE_AUTOPILOT)
        assert ctx.flags.system_state == prev_state == SystemState.MANUAL_DRIVING
