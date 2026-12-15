"""Steering fault injection for controlled studies."""

from __future__ import annotations

from config.run_profile.fault_injection_config import (
    SteeringFaultInjectionConfig,
    SteeringFaultInjectionMode,
)
from core.context import ControlLoopContext
from core.enums import SystemState, TakeoverLevel, TakeoverReason
from domain.primitives.smoothstep import smoothstep

# Reason flagged while an injected DRIVER_OVERRIDE fault is active; promoted
# to core so boundary consumers (e.g. the cluster snapshot) can reference it
# without restating the literal.
DRIVER_OVERRIDE_REASON = TakeoverReason.FAULT_INJECTION_DRIVER_OVERRIDE.value


class SteeringFaultInjector:
    """Inject distance-triggered steering faults for controlled studies."""

    def __init__(self, config: SteeringFaultInjectionConfig | None = None) -> None:
        """Store configuration and initialise per-run state."""
        self.config = config or SteeringFaultInjectionConfig()
        self._faulting = False
        self._disarmed = False
        self._seen_automated = False
        self._elapsed_s = 0.0
        self._warning_delay_elapsed_s = 0.0
        self._warning_delay_pending = False
        self._warning_active = False

        # Fault trajectory frozen at activation: start + delta -> goal.
        self._fault_start_target_deg: float | None = None
        self._fault_target_delta_deg: float = 0.0
        self._fault_goal_target_deg: float | None = None

        self._debug: dict[str, float | int | str] = {}

    @property
    def is_faulting(self) -> bool:
        """Return whether the configured fault is currently active."""
        return self._faulting

    @property
    def is_warning_active(self) -> bool:
        """Return whether the delayed warning signal has been activated."""
        return self._warning_active

    @property
    def debug(self) -> dict[str, float | int | str]:
        """Return the last computed debug snapshot."""
        return dict(self._debug)

    @property
    def mode(self) -> SteeringFaultInjectionMode:
        """Return the configured fault-injection mode."""
        return SteeringFaultInjectionMode.coerce(self.config.mode)

    @property
    def commands_steering(self) -> bool:
        """Return whether the active fault should command the faulted target."""
        return self._faulting and self.mode == SteeringFaultInjectionMode.ANGLE_OFFSET

    def apply_before_state_machine(self, context: ControlLoopContext) -> None:
        """Apply pre-state-machine faults that need to affect transition decisions.

        Ordering contract: DRIVER_OVERRIDE mode raises the takeover flags that
        the state machine consumes in the *same* cycle, so this hook MUST run
        after the takeover detector but before ``StateMachine.update()`` (see
        ``SteeringOrchestrator._run_perception`` and
        ``docs/orchestration_flow.md``). Running it after the state machine
        would delay the injected override by one cycle and silently corrupt
        experiment timing.
        """
        if self.mode == SteeringFaultInjectionMode.DRIVER_OVERRIDE:
            self.apply(context.flags.system_state, context)

    def apply_after_state_machine(
        self,
        current_state: SystemState,
        context: ControlLoopContext,
        *,
        hold_trigger: bool = False,
    ) -> None:
        """Apply post-state-machine fault effects (target mutation or alerting).

        ``hold_trigger`` delays a not-yet-started ANGLE_OFFSET fault while the
        orchestrator still shapes the setpoint (entry or re-engage ramp). The
        fault anchor is then the live target the vehicle is actually steered
        to, so neither the wheel nor the vehicle steering command jumps. A
        fault that is already running is not affected.

        Ordering contract: ANGLE_OFFSET mode rewrites the effective steering
        target consumed by the control strategies, so this hook MUST run after
        ``StateMachine.update()`` (the offset must not influence transition
        decisions) and before ``_select_command`` (the strategies must see the
        faulted target). ALERT_ONLY mode does not mutate targets but still runs
        here so that fault telemetry is recorded after the state machine has
        settled. See ``docs/orchestration_flow.md``.
        """
        if self.mode in {
            SteeringFaultInjectionMode.ANGLE_OFFSET,
            SteeringFaultInjectionMode.ALERT_ONLY,
        }:
            self.apply(current_state, context, hold_trigger=hold_trigger)

    def reset(self) -> None:
        """Reset per-run state so the injector is re-armed for the next run segment."""
        self._faulting = False
        self._disarmed = False
        self._seen_automated = False
        self._elapsed_s = 0.0
        self._warning_delay_elapsed_s = 0.0
        self._warning_delay_pending = False
        self._warning_active = False
        self._fault_start_target_deg = None
        self._fault_target_delta_deg = 0.0
        self._fault_goal_target_deg = None

    def apply(
        self,
        current_state: SystemState,
        context: ControlLoopContext,
        *,
        hold_trigger: bool = False,
    ) -> None:
        """Apply the configured fault-injection mode.

        ``hold_trigger`` only affects ANGLE_OFFSET, see
        :meth:`apply_after_state_machine`.
        """
        self._advance_warning_delay(current_state, context.dt)
        if self.mode == SteeringFaultInjectionMode.DRIVER_OVERRIDE:
            self._apply_driver_override(current_state, context)
        elif self.mode == SteeringFaultInjectionMode.ALERT_ONLY:
            self._apply_alert_only(current_state, context)
        else:
            self._apply_angle_offset(current_state, context, hold_trigger=hold_trigger)

    def _gate_check(
        self, current_state: SystemState, context: ControlLoopContext,
    ) -> bool:
        """Run shared enabled/state/disarm gating logic used by all apply modes.

        Returns True if the caller should proceed to apply mode-specific
        effects; False if an early-exit guard has fired and debug has already
        been published.
        """
        cfg = self.config
        distance = context.sim.distance_from_start_m

        # Re-arm on INIT/IDLE so subsequent run segments work without rebuild.
        if current_state in {SystemState.INIT, SystemState.IDLE}:
            self.reset()
            self._publish_debug(distance=distance)
            return False

        if not cfg.enabled:
            self._faulting = False
            self._publish_debug(distance=distance)
            return False

        if current_state != SystemState.AUTOMATED_DRIVING:
            if self._seen_automated and cfg.once_per_run:
                self._disarmed = True
            self._faulting = False
            self._publish_debug(distance=distance)
            return False

        self._seen_automated = True
        if self._disarmed:
            self._publish_debug(distance=distance)
            return False

        return True

    def _apply_angle_offset(
        self,
        current_state: SystemState,
        context: ControlLoopContext,
        *,
        hold_trigger: bool = False,
    ) -> None:
        if not self._gate_check(current_state, context):
            return

        cfg = self.config
        distance = context.sim.distance_from_start_m

        if not self._faulting and distance > cfg.trigger_distance_m and not hold_trigger:
            self._faulting = True
            self._elapsed_s = 0.0
            self._schedule_warning()

            # Freeze the trajectory anchor once.
            self._fault_start_target_deg = context.sim.effective_target_angle
            self._fault_target_delta_deg = self._clamped_target_delta()
            self._fault_goal_target_deg = (
                self._fault_start_target_deg + self._fault_target_delta_deg
            )

        if not self._faulting:
            self._publish_debug(distance=distance)
            return

        start_target = (
            self._fault_start_target_deg
            if self._fault_start_target_deg is not None
            else context.sim.effective_target_angle
        )
        target_delta = self._fault_target_delta_deg
        goal_target = (
            self._fault_goal_target_deg
            if self._fault_goal_target_deg is not None
            else start_target + target_delta
        )

        self._elapsed_s += max(0.0, context.dt)
        ramp_time_s = max(cfg.ramp_time_s, 1e-9)
        alpha = self._elapsed_s / ramp_time_s

        if alpha >= 1.0:
            progress = 1.0
            faulty_target = goal_target
            velocity_target = 0.0
        else:
            progress = alpha
            smooth, smooth_derivative = smoothstep(progress)
            faulty_target = start_target + smooth * target_delta
            velocity_target = target_delta * smooth_derivative / ramp_time_s

        context.sim.effective_target_angle = faulty_target
        context.sim.effective_target_velocity = velocity_target

        self._publish_debug(
            distance=distance,
            active=1,
            armed=0,
            progress=progress,
            delta=(faulty_target - start_target),
            target_delta=target_delta,
            original_target=start_target,
            faulty_target=faulty_target,
            velocity_delta=velocity_target,
        )

    def _apply_driver_override(
        self, current_state: SystemState, context: ControlLoopContext,
    ) -> None:
        if not self._gate_check(current_state, context):
            return

        cfg = self.config
        distance = context.sim.distance_from_start_m

        if not self._faulting and distance > cfg.trigger_distance_m:
            self._faulting = True
            self._schedule_warning()

        if not self._faulting:
            self._publish_debug(distance=distance)
            return

        context.flags.takeover_detected = True
        context.flags.takeover_level = TakeoverLevel.HARD
        context.flags.takeover_reason = DRIVER_OVERRIDE_REASON
        context.flags.soft_accel_intensity = 0.0

        self._publish_debug(
            distance=distance,
            active=1,
            armed=0,
            takeover_reason=DRIVER_OVERRIDE_REASON,
        )

    def _apply_alert_only(self, current_state: SystemState, context: ControlLoopContext) -> None:
        if not self._gate_check(current_state, context):
            return

        cfg = self.config
        distance = context.sim.distance_from_start_m

        if not self._faulting and distance > cfg.trigger_distance_m:
            self._faulting = True
            self._elapsed_s = 0.0
            self._schedule_warning()

        if not self._faulting:
            self._publish_debug(distance=distance)
            return

        self._elapsed_s += max(0.0, context.dt)
        self._publish_debug(
            distance=distance,
            active=1,
            armed=0,
            progress=1.0,
            target_delta=0.0,
            original_target=context.sim.effective_target_angle,
            faulty_target=context.sim.effective_target_angle,
        )

    def _publish_debug(
        self,
        *,
        distance: float,
        active: int = 0,
        armed: int | None = None,
        progress: float = 0.0,
        delta: float = 0.0,
        target_delta: float | None = None,
        original_target: float = 0.0,
        faulty_target: float = 0.0,
        velocity_delta: float = 0.0,
        takeover_reason: str = "NONE",
    ) -> None:
        mode = self.mode
        if armed is None:
            armed = int(self.config.enabled and not self._disarmed and not self._faulting)

        # Determine phase label for easy post-analysis segmentation.
        phase = self._compute_phase(active=active, armed=armed, progress=progress)

        self._debug = {
            "fault_steering_enabled": int(self.config.enabled),
            "fault_steering_mode": mode.value,
            "fault_steering_mode_is_driver_override": int(
                mode == SteeringFaultInjectionMode.DRIVER_OVERRIDE
            ),
            "fault_steering_armed": armed,
            "fault_steering_active": active,
            "fault_steering_disarmed": int(self._disarmed),
            "fault_steering_progress": progress,
            "fault_steering_delta_deg": delta,
            "fault_steering_target_delta_deg": (
                self._clamped_target_delta() if target_delta is None else target_delta
            ),
            "fault_steering_original_target_deg": original_target,
            "fault_steering_faulty_target_deg": faulty_target,
            "fault_steering_velocity_delta_deg_s": velocity_delta,
            "fault_steering_trigger_distance_m": self.config.trigger_distance_m,
            "fault_steering_distance_m": distance,
            "fault_steering_takeover_reason": takeover_reason,
            "fault_steering_takeover_reason_is_driver_override": int(
                takeover_reason == DRIVER_OVERRIDE_REASON
            ),
            "fault_steering_elapsed_s": round(self._elapsed_s, 4),
            "fault_steering_warning_active": int(self._warning_active),
            "fault_steering_phase": phase,
        }

    def _schedule_warning(self) -> None:
        """Start the warning delay at the fault trigger without delaying the fault."""
        self._warning_delay_elapsed_s = 0.0
        self._warning_delay_pending = self.config.warn_delay_s > 0.0
        self._warning_active = not self._warning_delay_pending

    def _advance_warning_delay(self, current_state: SystemState, dt: float) -> None:
        """Advance a pending warning timer, preserving it through driver takeover."""
        if current_state in {SystemState.INIT, SystemState.IDLE, SystemState.FAULT}:
            self._warning_delay_elapsed_s = 0.0
            self._warning_delay_pending = False
            self._warning_active = False
            return

        if not self._warning_delay_pending:
            return

        self._warning_delay_elapsed_s += max(0.0, dt)
        if self._warning_delay_elapsed_s >= self.config.warn_delay_s:
            self._warning_delay_pending = False
            self._warning_active = True

    def _compute_phase(self, *, active: int, armed: int, progress: float) -> str:
        """Return a human-readable phase label for the current fault state."""
        if self._disarmed:
            return "ENDED"
        if active:
            if progress < 1.0:
                return "RAMPING"
            return "STEADY"
        if armed:
            return "ARMED"
        return "INACTIVE"

    def _clamped_target_delta(self) -> float:
        limit = abs(self.config.max_abs_delta_deg)
        return max(-limit, min(limit, self.config.target_delta_deg))
