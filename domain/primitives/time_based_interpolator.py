"""Generic time-based linear interpolator for state-transition blending."""

from __future__ import annotations


class TimeBasedInterpolator:
    """Linearly interpolate a scalar value over a configurable time window.

    Usage::

        interp = TimeBasedInterpolator(blend_time_s=0.2)
        interp.start(from_value=prev)
        blended = interp.tick(target, dt)
    """

    def __init__(self, blend_time_s: float = 0.2) -> None:
        """Initialise with the default blend duration in seconds."""
        self._blend_time_s = blend_time_s
        self._active: bool = False
        self._elapsed_s: float = 0.0
        self._start_value: float = 0.0

    @property
    def blend_time_s(self) -> float:
        """Return the configured blend duration."""
        return self._blend_time_s

    @blend_time_s.setter
    def blend_time_s(self, value: float) -> None:
        self._blend_time_s = value

    @property
    def is_active(self) -> bool:
        """Return ``True`` while an interpolation is in progress."""
        return self._active

    @property
    def alpha(self) -> float:
        """Blend progress: 0.0 = start, 1.0 = complete."""
        if not self._active or self._blend_time_s <= 0:
            return 1.0
        return min(1.0, self._elapsed_s / self._blend_time_s)

    @property
    def elapsed_s(self) -> float:
        """Return the elapsed time since the blend started."""
        return self._elapsed_s

    @property
    def start_value(self) -> float:
        """Return the start value for the current interpolation."""
        return self._start_value

    def start(self, from_value: float, blend_time_s: float | None = None) -> None:
        """Begin a new interpolation from *from_value* toward the tick target."""
        self._start_value = from_value
        self._elapsed_s = 0.0
        if blend_time_s is not None:
            self._blend_time_s = blend_time_s
        self._active = self._blend_time_s > 0

    def tick(self, target_value: float, dt: float) -> float:
        """Advance the interpolation by *dt* seconds and return the blended value.

        When no interpolation is active, returns *target_value* unchanged.

        Args:
            target_value: The destination value being interpolated toward.
            dt: Time step in s. Must be >= 0.

        Returns:
            The interpolated scalar for this cycle.  Equals *target_value* once
            the blend window has elapsed or when no interpolation is active.
        """
        if not self._active:
            return target_value

        self._elapsed_s += dt
        a = self.alpha

        if a >= 1.0:
            self._active = False
            return target_value

        return (1.0 - a) * self._start_value + a * target_value

    def reset(self) -> None:
        """Cancel any active interpolation."""
        self._active = False
        self._elapsed_s = 0.0
        self._start_value = 0.0
