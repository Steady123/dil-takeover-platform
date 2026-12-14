"""Typed debug snapshot dataclasses for algorithm telemetry."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(slots=True)
class PidDebug:
    """Per-cycle debug output of :class:`PidAngleController`."""

    error_angle: float = 0.0
    effective_target_angle: float = 0.0
    effective_target_velocity: float = 0.0
    p_term: float = 0.0
    i_term: float = 0.0
    d_term_raw: float = 0.0
    d_term: float = 0.0
    d_fade: float = 0.0
    ff_vel_term: float = 0.0
    ff_friction_term: float = 0.0
    raw_output: float = 0.0
    clamped_output: float = 0.0
    integral_error: float = 0.0
    is_saturated: bool = False
    rate_limited: bool = False
    zero_cross_fired: bool = False
    cond_int_active: bool = False

    def to_dict(self) -> dict[str, float | int | bool]:
        """Return a flat dict representation of this snapshot.

        Returns:
            Mapping of field name to value, suitable for telemetry serialisation.
            Prefer this method over ``asdict()`` to keep callers independent of
            the underlying dataclass implementation.
        """
        return asdict(self)


@dataclass(slots=True)
class SteeringFeelDebug:
    """Per-cycle debug output of :class:`ScheduledSteeringFeelModel`."""

    speed_factor: float = 0.0
    kp: float = 0.0
    kd: float = 0.0
    angle_soft: float = 0.0
    centering_torque: float = 0.0
    damping_torque: float = 0.0
    velocity_damping: float = 0.0
    friction_torque: float = 0.0
    lateral_torque: float = 0.0
    total_before_clamp: float = 0.0
    total_after_clamp: float = 0.0
    total_after_slew: float = 0.0
    fallback_active: bool = False

    def to_dict(self) -> dict[str, float | int | bool]:
        """Return a flat dict representation of this snapshot.

        Returns:
            Mapping of field name to value, suitable for telemetry serialisation.
            Prefer this method over ``asdict()`` to keep callers independent of
            the underlying dataclass implementation.
        """
        return asdict(self)


@dataclass(slots=True)
class TakeoverDebug:
    """Per-cycle debug output of :class:`ThresholdTakeoverModel`."""

    to_hard_enter: int = 0
    to_hard_exit: int = 0
    to_soft_enter: int = 0
    to_soft_exit: int = 0
    to_hard_latched: int = 0
    to_soft_latched: int = 0
    to_raw_is_hard: int = 0
    to_raw_is_soft: int = 0
    to_torque_est: float = 0.0

    def to_dict(self) -> dict[str, float | int]:
        """Return a flat dict representation of this snapshot.

        Returns:
            Mapping of field name to value, suitable for telemetry serialisation.
            Prefer this method over ``asdict()`` to keep callers independent of
            the underlying dataclass implementation.
        """
        return asdict(self)
