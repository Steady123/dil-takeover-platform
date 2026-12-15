"""MockButtons: press steering-wheel buttons without hardware."""
from dataclasses import dataclass, field

from config.hardware_config import HardwareConfig
from config.run_profile.mock_wheel_config import MockWheelConfig
from core.context import ControlLoopContext


@dataclass
class MockButtonConfig:
    """Buttons that are held during the whole run."""
    held_buttons: list[int] = field(default_factory=list)


class MockButtons:
    """Write held buttons and the scripted autopilot button into the context."""

    def __init__(self, config: MockWheelConfig, button_config: MockButtonConfig | None = None):
        """Store the scripted input and the held buttons."""
        self._press_time_s = config.autopilot_button_time_s
        self._held_buttons = button_config.held_buttons if button_config else []

    def update(self, context: ControlLoopContext, elapsed_s: float) -> None:
        """Write the button states at ``elapsed_s`` seconds after the program start."""
        pressed = {index: True for index in self._held_buttons}
        # Never released: the platform reacts only to the moment of pressing,
        # and a short press could be missed by a late cycle.
        if 0.0 < self._press_time_s <= elapsed_s:
            pressed[HardwareConfig.BUTTON_MAP["SET_SPEED"]] = True
        context.buttons.states = pressed
