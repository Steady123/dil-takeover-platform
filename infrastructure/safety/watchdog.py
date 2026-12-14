"""SafetyWatchdog: monitors the steer-by-wire system for 9 fault categories."""
from __future__ import annotations

import math
from dataclasses import dataclass

from config.hardware_config import HardwareConfig
from config.run_profile import WatchdogConfig
from core.context import ControlLoopContext
from core.enums import SafetyFault, SystemState, TakeoverLevel
from core.results import ControlCommand


@dataclass(frozen=True)
class _GateContext:
    """Per-cycle scalars shared by every safety check."""
    cfg: WatchdogConfig
    state: SystemState
    torque: float
    angle: float
    velocity: float
    is_auto: bool
    driver_intervening: bool
    has_command: bool


class SafetyWatchdog:
    """Synchronous safety monitor for the configured control-loop rate."""

    def __init__(self, config: WatchdogConfig | None = None):
        """Initialise the watchdog configuration and state counters."""
        self._cfg = config or WatchdogConfig()

        # --- Hardware limits (from HardwareConfig) ---
        self._max_safe_torque = HardwareConfig.MAX_SAFE_TORQUE_COMMAND
        self._max_wheel_half_deg = HardwareConfig.MAX_WHEEL_ROTATION_DEG / 2.0

        # --- Consecutive-event counters ---
        self._loop_overrun_count: int = 0
        self._stale_sim_count: int = 0
        self._endstop_count: int = 0
        self._stall_count: int = 0
        self._mismatch_count: int = 0
        self._runaway_count: int = 0
        self._stuck_fault_count: int = 0

        # --- Per-session fault frequency counter ---
        # Increments on every ``_trigger()`` call (i.e. every time a
        # fault is latched). Exposed via :meth:`snapshot` for telemetry.
        self._fault_count: int = 0

        # --- State for delta detection ---
        self._prev_sim_seq: int = 0
        self._prev_wheel_angle: float = 0.0
        self._runaway_sample_elapsed_s: float = 0.0
        self._runaway_last_sample_period_s: float = 0.0
        self._first_cycle: bool = True

    # =================================================================
    # Public introspection
    # =================================================================

    def snapshot(self) -> dict[str, int]:
        """Return the consecutive-event counters as ``{name: value}``."""
        return {
            "loop_overrun_count": self._loop_overrun_count,
            "stale_sim_count": self._stale_sim_count,
            "endstop_count": self._endstop_count,
            "stall_count": self._stall_count,
            "mismatch_count": self._mismatch_count,
            "runaway_count": self._runaway_count,
            "stuck_fault_count": self._stuck_fault_count,
            "fault_count": self._fault_count,
        }

    def monitor(
        self,
        context: ControlLoopContext,
        last_command: ControlCommand | None,
    ) -> None:
        """Run all 9 safety checks in priority order."""
        # --- Master switch: disabled -> only track state ---
        if not self._cfg.enabled:
            self._update_state(context)
            return

        cfg = self._cfg
        state = context.flags.system_state
        torque = last_command.ffb.constant_force if last_command is not None else 0
        angle = context.wheel.angle
        velocity = context.wheel.velocity

        # D1 (sensor integrity) runs before the gate is built so the
        # gate scalars are guaranteed to be finite numbers.
        if self._check_sensor_integrity(context, torque, angle, velocity):
            return

        gate = _GateContext(
            cfg=cfg,
            state=state,
            torque=torque,
            angle=angle,
            velocity=velocity,
            is_auto=state in (SystemState.AUTOMATED_DRIVING, SystemState.RE_ENGAGING),
            # Driver intervention: takeover detected OR soft-accel active.
            # In that case C1 and C2 are not meaningful, because the PID
            # is correctly pushing AGAINST the driver's motion.
            driver_intervening=(
                context.flags.takeover_detected
                or context.flags.takeover_level == TakeoverLevel.SOFT_ACCEL
            ),
            has_command=last_command is not None,
        )

        # Priority order: A1 (loop timing) -> A2 (stale sim) -> B1
        # (torque limit, immediate) -> B2 (endstop) -> B3 (anti-pinch) ->
        # C1 (direction) -> C2 (runaway) -> C3 (stuck-in-fault).
        if (
            self._check_loop_overrun(context, gate)
            or self._check_stale_simulator(context, gate)
            or self._check_torque_exceeded(context, gate)
            or self._check_torque_at_endstop(context, gate)
            or self._check_torque_vs_stall(context, gate)
            or self._check_torque_direction_mismatch(context, gate)
            or self._check_runaway_angle(context, gate)
            or self._check_stuck_in_fault(context, gate)
        ):
            return

        # No fault -> clear flags (except inside the FAULT state).
        if state != SystemState.FAULT:
            context.flags.safety_fault = False
            context.flags.safety_reason = SafetyFault.NONE

        self._update_state(context)

    # =================================================================
    # Per-category checks
    # =================================================================

    def _check_sensor_integrity(
        self,
        context: ControlLoopContext,
        torque: float,
        angle: float,
        velocity: float,
    ) -> bool:
        """D1: NaN/Inf guard on the scalars consumed by every other check."""
        if (
            not math.isfinite(torque)
            or not math.isfinite(angle)
            or not math.isfinite(velocity)
        ):
            self._trigger(context, SafetyFault.SENSOR_INVALID)
            return True
        return False

    def _check_loop_overrun(
        self, context: ControlLoopContext, gate: _GateContext
    ) -> bool:
        """A1: Loop-timing overrun. Active in every state after the first cycle."""
        if not self._first_cycle and context.dt_raw > gate.cfg.max_loop_dt_s:
            self._loop_overrun_count += 1
        else:
            self._loop_overrun_count = 0

        if self._loop_overrun_count >= gate.cfg.loop_overrun_max_cycles:
            self._trigger(context, SafetyFault.LOOP_OVERRUN)
            return True
        return False

    def _check_stale_simulator(
        self, context: ControlLoopContext, gate: _GateContext
    ) -> bool:
        """A2: Frozen ``update_seq`` (or stale wall-clock) in AUTO states."""
        if gate.is_auto:
            cfg = gate.cfg
            seq_changed = context.sim.update_seq != self._prev_sim_seq
            sample_too_old = (
                cfg.max_sample_age_s > 0.0
                and context.sim.sample_age_s > cfg.max_sample_age_s
            )
            if not self._first_cycle and (not seq_changed or sample_too_old):
                self._stale_sim_count += 1
            else:
                self._stale_sim_count = 0
        else:
            self._stale_sim_count = 0

        if self._stale_sim_count >= gate.cfg.stale_sim_max_cycles:
            self._trigger(context, SafetyFault.STALE_SIMULATOR)
            return True
        return False

    def _check_torque_exceeded(
        self, context: ControlLoopContext, gate: _GateContext
    ) -> bool:
        """B1: Hard torque limit (immediate, no counter). Active in every state."""
        if gate.has_command and abs(gate.torque) > self._max_safe_torque:
            self._trigger(context, SafetyFault.TORQUE_EXCEEDED)
            return True
        return False

    def _check_torque_at_endstop(
        self, context: ControlLoopContext, gate: _GateContext
    ) -> bool:
        """B2: Sustained torque pushing into the mechanical end-stop."""
        endstop_limit = self._max_wheel_half_deg - gate.cfg.endstop_buffer_deg
        at_endstop = abs(gate.angle) > endstop_limit
        torque_towards_stop = (
            (gate.angle > 0 and gate.torque > 0)
            or (gate.angle < 0 and gate.torque < 0)
        )

        if at_endstop and torque_towards_stop and abs(gate.torque) > 0:
            self._endstop_count += 1
        else:
            self._endstop_count = 0

        if self._endstop_count >= gate.cfg.endstop_max_cycles:
            self._trigger(context, SafetyFault.TORQUE_AT_ENDSTOP)
            return True
        return False

    def _check_torque_vs_stall(
        self, context: ControlLoopContext, gate: _GateContext
    ) -> bool:
        """B3: Anti-pinch — high torque against a stalled wheel in AUTO states."""
        if gate.is_auto:
            cfg = gate.cfg
            high_torque = abs(gate.torque) > cfg.stall_torque_threshold
            low_velocity = abs(gate.velocity) < cfg.stall_velocity_threshold
            if high_torque and low_velocity:
                self._stall_count += 1
            else:
                self._stall_count = 0
        else:
            self._stall_count = 0

        if self._stall_count >= gate.cfg.stall_max_cycles:
            self._trigger(context, SafetyFault.TORQUE_VS_STALL)
            return True
        return False

    def _check_torque_direction_mismatch(
        self, context: ControlLoopContext, gate: _GateContext
    ) -> bool:
        """C1: Torque and wheel velocity sustainedly opposed in AUTO states."""
        if gate.is_auto and not gate.driver_intervening:
            cfg = gate.cfg
            significant_torque = abs(gate.torque) > cfg.mismatch_torque_threshold
            significant_velocity = abs(gate.velocity) > cfg.mismatch_velocity_threshold
            direction_opposed = (
                significant_torque
                and significant_velocity
                and math.copysign(1.0, gate.torque)
                != math.copysign(1.0, gate.velocity)
            )
            if direction_opposed:
                self._mismatch_count += 1
            else:
                self._mismatch_count = 0
        else:
            self._mismatch_count = 0

        if self._mismatch_count >= gate.cfg.mismatch_max_cycles:
            self._trigger(context, SafetyFault.TORQUE_DIRECTION_MISMATCH)
            return True
        return False

    def _check_runaway_angle(
        self, context: ControlLoopContext, gate: _GateContext
    ) -> bool:
        """C2: Wheel drifting fast against the commanded torque in AUTO states."""
        if gate.is_auto and not gate.driver_intervening and not self._first_cycle:
            cfg = gate.cfg
            angle_delta = gate.angle - self._prev_wheel_angle
            cycle_dt_s = context.dt
            sample_dt_s = context.dt_raw
            if not math.isfinite(cycle_dt_s) or cycle_dt_s <= 0.0:
                cycle_dt_s = sample_dt_s
            if not math.isfinite(sample_dt_s) or sample_dt_s <= 0.0:
                sample_dt_s = cycle_dt_s

            if math.isfinite(cycle_dt_s) and cycle_dt_s > 0.0:
                sample_dt_s += self._runaway_sample_elapsed_s
                if angle_delta == 0.0:
                    # Preserve the C2 time budget between slower angle updates.
                    if (
                        self._runaway_last_sample_period_s > 0.0
                        and sample_dt_s > 2.0 * self._runaway_last_sample_period_s
                    ):
                        self._runaway_count = 0
                        self._runaway_sample_elapsed_s = 0.0
                        self._runaway_last_sample_period_s = 0.0
                    else:
                        self._runaway_sample_elapsed_s = sample_dt_s
                else:
                    rate_limit_deg_s = cfg.runaway_angle_rate_deg / cycle_dt_s
                    observed_rate_deg_s = abs(angle_delta) / sample_dt_s
                    drift_against_torque = (
                        observed_rate_deg_s > rate_limit_deg_s
                        and abs(gate.torque) > 0
                        and math.copysign(1.0, angle_delta)
                        != math.copysign(1.0, gate.torque)
                    )
                    if drift_against_torque:
                        self._runaway_count += max(
                            1, math.ceil(sample_dt_s / cycle_dt_s)
                        )
                    else:
                        self._runaway_count = 0
                    self._runaway_last_sample_period_s = sample_dt_s
                    self._runaway_sample_elapsed_s = 0.0
            else:
                self._runaway_count = 0
                self._runaway_sample_elapsed_s = 0.0
                self._runaway_last_sample_period_s = 0.0
        else:
            self._runaway_count = 0
            self._runaway_sample_elapsed_s = 0.0
            self._runaway_last_sample_period_s = 0.0

        if self._runaway_count >= gate.cfg.runaway_max_cycles:
            self._trigger(context, SafetyFault.RUNAWAY_ANGLE)
            return True
        return False

    def _check_stuck_in_fault(
        self, context: ControlLoopContext, gate: _GateContext
    ) -> bool:
        """C3: Cycle counter that escalates a sustained FAULT to shutdown."""
        if gate.state == SystemState.FAULT:
            self._stuck_fault_count += 1
        else:
            self._stuck_fault_count = 0

        if (
            self._stuck_fault_count >= gate.cfg.stuck_fault_max_cycles
            and gate.cfg.auto_shutdown_enabled
        ):
            self._trigger(context, SafetyFault.STUCK_IN_FAULT, shutdown=True)
            return True
        return False

    # =================================================================
    # Private
    # =================================================================

    def _trigger(
        self,
        context: ControlLoopContext,
        fault: SafetyFault,
        shutdown: bool = False,
    ) -> None:
        """Set the safety flags for a detected fault."""
        context.flags.safety_fault = True
        context.flags.safety_reason = fault
        if shutdown:
            context.flags.safety_request_shutdown = True
        self._fault_count += 1
        self._update_state(context)

    def _update_state(self, context: ControlLoopContext) -> None:
        """Store the current state for delta detection in the next cycle."""
        self._prev_sim_seq = context.sim.update_seq
        self._prev_wheel_angle = context.wheel.angle
        self._first_cycle = False
        # Publish counters on the context for observability (issue #2).
        context.watchdog_debug = self.snapshot()