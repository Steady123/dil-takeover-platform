"""Paced hardware loop that centers the steering wheel before the simulation starts.

Runs once in ``ControlLoop.run()`` before ``start_simulation()``, outside the
state machine and the safety watchdog. Its own guards live in
:class:`domain.orchestration.wheel_centering.WheelCentering` (torque clamp,
rate-limited setpoint, blocked-wheel abort, timeout, emergency stop); this
module adds the hardware I/O, the pacing and the guarantee that the last
command sent to the wheel is zero torque on every exit path.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from config.run_profile.algorithm_configs import PIDConfig
from config.run_profile.orchestration_configs import StartupCenteringConfig
from config.system_config import SystemConfig
from core.context import ControlLoopContext
from core.enums import ButtonAction
from core.results import ControlCommand, FFBCommand
from domain.orchestration.button_handler import ButtonHandler
from domain.orchestration.wheel_centering import CenteringStatus, WheelCentering
from infrastructure.hardware.base_wheel import BaseWheel

logger = logging.getLogger(__name__)

_REPORT_PERIOD_S = 1.0


def run_startup_centering(
    wheel: BaseWheel,
    cfg: StartupCenteringConfig,
    pid_cfg: PIDConfig,
    *,
    action_map: dict[int, ButtonAction],
    loop_hz: float = SystemConfig.LOOP_HZ,
    clock: Callable[[], float] = time.perf_counter,
    sleep: Callable[[float], None] = time.sleep,
    report: Callable[[str], None] = print,
) -> CenteringStatus:
    """Center the wheel slowly and return how the routine ended.

    Args:
        wheel: Wheel adapter; read with ``update_context()``, driven with
            ``apply_command()``.
        cfg: Centering parameters (deg, deg/s, s, FFB units).
        pid_cfg: Tuned PID gains; the torque clamp is replaced by
            ``cfg.max_torque``.
        action_map: Button index to action map; ``EMERGENCY_STOP`` aborts.
        loop_hz: Cycle rate in Hz; every cycle uses the nominal period.
        clock: Monotonic clock in s (injectable for tests).
        sleep: Sleep function in s (injectable for tests).
        report: Sink for console progress lines.

    Returns:
        The final :class:`CenteringStatus`. ``KeyboardInterrupt`` and hardware
        exceptions propagate after zero torque has been commanded.
    """
    if not cfg.enabled:
        return CenteringStatus.SKIPPED_DISABLED

    period_s = 1.0 / loop_hz
    ctx = ControlLoopContext()
    ctx.dt = period_s
    centering = WheelCentering(cfg, pid_cfg)
    buttons = ButtonHandler(action_map=action_map)
    start_angle = 0.0
    status = CenteringStatus.RUNNING

    try:
        wheel.update_context(ctx)
        start_angle = ctx.wheel.angle
        if not getattr(wheel, "steering_reading_confirmed", True):
            report(
                "[centering] steering axis has not reported a real value yet; "
                "skipping the startup centering"
            )
            status = CenteringStatus.SKIPPED_UNCONFIRMED_SENSOR
            return status

        status = centering.start(start_angle)
        if status is not CenteringStatus.RUNNING:
            return status

        report(
            f"[centering] centering wheel from {start_angle:+.1f} deg to {cfg.target_deg:+.1f} deg "
            f"(about {centering.ramp_duration_s:.1f} s, press the emergency-stop button or Ctrl+C to abort)"
        )
        next_report_s = _REPORT_PERIOD_S
        while True:
            deadline = clock() + period_s
            ctx.dt = period_s
            wheel.update_context(ctx)
            buttons.evaluate(ctx)
            emergency_stop = ctx.flags.requested_action == ButtonAction.EMERGENCY_STOP

            result = centering.step(ctx.wheel.angle, ctx.wheel.velocity, period_s, emergency_stop)
            wheel.apply_command(ControlCommand(ffb=FFBCommand(constant_force=result.torque)))
            status = result.status
            if status is not CenteringStatus.RUNNING:
                return status

            if centering.elapsed_s >= next_report_s:
                report(
                    f"[centering] wheel {ctx.wheel.angle:+7.1f} deg | "
                    f"setpoint {result.setpoint_deg:+7.1f} deg"
                )
                next_report_s += _REPORT_PERIOD_S

            remaining_s = deadline - clock()
            if remaining_s > 0.0:
                sleep(remaining_s)
    finally:
        wheel.apply_command(ControlCommand())
        logger.info(
            "Startup centering %s: start %.1f deg, end %.1f deg, %.1f s",
            status.value,
            start_angle,
            ctx.wheel.angle,
            centering.elapsed_s,
        )
