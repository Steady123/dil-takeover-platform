"""Tests for EventLogger.detect_and_log() re_engage_rejection edge detection."""
from __future__ import annotations

import pytest

from core.context import ControlLoopContext
from core.enums import ButtonAction, ReEngageRejection, SystemState
from infrastructure.telemetry.event_logger import EventLogger

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_ctx(
    state: SystemState = SystemState.MANUAL_DRIVING,
    rejection: ReEngageRejection = ReEngageRejection.NONE,
    requested_action: ButtonAction = ButtonAction.NONE,
) -> ControlLoopContext:
    ctx = ControlLoopContext()
    ctx.flags.system_state = state
    ctx.flags.re_engage_rejection = rejection
    ctx.flags.requested_action = requested_action
    return ctx


def _rejection_events(logger: EventLogger) -> list[dict]:
    return [e for e in logger.events if e["kind"] == "re_engage_rejection"]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestReEngageRejectionEvent:

    def test_no_event_when_rejection_stays_none(self):
        """No re_engage_rejection event is emitted while rejection remains NONE."""
        logger = EventLogger()
        ctx = _make_ctx(rejection=ReEngageRejection.NONE)
        for _ in range(5):
            logger.detect_and_log(ctx, frame=0)
        assert _rejection_events(logger) == []

    def test_event_fires_on_first_non_none_rejection(self):
        """Transition NONE → ANGLE_TOO_LARGE emits exactly one event."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(rejection=ReEngageRejection.NONE), frame=0)
        logger.detect_and_log(_make_ctx(rejection=ReEngageRejection.ANGLE_TOO_LARGE), frame=1)
        evts = _rejection_events(logger)
        assert len(evts) == 1
        assert evts[0]["details"] == "ANGLE_TOO_LARGE"

    def test_same_value_repeated_does_not_refire(self):
        """Repeated calls with the same non-NONE rejection produce only one event."""
        logger = EventLogger()
        ctx = _make_ctx(rejection=ReEngageRejection.ANGLE_TOO_LARGE)
        for frame in range(4):
            logger.detect_and_log(ctx, frame=frame)
        assert len(_rejection_events(logger)) == 1

    def test_new_rejection_value_fires_again(self):
        """ANGLE_TOO_LARGE → SDL2_WHEEL_NOT_CENTERED emits a second event."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(rejection=ReEngageRejection.ANGLE_TOO_LARGE), frame=0)
        logger.detect_and_log(
            _make_ctx(rejection=ReEngageRejection.SDL2_WHEEL_NOT_CENTERED), frame=1
        )
        evts = _rejection_events(logger)
        assert len(evts) == 2
        assert evts[0]["details"] == "ANGLE_TOO_LARGE"
        assert evts[1]["details"] == "SDL2_WHEEL_NOT_CENTERED"

    def test_clearing_rejection_to_none_does_not_fire(self):
        """Transition back to NONE after a rejection produces no additional event."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(rejection=ReEngageRejection.ANGLE_TOO_LARGE), frame=0)
        logger.detect_and_log(_make_ctx(rejection=ReEngageRejection.NONE), frame=1)
        assert len(_rejection_events(logger)) == 1

    def test_same_reason_refires_for_new_manual_toggle_attempt(self):
        """Each rejected button press emits an event even when the latched reason is unchanged."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(rejection=ReEngageRejection.NONE), frame=0)
        logger.detect_and_log(
            _make_ctx(
                rejection=ReEngageRejection.MIN_DWELL_NOT_REACHED,
                requested_action=ButtonAction.TOGGLE_AUTOPILOT,
            ),
            frame=1,
        )
        logger.detect_and_log(_make_ctx(rejection=ReEngageRejection.MIN_DWELL_NOT_REACHED), frame=2)
        logger.detect_and_log(
            _make_ctx(
                rejection=ReEngageRejection.MIN_DWELL_NOT_REACHED,
                requested_action=ButtonAction.TOGGLE_AUTOPILOT,
            ),
            frame=3,
        )

        evts = _rejection_events(logger)
        assert [evt["frame"] for evt in evts] == [1, 3]
        assert [evt["details"] for evt in evts] == [
            "MIN_DWELL_NOT_REACHED",
            "MIN_DWELL_NOT_REACHED",
        ]

    @pytest.mark.parametrize("reason", [
        r for r in ReEngageRejection if r != ReEngageRejection.NONE
    ])
    def test_all_non_none_variants_produce_correct_details(self, reason: ReEngageRejection):
        """Every non-NONE rejection value produces an event whose details matches .value."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(rejection=reason), frame=0)
        evts = _rejection_events(logger)
        assert len(evts) == 1
        assert evts[0]["details"] == reason.value

    def test_reset_clears_edge_state(self):
        """After reset(), the same rejection value fires again."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(rejection=ReEngageRejection.ANGLE_TOO_LARGE), frame=0)
        assert len(_rejection_events(logger)) == 1
        logger.reset()
        logger.detect_and_log(_make_ctx(rejection=ReEngageRejection.ANGLE_TOO_LARGE), frame=1)
        assert len(_rejection_events(logger)) == 1  # buffer was cleared; only the new one

    def test_frame_index_forwarded_correctly(self):
        """The frame field of the emitted event matches the argument to detect_and_log()."""
        logger = EventLogger()
        logger.detect_and_log(_make_ctx(rejection=ReEngageRejection.SIM_NOT_READY), frame=42)
        evts = _rejection_events(logger)
        assert len(evts) == 1
        assert evts[0]["frame"] == 42

    def test_in_flight_abort_emits_both_state_change_and_rejection(self):
        """RE_ENGAGING abort: both state_change and re_engage_rejection events are emitted."""
        logger = EventLogger()
        # Establish RE_ENGAGING as the previous state
        logger.detect_and_log(
            _make_ctx(state=SystemState.RE_ENGAGING, rejection=ReEngageRejection.NONE),
            frame=10,
        )
        # Abort: transition back to MANUAL_DRIVING with a rejection reason
        logger.detect_and_log(
            _make_ctx(
                state=SystemState.MANUAL_DRIVING,
                rejection=ReEngageRejection.ANGLE_TOO_LARGE,
            ),
            frame=11,
        )

        kinds = [e["kind"] for e in logger.events if e["frame"] == 11]
        assert "state_change" in kinds
        assert "re_engage_rejection" in kinds
        # state_change must appear before re_engage_rejection in the buffer
        all_kinds = [e["kind"] for e in logger.events]
        assert all_kinds.index("state_change") < all_kinds.index("re_engage_rejection")

    def test_pre_entry_rejection_no_re_engaging_transition(self):
        """Rejection while state stays MANUAL_DRIVING still emits a re_engage_rejection event."""
        logger = EventLogger()
        # Establish MANUAL_DRIVING as previous state (no RE_ENGAGING ever entered)
        logger.detect_and_log(_make_ctx(rejection=ReEngageRejection.NONE), frame=0)
        logger.detect_and_log(
            _make_ctx(rejection=ReEngageRejection.MIN_DWELL_NOT_REACHED), frame=1
        )
        evts = _rejection_events(logger)
        assert len(evts) == 1
        assert evts[0]["details"] == "MIN_DWELL_NOT_REACHED"
        # No re_engage_start should have been emitted
        assert not any(e["kind"] == "re_engage_start" for e in logger.events)
