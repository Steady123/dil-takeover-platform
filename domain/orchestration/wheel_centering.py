"""Pure logic of the slow startup centering of the steering wheel.

Angles are in deg, angular velocities in deg/s, times in s and torques in
FFB constant-force units (32767 = hardware maximum). The class performs no
I/O and reads no clock; ``application/startup_centering.py`` drives it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum

from config.run_profile.algorithm_configs import PIDConfig
from config.run_profile.orchestration_configs import StartupCenteringConfig
from core.context import ControlLoopContext
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.primitives.smoothstep import smoothstep

# Peak of the smoothstep derivative s'(0.5) = 1.5. A ramp of duration
# 1.5 * |delta| / rate therefore never exceeds ``rate`` deg/s.
_SMOOTHSTEP_PEAK_SLOPE = 1.5

# Fraction of ``max_torque`` above which a motionless wheel counts as held.
_STALL_TORQUE_FRACTION = 0.9


class CenteringStatus(Enum):
    """Outcome of the startup centering."""

    RUNNING = "RUNNING"
    CENTERED = "CENTERED"
    SKIPPED_DISABLED = "SKIPPED_DISABLED"
    SKIPPED_WITHIN_TOLERANCE = "SKIPPED_WITHIN_TOLERANCE"
    SKIPPED_UNCONFIRMED_SENSOR = "SKIPPED_UNCONFIRMED_SENSOR"
    ABORTED_BLOCKED = "ABORTED_BLOCKED"
    ABORTED_TIMEOUT = "ABORTED_TIMEOUT"
    ABORTED_EMERGENCY_STOP = "ABORTED_EMERGENCY_STOP"


@dataclass(frozen=True)
class CenteringStep:
    """Result of one centering cycle.

    Attributes:
        torque: Constant-force command in FFB units; ``0.0`` once finished.
        status: Status after this cycle.
        setpoint_deg: Ramp setpoint of this cycle in deg.
    """

    torque: float
    status: CenteringStatus
    setpoint_deg: float


class WheelCentering:
    """Move the wheel slowly to ``target_deg`` along a rate-limited S-curve.

    The setpoint follows a smoothstep from the start angle to the target over
    ``1.5 * |target - start| / max_rate_deg_s`` s, so its peak velocity is
    ``max_rate_deg_s``. A ``PidAngleController`` with the tuned gains but the
    torque clamped to ``max_torque`` tracks it. Each ``step()`` checks, in
    this order: emergency stop, held/blocked wheel, timeout, settled inside
    the tolerance band. The wheel counts as held or blocked when the
    setpoint-to-wheel error exceeds ``max_tracking_error_deg``, or when the
    previous torque was at least 90 % of ``max_torque`` while the wheel stood
    still (below ``settle_velocity_deg_s``), in either case for
    ``max_tracking_error_s``. Every non-running status is final and commands
    zero torque.
    """

    def __init__(self, cfg: StartupCenteringConfig, pid_cfg: PIDConfig) -> None:
        """Initialise with the centering parameters and the tuned PID gains."""
        self._cfg = cfg
        self._pid = PidAngleController(cfg=replace(pid_cfg, max_output_torque=cfg.max_torque))
        self._pid_ctx = ControlLoopContext()
        self._status: CenteringStatus | None = None
        self._start_angle = 0.0
        self._ramp_s = 0.0
        self._elapsed_s = 0.0
        self._blocked_s = 0.0
        self._stall_s = 0.0
        self._settled_s = 0.0
        self._last_torque = 0.0
        self._setpoint = 0.0

    @property
    def ramp_duration_s(self) -> float:
        """Duration of the setpoint ramp in s (``0.0`` when nothing moves)."""
        return self._ramp_s

    @property
    def elapsed_s(self) -> float:
        """Time in s since ``start()``, advanced by ``step()``."""
        return self._elapsed_s

    def start(self, angle_deg: float) -> CenteringStatus:
        """Begin an episode at the measured wheel angle in deg.

        Returns:
            ``SKIPPED_DISABLED``, ``SKIPPED_WITHIN_TOLERANCE`` or ``RUNNING``.
        """
        cfg = self._cfg
        self._pid.reset_state()
        self._start_angle = angle_deg
        self._setpoint = angle_deg
        self._ramp_s = 0.0
        self._elapsed_s = 0.0
        self._blocked_s = 0.0
        self._stall_s = 0.0
        self._settled_s = 0.0
        self._last_torque = 0.0

        if not cfg.enabled:
            self._status = CenteringStatus.SKIPPED_DISABLED
        elif abs(angle_deg - cfg.target_deg) <= cfg.tolerance_deg:
            self._status = CenteringStatus.SKIPPED_WITHIN_TOLERANCE
        else:
            if cfg.max_rate_deg_s <= 0.0:
                raise ValueError("StartupCenteringConfig.max_rate_deg_s must be positive")
            delta = abs(cfg.target_deg - angle_deg)
            self._ramp_s = _SMOOTHSTEP_PEAK_SLOPE * delta / cfg.max_rate_deg_s
            self._status = CenteringStatus.RUNNING
        return self._status

    def step(
        self,
        angle_deg: float,
        velocity_deg_s: float,
        dt_s: float,
        emergency_stop: bool,
    ) -> CenteringStep:
        """Advance one cycle and return the torque command and status.

        Args:
            angle_deg: Measured wheel angle in deg.
            velocity_deg_s: Measured wheel velocity in deg/s.
            dt_s: Cycle time in s.
            emergency_stop: True when the emergency-stop button was pressed
                in this cycle.
        """
        if self._status is None:
            raise RuntimeError("WheelCentering.step() called before start()")
        if self._status is not CenteringStatus.RUNNING:
            return CenteringStep(0.0, self._status, self._setpoint)
        if emergency_stop:
            return self._finish(CenteringStatus.ABORTED_EMERGENCY_STOP)

        cfg = self._cfg
        self._elapsed_s += dt_s
        setpoint, setpoint_velocity = self._ramp()
        self._setpoint = setpoint

        if abs(setpoint - angle_deg) > cfg.max_tracking_error_deg:
            self._blocked_s += dt_s
        else:
            self._blocked_s = 0.0
        # Stall: pushing at the clamp without motion means a hand holds the wheel.
        stalled = (
            abs(self._last_torque) >= _STALL_TORQUE_FRACTION * cfg.max_torque
            and abs(velocity_deg_s) <= cfg.settle_velocity_deg_s
        )
        self._stall_s = self._stall_s + dt_s if stalled else 0.0
        if max(self._blocked_s, self._stall_s) >= cfg.max_tracking_error_s:
            return self._finish(CenteringStatus.ABORTED_BLOCKED)

        if self._elapsed_s > self._ramp_s + cfg.settle_timeout_s:
            return self._finish(CenteringStatus.ABORTED_TIMEOUT)

        settled = (
            self._elapsed_s >= self._ramp_s
            and abs(angle_deg - cfg.target_deg) <= cfg.tolerance_deg
            and abs(velocity_deg_s) <= cfg.settle_velocity_deg_s
        )
        self._settled_s = self._settled_s + dt_s if settled else 0.0
        if self._settled_s >= cfg.settle_time_s:
            return self._finish(CenteringStatus.CENTERED)

        torque = self._pid_torque(angle_deg, velocity_deg_s, dt_s, setpoint, setpoint_velocity)
        self._last_torque = torque
        return CenteringStep(torque, CenteringStatus.RUNNING, setpoint)

    def _ramp(self) -> tuple[float, float]:
        """Return the setpoint in deg and its velocity in deg/s."""
        alpha = min(1.0, self._elapsed_s / self._ramp_s)
        s, ds = smoothstep(alpha)
        delta = self._cfg.target_deg - self._start_angle
        return self._start_angle + s * delta, delta * ds / self._ramp_s

    def _pid_torque(
        self,
        angle_deg: float,
        velocity_deg_s: float,
        dt_s: float,
        setpoint_deg: float,
        setpoint_velocity_deg_s: float,
    ) -> float:
        ctx = self._pid_ctx
        ctx.dt = dt_s
        ctx.wheel.angle = angle_deg
        ctx.wheel.velocity = velocity_deg_s
        ctx.sim.effective_target_angle = setpoint_deg
        ctx.sim.effective_target_velocity = setpoint_velocity_deg_s
        return float(self._pid.calculate(ctx).ffb.constant_force)

    def _finish(self, status: CenteringStatus) -> CenteringStep:
        self._status = status
        return CenteringStep(0.0, status, self._setpoint)
