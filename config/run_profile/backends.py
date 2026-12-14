"""Backend and strategy enums for the runtime configuration."""
from enum import Enum


class WheelBackend(Enum):
    """Wheel input backend."""
    SDL2 = "SDL2"
    MOCK = "MOCK"


class SimulatorBackend(Enum):
    """Simulator backend."""
    CARMAKER = "CARMAKER"
    MOCK = "MOCK"


class SteeringModel(Enum):
    """Steering-feel models for ``MANUAL_DRIVING``."""
    SCHEDULED_STEERING_FEEL = "SCHEDULED_STEERING_FEEL"


class TakeoverStrategy(Enum):
    """Takeover-detection algorithm."""
    THRESHOLD = "THRESHOLD"


class AutoControlStrategy(Enum):
    """Steering-angle control algorithm."""
    PID_CONTROLLER = "PID_CONTROLLER"


class SteeringTargetMode(Enum):
    """Set-point mode for the steering-angle target during autonomous driving."""
    FULL_RANGE = "FULL_RANGE"
    NO_MOVEMENT = "NO_MOVEMENT"
    MINOR_MOVEMENT = "MINOR_MOVEMENT"


class DisplayMode(Enum):
    """CONSOLE: stdout. CLUSTER: WebSocket HTML. BOTH: both. NONE: telemetry only."""

    CONSOLE = "CONSOLE"
    CLUSTER = "CLUSTER"
    BOTH = "BOTH"
    NONE = "NONE"


class ManeuverType(Enum):
    """Mock simulator manoeuvre types."""
    SINE = "SINE"
    STEP = "STEP"
    CURVE = "CURVE"
    LANE_CHANGE = "LANE_CHANGE"
