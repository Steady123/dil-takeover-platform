"""Route driver pedal values and the soft-accel mix into a ControlCommand."""

from core.context import ControlLoopContext
from core.enums import SystemState, TakeoverLevel
from core.results import ControlCommand


class PedalRouter:
    """Process pedal inputs in two stages: soft-accel override then manual routing."""

    def __init__(
        self,
        manual_write_accel: bool = True,
        manual_write_brake: bool = True,
    ) -> None:
        """Initialise the router."""
        self._manual_write_accel = manual_write_accel
        self._manual_write_brake = manual_write_brake

    def apply(
        self,
        state: SystemState,
        command: ControlCommand,
        context: ControlLoopContext,
    ) -> ControlCommand:
        """Route pedals and the soft-accel mix into the command."""
        command = self._apply_soft_accel(state, command, context)
        command = self._apply_pedal_commands(state, command, context)
        return command

    def _apply_soft_accel(
        self,
        state: SystemState,
        command: ControlCommand,
        context: ControlLoopContext,
    ) -> ControlCommand:
        if state != SystemState.AUTOMATED_DRIVING:
            command.sim_accel_override = None
            return command

        if context.flags.takeover_level == TakeoverLevel.SOFT_ACCEL:
            command.sim_accel_override = context.flags.soft_accel_intensity
        else:
            command.sim_accel_override = None

        return command

    def _apply_pedal_commands(
        self,
        state: SystemState,
        command: ControlCommand,
        context: ControlLoopContext,
    ) -> ControlCommand:
        if state in (SystemState.MANUAL_DRIVING, SystemState.DRIVER_OVERRIDE):
            command.sim_accel_cmd = context.pedals.accelerator if self._manual_write_accel else None
            command.sim_brake_cmd = context.pedals.brake if self._manual_write_brake else None
        else:
            command.sim_accel_cmd = None
            command.sim_brake_cmd = None

        return command
