"""Map raw simulator steering targets to effective control targets."""

from __future__ import annotations

import math

from config.run_profile.backends import SteeringTargetMode
from core.context import ControlLoopContext


class SteeringTargetMapper:
    """Apply SteeringTargetMode to simulator steering targets."""

    def __init__(
        self,
        target_mode: SteeringTargetMode,
        target_angle_limit_deg: float,
    ) -> None:
        """Store target-mode mapping configuration."""
        self.target_mode = target_mode
        self.target_angle_limit_deg = target_angle_limit_deg

    def apply(self, context: ControlLoopContext) -> None:
        """Write effective target angle and velocity into context.sim."""
        raw_angle = context.sim.target_angle
        raw_velocity = context.sim.target_velocity
        limit = self.target_angle_limit_deg

        if self.target_mode == SteeringTargetMode.NO_MOVEMENT:
            context.sim.effective_target_angle = 0.0
            context.sim.effective_target_velocity = 0.0
            return

        if self.target_mode == SteeringTargetMode.MINOR_MOVEMENT:
            if limit <= 0.0:
                context.sim.effective_target_angle = 0.0
                context.sim.effective_target_velocity = 0.0
                return

            tanh_value = math.tanh(raw_angle / limit)
            context.sim.effective_target_angle = limit * tanh_value
            context.sim.effective_target_velocity = raw_velocity * (1.0 - tanh_value * tanh_value)
            return

        context.sim.effective_target_angle = raw_angle
        context.sim.effective_target_velocity = raw_velocity
