"""Abstract base interface for all steering-wheel hardware (physical and mock)."""
from abc import ABC, abstractmethod

from core.context import ControlLoopContext
from core.results import ControlCommand


class BaseWheel(ABC):
    """Abstract interface for all steering wheel hardware (physical and mock)."""

    @abstractmethod
    def wake_up_sensors(self) -> None:
        """Run a one-off sensor calibration before the control loop."""
        pass

    @abstractmethod
    def update_context(self, context: ControlLoopContext) -> None:
        """Reads hardware sensors and injects the data into the context."""
        pass

    @abstractmethod
    def apply_command(self, command: ControlCommand) -> None:
        """Translates the algorithm's torque request into hardware actuation."""
        pass

    @abstractmethod
    def shutdown(self) -> None:
        """Safely zeroes out forces and releases the USB/hardware locks."""
        pass

    @property
    def steering_reading_confirmed(self) -> bool:
        """Return whether the steering angle comes from a real sensor reading.

        Adapters whose driver may report a placeholder value (0) before the
        first real reading override this; the default is ``True``.
        """
        return True

    def ffb_snapshot(self) -> dict[str, int]:
        """Return per-cycle FFB pipeline counters, or ``{}`` if not applicable."""
        return {}