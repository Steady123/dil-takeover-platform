"""Linear interpolation of the torque output during state transitions."""

from core.enums import SystemState
from core.results import ControlCommand, FFBCommand
from domain.primitives.time_based_interpolator import TimeBasedInterpolator


class TorqueBlender:
    """Linearly interpolate constant_force between control strategies."""

    def __init__(self, blend_time_s: float = 0.2) -> None:
        """Initialise the blender."""
        self._interp = TimeBasedInterpolator(blend_time_s=blend_time_s)
        self._last_state = SystemState.INIT
        self._prev_torque: float = 0.0

    def blend(
        self,
        current_state: SystemState,
        new_cmd: ControlCommand,
        dt: float = 0.01,
    ) -> ControlCommand:
        """Apply torque blending to *new_cmd*."""
        if current_state != self._last_state:
            self._interp.start(from_value=self._prev_torque)
            # Transition cycle: don't advance time.
            blended_torque = self._interp.tick(new_cmd.ffb.constant_force, dt=0.0)
        else:
            blended_torque = self._interp.tick(new_cmd.ffb.constant_force, dt)

        blended_ffb = FFBCommand(
            constant_force=blended_torque,
            damper_coeff=new_cmd.ffb.damper_coeff,
            spring_coeff=new_cmd.ffb.spring_coeff,
            spring_center=new_cmd.ffb.spring_center,
            friction_coeff=new_cmd.ffb.friction_coeff,
            sine_amplitude=new_cmd.ffb.sine_amplitude,
            sine_frequency=new_cmd.ffb.sine_frequency,
            sine_duration_ms=new_cmd.ffb.sine_duration_ms,
        )

        blended_command = ControlCommand(
            ffb=blended_ffb,
            sim_steering_cmd=new_cmd.sim_steering_cmd,
            sim_accel_override=new_cmd.sim_accel_override,
            sim_accel_cmd=new_cmd.sim_accel_cmd,
            sim_brake_cmd=new_cmd.sim_brake_cmd,
            sim_selector_cmd=new_cmd.sim_selector_cmd,
        )

        self._last_state = current_state
        self._prev_torque = blended_command.ffb.constant_force

        return blended_command
