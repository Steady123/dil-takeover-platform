"""Unit tests for application.cluster_snapshot."""
from __future__ import annotations

import json
import time

import pytest

from application.cluster_snapshot import ClusterSnapshot, ClusterSnapshotBuilder
from core.context import ControlLoopContext
from core.enums import SafetyFault, SystemState, TakeoverLevel


def _ctx_with(speed_kmh: float = 0.0, target_angle_deg: float = 0.0,
              pedal_accelerator: float = 0.0,
              brake: float = 0.0,
              vehicle_gas: float = 0.0,
              autopilot_gas: float = 0.0,
              autopilot_brake: float = 0.0,
              is_active: bool = True, state: SystemState = SystemState.AUTOMATED_DRIVING,
              progress: float = 0.0, selector_ctrl: int | None = None,
              indicator_left: int | None = None, indicator_right: int | None = None,
              speed_limit_m_s: float | None = None,
              lane_right_type: int | None = None, lane_right_width_m: float | None = None,
              lane_left_type: int | None = None,
              lane_left_width_m: float | None = None,
              obj_left_dist_m: float | None = None,
              obj_center_dist_m: float | None = None,
              obj_right_dist_m: float | None = None) -> ControlLoopContext:
    ctx = ControlLoopContext()
    ctx.sim.vehicle_speed = speed_kmh
    ctx.sim.target_angle = target_angle_deg
    ctx.sim.vehicle_gas = vehicle_gas
    ctx.sim.autopilot_gas = autopilot_gas
    ctx.sim.autopilot_brake = autopilot_brake
    ctx.sim.is_active = is_active
    ctx.sim.selector_ctrl = selector_ctrl
    ctx.sim.indicator_left = indicator_left
    ctx.sim.indicator_right = indicator_right
    ctx.sim.speed_limit_m_s = speed_limit_m_s
    ctx.sim.lane_right_type = lane_right_type
    ctx.sim.lane_right_width_m = lane_right_width_m
    ctx.sim.lane_left_type = lane_left_type
    ctx.sim.lane_left_width_m = lane_left_width_m
    ctx.sim.obj_left_dist_m = obj_left_dist_m
    ctx.sim.obj_center_dist_m = obj_center_dist_m
    ctx.sim.obj_right_dist_m = obj_right_dist_m
    ctx.pedals.accelerator = pedal_accelerator
    ctx.pedals.brake = brake
    ctx.flags.system_state = state
    ctx.flags.re_engage_progress = progress
    return ctx


def _step_with_dt(builder: ClusterSnapshotBuilder, dt_s: float, ctx) -> ClusterSnapshot:
    """Drive the builder while spoofing the elapsed wall-clock delta."""
    builder._last_wall_s = time.monotonic() - dt_s
    return builder.build(ctx)


# =========================================================================
# JSON roundtrip & basic context mapping
# =========================================================================


def test_snapshot_to_json_roundtrip():
    snap = ClusterSnapshot(speed_kmh=76.0, soc_pct=62, range_km=312, gear='D')
    payload = json.loads(snap.to_json())
    assert payload['speed_kmh'] == 76.0
    assert payload['soc_pct'] == 62
    assert payload['range_km'] == 312
    assert payload['gear'] == 'D'
    assert payload['accelerator_pct'] == 0
    assert payload['brake_pct'] == 0
    assert payload['pedal_balance_pct'] == 0


def test_builder_maps_real_context_fields():
    ctx = _ctx_with(speed_kmh=76.4,
                    state=SystemState.AUTOMATED_DRIVING, progress=0.5)
    snap = ClusterSnapshotBuilder().build(ctx)
    assert snap.speed_kmh == 76.4
    assert snap.auto_state == 'AUTOMATED_DRIVING'
    assert snap.re_engage_progress == 0.5
    assert snap.is_sim_active is True


def test_builder_negative_speed_clamped():
    snap = ClusterSnapshotBuilder().build(_ctx_with(speed_kmh=-5.0))
    assert snap.speed_kmh == 0.0


# =========================================================================
# Gear mapping: valid selectors, unknown fallback, source tagging
# =========================================================================


def test_builder_gear_mapping_and_source():
    """Selector values map to gear letters with correct source; unknowns fall back."""
    builder = ClusterSnapshotBuilder()
    # Valid selectors -> carmaker source
    assert builder.build(_ctx_with(selector_ctrl=-9)).gear == 'P'
    assert builder.build(_ctx_with(selector_ctrl=-1)).gear == 'R'
    assert builder.build(_ctx_with(selector_ctrl=1)).gear == 'D'
    assert builder.build(_ctx_with(selector_ctrl=1)).gear_source == 'carmaker'

    # In automated driving, selector neutral is shown as D
    snap = builder.build(_ctx_with(selector_ctrl=0, state=SystemState.AUTOMATED_DRIVING, speed_kmh=0.0))
    assert snap.gear == 'D'
    assert snap.gear_source == 'carmaker'

    # Outside automated driving, selector neutral stays N
    snap = builder.build(_ctx_with(selector_ctrl=0, state=SystemState.MANUAL_DRIVING, speed_kmh=0.0))
    assert snap.gear == 'N'
    assert snap.gear_source == 'carmaker'

    # Unknown selector -> fallback to P
    snap = builder.build(_ctx_with(selector_ctrl=7))
    assert snap.gear == 'P'
    assert snap.gear_source == 'fallback'


# =========================================================================
# Indicator mapping: valid combinations, fallback
# =========================================================================


def test_builder_indicator_mapping_and_fallback():
    """Indicator lamps map correctly; invalid/missing values fall back."""
    builder = ClusterSnapshotBuilder()
    assert builder.build(_ctx_with(indicator_left=0, indicator_right=0)).indicator == 'none'
    assert builder.build(_ctx_with(indicator_left=1, indicator_right=0)).indicator == 'left'
    assert builder.build(_ctx_with(indicator_left=0, indicator_right=2)).indicator == 'right'
    assert builder.build(_ctx_with(indicator_left=2, indicator_right=1)).indicator == 'hazard'
    # Fallback cases
    snap = builder.build(_ctx_with(indicator_left=1, indicator_right=None))
    assert snap.indicator == 'none'
    assert snap.indicator_source == 'fallback'
    snap = builder.build(_ctx_with(indicator_left=4, indicator_right=0))
    assert snap.indicator == 'none'
    assert snap.indicator_source == 'fallback'


# =========================================================================
# Lane availability: carmaker, fallback, hidden
# =========================================================================


def test_builder_lane_availability():
    """Lane availability derives from type/width, falls back when missing, hides outside AD."""
    builder = ClusterSnapshotBuilder()
    # Valid lanes in AD: right wide enough, left too narrow
    snap = builder.build(_ctx_with(lane_right_type=0, lane_right_width_m=2.0,
                                   lane_left_type=0, lane_left_width_m=1.9))
    assert snap.neighbour_lane_right is True
    assert snap.neighbour_lane_left is False
    assert snap.lane_availability_source == 'carmaker'
    # No lane data -> fallback
    snap = builder.build(_ctx_with())
    assert snap.neighbour_lane_right is False
    assert snap.neighbour_lane_left is False
    assert snap.lane_availability_source == 'fallback'
    # Non-AD hides lanes
    snap = builder.build(_ctx_with(state=SystemState.MANUAL_DRIVING,
                                   lane_right_type=0, lane_right_width_m=3.5,
                                   lane_left_type=0, lane_left_width_m=3.5))
    assert snap.neighbour_lane_right is False
    assert snap.neighbour_lane_left is False
    assert snap.lane_availability_source == 'hidden'


# =========================================================================
# Steering & lane offset clamping
# =========================================================================


def test_builder_steering_and_lane_offset_clamped():
    ctx = _ctx_with(target_angle_deg=9999.0)
    snap = ClusterSnapshotBuilder().build(ctx)
    assert snap.lane_offset_m == 0.0
    assert snap.steering_target_deg == 540.0


# =========================================================================
# Speed limit: fallback buckets and carmaker source
# =========================================================================


def test_builder_speed_limit():
    """Speed-limit fallback buckets, carmaker source, and invalid handling."""
    builder = ClusterSnapshotBuilder()
    # Fallback buckets
    assert builder.build(_ctx_with(speed_kmh=30)).speed_limit_kmh == 50
    assert builder.build(_ctx_with(speed_kmh=70)).speed_limit_kmh == 80
    assert builder.build(_ctx_with(speed_kmh=95)).speed_limit_kmh == 100
    assert builder.build(_ctx_with(speed_kmh=140)).speed_limit_kmh == 130
    assert builder.build(_ctx_with(speed_kmh=70, speed_limit_m_s=None)).speed_limit_source == 'fallback'
    # CarMaker source
    snap = builder.build(_ctx_with(speed_kmh=30, speed_limit_m_s=22.222))
    assert snap.speed_limit_kmh == 80
    assert snap.speed_limit_source == 'carmaker'
    # Zero m/s treated as invalid -> fallback
    assert builder.build(_ctx_with(speed_kmh=70, speed_limit_m_s=0.0)).speed_limit_kmh == 80


# =========================================================================
# Safety & pedal meter
# =========================================================================


def test_builder_safety_reason_propagated():
    ctx = _ctx_with()
    ctx.flags.safety_reason = SafetyFault.TORQUE_EXCEEDED
    ctx.flags.takeover_level = TakeoverLevel.HARD
    snap = ClusterSnapshotBuilder().build(ctx)
    assert snap.safety_reason == 'TORQUE_EXCEEDED'
    assert snap.takeover_level == 'HARD'


def test_builder_pedal_meter():
    """Pedal meter uses max of driver/sim inputs, clamps, and computes balance."""
    # Automated-driving mapping
    snap = ClusterSnapshotBuilder().build(_ctx_with(
        pedal_accelerator=0.42, brake=0.1,
        vehicle_gas=0.35, autopilot_gas=0.25, autopilot_brake=0.64,
        state=SystemState.AUTOMATED_DRIVING,
    ))
    assert snap.accelerator_pct == 42
    assert snap.brake_pct == 64
    assert snap.pedal_balance_pct == -64

    # Manual-driving must use physical pedals only
    snap = ClusterSnapshotBuilder().build(_ctx_with(
        pedal_accelerator=0.23,
        brake=0.18,
        vehicle_gas=0.9,
        autopilot_gas=0.95,
        autopilot_brake=0.8,
        state=SystemState.MANUAL_DRIVING,
    ))
    assert snap.accelerator_pct == 23
    assert snap.brake_pct == 18
    assert snap.pedal_balance_pct == 23

    # Clamping edge cases
    snap = ClusterSnapshotBuilder().build(_ctx_with(
        pedal_accelerator=1.5, brake=-0.2,
        vehicle_gas=float('nan'), autopilot_gas=float('nan'), autopilot_brake=0.2,
        state=SystemState.MANUAL_DRIVING,
    ))
    assert snap.accelerator_pct == 100
    assert snap.brake_pct == 0
    assert snap.pedal_balance_pct == 100


# =========================================================================
# SoC drain (stateful)
# =========================================================================


def test_builder_soc_drains_only_when_moving():
    builder = ClusterSnapshotBuilder()
    builder._soc_pct = 80.0
    builder._last_wall_s = time.monotonic() - 10.0
    builder.build(_ctx_with(speed_kmh=0.0))
    assert builder._soc_pct == 80.0


# =========================================================================
# Lead-vehicle per-lane distances
# =========================================================================


def test_builder_lead_distances():
    """Per-lane lead distances: raw pass-through, saturation, clamping, fallback."""
    builder = ClusterSnapshotBuilder()
    lane_ctx = dict(lane_right_type=0, lane_right_width_m=3.5,
                    lane_left_type=0, lane_left_width_m=3.5)
    # All present
    snap = builder.build(_ctx_with(obj_left_dist_m=40.0, obj_center_dist_m=60.0,
                                   obj_right_dist_m=18.0, **lane_ctx))
    assert snap.lead_left_distance_m == 40.0
    assert snap.lead_center_distance_m == 60.0
    assert snap.lead_right_distance_m == 18.0
    assert snap.lead_distance_source == 'carmaker'
    # Saturated at horizon -> None
    snap = builder.build(_ctx_with(obj_left_dist_m=100.0, obj_center_dist_m=42.0,
                                   obj_right_dist_m=100.0, **lane_ctx))
    assert snap.lead_left_distance_m is None
    assert snap.lead_center_distance_m == 42.0
    assert snap.lead_right_distance_m is None
    # All missing -> fallback
    snap = ClusterSnapshotBuilder().build(_ctx_with())
    assert snap.lead_distance_source == 'fallback'
    assert snap.lead_center_distance_m is None
    # Negative clamped, above horizon hidden
    snap = builder.build(_ctx_with(obj_left_dist_m=200.0, obj_center_dist_m=-5.0,
                                   obj_right_dist_m=200.0))
    assert snap.lead_center_distance_m == 0.0
    assert snap.lead_left_distance_m is None
    assert snap.lead_right_distance_m is None


def test_builder_lead_vanishes_immediately_when_object_disappears():
    """Dropping a channel must zero the lane on the very next frame (no fade)."""
    builder = ClusterSnapshotBuilder()
    present_ctx = _ctx_with(
        obj_center_dist_m=30.0,
        lane_right_type=0, lane_right_width_m=3.5,
        lane_left_type=0, lane_left_width_m=3.5,
    )
    for _ in range(5):
        _step_with_dt(builder, 0.1, present_ctx)
    gone_ctx = _ctx_with(
        lane_right_type=0, lane_right_width_m=3.5,
        lane_left_type=0, lane_left_width_m=3.5,
    )
    snap = _step_with_dt(builder, 0.01, gone_ctx)
    assert snap.lead_center_distance_m is None
    assert snap.lead_left_distance_m is None
    assert snap.lead_right_distance_m is None


def test_builder_lead_neighbour_lanes_hidden_outside_automated_driving():
    """Left/right per-lane leads are cleared in non-AD modes; centre stays."""
    snap = ClusterSnapshotBuilder().build(_ctx_with(
        state=SystemState.MANUAL_DRIVING,
        obj_left_dist_m=20.0, obj_center_dist_m=40.0, obj_right_dist_m=15.0,
    ))
    assert snap.lead_left_distance_m is None
    assert snap.lead_right_distance_m is None
    assert snap.lead_center_distance_m == 40.0


def test_builder_snapshot_has_no_legacy_lead_fields():
    """The dropped legacy single-lead fields must no longer exist."""
    payload = json.loads(ClusterSnapshotBuilder().build(
        _ctx_with(obj_center_dist_m=50.0)).to_json())
    assert 'lead_distance_m' not in payload
    assert 'lead_offset_m' not in payload


# =========================================================================
# Steering fault fields
# =========================================================================


def test_builder_steering_fault_fields():
    """steering_fault_active mirrors strategy_debug; driver_override keyed on reason."""
    builder = ClusterSnapshotBuilder(warning_triangle_enabled=True)
    # Active from debug flag
    ctx = _ctx_with()
    ctx.strategy_debug["fault_steering_active"] = 1
    assert builder.build(ctx).steering_fault_active is True
    # Inactive from debug flag
    ctx2 = _ctx_with()
    ctx2.strategy_debug["fault_steering_active"] = 0
    assert builder.build(ctx2).steering_fault_active is False
    # Default (no debug entry)
    assert builder.build(_ctx_with()).steering_fault_active is False
    # driver_override True for fault injection
    ctx3 = _ctx_with()
    ctx3.flags.takeover_reason = "FAULT_INJECTION_DRIVER_OVERRIDE"
    assert builder.build(ctx3).steering_fault_driver_override is True
    # driver_override False for other reasons
    ctx4 = _ctx_with()
    ctx4.flags.takeover_reason = "ABS_ANGLE"
    assert builder.build(ctx4).steering_fault_driver_override is False


def test_builder_steering_fault_suppressed_when_warning_disabled():
    """steering_fault_active is always False when warning_triangle_enabled is False."""
    builder = ClusterSnapshotBuilder(warning_triangle_enabled=False)
    ctx = _ctx_with()
    ctx.strategy_debug["fault_steering_active"] = 1
    snap = builder.build(ctx)
    assert snap.steering_fault_active is False
    assert snap.steering_fault_driver_override is False


def test_warning_triangle_persists_until_timeout():
    """Warning triangle stays latched across state changes until its duration expires."""
    builder = ClusterSnapshotBuilder(
        warning_triangle_enabled=True,
        warning_triangle_max_duration_s=0.25,
    )

    automated = _ctx_with(state=SystemState.AUTOMATED_DRIVING)
    automated.strategy_debug["fault_steering_active"] = 1
    assert _step_with_dt(builder, 0.0, automated).warning_triangle_active is True

    override = _ctx_with(state=SystemState.DRIVER_OVERRIDE)
    override.strategy_debug["fault_steering_active"] = 0
    assert _step_with_dt(builder, 0.10, override).warning_triangle_active is True

    manual = _ctx_with(state=SystemState.MANUAL_DRIVING)
    manual.strategy_debug["fault_steering_active"] = 0
    assert _step_with_dt(builder, 0.10, manual).warning_triangle_active is True
    assert _step_with_dt(builder, 0.06, manual).warning_triangle_active is False


def test_warning_triangle_waits_for_delayed_warning_signal():
    builder = ClusterSnapshotBuilder(
        warning_triangle_enabled=True,
        warning_triangle_max_duration_s=1.0,
    )
    ctx = _ctx_with(state=SystemState.AUTOMATED_DRIVING)
    ctx.strategy_debug["fault_steering_active"] = 1
    ctx.strategy_debug["fault_steering_warning_active"] = 0

    assert _step_with_dt(builder, 0.0, ctx).steering_fault_active is True
    assert builder.build(ctx).warning_triangle_active is False

    ctx.strategy_debug["fault_steering_warning_active"] = 1
    assert _step_with_dt(builder, 0.01, ctx).warning_triangle_active is True


def test_warning_triangle_stops_immediately_in_init_idle_and_fault():
    """Boundary states cancel the latched warning immediately."""
    for stop_state in (SystemState.INIT, SystemState.IDLE, SystemState.FAULT):
        builder = ClusterSnapshotBuilder(
            warning_triangle_enabled=True,
            warning_triangle_max_duration_s=1.0,
        )

        automated = _ctx_with(state=SystemState.AUTOMATED_DRIVING)
        automated.strategy_debug["fault_steering_active"] = 1
        assert _step_with_dt(builder, 0.0, automated).warning_triangle_active is True

        stopped = _ctx_with(state=stop_state)
        stopped.strategy_debug["fault_steering_active"] = 0
        assert _step_with_dt(builder, 0.10, stopped).warning_triangle_active is False


def test_warning_triangle_requires_fault_clear_before_retrigger():
    """A timed-out warning stays off until the fault clears and triggers again."""
    builder = ClusterSnapshotBuilder(
        warning_triangle_enabled=True,
        warning_triangle_max_duration_s=0.10,
    )

    active_fault = _ctx_with(state=SystemState.AUTOMATED_DRIVING)
    active_fault.strategy_debug["fault_steering_active"] = 1
    assert _step_with_dt(builder, 0.0, active_fault).warning_triangle_active is True
    assert _step_with_dt(builder, 0.11, active_fault).warning_triangle_active is False
    assert _step_with_dt(builder, 0.01, active_fault).warning_triangle_active is False

    cleared_fault = _ctx_with(state=SystemState.MANUAL_DRIVING)
    cleared_fault.strategy_debug["fault_steering_active"] = 0
    assert _step_with_dt(builder, 0.01, cleared_fault).warning_triangle_active is False

    fresh_fault = _ctx_with(state=SystemState.AUTOMATED_DRIVING)
    fresh_fault.strategy_debug["fault_steering_active"] = 1
    assert _step_with_dt(builder, 0.01, fresh_fault).warning_triangle_active is True


def test_builder_rejects_negative_warning_triangle_duration():
    """Negative warning durations should fail fast during builder setup."""
    with pytest.raises(ValueError, match="warning_triangle_max_duration_s must be non-negative"):
        ClusterSnapshotBuilder(warning_triangle_max_duration_s=-0.1)


def test_snapshot_json_includes_steering_fault_fields():
    """New steering fault fields appear in JSON payload."""
    snap = ClusterSnapshot(
        steering_fault_active=True,
        steering_fault_driver_override=True,
        warning_triangle_active=True,
    )
    payload = json.loads(snap.to_json())
    assert payload['steering_fault_active'] is True
    assert payload['steering_fault_driver_override'] is True
    assert payload['warning_triangle_active'] is True
