"""Threshold-based takeover detector with debounce, telemetry and torque channel."""

from dataclasses import dataclass, field

from core.context import ControlLoopContext
from core.enums import AUTO_STATES, SystemState, TakeoverLevel, TakeoverReason
from domain.algorithms.base import BaseTakeoverDetector
from domain.algorithms.takeover_detection.torque_estimator import TorqueEstimator
from domain.primitives.debounce_channel import DebounceChannel
from domain.primitives.debug_snapshots import TakeoverDebug


@dataclass
class ThresholdTakeoverModel(BaseTakeoverDetector):
    """Detect human takeover by monitoring tracking error and pedal input.

    HARD channels request driver override; SOFT_ACCEL keeps autonomy active
    while forwarding a partial accelerator override to CarMaker.
    """

    # Steering thresholds
    max_angle_error_deg: float = 5.0
    max_angle_error_abs_deg: float = 10.0
    max_vel_error_deg_s: float = 150.0

    # ABS_ANGLE hysteresis: 0.0 disables (single-threshold behaviour).
    abs_angle_release_deg: float = 0.0

    # Pedal thresholds
    soft_accel_threshold: float = 0.05
    hard_accel_threshold: float = 0.95
    brake_takeover_threshold: float = 0.10

    # Startup grace period
    startup_grace_cycles: int = 100

    # Debounce: HARD channel (counts at the 100 Hz reference rate)
    hard_enter_cycles: int = 3
    hard_exit_cycles: int = 10

    # Debounce: SOFT_ACCEL channel (counts at the 100 Hz reference rate)
    soft_enter_cycles: int = 3
    soft_exit_cycles: int = 5

    # Torque estimator hard-takeover channel (0.0 disables)
    torque_hard_threshold: float = 0.0

    # Torque estimator configuration
    estimator_angle_gain: float = 15.0
    estimator_vel_gain: float = 0.5
    estimator_accel_gain: float = 0.2
    estimator_accel_noise_floor_deg_s2: float = 0.0
    estimator_tau: float = 0.05
    estimator_deadband_deg: float = 2.0
    estimator_deadband_vel_deg_s: float = 20.0

    # Runtime state
    _current_cycle: int = field(init=False, default=0, repr=False)

    _hard_debounce: DebounceChannel = field(init=False, repr=False)
    _soft_debounce: DebounceChannel = field(init=False, repr=False)
    _latch_hard_reason: str = field(init=False, default=TakeoverReason.NONE.value, repr=False)
    _latch_soft_intensity: float = field(init=False, default=0.0, repr=False)

    _torque_estimator: TorqueEstimator = field(
        init=False, repr=False, default_factory=TorqueEstimator
    )

    # ABS_ANGLE sticky state: stays True until |angle_error| < release threshold.
    _abs_angle_active: bool = field(init=False, default=False, repr=False)

    def __post_init__(self) -> None:
        """Build the TorqueEstimator and debounce channels from the configured gains."""
        self._torque_estimator = TorqueEstimator(
            conflict_angle_gain=self.estimator_angle_gain,
            conflict_vel_gain=self.estimator_vel_gain,
            accel_gain=self.estimator_accel_gain,
            accel_noise_floor_deg_s2=self.estimator_accel_noise_floor_deg_s2,
            tau=self.estimator_tau,
            deadband_deg=self.estimator_deadband_deg,
            deadband_vel_deg_s=self.estimator_deadband_vel_deg_s,
        )
        self._hard_debounce = DebounceChannel(
            enter_cycles=self.hard_enter_cycles,
            exit_cycles=self.hard_exit_cycles,
        )
        self._soft_debounce = DebounceChannel(
            enter_cycles=self.soft_enter_cycles,
            exit_cycles=self.soft_exit_cycles,
        )

    def reset_state(self) -> None:
        """Reset grace-period counter, debounce state and torque filter."""
        self._reset_runtime_state()

    def _write_takeover_debug(
        self,
        context: ControlLoopContext,
        raw_level: TakeoverLevel,
    ) -> None:
        debug = TakeoverDebug(
            to_hard_enter=self._hard_debounce.enter_count,
            to_hard_exit=self._hard_debounce.exit_count,
            to_soft_enter=self._soft_debounce.enter_count,
            to_soft_exit=self._soft_debounce.exit_count,
            to_hard_latched=int(self._hard_debounce.latched),
            to_soft_latched=int(self._soft_debounce.latched),
            to_raw_is_hard=int(raw_level == TakeoverLevel.HARD),
            to_raw_is_soft=int(raw_level == TakeoverLevel.SOFT_ACCEL),
            to_torque_est=context.wheel.torque_estimate,
        )
        context.takeover_debug.update(debug.to_dict())

    def evaluate(self, context: ControlLoopContext) -> None:
        """Evaluate the takeover signal channels for one cycle."""
        # Stays 0.0 in every cycle in which the estimator below does not run.
        context.wheel.torque_estimate = 0.0
        if context.flags.system_state not in AUTO_STATES:
            context.flags.takeover_detected = False
            context.flags.takeover_level = TakeoverLevel.NONE
            context.flags.takeover_reason = TakeoverReason.NONE.value
            context.flags.soft_accel_intensity = 0.0
            self._reset_runtime_state()
            return

        # Startup grace period (AUTOMATED_DRIVING only).
        if context.flags.system_state == SystemState.AUTOMATED_DRIVING:
            if self._current_cycle == 0:
                # Clear stale debounce latches from RE_ENGAGING.
                self._clear_debounce_state()
            in_grace = self._current_cycle < self.startup_grace_cycles
            self._current_cycle += 1
            if in_grace:
                context.flags.takeover_detected = False
                context.flags.takeover_level = TakeoverLevel.NONE
                context.flags.takeover_reason = TakeoverReason.GRACE_PERIOD.value
                context.flags.soft_accel_intensity = 0.0
                return

        self._torque_estimator.estimate(context)
        raw_level, raw_reason, raw_intensity = self._compute_raw(context)
        self._update_debounce(raw_level, raw_reason, raw_intensity)
        final_level = self._resolve_level()
        self._write_flags(context, final_level)
        self._write_takeover_debug(context, raw_level)

    def _compute_raw(
        self, context: ControlLoopContext
    ) -> tuple[TakeoverLevel, str, float]:
        """Evaluate signal channels (priority-ordered, safety-critical first)."""
        angle_error = abs(context.sim.effective_target_angle - context.wheel.angle)
        vel_error = abs(context.sim.effective_target_velocity - context.wheel.velocity)

        # ABS_ANGLE channel with optional hysteresis.
        if self.abs_angle_release_deg > 0.0:
            release = min(self.abs_angle_release_deg, self.max_angle_error_abs_deg)
            if angle_error > self.max_angle_error_abs_deg:
                self._abs_angle_active = True
            elif angle_error < release:
                self._abs_angle_active = False
            if self._abs_angle_active:
                return TakeoverLevel.HARD, TakeoverReason.ABS_ANGLE.value, 0.0
        else:
            self._abs_angle_active = False
            if angle_error > self.max_angle_error_abs_deg:
                return TakeoverLevel.HARD, TakeoverReason.ABS_ANGLE.value, 0.0

        if angle_error > self.max_angle_error_deg and vel_error > self.max_vel_error_deg_s:
            return TakeoverLevel.HARD, TakeoverReason.DYN_RESISTANCE.value, 0.0

        if context.pedals.brake > self.brake_takeover_threshold:
            return TakeoverLevel.HARD, TakeoverReason.BRAKE_PEDAL.value, 0.0

        if context.pedals.accelerator >= self.hard_accel_threshold:
            return TakeoverLevel.HARD, TakeoverReason.FULL_THROTTLE.value, 0.0

        if (
            self.torque_hard_threshold > 0.0
            and abs(context.wheel.torque_estimate) > self.torque_hard_threshold
        ):
            return TakeoverLevel.HARD, TakeoverReason.TORQUE_OVERRIDE.value, 0.0

        if context.pedals.accelerator > self.soft_accel_threshold:
            raw_intensity = (
                context.pedals.accelerator - self.soft_accel_threshold
            ) / (self.hard_accel_threshold - self.soft_accel_threshold)
            return TakeoverLevel.SOFT_ACCEL, TakeoverReason.SOFT_ACCEL.value, max(0.0, min(1.0, raw_intensity))

        return TakeoverLevel.NONE, TakeoverReason.NONE.value, 0.0

    def _update_debounce(
        self,
        raw_level: TakeoverLevel,
        raw_reason: str,
        raw_intensity: float,
    ) -> None:
        is_hard = raw_level == TakeoverLevel.HARD
        is_soft = raw_level == TakeoverLevel.SOFT_ACCEL

        self._hard_debounce.update(is_hard)
        if is_hard:
            self._latch_hard_reason = raw_reason

        # SOFT channel suppressed while HARD is latched.
        if self._hard_debounce.latched:
            self._soft_debounce.force_unlatch()
        else:
            self._soft_debounce.update(is_soft)
            if is_soft:
                self._latch_soft_intensity = raw_intensity

    def _resolve_level(self) -> TakeoverLevel:
        if self._hard_debounce.latched:
            return TakeoverLevel.HARD
        if self._soft_debounce.latched:
            return TakeoverLevel.SOFT_ACCEL
        return TakeoverLevel.NONE

    def _write_flags(
        self, context: ControlLoopContext, level: TakeoverLevel
    ) -> None:
        if level == TakeoverLevel.HARD:
            context.flags.takeover_detected = True
            context.flags.takeover_level = TakeoverLevel.HARD
            context.flags.takeover_reason = self._latch_hard_reason
            context.flags.soft_accel_intensity = 0.0
        elif level == TakeoverLevel.SOFT_ACCEL:
            context.flags.takeover_detected = False
            context.flags.takeover_level = TakeoverLevel.SOFT_ACCEL
            context.flags.takeover_reason = TakeoverReason.SOFT_ACCEL.value
            context.flags.soft_accel_intensity = self._latch_soft_intensity
        else:
            context.flags.takeover_detected = False
            context.flags.takeover_level = TakeoverLevel.NONE
            context.flags.takeover_reason = TakeoverReason.NONE.value
            context.flags.soft_accel_intensity = 0.0

    def _reset_runtime_state(self) -> None:
        self._current_cycle = 0
        self._clear_debounce_state()
        self._torque_estimator.reset_state()

    def _clear_debounce_state(self) -> None:
        """Clear debounce counters/latches, keeping cycle counter and torque-estimator intact."""
        self._hard_debounce.clear()
        self._soft_debounce.clear()
        self._latch_hard_reason = TakeoverReason.NONE.value
        self._latch_soft_intensity = 0.0
        self._abs_angle_active = False
