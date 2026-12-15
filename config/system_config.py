"""System-wide constants that never change between sessions."""

import math


class SystemConfig:
    """Hardware-independent timing and runtime constants."""

    # --- Timing ---
    REFERENCE_LOOP_HZ = 100
    LOOP_HZ = 100

    # --- dt plausibility window ---
    # Measured dt outside [nominal*MIN, nominal*MAX] is replaced by
    # nominal period (debugger pause / GC stall / scheduler hiccup).
    DT_PLAUSIBLE_MIN_FACTOR = 0.5
    DT_PLAUSIBLE_MAX_FACTOR = 2.0

    @classmethod
    def resolve_loop_hz(cls, loop_hz: int | float | None = None) -> float:
        """Return a validated loop frequency, defaulting to the system setting."""
        rate = cls.LOOP_HZ if loop_hz is None else loop_hz
        if (
            isinstance(rate, bool)
            or not isinstance(rate, int | float)
            or not math.isfinite(rate)
            or rate <= 0
        ):
            raise ValueError(f"loop_hz must be a positive finite number, got {rate!r}")
        return float(rate)

    @classmethod
    def scale_cycle_count(
        cls,
        reference_cycles: int,
        loop_hz: int | float | None = None,
        *,
        name: str = "reference_cycles",
    ) -> int:
        """Scale a 100 Hz reference count without shortening its duration.

        ``name`` is the name of the value in error messages.
        """
        if isinstance(reference_cycles, bool) or not isinstance(reference_cycles, int):
            raise TypeError(f"{name} must be an integer, got {reference_cycles!r}")
        if reference_cycles < 0:
            raise ValueError(f"{name} must be non-negative, got {reference_cycles}")
        rate = cls.resolve_loop_hz(loop_hz)
        return math.ceil(reference_cycles * rate / cls.REFERENCE_LOOP_HZ)

    @classmethod
    def scale_per_cycle_value(
        cls,
        reference_value: float,
        loop_hz: int | float | None = None,
    ) -> float:
        """Scale a per-cycle threshold to preserve its equivalent per-second value."""
        rate = cls.resolve_loop_hz(loop_hz)
        if not math.isfinite(reference_value):
            raise ValueError("reference_value must be finite")
        return reference_value * cls.REFERENCE_LOOP_HZ / rate
