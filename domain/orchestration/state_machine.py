"""State machine for the steer-by-wire application."""

import logging
from dataclasses import dataclass, field

from config.run_profile.backends import SteeringTargetMode
from config.run_profile.orchestration_configs import ReEngageConfig, StateDwellConfig
from core.context import ControlLoopContext
from core.enums import (
    ButtonAction,
    CarMakerSimStatus,
    ReEngageRejection,
    SystemState,
)

logger = logging.getLogger(__name__)


@dataclass
class StateMachineConfig:
    """Internal StateMachine parameter bundle."""

    target_mode: SteeringTargetMode
    post_init_state: SystemState
    re_engage: ReEngageConfig = field(default_factory=ReEngageConfig)
    dwell: StateDwellConfig = field(default_factory=StateDwellConfig)


class StateMachine:
    """Manage legal :class:`SystemState` transitions.

    The handlers are evaluated by priority on each control cycle: safety first,
    simulator readiness next, then takeover and re-engage logic.
    """

    def __init__(self, config: StateMachineConfig) -> None:
        """Initialise the state machine."""
        cfg = config
        self.current_state = SystemState.INIT
        self._re_engage_cycles = cfg.re_engage.validation_cycles
        self._re_engage_max_angle_error = cfg.re_engage.max_angle_error_deg
        self._re_engage_max_hw_center_deg = cfg.re_engage.max_wheel_center_deviation_deg
        self._re_engage_grace_cycles = cfg.re_engage.grace_cycles
        self._target_mode: SteeringTargetMode = cfg.target_mode
        # The release check relies on the angle check, which only FULL_RANGE runs.
        self._release_check_cycles = (
            cfg.re_engage.release_check_cycles
            if cfg.target_mode == SteeringTargetMode.FULL_RANGE
            else 0
        )
        self._re_engage_counter: int = 0
        self._re_engage_grace_counter: int = 0
        self._release_counter: int = 0
        self._release_active: bool = False
        self._min_override_dwell_cycles = cfg.dwell.min_override_dwell_cycles
        self._min_manual_dwell_cycles = cfg.dwell.min_manual_dwell_cycles
        self._override_dwell_counter: int = 0
        self._manual_dwell_counter: int = 0
        self._last_invalid_sim_status: int | None = None
        # Which state to enter when the simulator first becomes ready.
        # Only AUTOMATED_DRIVING and MANUAL_DRIVING are valid starting states.
        _VALID_POST_INIT = {SystemState.AUTOMATED_DRIVING, SystemState.MANUAL_DRIVING}
        if cfg.post_init_state not in _VALID_POST_INIT:
            raise ValueError(
                f"post_init_state must be AUTOMATED_DRIVING or MANUAL_DRIVING, "
                f"got {cfg.post_init_state!r}"
            )
        self._post_init_state: SystemState = cfg.post_init_state

    @property
    def re_engage_steering_released(self) -> bool:
        """True while RE_ENGAGING runs its release check.

        During the release check the simulator steering command is released,
        so the simulator target reflects the real driver-model demand instead
        of an echo of our own write.
        """
        return self.current_state == SystemState.RE_ENGAGING and self._release_active

    def update(self, context: ControlLoopContext) -> None:
        """Evaluate inputs, transition state, and update dwell counters."""
        state_at_entry = self.current_state
        self._update_impl(context)
        self._tick_dwell_counters(state_at_entry)

    def _update_impl(self, context: ControlLoopContext) -> None:
        sim = self._resolve_and_log_sim_status(context)
        priority_handlers = (
            self._handle_safety_fault,
            self._handle_emergency_stop,
            self._handle_simulator_status,
            self._handle_takeover,
            self._handle_disengage_button,
            self._handle_re_engage_request,
            self._advance_re_engage,
        )
        for handler in priority_handlers:
            if handler(context, sim):
                return
        # No transition occurred -- republish the current state so
        # consumers see a fresh value every cycle.
        context.flags.system_state = self.current_state

    # ------------------------------------------------------------------
    # Per-priority-level handlers.  Each returns True if it took a
    # decision for this cycle (transition or deliberate hold).
    # ------------------------------------------------------------------

    def _resolve_and_log_sim_status(self, context: ControlLoopContext) -> CarMakerSimStatus:
        try:
            sim_val = context.sim.status if context.sim.status is not None else -2
            return CarMakerSimStatus(sim_val)
        except ValueError:
            if sim_val != self._last_invalid_sim_status:
                logger.warning(
                    "Unknown CarMaker SimStatus %s; treating simulator as IDLE",
                    sim_val,
                )
                self._last_invalid_sim_status = sim_val
            return CarMakerSimStatus.IDLE

    def _enter(self, new_state: SystemState, context: ControlLoopContext) -> None:
        self.current_state = new_state
        context.flags.system_state = new_state

    def _handle_safety_fault(
        self, context: ControlLoopContext, _sim: CarMakerSimStatus,
    ) -> bool:
        if context.flags.safety_fault and self.current_state != SystemState.FAULT:
            self._reset_re_engage()
            self._enter(SystemState.FAULT, context)
            return True
        return False

    def _handle_emergency_stop(
        self, context: ControlLoopContext, _sim: CarMakerSimStatus,
    ) -> bool:
        if context.flags.requested_action == ButtonAction.EMERGENCY_STOP:
            self._reset_re_engage()
            self._enter(SystemState.FAULT, context)
            return True
        return False

    def _handle_simulator_status(
        self, context: ControlLoopContext, sim: CarMakerSimStatus,
    ) -> bool:
        if sim == CarMakerSimStatus.FATAL_ERROR:
            self._reset_re_engage()
            self._enter(SystemState.FAULT, context)
            return True

        if sim >= CarMakerSimStatus.INIT_DONE:
            if self.current_state in (
                SystemState.INIT, SystemState.IDLE,
            ):
                self._reset_re_engage()
                self._enter(self._post_init_state, context)
                return True
            return False

        # Sim not yet ready (including CarMaker PAUSED): fall back to IDLE.
        if self.current_state not in (
            SystemState.INIT, SystemState.IDLE,
            SystemState.FAULT,
        ):
            self._reset_re_engage()
            self._enter(SystemState.IDLE, context)
            return True
        return False

    def _handle_takeover(
        self, context: ControlLoopContext, _sim: CarMakerSimStatus,
    ) -> bool:
        if (self.current_state == SystemState.AUTOMATED_DRIVING
                and context.flags.takeover_detected):
            self._enter(SystemState.DRIVER_OVERRIDE, context)
            return True

        if (self.current_state == SystemState.DRIVER_OVERRIDE
                and not context.flags.takeover_detected):
            # Hold OVERRIDE until minimum dwell elapses.
            if self._override_dwell_counter < self._min_override_dwell_cycles:
                context.flags.system_state = self.current_state
                return True
            self._enter(SystemState.MANUAL_DRIVING, context)
            return True
        return False

    def _handle_disengage_button(
        self, context: ControlLoopContext, _sim: CarMakerSimStatus,
    ) -> bool:
        if (self.current_state == SystemState.AUTOMATED_DRIVING
                and context.flags.requested_action == ButtonAction.TOGGLE_AUTOPILOT):
            self._enter(SystemState.DRIVER_OVERRIDE, context)
            return True
        return False

    def _handle_re_engage_request(
        self, context: ControlLoopContext, sim: CarMakerSimStatus,
    ) -> bool:
        if not (self.current_state == SystemState.MANUAL_DRIVING
                and context.flags.requested_action == ButtonAction.TOGGLE_AUTOPILOT):
            return False

        if self._manual_dwell_counter < self._min_manual_dwell_cycles:
            context.flags.re_engage_rejection = ReEngageRejection.MIN_DWELL_NOT_REACHED
            context.flags.re_engage_progress = 0.0
            context.flags.system_state = self.current_state
            return True

        rejection = self._check_re_engage_preconditions(context, sim)
        if rejection == ReEngageRejection.NONE:
            self._reset_re_engage()
            context.flags.re_engage_progress = 0.0
            context.flags.re_engage_rejection = ReEngageRejection.NONE
            self._enter(SystemState.RE_ENGAGING, context)
        else:
            context.flags.re_engage_rejection = rejection
            context.flags.system_state = self.current_state
        return True

    def _advance_re_engage(
        self, context: ControlLoopContext, sim: CarMakerSimStatus,
    ) -> bool:
        if self.current_state != SystemState.RE_ENGAGING:
            return False

        # Increment grace counter so abort check sees up-to-date value.
        self._re_engage_grace_counter += 1

        abort_reason = self._check_re_engage_abort(context, sim)
        if abort_reason != ReEngageRejection.NONE:
            self._reset_re_engage()
            context.flags.re_engage_progress = 0.0
            context.flags.re_engage_rejection = abort_reason
            self._enter(SystemState.MANUAL_DRIVING, context)
            return True

        # During grace: expose suppression as a dedicated flag for telemetry.
        in_grace = self._re_engage_grace_counter <= self._re_engage_grace_cycles
        context.flags.takeover_suppressed_by_grace = (
            in_grace and bool(context.flags.takeover_detected)
        )

        if self._release_active:
            self._release_counter += 1
        else:
            self._re_engage_counter += 1
            if (self._re_engage_counter >= self._re_engage_cycles
                    and self._release_check_cycles > 0):
                # Validation done: release the steering write so the real
                # simulator target becomes visible to the release check.
                self._release_active = True

        total_cycles = self._re_engage_cycles + self._release_check_cycles
        progress = (
            min(1.0, (self._re_engage_counter + self._release_counter) / total_cycles)
            if total_cycles > 0 else 1.0
        )
        context.flags.re_engage_progress = progress

        if (self._re_engage_counter >= self._re_engage_cycles
                and self._release_counter >= self._release_check_cycles):
            self._reset_re_engage()
            context.flags.re_engage_progress = 1.0
            context.flags.re_engage_rejection = ReEngageRejection.NONE
            self._enter(SystemState.AUTOMATED_DRIVING, context)
            return True
        # Holding RE_ENGAGING for this cycle.
        context.flags.system_state = self.current_state
        return True

    def _reset_re_engage(self) -> None:
        self._re_engage_counter = 0
        self._re_engage_grace_counter = 0
        self._release_counter = 0
        self._release_active = False

    def _tick_dwell_counters(self, state_at_entry: SystemState) -> None:
        if self.current_state == SystemState.DRIVER_OVERRIDE:
            if state_at_entry != SystemState.DRIVER_OVERRIDE:
                self._override_dwell_counter = 0
            self._override_dwell_counter += 1
        else:
            self._override_dwell_counter = 0

        if self.current_state == SystemState.MANUAL_DRIVING:
            if state_at_entry != SystemState.MANUAL_DRIVING:
                self._manual_dwell_counter = 0
            self._manual_dwell_counter += 1
        else:
            self._manual_dwell_counter = 0

    def _check_re_engage_preconditions(
        self, context: ControlLoopContext, sim: CarMakerSimStatus,
    ) -> ReEngageRejection:
        """Return NONE when entry is allowed; otherwise the rejection reason."""
        if not context.sim.is_active or sim < CarMakerSimStatus.INIT_DONE:
            return ReEngageRejection.SIM_NOT_READY

        # SDL2 wheel must be near centre (0°).
        if abs(context.wheel.angle) > self._re_engage_max_hw_center_deg:
            return ReEngageRejection.SDL2_WHEEL_NOT_CENTERED

        # Angle check only meaningful in FULL_RANGE mode.
        if (self._target_mode == SteeringTargetMode.FULL_RANGE
                and self._angle_error_too_large(context)):
            return ReEngageRejection.ANGLE_TOO_LARGE

        return ReEngageRejection.NONE

    def _angle_error_too_large(self, context: ControlLoopContext) -> bool:
        """Return whether |wheel - simulator target| exceeds the re-engage limit (deg)."""
        angle_error = abs(context.wheel.angle - context.sim.target_angle)
        return angle_error > self._re_engage_max_angle_error

    def _check_re_engage_abort(
        self, context: ControlLoopContext, sim: CarMakerSimStatus,
    ) -> ReEngageRejection:
        # Safety-critical (no grace period):
        if context.flags.requested_action == ButtonAction.EMERGENCY_STOP:
            return ReEngageRejection.EMERGENCY

        if not context.sim.is_active or sim < CarMakerSimStatus.INIT_DONE:
            return ReEngageRejection.SIM_LOST

        # Release check (no grace period): the steering write is released, so
        # the target is the real simulator demand. Only active in FULL_RANGE.
        if self._release_active and self._angle_error_too_large(context):
            return ReEngageRejection.ANGLE_TOO_LARGE

        # Grace-period protected:
        in_grace = self._re_engage_grace_counter <= self._re_engage_grace_cycles
        if in_grace:
            return ReEngageRejection.NONE

        if context.flags.takeover_detected:
            return ReEngageRejection.TAKEOVER

        # Angle check skipped in restricted modes (PID converges actively).
        if (self._target_mode == SteeringTargetMode.FULL_RANGE
                and self._angle_error_too_large(context)):
            return ReEngageRejection.ANGLE_TOO_LARGE

        return ReEngageRejection.NONE
