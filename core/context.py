"""Shared blackboard data structures for the steer-by-wire control loop.

Field write-ownership (which component writes which field, in which loop
phase) is documented in ``docs/context_ownership.md``.
"""

from dataclasses import dataclass, field

from core.enums import (
    ButtonAction,
    ReEngageRejection,
    SafetyFault,
    SystemState,
    TakeoverLevel,
    TakeoverReason,
)


@dataclass
class WheelState:
    """Wheel state (deg, deg/s, deg/s², deg/s³; torque_estimate: takeover-threshold units, sign=wheel-target)."""

    angle: float = 0.0
    velocity: float = 0.0
    acceleration: float = 0.0
    jerk: float = 0.0
    # Takeover-threshold units (not physical N·m); sign follows wheel-minus-target.
    torque_estimate: float = 0.0


@dataclass
class PedalState:
    """Normalised pedal positions in [0.0, 1.0]."""

    accelerator: float = 0.0
    brake: float = 0.0
    clutch: float = 0.0


@dataclass
class ButtonState:
    """Digital inputs: buttons and the hat-switch (D-pad)."""

    states: dict[int, bool] = field(default_factory=dict)
    hat: tuple[int, int] = (0, 0)


@dataclass
class SimulatorState:
    """CarMaker simulator state: setpoints, vehicle dynamics, freshness."""

    target_angle: float = 0.0
    target_angle_raw: float = 0.0
    target_velocity: float = 0.0
    target_velocity_raw: float = 0.0
    effective_target_angle: float = 0.0
    effective_target_velocity: float = 0.0
    vehicle_speed: float = 0.0
    distance_from_start_m: float = 0.0
    vehicle_yaw_rate: float = 0.0
    vehicle_ay: float = 0.0
    lateral_deviation_m: float = 0.0
    steering_torque_nm: float = 0.0
    vehicle_ax: float = 0.0
    heading_error_rad: float = 0.0
    road_lat_slope_rad: float = 0.0
    is_active: bool = False
    status: int = -1
    vehicle_gas: float = 0.0
    autopilot_gas: float = 0.0
    autopilot_brake: float = 0.0
    selector_ctrl: int | None = None
    indicator_left: int | None = None
    indicator_right: int | None = None
    speed_limit_m_s: float | None = None
    lane_right_type: int | None = None
    lane_right_width_m: float | None = None
    lane_left_type: int | None = None
    lane_left_width_m: float | None = None
    obj_left_dist_m: float | None = None
    obj_center_dist_m: float | None = None
    obj_right_dist_m: float | None = None
    update_seq: int = 0
    sample_age_s: float = 0.0
    cmd_queue_age_s: float = 0.0
    snapshot_age_at_cmd_s: float = 0.0


@dataclass
class SystemFlags:
    """Takeover flags, button actions, re-engage progress, and safety state."""

    takeover_detected: bool = False
    takeover_suppressed_by_grace: bool = False
    takeover_level: TakeoverLevel = TakeoverLevel.NONE
    takeover_reason: str = TakeoverReason.NONE.value
    system_state: SystemState = SystemState.INIT

    soft_accel_intensity: float = 0.0

    requested_action: ButtonAction = ButtonAction.NONE

    re_engage_progress: float = 0.0
    re_engage_rejection: ReEngageRejection = ReEngageRejection.NONE

    safety_fault: bool = False
    safety_reason: SafetyFault = SafetyFault.NONE
    safety_request_shutdown: bool = False

    def reset(self) -> None:
        """Reset one-shot event flags."""
        self.takeover_detected = False
        self.takeover_suppressed_by_grace = False
        self.takeover_level = TakeoverLevel.NONE
        self.takeover_reason = TakeoverReason.NONE.value
        self.soft_accel_intensity = 0.0
        self.requested_action = ButtonAction.NONE


class ControlLoopContext:
    """Unified blackboard for the steer-by-wire control loop."""

    def __init__(self) -> None:
        """Initialise sub-objects."""
        self.dt: float = 0.01
        self.dt_raw: float = 0.01
        self.dt_clamped: bool = False
        self.wheel: WheelState = WheelState()
        self.pedals: PedalState = PedalState()
        self.buttons: ButtonState = ButtonState()
        self.sim: SimulatorState = SimulatorState()
        self.flags: SystemFlags = SystemFlags()

        self.strategy_debug: dict[str, float | int | bool | str] = {}  # "dbg_" prefix
        self.takeover_debug: dict[str, float | int | bool] = {}
        # Post-check watchdog counters; empty before the first watchdog tick.
        self.watchdog_debug: dict[str, int] = {}

    def reset_flags(self) -> None:
        """Clear one-shot event flags at the start of a loop iteration."""
        self.flags.reset()
        self.strategy_debug.clear()
        self.takeover_debug.clear()
