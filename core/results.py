"""Output command structures produced by the active control strategy."""

from dataclasses import dataclass, field


@dataclass
class FFBCommand:
    """Force-feedback parameters for SDL2 haptic effects."""

    constant_force: float = 0.0

    damper_coeff: int = 0
    spring_coeff: int = 0
    spring_center: int = 0
    spring_deadband: int = 0
    friction_coeff: int = 0

    sine_amplitude: int = 0
    sine_frequency: int = 0
    sine_duration_ms: int = 0


@dataclass
class ControlCommand:
    """Unified output command produced by the active control strategy."""

    sim_steering_cmd: float | None = None
    sim_accel_override: float | None = None
    sim_accel_cmd: float | None = None
    sim_brake_cmd: float | None = None
    sim_selector_cmd: int | None = None
    ffb: FFBCommand = field(default_factory=FFBCommand)

