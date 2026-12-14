"""Smooth setpoint trajectory for MANUAL -> AUTO hand-back."""

from __future__ import annotations

from core.context import ControlLoopContext
from core.enums import AUTO_STATES, MANUAL_STATES, SystemState
from domain.primitives.smoothstep import smoothstep


class ReEngageSetpointTrajectory:
    """Shape the PID setpoint across re-engage with a smoothstep S-curve."""

    def __init__(self, ramp_time_s: float) -> None:
        """Initialise the trajectory state with a ramp duration in seconds."""
        self.ramp_time_s = max(0.0, ramp_time_s)
        self._active = False
        self._elapsed_s = 0.0
        self._start_angle = 0.0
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

        if current_state not in AUTO_STATES:
            if not preview_only:
                self._active = False
            return

        if not self._active:
            return

        if not preview_only:
            self._elapsed_s += context.dt

        alpha = self._elapsed_s / self.ramp_time_s
        if alpha >= 1.0:
            if not preview_only:
                self._active = False
            return

        start = self._start_angle
        goal = context.sim.effective_target_angle
        goal_velocity = context.sim.effective_target_velocity
        s, ds = smoothstep(alpha)
        delta = goal - start

        context.sim.effective_target_angle = start + s * delta
        context.sim.effective_target_velocity = s * goal_velocity + delta * ds / self.ramp_time_s
