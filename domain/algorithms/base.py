"""Abstract base classes for the pluggable algorithm strategies."""

from abc import ABC, abstractmethod

from core.context import ControlLoopContext
from core.results import ControlCommand


class BaseTakeoverDetector(ABC):
    """Base class for takeover-detection algorithms.

    ``evaluate()`` runs in every cycle and in every system state, before the
    state machine. It has to

    - write ``takeover_detected``, ``takeover_level``, ``takeover_reason`` and
      ``soft_accel_intensity`` in ``context.flags``. They are cleared at the
      start of every cycle.
    - report no takeover outside ``AUTO_STATES``. A detector that keeps
      ``takeover_detected`` true holds the system in ``DRIVER_OVERRIDE``.
    - reset its own state there. The orchestrator never calls
      ``reset_state()`` on a detector.
    """

    @abstractmethod
    def evaluate(self, context: ControlLoopContext) -> None:
        """Evaluate driver inputs and publish takeover flags into *context*."""

    def reset_state(self) -> None:
        """Clear counters, debounce channels or filters; does nothing by default.

        Only the detector itself and tests call this, see the class docstring.
        """


class BaseControlStrategy(ABC):
    """Base class for control-strategy algorithms.

    Of the returned command, only ``ffb`` and ``sim_selector_cmd`` are used. The
    orchestrator and the pedal router overwrite ``sim_steering_cmd``,
    ``sim_accel_override``, ``sim_accel_cmd`` and ``sim_brake_cmd`` in every cycle.
    Leave ``sim_selector_cmd`` at ``None`` unless the strategy has to shift gears.
    """

    @abstractmethod
    def calculate(self, context: ControlLoopContext) -> ControlCommand:
        """Compute the control command for one cycle."""

    def reset_state(self) -> None:
        """Reset any internal state accumulated since the last reset.

        No-op hook for strategies that carry no state; concrete subclasses
        can override to clear integrators, history buffers, or filter state.
        """
