"""Linear interpolation of the torque output during state transitions."""

from dataclasses import replace

from core.enums import SystemState
from core.results import ControlCommand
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

        # Copy instead of changing new_cmd: the later stages and the safety override of the control
        # loop write into the returned command, and a strategy may still hold new_cmd.
        blended_command = replace(new_cmd, ffb=replace(new_cmd.ffb, constant_force=blended_torque))

        self._last_state = current_state
        self._prev_torque = blended_torque

        return blended_command
