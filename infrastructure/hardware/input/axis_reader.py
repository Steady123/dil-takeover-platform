"""Generic axis reader for SDL2 input values.

Converts raw SDL2 axis values into normalised ranges for steering and
pedals.
"""

# SDL2 axis constants
_SDL2_AXIS_MAX = 32767
_SDL2_AXIS_MIN = -32768


class AxisReader:
    """Read and normalise a single SDL2 axis."""

    def __init__(
        self,
        axis_index: int,
        inverted: bool = False,
        deadzone: float = 0.0,
        symmetric: bool = False,
    ):
        """Initialise the AxisReader with axis and normalisation parameters.

        Args:
            axis_index: SDL2 axis index.
            inverted: Whether the physical axis direction is reversed.
            deadzone: Threshold as a fraction of full scale.
            symmetric: Whether output should be ``[-1.0, 1.0]`` instead of ``[0.0, 1.0]``.
        """
        self._axis_index = axis_index
        self._inverted = inverted
        self._deadzone = max(0.0, min(deadzone, 0.5))  # Clamp to a sensible range.
        self._symmetric = symmetric

    @property
    def axis_index(self) -> int:
        """SDL2 axis index."""
        return self._axis_index

    def read_normalized(self, raw_value: int) -> float:
        """Convert a raw SDL2 axis value into the configured normalised range.

        Args:
            raw_value: SDL2 raw axis value in ``[-32768, 32767]``.

        Returns:
            Unitless axis value in ``[-1.0, 1.0]`` or ``[0.0, 1.0]``.
        """
        if self._symmetric:
            return self._normalize_symmetric(raw_value)
        return self._normalize_unipolar(raw_value)

    def _normalize_symmetric(self, raw: int) -> float:
        """Symmetric normalisation for a steering wheel.

        Raw -32768 -> -1.0,  raw 0 -> 0.0,  raw +32767 -> +1.0.
        """
        normalized = raw / _SDL2_AXIS_MAX

        # Clamp to exactly -1.0..+1.0.
        normalized = max(-1.0, min(1.0, normalized))

        # Deadzone around centre.
        if abs(normalized) < self._deadzone:
            return 0.0

        return normalized

    def _normalize_unipolar(self, raw: int) -> float:
        """Normalise a pedal axis to a unitless value in ``[0.0, 1.0]``."""
        if self._inverted:
            # Inverted: +32767=idle(0.0), -32768=full(1.0).
            normalized = (_SDL2_AXIS_MAX - raw) / (_SDL2_AXIS_MAX - _SDL2_AXIS_MIN)
        else:
            # Standard: -32768=idle(0.0), +32767=full(1.0).
            normalized = (raw - _SDL2_AXIS_MIN) / (_SDL2_AXIS_MAX - _SDL2_AXIS_MIN)

        # Clamp to 0.0..1.0.
        normalized = max(0.0, min(1.0, normalized))

        # Deadzone at the lower end.
        if normalized < self._deadzone:
            return 0.0

        # Rescale to use the full range after the dead zone.
        return (normalized - self._deadzone) / (1.0 - self._deadzone)
