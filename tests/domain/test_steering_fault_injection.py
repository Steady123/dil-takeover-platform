"""Tests for distance-triggered steering fault injection."""

from __future__ import annotations

import time

import pytest

from application.profile_validation import validate_profile
from config.run_profile import (
    BlendingConfig,
    RunProfile,
    SeatRelayVibrationConfig,
    SteeringFaultInjectionConfig,
    SteeringFaultInjectionMode,
)
from config.run_profile.algorithm_configs import PIDConfig
from core.context import ControlLoopContext
from core.enums import SystemState, TakeoverLevel
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.orchestration.steering_fault_injector import SteeringFaultInjector
from domain.orchestration.steering_orchestrator import SteeringOrchestrator
from infrastructure.simulator.carmaker.mock.mock_carmaker import MockCarMakerParametric


def _make_router(fault_config: SteeringFaultInjectionConfig) -> SteeringOrchestrator:
    return SteeringOrchestrator(
        takeover_strategy=None,
        auto_control_strategy=PidAngleController(cfg=PIDConfig()),
        steering_feel_strategy=None,
        blending=BlendingConfig(
            steering_blend_time_s=0.0,
            re_engage_setpoint_ramp_time_s=0.0,
            auto_entry_setpoint_max_rate_deg_s=0.0,  # legacy unshaped AUTO entry; this test is not about the entry ramp
        ),
        steering_fault_injection=fault_config,
    )


def _prepare_auto_context(distance_m: float, *, dt: float = 0.5) -> ControlLoopContext:
    context = ControlLoopContext()
    context.dt = dt
    context.sim.status = 1
    context.sim.is_active = True
    context.sim.target_angle = 10.0
    context.sim.target_velocity = 2.0
    context.sim.distance_from_start_m = distance_m
    return context


def test_disabled_fault_preserves_automated_steering_release() -> None:
    router = _make_router(SteeringFaultInjectionConfig(enabled=False))
    context = _prepare_auto_context(100.0)

    command = router.step(context)

    assert context.flags.system_state == SystemState.AUTOMATED_DRIVING
    assert command.sim_steering_cmd is None
    assert context.sim.effective_target_angle == pytest.approx(10.0)


def test_fault_waits_until_distance_exceeds_trigger() -> None:
    router = _make_router(
        SteeringFaultInjectionConfig(
            enabled=True,
            trigger_distance_m=20.0,
            target_delta_deg=30.0,
            ramp_time_s=1.0,
        )
    )
    context = _prepare_auto_context(20.0)

    command = router.step(context)

    assert command.sim_steering_cmd is None
    assert router.steering_fault_injector.debug["fault_steering_active"] == 0


def test_fault_ramps_angle_and_velocity_smoothly() -> None:
    router = _make_router(
        SteeringFaultInjectionConfig(
            enabled=True,
            trigger_distance_m=20.0,
            target_delta_deg=20.0,
            ramp_time_s=1.0,
        )
    )
    context = _prepare_auto_context(20.1, dt=0.5)

    command = router.step(context)

    assert context.sim.effective_target_angle == pytest.approx(20.0)
    assert context.sim.effective_target_velocity == pytest.approx(30.0)
    assert command.sim_steering_cmd == pytest.approx(20.0)
    assert context.strategy_debug["fault_steering_progress"] == pytest.approx(0.5)
    assert context.strategy_debug["fault_steering_delta_deg"] == pytest.approx(10.0)


def test_fault_holds_final_delta_after_ramp_without_velocity_step() -> None:
    router = _make_router(
        SteeringFaultInjectionConfig(
            enabled=True,
            trigger_distance_m=0.0,
            target_delta_deg=20.0,
            ramp_time_s=1.0,
        )
    )
    context = _prepare_auto_context(1.0, dt=0.5)

    router.step(context)
    context.reset_flags()
    context.sim.status = 1
    context.sim.is_active = True
    context.sim.target_angle = 10.0
    context.sim.target_velocity = 2.0
    context.sim.distance_from_start_m = 2.0
    command = router.step(context)

    assert context.sim.effective_target_angle == pytest.approx(30.0)
    assert context.sim.effective_target_velocity == pytest.approx(0.0)
    assert command.sim_steering_cmd == pytest.approx(30.0)
    assert context.strategy_debug["fault_steering_progress"] == pytest.approx(1.0)



def _make_ramped_router(fault_config: SteeringFaultInjectionConfig) -> SteeringOrchestrator:
    """Router with the default auto-entry setpoint ramp (30 deg/s, min 1.0 s)."""
    return SteeringOrchestrator(
        takeover_strategy=None,
        auto_control_strategy=PidAngleController(cfg=PIDConfig()),
        steering_feel_strategy=None,
        blending=BlendingConfig(steering_blend_time_s=0.0, re_engage_setpoint_ramp_time_s=0.0),
        steering_fault_injection=fault_config,
    )


def _cycle(router, context, *, wheel: float, target: float, distance: float, status: int = 1):
    context.reset_flags()
    context.dt = 0.01
    context.sim.status = status
    context.sim.is_active = True
    context.sim.target_angle = target
    context.sim.target_velocity = 0.0
    context.sim.distance_from_start_m = distance
    context.wheel.angle = wheel
    return router.step(context)


def _first_vehicle_command(commands) -> float:
    return next(c.sim_steering_cmd for c in commands if c.sim_steering_cmd is not None)


def test_angle_offset_waits_for_entry_ramp_and_anchors_on_live_target() -> None:
    """A fault due on the first AUTO cycle starts after the entry ramp, at the live target."""
    router = _make_ramped_router(
        SteeringFaultInjectionConfig(
            enabled=True, trigger_distance_m=0.0, target_delta_deg=5.0, ramp_time_s=1.0,
        )
    )
    context = ControlLoopContext()

    commands = []
    ramp_active = []
    for _ in range(400):
        commands.append(_cycle(router, context, wheel=-30.0, target=20.0, distance=1.0))
        ramp_active.append(router.re_engage_trajectory.active)

    assert all(c.sim_steering_cmd is None for c, active in zip(commands, ramp_active) if active)
    assert _first_vehicle_command(commands) == pytest.approx(20.0, abs=0.5)


def test_angle_offset_after_pause_does_not_jump_vehicle_command() -> None:
    """Resume after a pause past the trigger: the vehicle command continues at the live target."""
    router = _make_ramped_router(
        SteeringFaultInjectionConfig(
            enabled=True, trigger_distance_m=10.0, target_delta_deg=5.0, ramp_time_s=1.0,
        )
    )
    context = ControlLoopContext()
    for _ in range(300):
        _cycle(router, context, wheel=20.0, target=20.0, distance=50.0)
    assert router.steering_fault_injector.is_faulting

    _cycle(router, context, wheel=-60.0, target=20.0, distance=50.0, status=-8)  # CarMaker PAUSED
    assert context.flags.system_state == SystemState.IDLE

    commands = [_cycle(router, context, wheel=-60.0, target=20.0, distance=50.0) for _ in range(500)]

    assert _first_vehicle_command(commands) == pytest.approx(20.0, abs=0.5)


def test_fault_clamps_target_delta_to_safety_cap() -> None:
    injector = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=True,
            trigger_distance_m=0.0,
            target_delta_deg=120.0,
            ramp_time_s=1.0,
            max_abs_delta_deg=90.0,
        )
    )
    context = _prepare_auto_context(1.0, dt=1.0)
    context.sim.effective_target_angle = 10.0
    context.sim.effective_target_velocity = 2.0

    injector.apply(SystemState.AUTOMATED_DRIVING, context)

    assert context.sim.effective_target_angle == pytest.approx(100.0)
    assert injector.debug["fault_steering_target_delta_deg"] == pytest.approx(90.0)


def test_fault_stops_permanently_after_leaving_automated() -> None:
    injector = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=True,
            trigger_distance_m=0.0,
            target_delta_deg=20.0,
            ramp_time_s=1.0,
        )
    )
    context = _prepare_auto_context(1.0, dt=0.5)
    context.sim.effective_target_angle = 10.0
    context.sim.effective_target_velocity = 2.0

    injector.apply(SystemState.AUTOMATED_DRIVING, context)
    injector.apply(SystemState.DRIVER_OVERRIDE, context)
    context.sim.effective_target_angle = 10.0
    injector.apply(SystemState.AUTOMATED_DRIVING, context)

    assert context.sim.effective_target_angle == pytest.approx(10.0)
    assert injector.debug["fault_steering_disarmed"] == 1
    assert injector.is_faulting is False


def test_fault_rearmed_after_returning_to_idle_between_runs() -> None:
    """Fault injection must re-arm for a new run after passing through INIT/IDLE."""
    injector = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=True,
            trigger_distance_m=0.0,
            target_delta_deg=20.0,
            ramp_time_s=1.0,
        )
    )
    context = _prepare_auto_context(1.0, dt=0.5)
    context.sim.effective_target_angle = 10.0
    context.sim.effective_target_velocity = 2.0

    # First run: injector gets armed → faults → disarmed on leaving AUTOMATED.
    injector.apply(SystemState.AUTOMATED_DRIVING, context)
    injector.apply(SystemState.DRIVER_OVERRIDE, context)
    assert injector.debug["fault_steering_disarmed"] == 1

    # System returns to IDLE between runs – injector should reset.
    injector.apply(SystemState.IDLE, context)
    assert injector.debug["fault_steering_disarmed"] == 0
    assert injector.is_faulting is False

    # Second run: fault injection should be active again.
    context.sim.effective_target_angle = 10.0
    context.sim.effective_target_velocity = 2.0
    injector.apply(SystemState.AUTOMATED_DRIVING, context)
    assert context.sim.effective_target_angle != pytest.approx(10.0)


def test_fault_rearmed_after_returning_to_init_between_runs() -> None:
    """Fault injection must re-arm after passing through INIT (as well as IDLE)."""
    injector = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=True,
            trigger_distance_m=0.0,
            target_delta_deg=20.0,
            ramp_time_s=1.0,
        )
    )
    context = _prepare_auto_context(1.0, dt=0.5)
    context.sim.effective_target_angle = 10.0
    context.sim.effective_target_velocity = 2.0

    injector.apply(SystemState.AUTOMATED_DRIVING, context)
    injector.apply(SystemState.DRIVER_OVERRIDE, context)
    assert injector.debug["fault_steering_disarmed"] == 1

    injector.apply(SystemState.INIT, context)
    assert injector.debug["fault_steering_disarmed"] == 0

    context.sim.effective_target_angle = 10.0
    injector.apply(SystemState.AUTOMATED_DRIVING, context)
    assert context.sim.effective_target_angle != pytest.approx(10.0)


def test_driver_override_fault_transitions_from_automated() -> None:
    router = _make_router(
        SteeringFaultInjectionConfig(
            enabled=True,
            mode=SteeringFaultInjectionMode.DRIVER_OVERRIDE,
            trigger_distance_m=20.0,
        )
    )
    context = _prepare_auto_context(20.1)

    router.step(context)
    context.reset_flags()
    context.sim.status = 1
    context.sim.is_active = True
    context.sim.target_angle = 10.0
    context.sim.target_velocity = 2.0
    context.sim.distance_from_start_m = 20.1
    command = router.step(context)

    assert context.flags.system_state == SystemState.DRIVER_OVERRIDE
    assert context.flags.takeover_detected is True
    assert context.flags.takeover_level is TakeoverLevel.HARD
    assert context.flags.takeover_reason == "FAULT_INJECTION_DRIVER_OVERRIDE"
    assert command.sim_steering_cmd is None
    assert context.strategy_debug["fault_steering_mode"] == "DRIVER_OVERRIDE"
    assert context.strategy_debug["fault_steering_active"] == 1


def test_driver_override_fault_does_not_mutate_targets() -> None:
    injector = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=True,
            mode=SteeringFaultInjectionMode.DRIVER_OVERRIDE,
            trigger_distance_m=0.0,
        )
    )
    context = _prepare_auto_context(1.0, dt=1.0)
    context.sim.effective_target_angle = 10.0
    context.sim.effective_target_velocity = 2.0

    injector.apply(SystemState.AUTOMATED_DRIVING, context)

    assert context.sim.effective_target_angle == pytest.approx(10.0)
    assert context.sim.effective_target_velocity == pytest.approx(2.0)
    assert context.flags.takeover_detected is True
    assert context.flags.takeover_level is TakeoverLevel.HARD
    assert injector.debug["fault_steering_takeover_reason"] == "FAULT_INJECTION_DRIVER_OVERRIDE"


def test_driver_override_fault_respects_disabled_and_trigger_gate() -> None:
    context = _prepare_auto_context(10.0)
    disabled = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=False,
            mode=SteeringFaultInjectionMode.DRIVER_OVERRIDE,
            trigger_distance_m=0.0,
        )
    )
    disabled.apply(SystemState.AUTOMATED_DRIVING, context)
    assert context.flags.takeover_detected is False

    context.reset_flags()
    pre_trigger = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=True,
            mode=SteeringFaultInjectionMode.DRIVER_OVERRIDE,
            trigger_distance_m=10.0,
        )
    )
    pre_trigger.apply(SystemState.AUTOMATED_DRIVING, context)
    assert context.flags.takeover_detected is False
    assert pre_trigger.debug["fault_steering_active"] == 0


def test_driver_override_fault_disarms_once_per_run_after_leaving_automated() -> None:
    injector = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=True,
            mode=SteeringFaultInjectionMode.DRIVER_OVERRIDE,
            trigger_distance_m=0.0,
        )
    )
    context = _prepare_auto_context(1.0)

    injector.apply(SystemState.AUTOMATED_DRIVING, context)
    assert context.flags.takeover_detected is True

    context.reset_flags()
    injector.apply(SystemState.DRIVER_OVERRIDE, context)
    injector.apply(SystemState.AUTOMATED_DRIVING, context)

    assert context.flags.takeover_detected is False
    assert injector.debug["fault_steering_disarmed"] == 1


def test_driver_override_fault_rearms_after_idle_and_init() -> None:
    injector = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=True,
            mode=SteeringFaultInjectionMode.DRIVER_OVERRIDE,
            trigger_distance_m=0.0,
        )
    )
    context = _prepare_auto_context(1.0)

    injector.apply(SystemState.AUTOMATED_DRIVING, context)
    injector.apply(SystemState.DRIVER_OVERRIDE, context)
    injector.apply(SystemState.IDLE, context)
    context.reset_flags()
    injector.apply(SystemState.AUTOMATED_DRIVING, context)
    assert context.flags.takeover_detected is True

    injector.apply(SystemState.DRIVER_OVERRIDE, context)
    injector.apply(SystemState.INIT, context)
    context.reset_flags()
    injector.apply(SystemState.AUTOMATED_DRIVING, context)
    assert context.flags.takeover_detected is True


def test_alert_only_fault_triggers_debug_without_mutating_targets() -> None:
    injector = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=True,
            mode=SteeringFaultInjectionMode.ALERT_ONLY,
            trigger_distance_m=0.0,
            target_delta_deg=45.0,
        )
    )
    context = _prepare_auto_context(1.0, dt=0.5)
    context.sim.effective_target_angle = 10.0
    context.sim.effective_target_velocity = 2.0

    injector.apply(SystemState.AUTOMATED_DRIVING, context)

    assert injector.is_faulting is True
    assert injector.commands_steering is False
    assert context.sim.effective_target_angle == pytest.approx(10.0)
    assert context.sim.effective_target_velocity == pytest.approx(2.0)
    assert context.flags.takeover_detected is False
    assert injector.debug["fault_steering_mode"] == "ALERT_ONLY"
    assert injector.debug["fault_steering_active"] == 1
    assert injector.debug["fault_steering_warning_active"] == 1
    assert injector.debug["fault_steering_target_delta_deg"] == pytest.approx(0.0)


def test_warn_delay_activates_warning_after_fault_trigger() -> None:
    injector = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=True,
            mode=SteeringFaultInjectionMode.ALERT_ONLY,
            trigger_distance_m=0.0,
            warning_triangle_enabled=True,
            warn_delay_s=0.5,
        )
    )
    context = _prepare_auto_context(1.0, dt=0.125)

    injector.apply(SystemState.AUTOMATED_DRIVING, context)

    assert injector.is_faulting is True
    assert injector.is_warning_active is False
    assert injector.debug["fault_steering_warning_active"] == 0

    for _ in range(3):
        injector.apply(SystemState.AUTOMATED_DRIVING, context)
    assert injector.is_warning_active is False

    injector.apply(SystemState.AUTOMATED_DRIVING, context)
    assert injector.is_faulting is True
    assert injector.is_warning_active is True
    assert injector.debug["fault_steering_warning_active"] == 1


def test_warn_delay_continues_after_driver_takes_over() -> None:
    injector = SteeringFaultInjector(
        SteeringFaultInjectionConfig(
            enabled=True,
            mode=SteeringFaultInjectionMode.ALERT_ONLY,
            trigger_distance_m=0.0,
            warn_delay_s=0.25,
        )
    )
    context = _prepare_auto_context(1.0, dt=0.125)

    injector.apply(SystemState.AUTOMATED_DRIVING, context)
    injector.apply(SystemState.DRIVER_OVERRIDE, context)
    assert injector.is_faulting is False
    assert injector.is_warning_active is False

    injector.apply(SystemState.MANUAL_DRIVING, context)
    assert injector.is_warning_active is True


def test_alert_only_fault_leaves_automated_command_released() -> None:
    router = _make_router(
        SteeringFaultInjectionConfig(
            enabled=True,
            mode=SteeringFaultInjectionMode.ALERT_ONLY,
            trigger_distance_m=20.0,
            warning_triangle_enabled=True,
            seat_relay_vibration=SeatRelayVibrationConfig(enabled=True),
        )
    )
    context = _prepare_auto_context(20.1)

    command = router.step(context)

    assert context.flags.system_state == SystemState.AUTOMATED_DRIVING
    assert command.sim_steering_cmd is None
    assert context.sim.effective_target_angle == pytest.approx(10.0)
    assert context.strategy_debug["fault_steering_active"] == 1
    assert context.strategy_debug["fault_steering_mode"] == "ALERT_ONLY"


def test_validation_rejects_unknown_driver_fault_mode() -> None:
    profile = RunProfile()
    profile.fault_injection.steering.mode = "NOT_A_MODE"

    with pytest.raises(ValueError, match="SteeringFaultInjectionConfig.mode"):
        validate_profile(profile)


@pytest.mark.parametrize("warn_delay_s", [-0.1, float("nan"), float("inf")])
def test_validation_rejects_invalid_warn_delay(warn_delay_s: float) -> None:
    profile = RunProfile()
    profile.fault_injection.steering.warn_delay_s = warn_delay_s

    with pytest.raises(ValueError, match="warn_delay_s must be finite and non-negative"):
        validate_profile(profile)


def test_validation_rejects_invalid_seat_relay_vibration_for_driver_override() -> None:
    profile = RunProfile()
    profile.fault_injection.steering.mode = SteeringFaultInjectionMode.DRIVER_OVERRIDE
    profile.fault_injection.steering.seat_relay_vibration = SeatRelayVibrationConfig(
        enabled=True,
        channels=[5],
    )

    with pytest.raises(ValueError, match="not in range 1..4"):
        validate_profile(profile)


def test_mock_carmaker_populates_deterministic_distance(monkeypatch: pytest.MonkeyPatch) -> None:
    base_time = 1000.0
    monkeypatch.setattr(time, "perf_counter", lambda: base_time)
    mock = MockCarMakerParametric(vehicle_speed_kmh=36.0)
    monkeypatch.setattr(time, "perf_counter", lambda: base_time + 2.0)
    context = ControlLoopContext()

    mock.update_context(context)

    assert context.sim.distance_from_start_m == pytest.approx(20.0)
