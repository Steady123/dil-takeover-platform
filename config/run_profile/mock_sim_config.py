"""Mock-simulator configuration."""
from dataclasses import dataclass

from config.run_profile.backends import ManeuverType


@dataclass
class MockSimConfig:
    """Parameters for :class:`MockCarMakerParametric`."""
    maneuver: ManeuverType = ManeuverType.LANE_CHANGE
    amplitude_deg: float = 90.0
    vehicle_speed_kmh: float = 100.0
    maneuver_delay_s: float = 2.0
    maneuver_duration_s: float = 6.0
