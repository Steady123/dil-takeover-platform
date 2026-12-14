"""Tests for EventLogger fault-injection edge detection."""
from __future__ import annotations

from core.context import ControlLoopContext
from core.enums import SystemState
from infrastructure.telemetry.event_logger import EventLogger

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_ctx(
    *,
    state: SystemState = SystemState.AUTOMATED_DRIVING,
    fault_active: int = 0,
    fault_mode: str = "ANGLE_OFFSET",
    trigger_distance_m: float = 500.0,
    target_delta_deg: float = 15.0,
    takeover_detected: bool = False,
    takeover_reason: str = "NONE",
) -> ControlLoopContext:
    ctx = ControlLoopContext()
    ctx.flags.system_state = state
    ctx.flags.takeover_detected = takeover_detected
    ctx.flags.takeover_reason = takeover_reason
    ctx.strategy_debug = {
        "fault_steering_active": fault_active,
        "fault_steering_mode": fault_mode,
        "fault_steering_trigger_distance_m": trigger_distance_m,
        "fault_steering_target_delta_deg": target_delta_deg,
    }
    return ctx


def _fault_events(logger: EventLogger) -> list[dict]:
    return [e for e in logger.events if e["kind"].startswith("fault_")]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestFaultInjectionEvents:

    def test_no_event_when_fault_stays_inactive(self):
        """No fault events emitted when fault never activates."""
        logger = EventLogger()
        ctx = _make_ctx(fault_active=0)
        for _ in range(5):
            logger.detect_and_log(ctx, frame=0)
        assert _fault_events(logger) == []

    def test_fault_start_emitted_on_rising_edge(self):
        """fault_injection_start is emitted when fault_steering_active goes 0→1."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(fault_active=0), frame=0)
        logger.detect_and_log(_make_ctx(fault_active=1), frame=1)

        evts = _fault_events(logger)
        assert len(evts) == 1
        assert evts[0]["kind"] == "fault_injection_start"
        assert "mode=ANGLE_OFFSET" in evts[0]["details"]
        assert "trigger_distance_m=500.0" in evts[0]["details"]
        assert "target_delta_deg=15.0" in evts[0]["details"]

    def test_fault_end_emitted_on_falling_edge(self):
        """fault_injection_end is emitted when fault_steering_active goes 1→0."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(fault_active=0), frame=0)
        logger.detect_and_log(_make_ctx(fault_active=1), frame=1)
        logger.detect_and_log(_make_ctx(fault_active=0), frame=2)

        kinds = [e["kind"] for e in _fault_events(logger)]
        assert kinds == ["fault_injection_start", "fault_injection_end"]

    def test_no_duplicate_on_sustained_active(self):
        """Only one start event for sustained fault_active=1."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(fault_active=0), frame=0)
        for i in range(1, 10):
            logger.detect_and_log(_make_ctx(fault_active=1), frame=i)

        starts = [e for e in _fault_events(logger) if e["kind"] == "fault_injection_start"]
        assert len(starts) == 1

    def test_warning_shown_emitted_when_enabled(self):
        """A zero-delay warning is emitted alongside start when enabled."""
        logger = EventLogger(warning_triangle_enabled=True)
        logger.detect_and_log(_make_ctx(fault_active=0), frame=0)
        logger.detect_and_log(_make_ctx(fault_active=1), frame=1)

        evts = _fault_events(logger)
        kinds = [e["kind"] for e in evts]
        assert "fault_injection_start" in kinds
        assert "fault_warning_shown" in kinds

    def test_warning_shown_is_logged_on_delayed_warning_edge(self):
        logger = EventLogger(warning_triangle_enabled=True)
        logger.detect_and_log(_make_ctx(fault_active=0), frame=0)

        pending = _make_ctx(fault_active=1)
        pending.strategy_debug["fault_steering_warning_active"] = 0
        logger.detect_and_log(pending, frame=1)
        assert [event["kind"] for event in _fault_events(logger)] == ["fault_injection_start"]

        shown = _make_ctx(fault_active=1)
        shown.strategy_debug["fault_steering_warning_active"] = 1
        logger.detect_and_log(shown, frame=2)
        warning = next(event for event in _fault_events(logger) if event["kind"] == "fault_warning_shown")
        assert warning["frame"] == 2

    def test_no_warning_shown_when_disabled(self):
        """No fault_warning_shown when warning_triangle_enabled=False."""
        logger = EventLogger(warning_triangle_enabled=False)
        logger.detect_and_log(_make_ctx(fault_active=0), frame=0)
        logger.detect_and_log(_make_ctx(fault_active=1), frame=1)

        evts = _fault_events(logger)
        kinds = [e["kind"] for e in evts]
        assert "fault_warning_shown" not in kinds

    def test_reset_clears_fault_edge_state(self):
        """After reset(), the same fault rising edge fires again."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(fault_active=1), frame=0)
        assert len(_fault_events(logger)) == 1
        logger.reset()
        logger.detect_and_log(_make_ctx(fault_active=1), frame=1)
        # Buffer was cleared, so only the new event
        assert len(_fault_events(logger)) == 1

    def test_driver_override_mode_in_details(self):
        """DRIVER_OVERRIDE mode is correctly encoded in event details."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(fault_active=0, fault_mode="DRIVER_OVERRIDE"), frame=0)
        logger.detect_and_log(
            _make_ctx(fault_active=1, fault_mode="DRIVER_OVERRIDE", target_delta_deg=0.0),
            frame=1,
        )

        evts = _fault_events(logger)
        assert "mode=DRIVER_OVERRIDE" in evts[0]["details"]
