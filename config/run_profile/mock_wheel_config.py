"""Scripted driver input for the mock wheel."""
from dataclasses import dataclass
from enum import Enum


class MockPedal(Enum):
    """Pedal that the mock driver can press."""
    BRAKE = "BRAKE"
    ACCELERATOR = "ACCELERATOR"


@dataclass
class MockWheelConfig:
    """One pedal press and one press of the autopilot button for :class:`MockWheel`.

    All times are in s from the start of the program. The defaults press nothing.
    """
    pedal: MockPedal = MockPedal.BRAKE
    pedal_value: float = 0.0              # 0.0-1.0; 0.0 = no pedal press
    # After the 1 s in which automated driving ignores a takeover.
    pedal_start_s: float = 3.0
    pedal_duration_s: float = 1.0
    autopilot_button_time_s: float = 0.0  # 0.0 = button not pressed
