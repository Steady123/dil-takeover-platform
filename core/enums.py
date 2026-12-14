"""Enums shared across the domain layer."""

from enum import Enum, IntEnum


class CarMakerSimStatus(IntEnum):
    """Status values reported by IPG CarMaker."""

    RUNNING = 1
    INIT_DONE = 0
    PREPROCESSING = -1
    IDLE = -2
    POSTPROCESSING = -3
    MODEL_CHECK = -4
    DRIVER_ADAPTION = -5
    FATAL_ERROR = -6
    WAITING_FOR_LICENSE = -7
    PAUSED = -8
    STARTING_APP = -10
    SIMULINK_INIT = -11


class SystemState(Enum):
    """High-level states of the steer-by-wire application."""

    INIT = "INIT"
    IDLE = "IDLE"
    MANUAL_DRIVING = "MANUAL_DRIVING"
    AUTOMATED_DRIVING = "AUTOMATED_DRIVING"
    DRIVER_OVERRIDE = "DRIVER_OVERRIDE"
    RE_ENGAGING = "RE_ENGAGING"
    FAULT = "FAULT"


AUTO_STATES = frozenset({SystemState.AUTOMATED_DRIVING, SystemState.RE_ENGAGING})
MANUAL_STATES = frozenset({SystemState.MANUAL_DRIVING, SystemState.DRIVER_OVERRIDE})


class TakeoverLevel(Enum):
    """Levels of driver takeover."""

    NONE = "NONE"
    SOFT_ACCEL = "SOFT_ACCEL"
    HARD = "HARD"


class TakeoverReason(Enum):
    """Reasons reported for a (suppressed or active) driver takeover.

    ``SystemFlags.takeover_reason`` stores the ``.value`` string so the
    telemetry CSV column stays plain text; producers and consumers must
    reference these members instead of restating the literals.
    """

    NONE = "NONE"
    GRACE_PERIOD = "GRACE_PERIOD"
    SOFT_ACCEL = "SOFT_ACCEL"
    ABS_ANGLE = "ABS_ANGLE"
    DYN_RESISTANCE = "DYN_RESISTANCE"
    BRAKE_PEDAL = "BRAKE_PEDAL"
    FULL_THROTTLE = "FULL_THROTTLE"
    TORQUE_OVERRIDE = "TORQUE_OVERRIDE"
    FAULT_INJECTION_DRIVER_OVERRIDE = "FAULT_INJECTION_DRIVER_OVERRIDE"


class SoftAccelStrategy(Enum):
    """Soft-accel throttle mixing strategy during AUTOMATED_DRIVING."""

    REPLACE = "REPLACE"
    ADDITIVE = "ADDITIVE"
    MAX = "MAX"


class ButtonAction(Enum):
    """Semantic actions triggered by the steering-wheel buttons."""

    NONE = "NONE"
    TOGGLE_AUTOPILOT = "TOGGLE_AUTOPILOT"
    EMERGENCY_STOP = "EMERGENCY_STOP"


class ReEngageRejection(Enum):
    """Reasons why a re-engage attempt was rejected or aborted."""

    NONE = "NONE"
    ANGLE_TOO_LARGE = "ANGLE_TOO_LARGE"
    SDL2_WHEEL_NOT_CENTERED = "SDL2_WHEEL_NOT_CENTERED"
    SIM_LOST = "SIM_LOST"
    TAKEOVER = "TAKEOVER"
    EMERGENCY = "EMERGENCY"
    SIM_NOT_READY = "SIM_NOT_READY"
    MIN_DWELL_NOT_REACHED = "MIN_DWELL_NOT_REACHED"


class SafetyFault(Enum):
    """Fault reasons reported by the SafetyWatchdog."""

    NONE = "NONE"
    LOOP_OVERRUN = "LOOP_OVERRUN"
    STALE_SIMULATOR = "STALE_SIMULATOR"
    TORQUE_EXCEEDED = "TORQUE_EXCEEDED"
    TORQUE_AT_ENDSTOP = "TORQUE_AT_ENDSTOP"
    TORQUE_VS_STALL = "TORQUE_VS_STALL"
    TORQUE_DIRECTION_MISMATCH = "TORQUE_DIRECTION_MISMATCH"
    RUNAWAY_ANGLE = "RUNAWAY_ANGLE"
    STUCK_IN_FAULT = "STUCK_IN_FAULT"
    SENSOR_INVALID = "SENSOR_INVALID"
