"""EventLogger: discrete-event sidecar for the high-rate telemetry CSV."""
from __future__ import annotations

import csv
import time
from pathlib import Path

from core.context import ControlLoopContext
from core.enums import ButtonAction, ReEngageRejection, SystemState
from infrastructure.telemetry.file_replace import open_for_replace


class EventLogger:
    """Append-only RAM buffer for discrete events."""

    _FIELDS = ("time", "frame", "kind", "details")

    def __init__(self, *, warning_triangle_enabled: bool = False) -> None:
        """Initialise an empty event buffer and capture the start time.

        Args:
            warning_triangle_enabled: When ``True``, a ``fault_warning_shown``
                event is emitted on the delayed warning signal's rising edge.
                With zero delay it coincides with ``fault_injection_start``;
                the event marks logical activation, not physical rendering.
        """
        self.events: list[dict] = []
        self._start_time = time.perf_counter()
        self._warning_triangle_enabled = warning_triangle_enabled

        # State for edge detection.
        self._prev_state: SystemState | None = None
        self._prev_takeover: bool = False
        self._prev_safety_fault: bool = False
        self._prev_takeover_reason: str = "NONE"
        self._prev_rejection: ReEngageRejection = ReEngageRejection.NONE
        self._prev_fault_active: bool = False
        self._prev_warning_active: bool = False

    # =================================================================
    # Public API
    # =================================================================

    def sync_clock(self, start_time: float) -> None:
        """Use the start time of the telemetry log, so that both files share one clock.

        Args:
            start_time: ``time.perf_counter()`` value that corresponds to ``time = 0``.
        """
        self._start_time = start_time

    def reset(self) -> None:
        """Clear the event buffer and reset edge-detection markers."""
        self.events = []
        self._start_time = time.perf_counter()
        self._prev_state = None
        self._prev_takeover = False
        self._prev_safety_fault = False
        self._prev_takeover_reason = "NONE"
        self._prev_rejection = ReEngageRejection.NONE
        self._prev_fault_active = False
        self._prev_warning_active = False

    def log(self, kind: str, details: str = "", frame: int | None = None) -> None:
        """Record an event with the current run time and frame index."""
        self.events.append({
            "time": round(time.perf_counter() - self._start_time, 4),
            "frame": int(frame) if frame is not None else len(self.events),
            "kind": kind,
            "details": details,
        })

    def detect_and_log(
        self,
        context: ControlLoopContext,
        frame: int | None = None,
    ) -> None:
        """Inspect ``context`` for flanks and append matching events."""
        flags = context.flags
        state = flags.system_state

        if self._prev_state is not None and state != self._prev_state:
            self.log("state_change",
                     f"{self._prev_state.value}->{state.value}",
                     frame=frame)

        if (
            state == SystemState.RE_ENGAGING
            and self._prev_state != SystemState.RE_ENGAGING
        ):
            self.log("re_engage_start", state.value, frame=frame)

        takeover = bool(flags.takeover_detected)
        if takeover and not self._prev_takeover:
            self.log("takeover_start", flags.takeover_reason, frame=frame)
        elif not takeover and self._prev_takeover:
            self.log("takeover_end", self._prev_takeover_reason, frame=frame)

        if flags.safety_fault and not self._prev_safety_fault:
            self.log("safety_fault", flags.safety_reason.value, frame=frame)

        rejection = flags.re_engage_rejection
        rejected_manual_toggle_attempt = (
            rejection != ReEngageRejection.NONE
            and state == SystemState.MANUAL_DRIVING
            and flags.requested_action == ButtonAction.TOGGLE_AUTOPILOT
        )
        if rejection != ReEngageRejection.NONE and (
            rejection != self._prev_rejection or rejected_manual_toggle_attempt
        ):
            self.log("re_engage_rejection", rejection.value, frame=frame)

        # --- Fault injection edge detection ---
        self._detect_fault_edges(context, frame=frame)

        self._prev_state = state
        self._prev_takeover = takeover
        self._prev_takeover_reason = flags.takeover_reason
        self._prev_safety_fault = bool(flags.safety_fault)
        self._prev_rejection = rejection

    def _detect_fault_edges(
        self, context: ControlLoopContext, *, frame: int | None = None,
    ) -> None:
        """Emit fault_injection_start/end and fault_warning_shown on edges."""
        debug = context.strategy_debug
        fault_active = bool(debug.get("fault_steering_active", 0))
        warning_active = bool(debug.get("fault_steering_warning_active", fault_active))
        mode = debug.get("fault_steering_mode", "UNKNOWN")
        trigger_dist = debug.get("fault_steering_trigger_distance_m", 0.0)
        target_delta = debug.get("fault_steering_target_delta_deg", 0.0)
        details = f"mode={mode};trigger_distance_m={trigger_dist};target_delta_deg={target_delta}"

        if fault_active and not self._prev_fault_active:
            self.log("fault_injection_start", details, frame=frame)

        elif not fault_active and self._prev_fault_active:
            self.log("fault_injection_end", "", frame=frame)

        if (
            warning_active
            and not self._prev_warning_active
            and self._warning_triangle_enabled
        ):
            self.log("fault_warning_shown", details, frame=frame)

        self._prev_fault_active = fault_active
        self._prev_warning_active = warning_active

    def save_to_csv(self, filepath: str | Path) -> None:
        """Write the event buffer to ``filepath`` (always, even if empty)."""
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open_for_replace(path) as fh:
            writer = csv.DictWriter(fh, fieldnames=self._FIELDS,
                                    extrasaction="ignore")
            writer.writeheader()
            writer.writerows(self.events)
