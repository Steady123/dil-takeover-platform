"""PID controller with eight algorithmic improvements for autonomous steering."""

import math
from dataclasses import dataclass, field, replace

from config.run_profile.algorithm_configs import PIDConfig
from core.context import ControlLoopContext
from core.results import ControlCommand, FFBCommand
from domain.algorithms.base import BaseControlStrategy
from domain.primitives.debug_snapshots import PidDebug


@dataclass
class PidAngleController(BaseControlStrategy):
    """PID controller for autonomous steering (degrees in, constant-force out)."""

    cfg: PIDConfig

    integral_error: float = field(init=False, default=0.0, repr=False)
    _prev_error: float = field(init=False, default=0.0, repr=False)
    _prev_output: float = field(init=False, default=0.0, repr=False)

    def __post_init__(self) -> None:
        """Validate parameters after dataclass init."""
        self.cfg = replace(
            self.cfg,
            d_fade_velocity_deg_s=max(self.cfg.d_fade_velocity_deg_s, 0.1),
            d_fade_error_deg=max(self.cfg.d_fade_error_deg, 0.1),
        )

    def reset_state(self) -> None:
        """Reset PID runtime state for a clean restart."""
        self.integral_error = 0.0
        self._prev_error = 0.0
        self._prev_output = 0.0

    def _d_fade_factor(self, wheel_velocity: float, error_angle: float) -> float:
        cfg = self.cfg
        if not cfg.d_fade_enabled:
            return 1.0
        velocity_weight = math.tanh(abs(wheel_velocity) / cfg.d_fade_velocity_deg_s)
        error_weight = math.tanh(abs(error_angle) / cfg.d_fade_error_deg)
        return velocity_weight + (1.0 - velocity_weight) * error_weight

    def _check_zero_cross_reset(self, error_angle: float) -> bool:
        """Reset the integrator when the error sign flips.

        Returns:
            ``True`` if a zero-crossing was detected and the integrator was
            cleared; ``False`` if the feature is disabled or no crossing
            occurred this cycle.
        """
        if not self.cfg.zero_cross_reset_enabled:
            return False
        if (error_angle > 0.0 and self._prev_error < 0.0) or \
           (error_angle < 0.0 and self._prev_error > 0.0):
            self.integral_error = 0.0
            return True
        return False

    def _integrate_with_conditional_gate(
        self, error_angle: float, wheel_velocity: float, dt: float
    ) -> bool:
        """Advance the integrator unless the conditional-integration gate blocks it."""
        cfg = self.cfg
        if not cfg.conditional_integration_enabled:
            self.integral_error += error_angle * dt
            return True
        in_angle_zone = abs(error_angle) < cfg.integration_zone_deg
        in_velocity_zone = abs(wheel_velocity) < cfg.integration_max_velocity_deg_s
        gate_open = in_angle_zone and in_velocity_zone
        if gate_open:
            self.integral_error += error_angle * dt
        return gate_open

    def _compute_derivative(
        self,
        context: ControlLoopContext,
        error_angle: float,
    ) -> tuple[float, float, float]:
        cfg = self.cfg
        if cfg.derivative_on_measurement:
            d_term_raw = -cfg.Kd * context.wheel.velocity
        else:
            error_velocity = (
                context.sim.effective_target_velocity - context.wheel.velocity
            )
            d_term_raw = cfg.Kd * error_velocity
        d_fade = self._d_fade_factor(context.wheel.velocity, error_angle)
        return d_term_raw * d_fade, d_term_raw, d_fade

    def _velocity_feedforward(self, context: ControlLoopContext) -> float:
        cfg = self.cfg
        if not cfg.vel_ff_enabled:
            return 0.0
        return cfg.Kff * context.sim.effective_target_velocity

    def _friction_feedforward(self, error_angle: float) -> float:
        """Continuous tanh ramp replacing copysign at the dead-zone edge."""
        cfg = self.cfg
        if not cfg.friction_ff_enabled:
            return 0.0
        excess = abs(error_angle) - cfg.friction_ff_deadzone_deg
        if excess <= 0.0:
            return 0.0
        width = max(cfg.friction_ff_smooth_deg, 1e-6)
        magnitude = cfg.friction_ff_offset * math.tanh(excess / width)
        return math.copysign(magnitude, error_angle)

    def _apply_anti_windup(
        self, raw_output: float, clamped_output: float, i_term: float, dt: float
    ) -> None:
        """Back-calculation or hard-clamp anti-windup."""
        cfg = self.cfg
        if cfg.back_calc_enabled:
            saturation_error = clamped_output - raw_output
            if cfg.Ki != 0:
                self.integral_error += (cfg.Kb * saturation_error / cfg.Ki) * dt
            return
        max_integral = cfg.max_output_torque
        if cfg.Ki != 0:
            if i_term > max_integral:
                self.integral_error = max_integral / cfg.Ki
            elif i_term < -max_integral:
                self.integral_error = -max_integral / cfg.Ki

    def _apply_rate_limit(self, output: float, dt: float) -> tuple[float, bool]:
        cfg = self.cfg
        if not cfg.rate_limit_enabled or dt <= 0:
            return output, False
        max_delta = cfg.max_torque_rate_per_s * dt
        delta = output - self._prev_output
        if delta > max_delta:
            return self._prev_output + max_delta, True
        if delta < -max_delta:
            return self._prev_output - max_delta, True
        return output, False

    def calculate(self, context: ControlLoopContext) -> ControlCommand:
        """Run one PID cycle and return the resulting control command."""
        cfg = self.cfg
        dt = context.dt
        error_angle = context.sim.effective_target_angle - context.wheel.angle

        zero_cross_fired = self._check_zero_cross_reset(error_angle)
        cond_int_active = self._integrate_with_conditional_gate(
            error_angle, context.wheel.velocity, dt,
        )

        p_term = cfg.Kp * error_angle
        i_term = cfg.Ki * self.integral_error
        d_term, d_term_raw, d_fade = self._compute_derivative(context, error_angle)
        ff_vel_term = self._velocity_feedforward(context)
        ff_friction_term = self._friction_feedforward(error_angle)

        raw_output = p_term + i_term + d_term + ff_vel_term + ff_friction_term

        clamped_output = max(
            -cfg.max_output_torque,
            min(cfg.max_output_torque, raw_output),
        )
        is_saturated = (clamped_output != raw_output)

        self._apply_anti_windup(raw_output, clamped_output, i_term, dt)
        clamped_output, rate_limited = self._apply_rate_limit(clamped_output, dt)

        context.strategy_debug = PidDebug(
            error_angle=error_angle,
            effective_target_angle=context.sim.effective_target_angle,
            effective_target_velocity=context.sim.effective_target_velocity,
            p_term=p_term,
            i_term=i_term,
            d_term_raw=d_term_raw,
            d_term=d_term,
            d_fade=d_fade,
            ff_vel_term=ff_vel_term,
            ff_friction_term=ff_friction_term,
            raw_output=raw_output,
            clamped_output=clamped_output,
            integral_error=self.integral_error,
            is_saturated=is_saturated,
            rate_limited=rate_limited,
            zero_cross_fired=zero_cross_fired,
            cond_int_active=cond_int_active,
        ).to_dict()

        self._prev_error = error_angle
        self._prev_output = clamped_output

        return ControlCommand(
            ffb=FFBCommand(constant_force=clamped_output),
            sim_steering_cmd=None,
        )
