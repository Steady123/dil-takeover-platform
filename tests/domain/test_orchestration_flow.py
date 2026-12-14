"""Integration tests for the SteeringOrchestrator step choreography.

Covers the ordering invariants documented in ``docs/orchestration_flow.md``:
the preview pass of the re-engage setpoint trajectory must be idempotent and
side-effect free apart from the effective target fields, which the
orchestrator stashes and restores around perception.
"""
from __future__ import annotations

from core.context import ControlLoopContext
from core.enums import SystemState
from domain.orchestration.re_engage_setpoint_trajectory import (
    ReEngageSetpointTrajectory,
)


def _make_context() -> ControlLoopContext:
    ctx = ControlLoopContext()
    ctx.flags.system_state = SystemState.RE_ENGAGING
    ctx.wheel.angle = 30.0
    ctx.sim.effective_target_angle = 10.0
    ctx.sim.effective_target_velocity = 5.0
    return ctx


def _activate(trajectory: ReEngageSetpointTrajectory, ctx: ControlLoopContext) -> None:
    """Drive the trajectory through MANUAL -> RE_ENGAGING so it activates."""
    trajectory.apply(SystemState.MANUAL_DRIVING, ctx)
    trajectory.apply(SystemState.RE_ENGAGING, ctx)


def test_preview_does_not_advance_trajectory_time() -> None:
    trajectory = ReEngageSetpointTrajectory(ramp_time_s=1.0)
    ctx = _make_context()
    _activate(trajectory, ctx)
    assert trajectory.active

    elapsed_before = trajectory._elapsed_s
    for _ in range(5):
        trajectory.apply(SystemState.RE_ENGAGING, ctx, preview_only=True)
    assert trajectory._elapsed_s == elapsed_before
    assert trajectory.active


def test_preview_is_idempotent_on_effective_target() -> None:
    """Repeated previews must produce the same shaped setpoint each time."""
    trajectory = ReEngageSetpointTrajectory(ramp_time_s=1.0)
    ctx = _make_context()
    _activate(trajectory, ctx)
    ctx.dt = 0.01
    trajectory.apply(SystemState.RE_ENGAGING, ctx)  # advance one live step

    live_angle = 10.0
    live_velocity = 5.0
    results = []
    for _ in range(3):
        # Stash/preview/record/restore — exactly what step() does.
        ctx.sim.effective_target_angle = live_angle
        ctx.sim.effective_target_velocity = live_velocity
        trajectory.apply(SystemState.RE_ENGAGING, ctx, preview_only=True)
        results.append(
            (ctx.sim.effective_target_angle, ctx.sim.effective_target_velocity)
        )
    assert results[0] == results[1] == results[2]


def test_preview_does_not_mutate_latched_state_on_transition() -> None:
    """A preview during MANUAL -> RE_ENGAGING must not start the trajectory."""
    trajectory = ReEngageSetpointTrajectory(ramp_time_s=1.0)
    ctx = _make_context()
    trajectory.apply(SystemState.MANUAL_DRIVING, ctx)
    assert not trajectory.active

    trajectory.apply(SystemState.RE_ENGAGING, ctx, preview_only=True)
    assert not trajectory.active, "preview must not latch trajectory activation"

    # The live pass afterwards still sees the MANUAL -> RE_ENGAGING edge.
    trajectory.apply(SystemState.RE_ENGAGING, ctx)
    assert trajectory.active


def test_disabled_trajectory_preview_is_a_no_op() -> None:
    """Default ramp_time_s=0.0 disables shaping entirely (see BlendingConfig)."""
    trajectory = ReEngageSetpointTrajectory(ramp_time_s=0.0)
    ctx = _make_context()
    _activate(trajectory, ctx)

    trajectory.apply(SystemState.RE_ENGAGING, ctx, preview_only=True)
    assert ctx.sim.effective_target_angle == 10.0
    assert ctx.sim.effective_target_velocity == 5.0
    assert not trajectory.active
