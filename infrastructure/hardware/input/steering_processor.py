"""SteeringProcessor: pipeline from a raw SDL2 axis value to derivatives."""
from core.context import ControlLoopContext
from infrastructure.hardware.input.axis_reader import AxisReader
from infrastructure.hardware.input.signal_processing import DirtyDerivativeFilter


class SteeringProcessor:
    """Process a raw axis value into angle, velocity, acceleration and jerk in the context."""

    def __init__(
        self,
        axis_reader: AxisReader,
        max_rotation_deg: float,
        derivative_tau: float = 0.05,
    ):
        """Initialise the AxisReader binding and the DirtyDerivativeFilter."""
        self._reader = axis_reader
        self._half_rotation = max_rotation_deg / 2.0
        self._filter = DirtyDerivativeFilter(tau=derivative_tau)

        self._first_loop: bool = True

    @property
    def is_first_loop(self) -> bool:
        """True until a full cycle has been executed."""
        return self._first_loop

    def process(self, raw_axis_value: int, context: ControlLoopContext) -> None:
        """Process a raw axis value and write the results into the context."""
        normalized = self._reader.read_normalized(raw_axis_value)
        current_angle = -normalized * self._half_rotation

        if self._first_loop:
            self._filter.reset(initial_position=current_angle)
            context.wheel.angle = current_angle
            self._first_loop = False
            return

        context.wheel.angle = current_angle

        self._filter.update(current_angle, context.dt)
        context.wheel.velocity = self._filter.velocity
        context.wheel.acceleration = self._filter.acceleration
        context.wheel.jerk = self._filter.jerk