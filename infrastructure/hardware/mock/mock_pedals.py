"""MockPedals: simulate pedal inputs (throttle, brake, clutch) for tests without hardware."""
from dataclasses import dataclass

from core.context import ControlLoopContext


@dataclass
class MockPedalConfig:
    """Configuration for simulated pedal inputs."""
    # Static value (0.0-1.0); used when no profile is active.
    accelerator: float = 0.0
    brake: float = 0.0
    clutch: float = 0.0

    # Ramp profile: pedal moves linearly from 0 to the target value
    # over ``ramp_duration_s`` seconds, starting after ``ramp_delay_s``.
    ramp_target: float = 0.0          # target value (0.0-1.0)
    ramp_pedal: str = "accelerator"   # which pedal ("accelerator", "brake", "clutch")
    ramp_delay_s: float = 0.0         # delay before ramp starts
    ramp_duration_s: float = 1.0      # ramp duration


class MockPedals:
    """Simulate pedal inputs based on a :class:`MockPedalConfig`."""

    def __init__(self, config: MockPedalConfig | None = None):
        """Initialise the MockPedals simulator with an optional configuration."""
        self._cfg = config or MockPedalConfig()

    @property
    def config(self) -> MockPedalConfig:
        """Active pedal-simulator configuration."""
        return self._cfg

    def update(self, context: ControlLoopContext, elapsed_s: float) -> None:
        """Write the simulated pedal values into the context."""
        cfg = self._cfg

        # Base values (static).
        accel = cfg.accelerator
        brake = cfg.brake
        clutch = cfg.clutch

        # Apply ramp profile on top of the static values.
        if cfg.ramp_target > 0.0:
            ramp_elapsed = elapsed_s - cfg.ramp_delay_s

            if ramp_elapsed < 0.0:
                ramp_value = 0.0
            elif ramp_elapsed >= cfg.ramp_duration_s:
                ramp_value = cfg.ramp_target
            else:
                ramp_value = cfg.ramp_target * (ramp_elapsed / cfg.ramp_duration_s)

            if cfg.ramp_pedal == "accelerator":
                accel = ramp_value
            elif cfg.ramp_pedal == "brake":
                brake = ramp_value
            elif cfg.ramp_pedal == "clutch":
                clutch = ramp_value

        # Clamp to 0.0-1.0.
        context.pedals.accelerator = max(0.0, min(1.0, accel))
        context.pedals.brake = max(0.0, min(1.0, brake))
        context.pedals.clutch = max(0.0, min(1.0, clutch))