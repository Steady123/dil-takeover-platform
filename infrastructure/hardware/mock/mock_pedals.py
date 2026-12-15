"""MockPedals: press one pedal at a set time, for runs without hardware."""
from config.run_profile.mock_wheel_config import MockPedal, MockWheelConfig
from core.context import ControlLoopContext


class MockPedals:
    """Write the pedal press from a :class:`MockWheelConfig` into the context."""

    def __init__(self, config: MockWheelConfig):
        """Store the scripted input."""
        self._cfg = config

    def update(self, context: ControlLoopContext, elapsed_s: float) -> None:
        """Write the pedal values at ``elapsed_s`` seconds after the program start."""
        cfg = self._cfg
        is_pressed = cfg.pedal_start_s <= elapsed_s < cfg.pedal_start_s + cfg.pedal_duration_s
        value = cfg.pedal_value if is_pressed else 0.0
        context.pedals.accelerator = value if cfg.pedal == MockPedal.ACCELERATOR else 0.0
        context.pedals.brake = value if cfg.pedal == MockPedal.BRAKE else 0.0
