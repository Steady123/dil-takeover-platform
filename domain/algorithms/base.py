"""Abstract base classes for the pluggable algorithm strategies."""

from abc import ABC, abstractmethod

from core.context import ControlLoopContext
from core.results import ControlCommand


class BaseTakeoverDetector(ABC):
    """Base class for takeover-detection algorithms."""

    @abstractmethod
    def evaluate(self, context: ControlLoopContext) -> None:
        """Evaluate driver inputs and publish takeover flags into *context*."""

    def reset_state(self) -> None:
        """Reset any internal state accumulated since the last reset.

        No-op hook for detectors that carry no state; concrete subclasses
        can override to clear counters, debounce channels, or history buffers.
        """


class BaseControlStrategy(ABC):
    """Base class for control-strategy algorithms."""

    @abstractmethod
    def calculate(self, context: ControlLoopContext) -> ControlCommand:
        """Compute the control command for one cycle."""

    def reset_state(self) -> None:
        """Reset any internal state accumulated since the last reset.

        No-op hook for strategies that carry no state; concrete subclasses
        can override to clear integrators, history buffers, or filter state.
        """
