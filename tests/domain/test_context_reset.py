"""Unit tests for ``ControlLoopContext.reset_flags()`` (M7)."""
from core.context import ControlLoopContext
from core.enums import (
    ButtonAction,
    ReEngageRejection,
    SafetyFault,
    SystemState,
    TakeoverLevel,
)


def test_reset_flags_clears_requested_action():
    """``requested_action`` must always start as ``NONE`` per cycle (M7)."""
    ctx = ControlLoopContext()
    ctx.flags.requested_action = ButtonAction.TOGGLE_AUTOPILOT

    ctx.reset_flags()

    assert ctx.flags.requested_action == ButtonAction.NONE


def test_reset_flags_clears_takeover_signals():
    """All takeover-related flags must be cleared each cycle."""
    ctx = ControlLoopContext()
    ctx.flags.takeover_detected = True
    ctx.flags.takeover_suppressed_by_grace = True
    ctx.flags.takeover_level = TakeoverLevel.HARD
    ctx.flags.takeover_reason = "BRAKE_PEDAL"

    ctx.reset_flags()

    assert ctx.flags.takeover_detected is False
    assert ctx.flags.takeover_suppressed_by_grace is False
    assert ctx.flags.takeover_level == TakeoverLevel.NONE
    assert ctx.flags.takeover_reason == "NONE"


def test_reset_flags_preserves_state_machine_state():
    """``system_state`` must be preserved across ``reset_flags`` calls."""
    ctx = ControlLoopContext()
    ctx.flags.system_state = SystemState.AUTOMATED_DRIVING

    ctx.reset_flags()

    assert ctx.flags.system_state == SystemState.AUTOMATED_DRIVING


def test_reset_flags_preserves_safety_fault():
    """Safety latches are not reset by the per-cycle flag clear."""
    ctx = ControlLoopContext()
    ctx.flags.safety_fault = True
    ctx.flags.safety_reason = SafetyFault.LOOP_OVERRUN

    ctx.reset_flags()

    assert ctx.flags.safety_fault is True
    assert ctx.flags.safety_reason == SafetyFault.LOOP_OVERRUN


def test_reset_flags_preserves_re_engage_rejection():
    """``re_engage_rejection`` is a *latched* status, not a per-cycle event."""
    ctx = ControlLoopContext()
    ctx.flags.re_engage_rejection = ReEngageRejection.ANGLE_TOO_LARGE

    ctx.reset_flags()

    assert ctx.flags.re_engage_rejection == ReEngageRejection.ANGLE_TOO_LARGE
