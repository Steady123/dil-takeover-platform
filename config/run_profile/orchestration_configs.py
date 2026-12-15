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
