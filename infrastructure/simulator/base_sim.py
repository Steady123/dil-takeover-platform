"""Abstract base interface for all simulator adapters."""
from abc import ABC, abstractmethod

from core.context import ControlLoopContext
from core.results import ControlCommand


class BaseSimulator(ABC):
    """Abstract base class for all simulator interfaces.

    Guarantees interchangeability between Mock, TCP, UDP, etc.
    """

    @abstractmethod
    def update_context(self, context: ControlLoopContext) -> None:
        """Read data from the simulator and write it into the context."""
        pass

    @abstractmethod
    def apply_command(self, command: ControlCommand) -> None:
        """Send the computed control command to the simulator."""
        pass

    @abstractmethod
    def shutdown(self) -> None:
        """Tear connections down cleanly on shutdown."""
        pass

    def get_debug_info(self) -> dict:
        """Return diagnostic information. Default: empty."""
        return {}

    def start_simulation(self, delay_s: float = 0.0) -> None:
        """Start a deferred simulator run if the backend supports it."""
        del delay_s