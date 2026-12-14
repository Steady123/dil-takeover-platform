"""Closed-loop re-engage with MockWheel and a CarMaker-like steering echo.

CarMaker reads and writes the same quantity ``DM.Steer.Ang``. While our
steering DVA write is active (MANUAL_DRIVING and most of RE_ENGAGING) the
read-back only echoes our own command, so the re-engage entry gate cannot
see the IPGDriver demand. The stub below reproduces that behaviour. The
tests pin the second protection layer: the release check aborts when the
demand is far away, and the setpoint slew cap keeps the wheel from snapping
when the release check is disabled.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from application.component_factories import (
    build_steering_control,
    build_steering_feel,
    build_takeover_model,
)
from config.run_profile import RunProfile
from config.system_config import SystemConfig
from core.context import ControlLoopContext
from core.enums import ButtonAction, ReEngageRejection, SystemState
from core.results import ControlCommand
from domain.orchestration.steering_orchestrator import SteeringOrchestrator
from infrastructure.hardware.mock import MockWheel

_BTN_TOGGLE = 99


class _DvaEchoSimulator:
    """Simulator double whose steering target echoes the active steering write (deg)."""

    def __init__(self) -> None:
        self.ipg_demand_deg = 0.0
        self._steer_write_deg: float | None = None

    def update_context(self, ctx: ControlLoopContext) -> None:
        angle = self._steer_write_deg if self._steer_write_deg is not None else self.ipg_demand_deg
        ctx.sim.target_angle = angle
        ctx.sim.target_angle_raw = angle
        ctx.sim.target_velocity = 0.0
        ctx.sim.effective_target_angle = angle
        ctx.sim.effective_target_velocity = 0.0
        ctx.sim.vehicle_speed = 50.0
        ctx.sim.status = 1
        ctx.sim.is_active = True
        ctx.sim.update_seq += 1

    def apply_command(self, command: ControlCommand) -> None:
        self._steer_write_deg = command.sim_steering_cmd


@dataclass
class _Outcome:
    states: list[SystemState] = field(default_factory=list)
    rejection: ReEngageRejection = ReEngageRejection.NONE
    # Peaks in AUTOMATED_DRIVING only, where the legacy snap happened. The
    # earlier cycles contain the MockWheel transient of the driver letting go.
    peak_auto_wheel_speed_deg_s: float = 0.0
    peak_auto_abs_ffb: float = 0.0
    min_angle_deg: float = float("inf")
    max_angle_deg: float = float("-inf")
    final_angle_deg: float = 0.0


def _run(
    wheel_deg: float,
    ipg_demand_deg: float,
    *,
    release_check_cycles: int | None = None,
    observe_cycles: int = 300,
) -> _Outcome:
    """Drive AUTO -> MANUAL, press re-engage at ``wheel_deg`` and let go of the wheel."""
    profile = RunProfile()
    if release_check_cycles is not None:
        profile = replace(
            profile, re_engage=replace(profile.re_engage, release_check_cycles=release_check_cycles),
        )
    profile = profile.scaled_for_loop_hz(SystemConfig.LOOP_HZ)
    router = SteeringOrchestrator(
        takeover_strategy=build_takeover_model(profile),
        auto_control_strategy=build_steering_control(profile),
        steering_feel_strategy=build_steering_feel(profile),
        blending=profile.blending,
        re_engage=profile.re_engage,
        dwell=profile.dwell,
        orchestrator=profile.orchestrator,
        button_action_map={_BTN_TOGGLE: ButtonAction.TOGGLE_AUTOPILOT},
    )
    ctx = ControlLoopContext()
    ctx.dt = 1.0 / SystemConfig.LOOP_HZ
    wheel = MockWheel()
    sim = _DvaEchoSimulator()

    def cycle(*, hold_deg: float | None = None, press: bool = False) -> ControlCommand:
        ctx.reset_flags()
        sim.update_context(ctx)
        if hold_deg is not None:  # the driver's hand pins the wheel
            wheel.angle, wheel.velocity = hold_deg, 0.0
        wheel.update_context(ctx)
        ctx.pedals.brake = ctx.pedals.accelerator = 0.0
        ctx.buttons.states = {_BTN_TOGGLE: True} if press else {}
        command = router.step(ctx)
        wheel.apply_command(command)
        sim.apply_command(command)
        return command

    for _ in range(200):
        cycle(hold_deg=0.0)
    cycle(hold_deg=0.0, press=True)
    for _ in range(300):
        cycle(hold_deg=wheel_deg)
    assert ctx.flags.system_state == SystemState.MANUAL_DRIVING
    sim.ipg_demand_deg = ipg_demand_deg  # drifted while hidden behind the echo
    for _ in range(3):
        cycle(hold_deg=wheel_deg)
    cycle(hold_deg=wheel_deg, press=True)
    assert ctx.flags.system_state == SystemState.RE_ENGAGING, "entry gate only sees the echo"

    outcome = _Outcome()
    for _ in range(observe_cycles):
        command = cycle()
        outcome.states.append(ctx.flags.system_state)
        if ctx.flags.system_state == SystemState.AUTOMATED_DRIVING:
            outcome.peak_auto_wheel_speed_deg_s = max(
                outcome.peak_auto_wheel_speed_deg_s, abs(ctx.wheel.velocity),
            )
            outcome.peak_auto_abs_ffb = max(outcome.peak_auto_abs_ffb, abs(command.ffb.constant_force))
        outcome.min_angle_deg = min(outcome.min_angle_deg, ctx.wheel.angle)
        outcome.max_angle_deg = max(outcome.max_angle_deg, ctx.wheel.angle)
    outcome.rejection = ctx.flags.re_engage_rejection
    outcome.final_angle_deg = ctx.wheel.angle
    return outcome


def test_far_ipg_demand_aborts_before_automated_driving():
    """Demand 140 deg away from the wheel: back to MANUAL, wheel not dragged towards it."""
    outcome = _run(wheel_deg=20.0, ipg_demand_deg=-120.0)

    assert SystemState.AUTOMATED_DRIVING not in outcome.states
    assert outcome.states[-1] == SystemState.MANUAL_DRIVING
    assert outcome.rejection == ReEngageRejection.ANGLE_TOO_LARGE
    assert outcome.min_angle_deg > -10.0


def test_near_ipg_demand_completes_re_engage():
    """Demand within the angle limit: re-engage completes and the wheel follows."""
    outcome = _run(wheel_deg=20.0, ipg_demand_deg=0.0)

    assert outcome.states[-1] == SystemState.AUTOMATED_DRIVING
    assert outcome.rejection == ReEngageRejection.NONE
    assert abs(outcome.final_angle_deg) < 2.0


def test_slew_cap_alone_keeps_wheel_from_snapping():
    """Without the release check the wheel still moves slowly towards a far demand."""
    outcome = _run(wheel_deg=40.0, ipg_demand_deg=-300.0, release_check_cycles=0)

    assert outcome.states[-1] == SystemState.AUTOMATED_DRIVING
    # Default cap is 60 deg/s (PID settling adds ~20 deg/s at the start); the
    # legacy snap reached ~630 deg/s and saturated the FFB at 32000.
    assert outcome.peak_auto_wheel_speed_deg_s < 100.0
    assert outcome.peak_auto_abs_ffb < 10000.0
