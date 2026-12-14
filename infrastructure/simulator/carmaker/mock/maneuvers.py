"""Manoeuvre library for the MockCarMaker simulator."""
from __future__ import annotations

import math
from abc import ABC, abstractmethod

from config.run_profile.backends import ManeuverType


class BaseManeuver(ABC):
    """Abstract base class for all manoeuvres."""

    @abstractmethod
    def calculate(self, elapsed_s: float) -> tuple[float, float]:
        """Compute setpoint angle and setpoint velocity."""
        pass


class SineManeuver(BaseManeuver):
    """Permanent sine (slalom). Runs forever."""

    def __init__(self, amplitude_deg: float, duration_s: float):
        """Initialise the sine with amplitude (deg) and period (seconds)."""
        self._amplitude = amplitude_deg
        self._freq = 1.0 / duration_s

    def calculate(self, elapsed_s: float) -> tuple[float, float]:
        """Compute the sine angle and its derivative at ``elapsed_s``."""
        omega = 2.0 * math.pi * self._freq
        angle = self._amplitude * math.sin(omega * elapsed_s)
        velocity = self._amplitude * omega * math.cos(omega * elapsed_s)
        return angle, velocity


class StepManeuver(BaseManeuver):
    """Hard step response after a delay."""

    def __init__(self, amplitude_deg: float, delay_s: float):
        """Initialise the step with target amplitude and start delay."""
        self._amplitude = amplitude_deg
        self._delay = delay_s

    def calculate(self, elapsed_s: float) -> tuple[float, float]:
        """Return 0 before ``delay_s``, then constant amplitude (velocity = 0)."""
        if elapsed_s >= self._delay:
            return self._amplitude, 0.0
        return 0.0, 0.0


class CurveManeuver(BaseManeuver):
    """Smooth turn-in via a cosine ramp, then hold."""

    def __init__(self, amplitude_deg: float, delay_s: float, duration_s: float):
        """Initialise the curve with amplitude, start delay and ramp duration."""
        self._amplitude = amplitude_deg
        self._delay = delay_s
        self._duration = duration_s

    def calculate(self, elapsed_s: float) -> tuple[float, float]:
        """Compute position and velocity along the cosine ramp."""
        if elapsed_s < self._delay:
            return 0.0, 0.0

        if elapsed_s < self._delay + self._duration:
            t_ramp = elapsed_s - self._delay
            progress = t_ramp / self._duration
            angle = (self._amplitude / 2.0) * (1.0 - math.cos(math.pi * progress))
            velocity = (self._amplitude / 2.0) * (math.pi / self._duration) * math.sin(math.pi * progress)
            return angle, velocity

        return self._amplitude, 0.0


class LaneChangeManeuver(BaseManeuver):
    """Overtake manoeuvre: sine for exactly one period with smooth ramp-in."""

    _RAMP_DURATION_S = 0.5

    def __init__(self, amplitude_deg: float, delay_s: float, duration_s: float):
        """Initialise the lane change with amplitude, start delay and period."""
        self._amplitude = amplitude_deg
        self._delay = delay_s
        self._duration = duration_s
        self._freq = 1.0 / duration_s

    def calculate(self, elapsed_s: float) -> tuple[float, float]:
        """Compute the lane-change angle including the smooth ramp-in."""
        if elapsed_s < self._delay:
            return 0.0, 0.0

        if elapsed_s >= self._delay + self._duration:
            return 0.0, 0.0

        t = elapsed_s - self._delay
        omega = 2.0 * math.pi * self._freq

        raw_angle = self._amplitude * math.sin(omega * t)
        raw_vel = self._amplitude * omega * math.cos(omega * t)

        if t < self._RAMP_DURATION_S:
            ramp_progress = t / self._RAMP_DURATION_S
            envelope = (1.0 - math.cos(math.pi * ramp_progress)) / 2.0
            envelope_dot = (math.pi / (2.0 * self._RAMP_DURATION_S)) * math.sin(math.pi * ramp_progress)

            angle = raw_angle * envelope
            velocity = (raw_vel * envelope) + (raw_angle * envelope_dot)
            return angle, velocity

        return raw_angle, raw_vel


def create_maneuver(
    maneuver_type: ManeuverType,
    amplitude_deg: float,
    delay_s: float,
    duration_s: float,
) -> BaseManeuver:
    """Factory function: build the matching manoeuvre object."""
    if maneuver_type == ManeuverType.SINE:
        return SineManeuver(amplitude_deg, duration_s)

    if maneuver_type == ManeuverType.STEP:
        return StepManeuver(amplitude_deg, delay_s)

    if maneuver_type == ManeuverType.CURVE:
        return CurveManeuver(amplitude_deg, delay_s, duration_s)

    if maneuver_type == ManeuverType.LANE_CHANGE:
        return LaneChangeManeuver(amplitude_deg, delay_s, duration_s)

    raise ValueError(f"Unknown ManeuverType: {maneuver_type}")