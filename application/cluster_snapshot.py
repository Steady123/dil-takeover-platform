"""UI-facing instrument-cluster data snapshot.

Maps :class:`ControlLoopContext` to the JSON payload consumed by
``cluster_ui/index.html``.

Sign conventions: positive steering angle = left, lane offset
positive = ego left of lane centre.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import asdict, dataclass

from core.context import ControlLoopContext
from core.enums import SystemState, TakeoverReason
from domain.orchestration.gear_shift_controller import GearShiftController

METERS_PER_SEC_TO_KM_PER_HOUR = 3.6

# Object-detection sensor horizon. Distances at or above this value are treated
# as "no object" because the CarMaker ObjByLane channels saturate at 100 m.
OBJ_SENSOR_HORIZON_M = 100.0


@dataclass(frozen=True)
class _LeadResult:
    """Per-lane lead distances."""

    left_m: float | None
    center_m: float | None
    right_m: float | None
    source: str


@dataclass(frozen=True)
class ClusterSnapshot:
    """One frame of UI-facing telemetry sent over the WebSocket.

    All attributes are JSON-serialisable primitives. Field names use
    the project unit-suffix convention (``_kmh``, ``_km``, ``_pct``, ``_deg``).
    """

    timestamp_ms: int = 0

    # Speedometer card
    speed_kmh: float = 0.0
    speed_limit_kmh: int = 80

    # Gear / drive train
    gear: str = "P"

    # Energy card
    soc_pct: int = 62
    range_km: int = 312

    # Automation status (used for the small badge / overlay only)
    auto_state: str = SystemState.INIT.value
    takeover_level: str = "NONE"
    re_engage_progress: float = 0.0
    is_sim_active: bool = False
    safety_reason: str = "NONE"

    # Center perspective view
    lead_left_distance_m: float | None = None
    lead_center_distance_m: float | None = None
    lead_right_distance_m: float | None = None
    lane_offset_m: float = 0.0
    steering_target_deg: float = 0.0

    # Neighbour lane availability (mock until the simulator exposes it)
    neighbour_lane_right: bool = True
    neighbour_lane_left: bool = False

    # Turn indicator / hazard state: 'left', 'right', 'hazard', 'none'
    indicator: str = "none"

    # EV / automatic pedal meter
    accelerator_pct: int = 0
    brake_pct: int = 0
    pedal_balance_pct: int = 0

    # Steering fault injection state (for warning triangle UI)
    steering_fault_active: bool = False
    steering_fault_driver_override: bool = False
    warning_triangle_active: bool = False
    warning_triangle_max_duration_s: float = 5.0

    # Source labels for fields that can be either CarMaker-backed or fallback/mock.
    gear_source: str = "fallback"
    indicator_source: str = "fallback"
    speed_limit_source: str = "fallback"
    lane_availability_source: str = "fallback"
    lead_distance_source: str = "fallback"

    # Optional small status line (top-centre area in the reference image)
    ambient_temp_c: int = 12
    clock_hhmm: str = ""

    def to_json(self) -> str:
        """Serialise to compact JSON."""
        return json.dumps(asdict(self), separators=(",", ":"))


class ClusterSnapshotBuilder:
    """Convert a :class:`ControlLoopContext` into a :class:`ClusterSnapshot`.

    Stateful: mock fields (battery SoC) drift slowly so the UI shows
    believable motion even without real simulator channels.
    """

    _SOC_DRAIN_PCT_PER_S: float = 0.05
    _RANGE_PER_PCT_KM: float = 5.0                # 100% -> ~500 km

    def __init__(
        self,
        *,
        warning_triangle_enabled: bool = False,
        warning_triangle_max_duration_s: float = 5.0,
    ) -> None:
        """Initialise mock state."""
        if warning_triangle_max_duration_s < 0.0:
            raise ValueError("warning_triangle_max_duration_s must be non-negative")
        self._soc_pct: float = 62.0
        self._last_wall_s: float | None = None
        self._last_mock_speed_limit: int = 50
        self._warning_triangle_enabled = warning_triangle_enabled
        self._warning_triangle_max_duration_s = warning_triangle_max_duration_s
        self._warning_triangle_active = False
        self._warning_triangle_elapsed_s = 0.0
        self._warning_triangle_shown_for_current_fault = False

    def build(self, context: ControlLoopContext) -> ClusterSnapshot:
        """Return a new snapshot for the current control-loop frame."""
        now_s = time.monotonic()
        if self._last_wall_s is None:
            elapsed_s = 0.0
        else:
            elapsed_s = max(0.0, now_s - self._last_wall_s)
        self._last_wall_s = now_s

        # ------ real channels ------
        speed_kmh = max(0.0, float(context.sim.vehicle_speed))
        auto_state = context.flags.system_state.value
        takeover = context.flags.takeover_level.value
        progress = float(context.flags.re_engage_progress)
        is_active = bool(context.sim.is_active)
        safety = context.flags.safety_reason.value

        # ------ real/derived channels with explicit fallbacks ------
        gear, gear_source = self._derive_gear(context)
        indicator, indicator_source = self._derive_indicator(context)
        lane_right, lane_left, lane_source = self._derive_lane_availability(context)
        speed_limit, speed_limit_source = self._derive_speed_limit(context, speed_kmh)
        accelerator_pct, brake_pct, pedal_balance_pct = self._derive_pedal_meter(context)
        lead = self._derive_lead_vehicle(context)
        if self._warning_triangle_enabled:
            steering_fault_active, warning_active, steering_fault_driver_override = (
                self._derive_steering_fault(context)
            )
        else:
            steering_fault_active = False
            warning_active = False
            steering_fault_driver_override = False
        warning_triangle_active = self._advance_warning_triangle(
            elapsed_s,
            warning_active=warning_active,
            system_state=context.flags.system_state,
        )

        # ------ mock channels ------
        self._advance_mock_state(elapsed_s, context)

        # Keep lane offset centered to avoid artificial ego lateral motion
        # in the perspective scene.
        lane_offset_m = 0.0
        steering_target_deg = max(-540.0, min(540.0, float(context.sim.target_angle)))

        return ClusterSnapshot(
            timestamp_ms=int(time.time() * 1000),
            speed_kmh=speed_kmh,
            speed_limit_kmh=speed_limit,
            gear=gear,
            soc_pct=int(round(self._soc_pct)),
            range_km=int(round(self._soc_pct * self._RANGE_PER_PCT_KM)),
            auto_state=auto_state,
            takeover_level=takeover,
            re_engage_progress=progress,
            is_sim_active=is_active,
            safety_reason=safety,
            lead_left_distance_m=lead.left_m,
            lead_center_distance_m=lead.center_m,
            lead_right_distance_m=lead.right_m,
            lane_offset_m=lane_offset_m,
            steering_target_deg=steering_target_deg,
            neighbour_lane_right=lane_right,
            neighbour_lane_left=lane_left,
            indicator=indicator,
            accelerator_pct=accelerator_pct,
            brake_pct=brake_pct,
            pedal_balance_pct=pedal_balance_pct,
            gear_source=gear_source,
            indicator_source=indicator_source,
            speed_limit_source=speed_limit_source,
            lane_availability_source=lane_source,
            lead_distance_source=lead.source,
            steering_fault_active=steering_fault_active,
            steering_fault_driver_override=steering_fault_driver_override,
            warning_triangle_active=warning_triangle_active,
            warning_triangle_max_duration_s=self._warning_triangle_max_duration_s,
            clock_hhmm=time.strftime("%H:%M"),
        )

    # ----- mock helpers -----

    def _advance_mock_state(self, dt_s: float, context: ControlLoopContext) -> None:
        if context.sim.vehicle_speed > 1.0:
            self._soc_pct = max(5.0, self._soc_pct - self._SOC_DRAIN_PCT_PER_S * dt_s)

    def _advance_warning_triangle(
        self,
        dt_s: float,
        *,
        warning_active: bool,
        system_state: SystemState,
    ) -> bool:
        """Advance the warning-triangle latch and return its current output."""
        if system_state in (
            SystemState.INIT,
            SystemState.IDLE,
            SystemState.FAULT,
        ):
            # Treat boundary states as a full reset so an active fault can re-trigger after leaving.
            self._clear_warning_triangle(warning_active=False)
            return False

        if not warning_active and not self._warning_triangle_active:
            self._warning_triangle_shown_for_current_fault = False

        if (
            warning_active
            and not self._warning_triangle_active
            and not self._warning_triangle_shown_for_current_fault
            and self._warning_triangle_max_duration_s > 0.0
        ):
            self._warning_triangle_active = True
            self._warning_triangle_elapsed_s = 0.0
            self._warning_triangle_shown_for_current_fault = True

        if self._warning_triangle_active:
            self._warning_triangle_elapsed_s += dt_s
            if self._warning_triangle_elapsed_s >= self._warning_triangle_max_duration_s:
                self._clear_warning_triangle(warning_active=warning_active)

        return self._warning_triangle_active

    def _clear_warning_triangle(self, *, warning_active: bool) -> None:
        """Turn the warning off and optionally re-arm it for the next fault."""
        self._warning_triangle_active = False
        self._warning_triangle_elapsed_s = 0.0
        if not warning_active:
            self._warning_triangle_shown_for_current_fault = False

    def _derive_lead_vehicle(self, context: ControlLoopContext) -> _LeadResult:
        """Return per-lane lead distances; ``None`` when missing or at horizon."""
        is_auto = context.flags.system_state is SystemState.AUTOMATED_DRIVING

        def lane_distance(raw: float | None) -> float | None:
            if raw is None or not math.isfinite(raw):
                return None
            distance = max(0.0, min(OBJ_SENSOR_HORIZON_M, float(raw)))
            if distance >= OBJ_SENSOR_HORIZON_M:
                return None
            return distance

        left_raw = lane_distance(context.sim.obj_left_dist_m)
        center_m = lane_distance(context.sim.obj_center_dist_m)
        right_raw = lane_distance(context.sim.obj_right_dist_m)

        left_m = left_raw if is_auto else None
        right_m = right_raw if is_auto else None

        any_channel_present = any(
            raw is not None and math.isfinite(raw)
            for raw in (
                context.sim.obj_left_dist_m,
                context.sim.obj_center_dist_m,
                context.sim.obj_right_dist_m,
            )
        )
        source = "carmaker" if any_channel_present else "fallback"

        return _LeadResult(
            left_m=left_m,
            center_m=center_m,
            right_m=right_m,
            source=source,
        )

    @staticmethod
    def _derive_gear(context: ControlLoopContext) -> tuple[str, str]:
        selector_map = {
            GearShiftController.PARK: "P",
            GearShiftController.REVERSE: "R",
            GearShiftController.NEUTRAL: "N",
            GearShiftController.DRIVE: "D",
        }
        selector = context.sim.selector_ctrl
        if selector in selector_map:
            if (
                selector == GearShiftController.NEUTRAL
                and context.flags.system_state is SystemState.AUTOMATED_DRIVING
                and float(context.sim.vehicle_speed) >= 0.0
            ):
                return "D", "carmaker"
            return selector_map[selector], "carmaker"
        return "P", "fallback"

    @staticmethod
    def _derive_indicator(context: ControlLoopContext) -> tuple[str, str]:
        left = context.sim.indicator_left
        right = context.sim.indicator_right
        valid_values = {0, 1, 2}
        if left not in valid_values or right not in valid_values:
            return "none", "fallback"

        left_active = left in (1, 2)
        right_active = right in (1, 2)
        if left_active and right_active:
            return "hazard", "carmaker"
        if left_active:
            return "left", "carmaker"
        if right_active:
            return "right", "carmaker"
        return "none", "carmaker"

    @staticmethod
    def _derive_lane_availability(context: ControlLoopContext) -> tuple[bool, bool, str]:
        if context.flags.system_state is not SystemState.AUTOMATED_DRIVING:
            return False, False, "hidden"

        right = ClusterSnapshotBuilder._is_driveable_lane(
            context.sim.lane_right_type,
            context.sim.lane_right_width_m,
        )
        left = ClusterSnapshotBuilder._is_driveable_lane(
            context.sim.lane_left_type,
            context.sim.lane_left_width_m,
        )
        source = "carmaker"
        if (
            context.sim.lane_right_type is None
            or context.sim.lane_right_width_m is None
            or context.sim.lane_left_type is None
            or context.sim.lane_left_width_m is None
        ):
            source = "fallback"
        return right, left, source

    @staticmethod
    def _is_driveable_lane(lane_type: int | None, width_m: float | None) -> bool:
        return lane_type == 0 and width_m is not None and width_m >= 2.0

    def _derive_speed_limit(self, context: ControlLoopContext, speed_kmh: float) -> tuple[int, str]:
        speed_limit_m_s = context.sim.speed_limit_m_s
        if (
            speed_limit_m_s is not None
            and math.isfinite(speed_limit_m_s)
            and speed_limit_m_s > 0.0
        ):
            return round(speed_limit_m_s * METERS_PER_SEC_TO_KM_PER_HOUR), "carmaker"
        return self._mock_speed_limit(speed_kmh), "fallback"

    def _mock_speed_limit(self, speed_kmh: float) -> int:
        """Pick a posted limit close to the current speed.

        Holds the last seen limit while stationary so the sign doesn't
        snap to 50 km/h when parked.
        """
        if speed_kmh < 5.0:
            return self._last_mock_speed_limit
        # Snap to 50 / 80 / 100 / 130 buckets so the UI stays calm.
        for limit in (50, 80, 100, 130):
            if speed_kmh <= limit + 10:
                self._last_mock_speed_limit = limit
                return limit
        self._last_mock_speed_limit = 130
        return 130

    @staticmethod
    def _derive_pedal_meter(context: ControlLoopContext) -> tuple[int, int, int]:
        state = context.flags.system_state

        if state in (SystemState.MANUAL_DRIVING, SystemState.DRIVER_OVERRIDE):
            accelerator = ClusterSnapshotBuilder._normalised_to_pct(context.pedals.accelerator)
            brake = ClusterSnapshotBuilder._normalised_to_pct(context.pedals.brake)
        else:
            # Use the strongest available demand so the gauge stays meaningful
            # whether the source is physical pedals, CarMaker, or autopilot.
            accelerator = max(
                ClusterSnapshotBuilder._normalised_to_pct(context.pedals.accelerator),
                ClusterSnapshotBuilder._normalised_to_pct(context.sim.vehicle_gas),
                ClusterSnapshotBuilder._normalised_to_pct(context.sim.autopilot_gas),
            )
            brake = max(
                ClusterSnapshotBuilder._normalised_to_pct(context.pedals.brake),
                ClusterSnapshotBuilder._normalised_to_pct(context.sim.autopilot_brake),
            )

        if brake > accelerator:
            balance = -brake
        else:
            balance = accelerator
        return accelerator, brake, balance

    def _derive_steering_fault(self, context: ControlLoopContext) -> tuple[bool, bool, bool]:
        debug = context.strategy_debug
        fault_active = bool(debug.get("fault_steering_active", 0)) and self._warning_triangle_max_duration_s > 0.0
        warning_active = bool(debug.get("fault_steering_warning_active", fault_active))
        driver_override = (
            context.flags.takeover_reason
            == TakeoverReason.FAULT_INJECTION_DRIVER_OVERRIDE.value
        )
        return fault_active, warning_active, driver_override

    @staticmethod
    def _normalised_to_pct(value: float) -> int:
        if not math.isfinite(value):
            return 0
        return round(max(0.0, min(1.0, value)) * 100.0)
