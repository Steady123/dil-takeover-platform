"""Parameter dataclasses for swappable algorithms."""
from dataclasses import dataclass


@dataclass
class PIDConfig:
    """PID controller parameters for :class:`PidAngleController`."""
    # Tuning baseline: Kp=1147, Ki=1800, Kd=95, Kff=15
    Kp: float = 1147.5              
    Ki: float = 1800.0
    Kd: float = 65.00               
    max_output_torque: float = 32000.0

    # Friction Feedforward
    friction_ff_enabled: bool = False
    friction_ff_offset: float = 200.0
    friction_ff_deadzone_deg: float = 1.0
    # Smooth tanh transition width replacing legacy copysign step.
    friction_ff_smooth_deg: float = 0.5

    # Conditional Integration
    conditional_integration_enabled: bool = True
    integration_zone_deg: float = 2.0
    integration_max_velocity_deg_s: float = 50.0

    # Torque Rate Limiter
    rate_limit_enabled: bool = False
    max_torque_rate_per_s: float = 250000.0

    # Integral Reset (Zero-Cross)
    zero_cross_reset_enabled: bool = True

    # Velocity Feedforward
    vel_ff_enabled: bool = True
    Kff: float = 30.0

    # Derivative-on-Measurement
    derivative_on_measurement: bool = False

    # Back-Calculation Anti-Windup
    back_calc_enabled: bool = True
    Kb: float = 0.5

    # D-Term Low-Velocity Fade
    # Fades D contribution at low wheel velocity to suppress quantisation noise.
    d_fade_enabled: bool = True
    d_fade_velocity_deg_s: float = 10.0
    d_fade_error_deg: float = 1.5


@dataclass
class ThresholdDetectorConfig:
    """Takeover detection: thresholds, debounce, hysteresis and torque estimation."""
    # Steering-wheel criteria
    max_angle_error_deg: float = 5.0
    max_angle_error_abs_deg: float = 10.0
    max_vel_error_deg_s: float = 50.0

    # Pedal criteria
    soft_accel_threshold: float = 0.05
    hard_accel_threshold: float = 0.95
    brake_takeover_threshold: float = 0.10

    # Grace Period
    startup_grace_cycles: int = 100

    # Debounce HARD (cycle counts use the 100 Hz reference rate)
    hard_enter_cycles: int = 10      # 100 ms
    hard_exit_cycles: int = 20       # 200 ms

    # Debounce SOFT_ACCEL (cycle counts use the 100 Hz reference rate)
    soft_enter_cycles: int = 5       # 50 ms
    soft_exit_cycles: int = 10       # 100 ms

    # ABS_ANGLE hysteresis: held until |error| < release_deg. 0.0 = disabled.
    abs_angle_release_deg: float = 8.0

    # Torque estimator HARD threshold (0 = disabled).
    # Catches static-grip scenario before watchdog B3 escalates.
    torque_hard_threshold: float = 20000.0

    # Torque estimator configuration
    estimator_angle_gain: float = 100.0
    estimator_vel_gain: float = 40.0
    estimator_accel_gain: float = 5.0
    estimator_accel_noise_floor_deg_s2: float = 0.0
    estimator_tau: float = 0.05
    estimator_deadband_deg: float = 2.0
    estimator_deadband_vel_deg_s: float = 20.0


@dataclass
class ScheduledSteeringFeelConfig:
    """Parameters for :class:`ScheduledSteeringFeelModel`."""
    # Centering (speed-scheduled)
    spring_stiffness_low: float = 250.0
    spring_stiffness_high: float = 900.0
    angle_softsat_deg: float = 16.0

    # Damping (speed-scheduled)
    damper_low: float = 32.0
    damper_high: float = 62.0

    # Velocity-dependent damping boost
    velocity_damping_gain: float = 2.0
    velocity_damping_threshold_deg_s: float = 30.0

    # Friction (Stribeck/Coulomb)
    friction_static: float = 750.0
    friction_coulomb: float = 420.0
    friction_vs_deg_s: float = 18.0
    friction_smooth_deg_s: float = 10.0

    # Speed ramp
    standstill_speed_kmh: float = 5.0
    full_force_speed_kmh: float = 40.0
    standstill_factor: float = 0.15

    # Standstill gate
    min_wheel_velocity_deg_s: float = 20.0

    # Lateral dynamics feedback
    lateral_ff_enabled: bool = True
    lateral_ff_gain: float = 1050.0
    lateral_ff_max_force: float = 8000.0

    # Output limits
    total_max_force: float = 30000.0
    final_slew_rate: float = 88000.0

    # Safety guards
    dt_min: float = 1e-4
    dt_max: float = 0.05
