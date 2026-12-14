"""Estimate driver torque on the steering wheel from kinematic conflict signals."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from core.context import ControlLoopContext


@dataclass
class TorqueEstimator:
    """Conflict-residual torque estimator for the Fanatec steering wheel."""

    conflict_angle_gain: float = 15.0
    conflict_vel_gain: float = 0.5
    accel_gain: float = 0.2
    accel_noise_floor_deg_s2: float = 50.0
    tau: float = 0.05
    deadband_deg: float = 2.0
    deadband_vel_deg_s: float = 20.0

    _filtered: float = field(init=False, default=0.0, repr=False)

    def reset_state(self) -> None:
        """Reset the low-pass filter state."""
        self._filtered = 0.0

    def estimate(self, context: ControlLoopContext) -> float:
        """Compute one cycle of the torque estimate and write it to context."""
        angle_error = context.wheel.angle - context.sim.effective_target_angle
        vel_error = context.wheel.velocity - context.sim.effective_target_velocity
        accel = context.wheel.acceleration

        if abs(angle_error) < self.deadband_deg:
            angle_error = 0.0
        if abs(vel_error) < self.deadband_vel_deg_s:
            vel_error = 0.0

        accel_above_floor = max(0.0, abs(accel) - self.accel_noise_floor_deg_s2)
        accel_contribution = math.copysign(accel_above_floor, accel)

        raw = (
            self.conflict_angle_gain * angle_error
            + self.conflict_vel_gain * vel_error
            + self.accel_gain * accel_contribution
        )

        dt = max(context.dt, 1e-6)
        alpha = dt / (self.tau + dt)
        self._filtered = (1.0 - alpha) * self._filtered + alpha * raw

        context.wheel.torque_estimate = self._filtered
        return self._filtered
