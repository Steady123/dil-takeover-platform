"""Smooth setpoint trajectory for MANUAL -> AUTO hand-back and auto entry."""

from __future__ import annotations

import math

from core.context import ControlLoopContext
from core.enums import AUTO_STATES, MANUAL_STATES, SystemState
from domain.primitives.smoothstep import smoothstep

# Peak of the smoothstep derivative s'(0.5) = 1.5. A ramp of duration
# 1.5 * |delta| / rate therefore never exceeds ``rate`` deg/s.
_SMOOTHSTEP_PEAK_SLOPE = 1.5

_AUTO_ENTRY_ORIGINS = frozenset({SystemState.INIT, SystemState.IDLE})


class ReEngageSetpointTrajectory:
    """Shape the PID setpoint with a smoothstep S-curve on entry into automation.

    An episode starts at the current wheel angle (deg) and moves the effective
    target towards the live effective target. Two triggers start an episode:

    * ``RE_ENGAGING`` entered from a manual state: fixed duration
      ``ramp_time_s`` in s (``0.0`` disables this trigger).
    * ``AUTOMATED_DRIVING`` entered from ``INIT`` or ``IDLE``: duration
      ``max(auto_entry_min_ramp_time_s, 1.5 * |goal - start| / auto_entry_max_rate_deg_s)``
      in s, computed once at entry. The factor 1.5 keeps the peak setpoint
      velocity at ``auto_entry_max_rate_deg_s`` deg/s (``0.0`` disables this
      trigger).

    An optional rate cap (``max_slew_deg_s``) bounds how fast the shaped
    setpoint may move in either episode. It matters when the live goal jumps
    after the episode has started, for example when CarMaker reveals the
    IPGDriver demand only once the steering DVA write is released. While the
    cap binds, the episode stays active beyond its ramp duration until it has
    caught up with the live goal.

    The episode runs on through ``RE_ENGAGING -> AUTOMATED_DRIVING`` and ends
    when the ramp completes (and the cap no longer binds) or a non-AUTO state
    is entered.
    """

    def __init__(
        self,
        ramp_time_s: float,
        max_slew_deg_s: float = 0.0,
        auto_entry_max_rate_deg_s: float = 0.0,
        auto_entry_min_ramp_time_s: float = 1.0,
    ) -> None:
        """Initialise the trajectory.

        Args:
            ramp_time_s: Re-engage ramp duration in s; ``0.0`` disables it.
            max_slew_deg_s: Rate cap of the shaped setpoint in deg/s;
                ``0.0`` means no cap.
            auto_entry_max_rate_deg_s: Peak setpoint velocity of the auto-entry
                ramp in deg/s; ``0.0`` disables it.
            auto_entry_min_ramp_time_s: Lower bound of the auto-entry ramp
                duration in s.
        """
        self.ramp_time_s = max(0.0, ramp_time_s)
        self.max_slew_deg_s = max(0.0, max_slew_deg_s)
        self.auto_entry_max_rate_deg_s = max(0.0, auto_entry_max_rate_deg_s)
        self.auto_entry_min_ramp_time_s = max(0.0, auto_entry_min_ramp_time_s)
        self._active = False
        self._elapsed_s = 0.0
        self._start_angle = 0.0
        self._last_angle = 0.0
        self._episode_ramp_s = 0.0
        self._last_state = SystemState.INIT

    @property
    def enabled(self) -> bool:
        """Return whether the re-engage trigger is enabled."""
        return self.ramp_time_s > 0.0

    @property
    def auto_entry_enabled(self) -> bool:
        """Return whether the INIT/IDLE -> AUTOMATED_DRIVING trigger is enabled."""
        return self.auto_entry_max_rate_deg_s > 0.0

    @property
    def active(self) -> bool:
        """Return whether a trajectory is currently in progress."""
        return self._active

    @property
    def episode_ramp_time_s(self) -> float:
        """Return the duration in s of the current or last episode."""
        return self._episode_ramp_s

    def apply(
        self,
        current_state: SystemState,
        context: ControlLoopContext,
        *,
        preview_only: bool = False,
    ) -> None:
        """Shape effective target; *preview_only* skips time advancement."""
        if not (self.enabled or self.auto_entry_enabled):
            return

        prev_state = self._last_state
        if not preview_only:
            self._last_state = current_state
            self._maybe_start_episode(prev_state, current_state, context)

        if current_state not in AUTO_STATES:
            if not preview_only:
                self._active = False
            return

        if not self._active:
            return

        if not preview_only:
            self._elapsed_s += context.dt

        ramp_s = self._episode_ramp_s
        goal = context.sim.effective_target_angle
        goal_velocity = context.sim.effective_target_velocity
        alpha = self._elapsed_s / ramp_s
        if alpha >= 1.0:
            angle, velocity = goal, goal_velocity
        else:
            start = self._start_angle
            s, ds = smoothstep(alpha)
            delta = goal - start
            angle = start + s * delta
            velocity = s * goal_velocity + delta * ds / ramp_s

        angle, velocity, capped = self._cap_rate(angle, velocity, context.dt)
        if alpha >= 1.0 and not capped:
            # Caught up with the live goal: hand over to the unshaped target.
            if not preview_only:
                self._active = False
            return

        context.sim.effective_target_angle = angle
        context.sim.effective_target_velocity = velocity
        if not preview_only:
            self._last_angle = angle

    def _cap_rate(self, angle: float, velocity: float, dt: float) -> tuple[float, float, bool]:
        """Limit the step from the last live setpoint to ``max_slew_deg_s * dt`` (deg).

        Returns the (possibly capped) angle in deg, the velocity in deg/s and
        whether the cap was binding. A binding cap replaces the velocity with
        the applied slew rate so the PID feed-forward matches the setpoint.
        """
        if self.max_slew_deg_s <= 0.0 or dt <= 0.0:
            return angle, velocity, False
        max_step = self.max_slew_deg_s * dt
        step = angle - self._last_angle
        if abs(step) <= max_step:
            return angle, velocity, False
        capped_step = math.copysign(max_step, step)
        return self._last_angle + capped_step, capped_step / dt, True

    def _maybe_start_episode(
        self,
        prev_state: SystemState,
        current_state: SystemState,
        context: ControlLoopContext,
    ) -> None:
        if (self.enabled
                and current_state == SystemState.RE_ENGAGING
                and prev_state in MANUAL_STATES):
            self._start_episode(self.ramp_time_s, context)
        elif (self.auto_entry_enabled
                and current_state == SystemState.AUTOMATED_DRIVING
                and prev_state in _AUTO_ENTRY_ORIGINS):
            delta = abs(context.sim.effective_target_angle - context.wheel.angle)
            duration = max(
                self.auto_entry_min_ramp_time_s,
                _SMOOTHSTEP_PEAK_SLOPE * delta / self.auto_entry_max_rate_deg_s,
            )
            self._start_episode(duration, context)

    def _start_episode(self, ramp_s: float, context: ControlLoopContext) -> None:
        if ramp_s <= 0.0:
            # A zero-length episode would divide by zero; the live target applies.
            self._active = False
            return
        self._active = True
        self._elapsed_s = 0.0
        self._start_angle = context.wheel.angle
        self._last_angle = context.wheel.angle
        self._episode_ramp_s = ramp_s
