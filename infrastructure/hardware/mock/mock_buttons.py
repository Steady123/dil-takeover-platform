"""MockButtons: simulate button and hat-switch inputs for tests without Fanatec hardware."""
import time
from dataclasses import dataclass, field

from core.context import ControlLoopContext


@dataclass
class MockButtonConfig:
    """Configuration for simulated button inputs."""
    held_buttons: list[int] = field(default_factory=list)

    # Pulsing button: toggled every ``toggle_interval_s``.
    toggle_button: int = -1           # -1 = disabled
    toggle_interval_s: float = 1.0    # toggle interval

    # Static hat value.
    hat: tuple[int, int] = (0, 0)


class MockButtons:
    """Simulate button inputs based on a :class:`MockButtonConfig`."""

    def __init__(self, config: MockButtonConfig | None = None):
        """Initialise the MockButtons simulator with an optional configuration."""
        self._cfg = config or MockButtonConfig()
        self._toggle_state: bool = False
        self._last_toggle_time: float = time.perf_counter()

    @property
    def config(self) -> MockButtonConfig:
        """Active button-simulator configuration."""
        return self._cfg

    def update(self, context: ControlLoopContext, current_time: float) -> None:
        """Write the simulated button states into the context."""
        cfg = self._cfg
        pressed: dict[int, bool] = {}

        # Statically held buttons.
        for btn_idx in cfg.held_buttons:
            pressed[btn_idx] = True

        # Toggle button (pulsing).
        if cfg.toggle_button >= 0:
            if (current_time - self._last_toggle_time) >= cfg.toggle_interval_s:
                self._toggle_state = not self._toggle_state
                self._last_toggle_time = current_time

            if self._toggle_state:
                pressed[cfg.toggle_button] = True

        context.buttons.states = pressed
        context.buttons.hat = cfg.hat