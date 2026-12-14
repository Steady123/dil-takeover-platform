"""Tests for the takeover sine-vibration cue."""

from config.run_profile import TakeoverVibrationConfig
from core.enums import SystemState
from core.results import ControlCommand, FFBCommand
from domain.orchestration.takeover_vibration_cue import TakeoverVibrationCue


def _command() -> ControlCommand:
    """Create a command with non-sine FFB values that should be preserved."""
    return ControlCommand(
        sim_steering_cmd=12.0,
        sim_accel_cmd=0.3,
        sim_brake_cmd=0.4,
        ffb=FFBCommand(
            constant_force=111,
            damper_coeff=222,
            spring_coeff=333,
            friction_coeff=444,
        ),
    )


def test_no_vibration_before_takeover() -> None:
    cue = TakeoverVibrationCue(TakeoverVibrationConfig())

    command = cue.apply(SystemState.AUTOMATED_DRIVING, _command(), dt=0.01)

    assert command.ffb.sine_amplitude == 0
    assert command.ffb.sine_frequency == 0
    assert command.ffb.sine_duration_ms == 0


def test_starts_on_automated_to_driver_override() -> None:
    cue = TakeoverVibrationCue(
        TakeoverVibrationConfig(duration_ms=700, frequency_hz=12.0, amplitude=5000)
    )
    cue.apply(SystemState.AUTOMATED_DRIVING, _command(), dt=0.01)

    command = cue.apply(SystemState.DRIVER_OVERRIDE, _command(), dt=0.01)

    assert command.ffb.sine_amplitude == 5000
    assert command.ffb.sine_frequency == 1200
    assert command.ffb.sine_duration_ms == 700


def test_preserves_non_sine_command_fields() -> None:
    cue = TakeoverVibrationCue(TakeoverVibrationConfig(duration_ms=20))
    cue.apply(SystemState.AUTOMATED_DRIVING, _command(), dt=0.01)

    command = cue.apply(SystemState.DRIVER_OVERRIDE, _command(), dt=0.01)

    assert command.ffb.constant_force == 111
    assert command.ffb.damper_coeff == 222
    assert command.ffb.spring_coeff == 333
    assert command.ffb.friction_coeff == 444
    assert command.sim_steering_cmd == 12.0
    assert command.sim_accel_cmd == 0.3
    assert command.sim_brake_cmd == 0.4


def test_expires_and_returns_zero_sine() -> None:
    cue = TakeoverVibrationCue(TakeoverVibrationConfig(duration_ms=20))
    cue.apply(SystemState.AUTOMATED_DRIVING, _command(), dt=0.01)

    first = cue.apply(SystemState.DRIVER_OVERRIDE, _command(), dt=0.01)
    second = cue.apply(SystemState.MANUAL_DRIVING, _command(), dt=0.01)
    expired = cue.apply(SystemState.MANUAL_DRIVING, _command(), dt=0.01)

    assert first.ffb.sine_amplitude == 5000
    assert second.ffb.sine_amplitude == 5000
    assert expired.ffb.sine_amplitude == 0


def test_disabled_config_produces_no_sine_command() -> None:
    cue = TakeoverVibrationCue(TakeoverVibrationConfig(enabled=False))
    cue.apply(SystemState.AUTOMATED_DRIVING, _command(), dt=0.01)

    command = cue.apply(SystemState.DRIVER_OVERRIDE, _command(), dt=0.01)

    assert command.ffb.sine_amplitude == 0
    assert command.ffb.sine_frequency == 0
    assert command.ffb.sine_duration_ms == 0


def test_zero_amplitude_treats_cue_as_silent() -> None:
    cue = TakeoverVibrationCue(TakeoverVibrationConfig(amplitude=0))
    cue.apply(SystemState.AUTOMATED_DRIVING, _command(), dt=0.01)

    command = cue.apply(SystemState.DRIVER_OVERRIDE, _command(), dt=0.01)

    assert command.ffb.sine_amplitude == 0
    assert command.ffb.sine_frequency == 0
    assert command.ffb.sine_duration_ms == 0


def test_cue_cancelled_on_idle_state() -> None:
    """Active cue must stop immediately when state transitions to IDLE."""
    cue = TakeoverVibrationCue(
        TakeoverVibrationConfig(duration_ms=700, frequency_hz=12.0, amplitude=5000)
    )
    cue.apply(SystemState.AUTOMATED_DRIVING, _command(), dt=0.01)
    cue.apply(SystemState.DRIVER_OVERRIDE, _command(), dt=0.01)

    idle_cmd = cue.apply(SystemState.IDLE, _command(), dt=0.01)

    assert idle_cmd.ffb.sine_amplitude == 0
    assert idle_cmd.ffb.sine_frequency == 0
    assert idle_cmd.ffb.sine_duration_ms == 0


def test_cue_cancelled_on_fault_state() -> None:
    """Active cue must stop immediately when state transitions to FAULT."""
    cue = TakeoverVibrationCue(
        TakeoverVibrationConfig(duration_ms=700, frequency_hz=12.0, amplitude=5000)
    )
    cue.apply(SystemState.AUTOMATED_DRIVING, _command(), dt=0.01)
    cue.apply(SystemState.DRIVER_OVERRIDE, _command(), dt=0.01)

    fault_cmd = cue.apply(SystemState.FAULT, _command(), dt=0.01)

    assert fault_cmd.ffb.sine_amplitude == 0
    assert fault_cmd.ffb.sine_frequency == 0
    assert fault_cmd.ffb.sine_duration_ms == 0


def test_restart_while_active_emits_zero_then_restarts() -> None:
    """Restarting a live cue emits zeros first so FFBManager dedup is bypassed."""
    cue = TakeoverVibrationCue(
        TakeoverVibrationConfig(duration_ms=700, frequency_hz=12.0, amplitude=5000)
    )
    # Start the cue.
    cue.apply(SystemState.AUTOMATED_DRIVING, _command(), dt=0.01)
    cue.apply(SystemState.DRIVER_OVERRIDE, _command(), dt=0.01)

    # Simulate a second AUTOMATED_DRIVING -> DRIVER_OVERRIDE transition while
    # the first cue is still active (before it has emitted a zero command).
    cue._last_state = SystemState.AUTOMATED_DRIVING  # noqa: SLF001
    zero_cmd = cue.apply(SystemState.DRIVER_OVERRIDE, _command(), dt=0.01)

    # This cycle must emit zeros so the FFBManager dirty flag is cleared.
    assert zero_cmd.ffb.sine_amplitude == 0
    assert zero_cmd.ffb.sine_frequency == 0
    assert zero_cmd.ffb.sine_duration_ms == 0

    # The next cycle re-emits the full sine parameters.
    restart_cmd = cue.apply(SystemState.DRIVER_OVERRIDE, _command(), dt=0.01)
    assert restart_cmd.ffb.sine_amplitude == 5000
    assert restart_cmd.ffb.sine_frequency == 1200
    assert restart_cmd.ffb.sine_duration_ms == 700
