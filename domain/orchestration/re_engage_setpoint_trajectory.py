"""Smooth setpoint trajectory for MANUAL -> AUTO hand-back."""

from __future__ import annotations

import math

from core.context import ControlLoopContext
from core.enums import AUTO_STATES, MANUAL_STATES, SystemState
from domain.primitives.smoothstep import smoothstep


class ReEngageSetpointTrajectory:
    """Shape the PID setpoint across re-engage with a smoothstep S-curve.

    An optional rate cap (``max_slew_deg_s``) bounds how fast the shaped
    setpoint may move. It matters when the live goal jumps after the
    trajectory has started, for example when CarMaker reveals the IPGDriver
    demand only once the steering DVA write is released. While the cap
    binds, the trajectory stays active beyond ``ramp_time_s`` until it has
    caught up with the live goal.
    """

    def __init__(self, ramp_time_s: float, max_slew_deg_s: float = 0.0) -> None:
        """Initialise with a ramp duration (s) and a rate cap (deg/s, ``0.0`` = no cap)."""
        self.ramp_time_s = max(0.0, ramp_time_s)
        self.max_slew_deg_s = max(0.0, max_slew_deg_s)
        self._active = False
        self._elapsed_s = 0.0
        self._start_angle = 0.0
        self._last_angle = 0.0
        self._last_state = SystemState.INIT

    @property
    def enabled(self) -> bool:
        """Return whether setpoint shaping is enabled."""
        return self.ramp_time_s > 0.0

    @property
    def active(self) -> bool:
        """Return whether a trajectory is currently in progress."""
        return self._active

    def apply(
        self,
        current_state: SystemState,
        context: ControlLoopContext,
        *,
        preview_only: bool = False,
    ) -> None:
        """Shape effective target; *preview_only* skips time advancement."""
        if not self.enabled:
            return
        assert self.ramp_time_s > 0.0

        prev_state = self._last_state
        if not preview_only:
            self._last_state = current_state

        entered_re_engage = (
            current_state == SystemState.RE_ENGAGING
            and prev_state in MANUAL_STATES
        )
        if entered_re_engage and not preview_only:
            self._active = True
            self._elapsed_s = 0.0
            self._start_angle = context.wheel.angle
            self._last_angle = context.wheel.angle

        if current_state not in AUTO_STATES:
            if not preview_only:
                self._active = False
            return

        if not self._active:
            return

        if not preview_only:
            self._elapsed_s += context.dt

        goal = context.sim.effective_target_angle
        goal_velocity = context.sim.effective_target_velocity
        alpha = self._elapsed_s / self.ramp_time_s
        if alpha >= 1.0:
            angle, velocity = goal, goal_velocity
        else:
            start = self._start_angle
            s, ds = smoothstep(alpha)
            delta = goal - start
            angle = start + s * delta
            velocity = s * goal_velocity + delta * ds / self.ramp_time_s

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
