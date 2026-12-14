"""Orchestration configuration: blending, state machine and manual writes."""
from __future__ import annotations

from dataclasses import dataclass

from config.run_profile.backends import SteeringTargetMode
from core.enums import SystemState


@dataclass
class BlendingConfig:
    """Torque- and steering-blending parameters on state transitions."""
    torque_blend_time_s: float = 0.3
    steering_blend_time_s: float = 0.0

    # Per-direction overrides
    steering_auto_to_manual_blend_time_s: float = 1.0
    steering_manual_to_re_engage_blend_time_s: float = 0.0

    # Re-engage setpoint S-curve (0.0 = disabled, uses live target directly).
    re_engage_setpoint_ramp_time_s: float = 1.2
    # Rate cap on the re-engage setpoint (deg/s). 0.0 = no cap. Only active
    # while the S-curve is enabled (re_engage_setpoint_ramp_time_s > 0).
    re_engage_setpoint_max_slew_deg_s: float = 60.0

    # AUTO -> MANUAL adaptive slew cap (deg/s). 0.0 = use fixed blend time.
    auto_to_manual_max_slew_deg_s: float = 60.0

    # INIT/IDLE -> AUTOMATED_DRIVING setpoint S-curve from the wheel angle to the
    # live target. Peak setpoint velocity in deg/s; 0.0 = disabled (legacy jump).
    auto_entry_setpoint_max_rate_deg_s: float = 30.0
    # Lower bound of the auto-entry ramp duration in s.
    auto_entry_setpoint_min_ramp_time_s: float = 1.0


@dataclass
class StartupCenteringConfig:
    """Slow wheel centering before the simulation is started.

    Runs once in ``ControlLoop.run()`` between the initial display snapshot
    and ``start_simulation()``, outside the state machine and the watchdog.

    Attributes:
        enabled: Run the routine at startup.
        target_deg: Target wheel angle in deg.
        tolerance_deg: Accepted band around the target in deg; a wheel already
            inside it is not moved.
        max_rate_deg_s: Peak setpoint velocity of the centering ramp in deg/s.
        max_torque: Torque clamp in FFB constant-force units (32767 = hardware
            maximum).
        max_tracking_error_deg: Setpoint-to-wheel error in deg above which the
            wheel counts as held or blocked.
        max_tracking_error_s: Time in s the error must persist before the
            routine aborts as blocked.
        settle_velocity_deg_s: Wheel speed in deg/s below which the wheel
            counts as standing still.
        settle_time_s: Time in s the wheel must stay inside the band and still.
        settle_timeout_s: Extra time in s after the ramp before the routine
            aborts with a timeout.
    """
    enabled: bool = True
    target_deg: float = 0.0
    tolerance_deg: float = 5.0
    max_rate_deg_s: float = 10.0
    max_torque: float = 4000.0
    max_tracking_error_deg: float = 15.0
    max_tracking_error_s: float = 2.0
    settle_velocity_deg_s: float = 5.0
    settle_time_s: float = 0.3
    settle_timeout_s: float = 5.0


@dataclass
class ReEngageConfig:
    """Re-engage transition parameters (MANUAL -> AUTOMATED)."""
    validation_cycles: int = 20                   # 20 cycles = 0.2 s at reference rate
    max_angle_error_deg: float = 45.0             # max HW-vs-target delta (FULL_RANGE only)
    max_wheel_center_deviation_deg: float = 45.0  # max abs wheel angle from centre
    # Grace period: takeover/angle checks ignored while PID builds torque.
    grace_cycles: int = 100                       # 1.0 s at reference rate. 0 = disabled.
    # Release check after validation (FULL_RANGE only): steering write released,
    # angle check against the real simulator target without grace. 0 = disabled.
    release_check_cycles: int = 20                # 0.2 s at reference rate


@dataclass
class StateDwellConfig:
    """Minimum dwell-time gates for override and manual states."""
    min_override_dwell_cycles: int = 0
    min_manual_dwell_cycles: int = 0


@dataclass
class TakeoverVibrationConfig:
    """Sine vibration cue on driver override detection."""
    enabled: bool = True
    duration_ms: int = 700
    frequency_hz: float = 12.0
    amplitude: int = 5000


@dataclass
class ManualWriteConfig:
    """Steering and pedal DVA write flags for manual states."""
    manual_write_steering: bool = True
    manual_write_accel: bool = True
    manual_write_brake: bool = True


@dataclass
class OrchestratorConfig:
    """Top-level :class:`SteeringOrchestrator` parameters."""
    target_mode: SteeringTargetMode = SteeringTargetMode.FULL_RANGE
    target_angle_limit_deg: float = 20.0
    post_init_state: SystemState = SystemState.AUTOMATED_DRIVING
