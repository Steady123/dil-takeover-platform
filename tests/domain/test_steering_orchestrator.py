"""Tests for SteeringOrchestrator blending and simulator command routing.

Deterministisch: blend_time_s=0 eliminiert Timing-Abhaengigkeiten.
"""
import pytest

from config.run_profile import (
    BlendingConfig,
    ManualWriteConfig,
    OrchestratorConfig,
    StateDwellConfig,
    TakeoverVibrationConfig,
)
from config.run_profile.algorithm_configs import PIDConfig, ScheduledSteeringFeelConfig
from core.context import ControlLoopContext
from core.enums import SystemState, TakeoverLevel
from core.results import ControlCommand
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel
from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel
from domain.orchestration.steering_orchestrator import SteeringOrchestrator

# =================================================================
# Helpers
# =================================================================

# Single-cycle debounce for compact routing tests.
_SINGLE_CYCLE_DEBOUNCE = {
    "hard_enter_cycles": 1,
    "hard_exit_cycles": 1,
    "soft_enter_cycles": 1,
    "soft_exit_cycles": 1,
}


def _make_router(steering_feel=None, blend_time_s=0.0, takeover_vibration=None):
    """Create a router with blend_time=0 for deterministic tests."""
    return SteeringOrchestrator(
        takeover_strategy=ThresholdTakeoverModel(
            startup_grace_cycles=0,
            **_SINGLE_CYCLE_DEBOUNCE,
        ),
        auto_control_strategy=PidAngleController(cfg=PIDConfig()),
        steering_feel_strategy=steering_feel or ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
        blending=BlendingConfig(
            torque_blend_time_s=blend_time_s,
            steering_blend_time_s=0.0,
        ),
        dwell=StateDwellConfig(
            min_override_dwell_cycles=0,
            min_manual_dwell_cycles=0,
        ),
        takeover_vibration=takeover_vibration or TakeoverVibrationConfig(),
        # Tests assert that all manual write channels reach the simulator;
        # ManualWriteConfig controls all manual write channels, so opt them in
        # explicitly here.
        manual_writes=ManualWriteConfig(
            manual_write_steering=True,
            manual_write_accel=True,
            manual_write_brake=True,
        ),
    )


def _settle_to_automated(router, context, cycles=3):
    """Pendelt den Router in AUTOMATED_DRIVING ein."""
    for _ in range(cycles):
        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.accelerator = 0.0
        context.pedals.brake = 0.0
        router.step(context)
    assert context.flags.system_state == SystemState.AUTOMATED_DRIVING


def _trigger_hard_takeover(router, context):
    """Loest Hard Takeover via Bremse aus -> DRIVER_OVERRIDE."""
    context.reset_flags()
    context.sim.status = 1
    context.sim.is_active = True
    context.pedals.brake = 0.50
    router.step(context)
    assert context.flags.system_state == SystemState.DRIVER_OVERRIDE


def _transition_to_manual(router, context):
    """DRIVER_OVERRIDE -> MANUAL_DRIVING (1 Zyklus ohne Hard-Takeover)."""
    context.reset_flags()
    context.sim.status = 1
    context.sim.is_active = True
    context.pedals.brake = 0.0
    context.pedals.accelerator = 0.0
    router.step(context)
    assert context.flags.system_state == SystemState.MANUAL_DRIVING


# =================================================================
# Pedal-Routing: sim_accel_cmd & sim_brake_cmd
# =================================================================

class TestPedalRouting:
    """Prueft das Pedal-Routing basierend auf dem SystemState."""

    def test_automated_no_pedal_commands(self):
        """AUTOMATED_DRIVING: sim_accel_cmd und sim_brake_cmd muessen None sein."""
        router = _make_router()
        context = ControlLoopContext()
        _settle_to_automated(router, context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.accelerator = 0.0
        context.pedals.brake = 0.0
        command = router.step(context)

        assert command.sim_accel_cmd is None
        assert command.sim_brake_cmd is None

    def test_manual_routes_pedals(self):
        """MANUAL_DRIVING: Pedalwerte werden 1:1 durchgereicht."""
        router = _make_router()
        context = ControlLoopContext()
        _settle_to_automated(router, context)
        _trigger_hard_takeover(router, context)
        _transition_to_manual(router, context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.accelerator = 0.4
        context.pedals.brake = 0.6
        command = router.step(context)

        assert command.sim_accel_cmd == pytest.approx(0.4)
        assert command.sim_brake_cmd == pytest.approx(0.6)

    def test_manual_zero_pedals_not_none(self):
        """MANUAL: Pedal=0.0 muss als 0.0 gesendet werden, NICHT als None."""
        router = _make_router()
        context = ControlLoopContext()
        _settle_to_automated(router, context)
        _trigger_hard_takeover(router, context)
        _transition_to_manual(router, context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.accelerator = 0.0
        context.pedals.brake = 0.0
        command = router.step(context)

        assert command.sim_accel_cmd == 0.0
        assert command.sim_brake_cmd == 0.0
        assert command.sim_accel_cmd is not None
        assert command.sim_brake_cmd is not None

    def test_override_routes_pedals(self):
        """DRIVER_OVERRIDE: Pedalwerte muessen durchgereicht werden."""
        router = _make_router()
        context = ControlLoopContext()
        _settle_to_automated(router, context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.brake = 0.80
        context.pedals.accelerator = 0.0
        command = router.step(context)

        assert context.flags.system_state == SystemState.DRIVER_OVERRIDE
        assert command.sim_brake_cmd == pytest.approx(0.80)
        assert command.sim_accel_cmd == pytest.approx(0.0)

    def test_soft_accel_no_direct_pedal(self):
        """AUTOMATED + SOFT_ACCEL: sim_accel_cmd=None, sim_accel_override gesetzt."""
        router = _make_router()
        context = ControlLoopContext()
        _settle_to_automated(router, context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.accelerator = 0.50
        command = router.step(context)

        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING
        assert command.sim_accel_cmd is None
        assert command.sim_brake_cmd is None
        assert command.sim_accel_override == pytest.approx(0.5, abs=0.1)


# =================================================================
# Pedal-Routing: Exclusivitaet (sim_accel_cmd vs. sim_accel_override)
# =================================================================

class TestPedalExclusivity:
    """Prueft dass sim_accel_cmd und sim_accel_override nie gleichzeitig gesetzt sind."""

    def test_automated_exclusive(self):
        """AUTOMATED: Nur override, kein cmd."""
        router = _make_router()
        context = ControlLoopContext()
        _settle_to_automated(router, context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.accelerator = 0.50
        command = router.step(context)

        has_cmd = command.sim_accel_cmd is not None
        has_override = command.sim_accel_override is not None

        assert not (has_cmd and has_override), "cmd und override duerfen nicht gleichzeitig gesetzt sein"

    def test_manual_exclusive(self):
        """MANUAL: Nur cmd, kein override."""
        router = _make_router()
        context = ControlLoopContext()
        _settle_to_automated(router, context)
        _trigger_hard_takeover(router, context)
        _transition_to_manual(router, context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.accelerator = 0.50
        command = router.step(context)

        assert command.sim_accel_cmd is not None
        assert command.sim_accel_override is None

    def test_transition_automated_to_manual_switches_mode(self):
        """Beim Wechsel AUTOMATED->MANUAL muss override->cmd wechseln."""
        router = _make_router()
        context = ControlLoopContext()
        _settle_to_automated(router, context)

        # Soft-Accel Phase
        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.accelerator = 0.50
        cmd_auto = router.step(context)

        assert cmd_auto.sim_accel_override is not None
        assert cmd_auto.sim_accel_cmd is None

        # Hard Takeover -> OVERRIDE
        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.brake = 0.80
        cmd_override = router.step(context)

        assert cmd_override.sim_accel_override is None
        assert cmd_override.sim_accel_cmd is not None
        assert cmd_override.sim_brake_cmd is not None


# =================================================================
# sim_steering_cmd Routing
# =================================================================

class TestSteeringRouting:
    """Prueft sim_steering_cmd pro State."""

    def test_steering_control_none(self):
        """AUTOMATED: sim_steering_cmd = None (IPGDriver steuert)."""
        router = _make_router()
        context = ControlLoopContext()
        _settle_to_automated(router, context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        command = router.step(context)

        assert command.sim_steering_cmd is None

    def test_steering_feel_follows_wheel(self):
        """MANUAL: sim_steering_cmd = wheel.angle."""
        router = _make_router()
        context = ControlLoopContext()
        _settle_to_automated(router, context)
        _trigger_hard_takeover(router, context)
        _transition_to_manual(router, context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.wheel.angle = 42.5
        command = router.step(context)

        assert command.sim_steering_cmd == pytest.approx(42.5)


class TestTakeoverVibrationCue:
    """Checks the sine cue emitted on automated-to-override handover."""

    def test_hard_takeover_emits_configured_sine_cue(self):
        router = _make_router(
            takeover_vibration=TakeoverVibrationConfig(
                duration_ms=500,
                frequency_hz=15.0,
                amplitude=6000,
            )
        )
        context = ControlLoopContext()
        _settle_to_automated(router, context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.brake = 0.80
        command = router.step(context)

        assert context.flags.system_state == SystemState.DRIVER_OVERRIDE
        assert command.ffb.sine_amplitude == 6000
        assert command.ffb.sine_frequency == 1500
        assert command.ffb.sine_duration_ms == 500

    def test_takeover_sine_cue_expires_in_manual(self):
        router = _make_router(
            takeover_vibration=TakeoverVibrationConfig(
                duration_ms=20,
                frequency_hz=10.0,
                amplitude=4000,
            )
        )
        context = ControlLoopContext()
        _settle_to_automated(router, context)
        _trigger_hard_takeover(router, context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.brake = 0.0
        first_manual = router.step(context)

        context.reset_flags()
        context.sim.status = 1
        context.sim.is_active = True
        context.pedals.brake = 0.0
        expired = router.step(context)

        assert first_manual.ffb.sine_amplitude == 4000
        assert expired.ffb.sine_amplitude == 0


# =================================================================
# Strategy reset on entry from INIT/IDLE
# =================================================================

class _SpySteeringFeel:
    """Steering-feel stand-in that counts ``reset_state()`` calls."""

    def __init__(self):
        self.reset_calls = 0

    def calculate(self, context):
        return ControlCommand()

    def reset_state(self):
        self.reset_calls += 1


def _cycle(router, context, status):
    context.reset_flags()
    context.sim.status = status
    context.sim.is_active = True
    router.step(context)


class TestStrategyResetOnEntry:

    def test_pid_integrator_cleared_after_pause_resume(self):
        """AUTO -> IDLE (CarMaker pause) -> AUTO starts the PID from a clean state."""
        router = _make_router()
        context = ControlLoopContext()
        context.wheel.angle = 1.0  # error -1 deg, inside the 2 deg integration zone
        for _ in range(200):
            _cycle(router, context, status=1)
        assert router.auto_control.integral_error < -0.5

        _cycle(router, context, status=-8)  # CarMaker PAUSED
        assert context.flags.system_state == SystemState.IDLE

        _cycle(router, context, status=1)
        assert context.flags.system_state == SystemState.AUTOMATED_DRIVING
        assert abs(router.auto_control.integral_error) < 0.05

    def test_steering_feel_reset_on_entry_from_init_and_idle(self):
        """INIT -> MANUAL and IDLE -> MANUAL both reset the steering feel."""
        spy = _SpySteeringFeel()
        router = SteeringOrchestrator(
            takeover_strategy=ThresholdTakeoverModel(
                startup_grace_cycles=0,
                **_SINGLE_CYCLE_DEBOUNCE,
            ),
            auto_control_strategy=PidAngleController(cfg=PIDConfig()),
            steering_feel_strategy=spy,
            blending=BlendingConfig(torque_blend_time_s=0.0, steering_blend_time_s=0.0),
            orchestrator=OrchestratorConfig(post_init_state=SystemState.MANUAL_DRIVING),
        )
        context = ControlLoopContext()

        _cycle(router, context, status=1)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING
        _cycle(router, context, status=-8)
        assert context.flags.system_state == SystemState.IDLE
        _cycle(router, context, status=1)
        assert context.flags.system_state == SystemState.MANUAL_DRIVING

        assert spy.reset_calls == 2
