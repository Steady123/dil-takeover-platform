"""Linear interpolation of the steering angle during state transitions."""

from core.context import ControlLoopContext
from core.enums import AUTO_STATES, MANUAL_STATES, SystemState
from core.results import ControlCommand
from domain.primitives.time_based_interpolator import TimeBasedInterpolator


class SteeringBlender:
    """Linear steering-angle blending across state transitions."""

    def __init__(
        self,
        blend_time_s: float = 0.5,
        auto_to_manual_blend_time_s: float | None = None,
        manual_to_re_engage_blend_time_s: float | None = None,
        auto_to_manual_max_slew_deg_s: float = 0.0,
    ) -> None:
        """Initialise the blender."""
        self._auto_to_manual_time = (
            auto_to_manual_blend_time_s
            if auto_to_manual_blend_time_s is not None
            else blend_time_s
        )
        self._manual_to_re_engage_time = (
            manual_to_re_engage_blend_time_s
            if manual_to_re_engage_blend_time_s is not None
            else blend_time_s
        )
        self._auto_to_manual_max_slew_deg_s = max(0.0, auto_to_manual_max_slew_deg_s)
        self._interp = TimeBasedInterpolator(blend_time_s=0.0)
        self._last_state = SystemState.INIT

    @property
    def is_blending(self) -> bool:
        """``True`` while a steering-angle interpolation is in progress."""
        return self._interp.is_active

    @property
    def alpha(self) -> float:
        """Current blend progress (``0.0`` = start, ``1.0`` = complete)."""
        return self._interp.alpha

    def snapshot(self) -> dict[str, float | int]:
        """Return the current blender state for telemetry."""
        return {
            "is_blending": int(self._interp.is_active),
            "alpha": self._interp.alpha,
            "start_angle": self._interp.start_value,
            "elapsed_s": self._interp.elapsed_s,
            "active_time_s": self._interp.blend_time_s,
        }

    def blend(
        self,
        current_state: SystemState,
        command: ControlCommand,
        context: ControlLoopContext,
    ) -> ControlCommand:
        """Apply steering blending to *command*."""
        if current_state != self._last_state:
            self._on_transition(current_state, context)

        self._last_state = current_state

        if not self._interp.is_active:
            return command

        target_angle = command.sim_steering_cmd

        if target_angle is None:
            self._interp.reset()
            return command

        blended_angle = self._interp.tick(target_angle, context.dt)

        if not self._interp.is_active:
            return command

        command.sim_steering_cmd = blended_angle
        return command

    def _on_transition(self, new_state: SystemState, context: ControlLoopContext) -> None:
        needs_blend = self._is_steering_transition(self._last_state, new_state)

        if needs_blend:
            old_is_auto = self._last_state in AUTO_STATES
            if old_is_auto:
                active_time = self._auto_to_manual_time
                start_angle = context.sim.target_angle
                # Stretch ramp so slew rate stays within cap.
                if self._auto_to_manual_max_slew_deg_s > 0.0:
                    delta = abs(context.wheel.angle - start_angle)
                    slew_required_time_s = delta / self._auto_to_manual_max_slew_deg_s
                    active_time = max(active_time, slew_required_time_s)
            else:
                active_time = self._manual_to_re_engage_time
                start_angle = context.wheel.angle

            if active_time > 0:
                self._interp.start(from_value=start_angle, blend_time_s=active_time)
            else:
                self._interp.reset()
        else:
            self._interp.reset()

    @staticmethod
    def _is_steering_transition(old_state: SystemState, new_state: SystemState) -> bool:
        old_is_auto = old_state in AUTO_STATES
        old_is_manual = old_state in MANUAL_STATES
        new_is_auto = new_state in AUTO_STATES
        new_is_manual = new_state in MANUAL_STATES

        return (old_is_auto and new_is_manual) or (old_is_manual and new_is_auto)
