"""Cubic smoothstep primitive shared by ramped steering transitions."""

from __future__ import annotations


def smoothstep(alpha: float) -> tuple[float, float]:
    """Return cubic smoothstep ``s(a)`` and its derivative ``s'(a)``.

    ``alpha`` is clamped to ``[0, 1]`` before evaluation. The smoothstep
    ``s(a) = a^2 (3 - 2a)`` gives a C1-continuous ramp (zero slope at both
    ends); the derivative ``s'(a) = 6 a (1 - a)`` is returned so callers can
    propagate a velocity feed-forward through the ramp.
    """
    a = max(0.0, min(1.0, alpha))
    smooth = a * a * (3.0 - 2.0 * a)
    derivative = 6.0 * a * (1.0 - a)
    return smooth, derivative
