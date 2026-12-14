"""Signal processing for steering-wheel data."""


class DirtyDerivativeFilter:
    """Cascaded dirty derivatives with a configurable tau."""

    def __init__(self, tau: float = 0.05):
        """Initialise the filter with the desired time constant ``tau``."""
        self._tau = tau

        # State storage.
        self._prev_position: float = 0.0
        self._prev_velocity: float = 0.0
        self._prev_acceleration: float = 0.0
        self._prev_jerk: float = 0.0
        self._first_sample: bool = True

    @property
    def velocity(self) -> float:
        """Currently filtered velocity (1st derivative)."""
        return self._prev_velocity

    @property
    def acceleration(self) -> float:
        """Currently filtered acceleration (2nd derivative)."""
        return self._prev_acceleration

    @property
    def jerk(self) -> float:
        """Currently filtered jerk (3rd derivative)."""
        return self._prev_jerk

    def reset(self, initial_position: float = 0.0) -> None:
        """Reset the filter to a known initial state."""
        self._prev_position = initial_position
        self._prev_velocity = 0.0
        self._prev_acceleration = 0.0
        self._prev_jerk = 0.0
        self._first_sample = True

    def update(self, position: float, dt: float) -> None:
        """Compute filtered velocity, acceleration and jerk from a new position."""
        if self._first_sample:
            self._prev_position = position
            self._first_sample = False
            return

        if dt <= 0:
            return

        alpha = self._tau / (self._tau + dt)
        beta = dt / (self._tau + dt)

        # Velocity (1st derivative).
        raw_vel = (position - self._prev_position) / dt
        curr_vel = (alpha * self._prev_velocity) + (beta * raw_vel)

        # Acceleration (2nd derivative).
        raw_accel = (curr_vel - self._prev_velocity) / dt
        curr_accel = (alpha * self._prev_acceleration) + (beta * raw_accel)

        # Jerk (3rd derivative).
        raw_jerk = (curr_accel - self._prev_acceleration) / dt
        curr_jerk = (alpha * self._prev_jerk) + (beta * raw_jerk)

        # Store state.
        self._prev_position = position
        self._prev_velocity = curr_vel
        self._prev_acceleration = curr_accel
        self._prev_jerk = curr_jerk


class LowPassFilter:
    """Simple first-order low-pass (EMA) for an already-existing signal."""

    def __init__(self, tau: float = 0.02):
        """Initialise the low-pass filter with the desired time constant ``tau``."""
        self._tau = tau
        self._value: float = 0.0
        self._first_sample: bool = True

    @property
    def value(self) -> float:
        """Current filtered value."""
        return self._value

    def reset(self, initial_value: float = 0.0) -> None:
        """Reset the filter to a known initial state."""
        self._value = initial_value
        self._first_sample = True

    def update(self, raw: float, dt: float) -> float:
        """Filter a new raw value and return the filtered value."""
        if self._first_sample:
            self._value = raw
            self._first_sample = False
            return self._value

        if dt <= 0:
            return self._value

        alpha = self._tau / (self._tau + dt)
        beta = dt / (self._tau + dt)
        self._value = alpha * self._value + beta * raw
        return self._value