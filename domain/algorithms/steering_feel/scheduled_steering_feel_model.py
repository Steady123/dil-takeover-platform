"""Software-based steering feel via ``constant_force``."""

import math
from dataclasses import dataclass, field, replace

from config.run_profile.algorithm_configs import ScheduledSteeringFeelConfig
from core.context import ControlLoopContext
from core.results import ControlCommand, FFBCommand
from domain.algorithms.base import BaseControlStrategy
from domain.primitives.debug_snapshots import SteeringFeelDebug


@dataclass
class ScheduledSteeringFeelModel(BaseControlStrategy):
    """Manual-driving steering feel: centering, damping, friction, lateral feedback."""

    cfg: ScheduledSteeringFeelConfig

    _prev_torque_cmd: float = field(init=False, default=0.0, repr=False)
    _standstill_hold_angle: float = field(init=False, default=0.0, repr=False)
    _standstill_hold_valid: bool = field(init=False, default=False, repr=False)
    last_debug: dict = field(init=False, default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        """Validate and normalise parameters after dataclass init."""
        cfg = self.cfg
        self.cfg = replace(
            cfg,
            angle_softsat_deg=max(cfg.angle_softsat_deg, 0.1),
            friction_vs_deg_s=max(cfg.friction_vs_deg_s, 0.1),
            friction_smooth_deg_s=max(cfg.friction_smooth_deg_s, 0.1),
            full_force_speed_kmh=max(cfg.full_force_speed_kmh, cfg.standstill_speed_kmh + 1.0),
            final_slew_rate=max(cfg.final_slew_rate, 1.0),
        )

    def reset_state(self) -> None:
        """Reset slew-rate state for a clean restart."""
        self._prev_torque_cmd = 0.0
        self._standstill_hold_angle = 0.0
        self._standstill_hold_valid = False
        self.last_debug = {}

    def _clamp(self, x: float, lo: float, hi: float) -> float:
        return max(lo, min(hi, x))

    def _safe_dt(self, dt: float) -> float:
        return self._clamp(dt, self.cfg.dt_min, self.cfg.dt_max)

    def _speed_factor(self, vehicle_speed: float) -> float:
        """Linear speed-ramp factor in [standstill_factor, 1.0]."""
        cfg = self.cfg
        if vehicle_speed <= cfg.standstill_speed_kmh:
            return cfg.standstill_factor
        if vehicle_speed >= cfg.full_force_speed_kmh:
            return 1.0
        ramp = (vehicle_speed - cfg.standstill_speed_kmh) / (
            cfg.full_force_speed_kmh - cfg.standstill_speed_kmh)
        return cfg.standstill_factor + ramp * (1.0 - cfg.standstill_factor)

    def _soft_angle(self, wheel_angle: float) -> float:
        a = self.cfg.angle_softsat_deg
        return a * math.tanh(wheel_angle / a)

    def _friction_torque(self, wheel_velocity: float) -> float:
        """Stribeck/Coulomb friction torque."""
        cfg = self.cfg
        abs_v = abs(wheel_velocity)
        stribeck = cfg.friction_coulomb + (
            cfg.friction_static - cfg.friction_coulomb
        ) * math.exp(-((abs_v / cfg.friction_vs_deg_s) ** 2))
        return stribeck * math.tanh(wheel_velocity / cfg.friction_smooth_deg_s)

    def _lateral_force(self, vehicle_ay: float, wheel_angle: float, speed_factor: float) -> float:
        cfg = self.cfg
        if not cfg.lateral_ff_enabled:
            return 0.0
        blend = min(1.0, abs(wheel_angle) / cfg.angle_softsat_deg)
        raw_force = -cfg.lateral_ff_gain * vehicle_ay * speed_factor * blend
        return self._clamp(raw_force, -cfg.lateral_ff_max_force, cfg.lateral_ff_max_force)

    def _slew_limit(self, target: float, dt: float) -> float:
        dt = self._safe_dt(dt)
        max_delta = self.cfg.final_slew_rate * dt
        delta = target - self._prev_torque_cmd
        if delta > max_delta:
            delta = max_delta
        elif delta < -max_delta:
            delta = -max_delta
        self._prev_torque_cmd += delta
        return self._prev_torque_cmd

    def calculate(self, context: ControlLoopContext) -> ControlCommand:
        """Compute one cycle of the scheduled steering-feel torque."""
        cfg = self.cfg
        angle = context.wheel.angle
        velocity = context.wheel.velocity
        speed = context.sim.vehicle_speed
        vehicle_ay = context.sim.vehicle_ay
        dt = self._safe_dt(context.dt)

        if speed < cfg.standstill_speed_kmh:
            if abs(velocity) >= cfg.min_wheel_velocity_deg_s:
                self._standstill_hold_angle = angle
                self._standstill_hold_valid = True
            elif not self._standstill_hold_valid:
                self._standstill_hold_angle = angle
                self._standstill_hold_valid = True

            hold_ref = self._standstill_hold_angle
            hold_error = angle - hold_ref
            hold_error_soft = self._soft_angle(hold_error)

            standstill_centering = -cfg.spring_stiffness_low * cfg.standstill_factor * hold_error_soft
            standstill_damping = -cfg.damper_low * velocity
            standstill_friction = -self._friction_torque(velocity)

            standstill_total_before_clamp = (
                standstill_centering + standstill_damping + standstill_friction
            )
            standstill_total_after_clamp = self._clamp(
                standstill_total_before_clamp, -cfg.total_max_force, cfg.total_max_force,
            )
            torque_after_slew = self._slew_limit(standstill_total_after_clamp, dt)

            self._write_debug(
                context,
                centering_torque=standstill_centering,
                damping_torque=standstill_damping,
                friction_torque=standstill_friction,
                total_before_clamp=standstill_total_before_clamp,
                total_after_clamp=standstill_total_after_clamp,
                total_after_slew=torque_after_slew,
            )
            return ControlCommand(
                ffb=FFBCommand(constant_force=torque_after_slew),
                sim_steering_cmd=angle,
            )

        self._standstill_hold_valid = False

        sf = self._speed_factor(speed)
        kp = cfg.spring_stiffness_low + (cfg.spring_stiffness_high - cfg.spring_stiffness_low) * sf
        kd = cfg.damper_low + (cfg.damper_high - cfg.damper_low) * sf

        angle_soft = self._soft_angle(angle)
        centering_torque = -kp * angle_soft
        damping_torque = -kd * velocity

        velocity_damping = 0.0
        if abs(velocity) > cfg.velocity_damping_threshold_deg_s:
            velocity_damping = -cfg.velocity_damping_gain * velocity

        friction_torque = -self._friction_torque(velocity)
        lateral_torque = self._lateral_force(vehicle_ay, angle, sf)

        total_before_clamp = centering_torque + damping_torque + velocity_damping + friction_torque + lateral_torque
        total_after_clamp = self._clamp(total_before_clamp, -cfg.total_max_force, cfg.total_max_force)
        total_after_slew = self._slew_limit(total_after_clamp, dt)

        self._write_debug(
            context, speed_factor=sf, kp=kp, kd=kd, angle_soft=angle_soft,
            centering_torque=centering_torque, damping_torque=damping_torque,
            velocity_damping=velocity_damping,
            friction_torque=friction_torque, lateral_torque=lateral_torque,
            total_before_clamp=total_before_clamp, total_after_clamp=total_after_clamp,
            total_after_slew=total_after_slew,
        )

        return ControlCommand(
            ffb=FFBCommand(constant_force=total_after_slew),
            sim_steering_cmd=angle,
        )

    def _write_debug(self, context: ControlLoopContext, **kwargs) -> None:
        debug = SteeringFeelDebug(
            speed_factor=kwargs.get("speed_factor", 0.0),
            kp=kwargs.get("kp", 0.0),
            kd=kwargs.get("kd", 0.0),
            angle_soft=kwargs.get("angle_soft", 0.0),
            centering_torque=kwargs.get("centering_torque", 0.0),
            damping_torque=kwargs.get("damping_torque", 0.0),
            velocity_damping=kwargs.get("velocity_damping", 0.0),
            friction_torque=kwargs.get("friction_torque", 0.0),
            lateral_torque=kwargs.get("lateral_torque", 0.0),
            total_before_clamp=kwargs.get("total_before_clamp", 0.0),
            total_after_clamp=kwargs.get("total_after_clamp", 0.0),
            total_after_slew=kwargs.get("total_after_slew", 0.0),
            fallback_active=False,
        )
        self.last_debug = debug.to_dict()
        context.strategy_debug = self.last_debug
