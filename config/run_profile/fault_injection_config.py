"""Fault-injection configuration for controlled simulator studies."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SteeringFaultInjectionMode(Enum):
    """Supported steering fault-injection behaviours."""

    ANGLE_OFFSET = "ANGLE_OFFSET"
    DRIVER_OVERRIDE = "DRIVER_OVERRIDE"
    ALERT_ONLY = "ALERT_ONLY"

    @classmethod
    def coerce(cls, value: SteeringFaultInjectionMode | str) -> SteeringFaultInjectionMode:
        """Return a mode enum from an enum, value string or member name."""
        if isinstance(value, cls):
            return value
        try:
            return cls(value)
        except ValueError:
            try:
                return cls[value]
            except KeyError as exc:
                raise ValueError(value) from exc


@dataclass
class SeatRelayVibrationConfig:
    """USB-RELAY04 seat vibration motor (channels 1-based, active-low)."""

    enabled: bool = False
    port: str = "COM3"
    baudrate: int = 9600
    timeout_s: float = 2.0
    channels: list[int] = field(default_factory=lambda: [1, 2])
    pulse_duration_s: float = 3.0
    alert_delay_s: float = 0.0


@dataclass
class SteeringFaultInjectionConfig:
    """Distance-triggered steering fault injection."""

    enabled: bool = False
    mode: SteeringFaultInjectionMode | str = SteeringFaultInjectionMode.ANGLE_OFFSET
    trigger_distance_m: float = 0.0
    target_delta_deg: float = 0.0
    ramp_time_s: float = 1.0
    max_abs_delta_deg: float = 90.0
    once_per_run: bool = True

    warning_triangle_enabled: bool = False
    warn_delay_s: float = 0.0
    warning_triangle_max_duration_s: float = 5.0

    seat_relay_vibration: SeatRelayVibrationConfig = field(default_factory=SeatRelayVibrationConfig)


@dataclass
class FaultInjectionConfig:
    """Fault-injection groups for one run profile."""

    steering: SteeringFaultInjectionConfig = field(default_factory=SteeringFaultInjectionConfig)
