"""CarMaker TCP/DVA adapter package with lazy optional imports."""

from infrastructure.simulator.carmaker.soft_accel_mixer import SoftAccelMixer

__all__ = ["CarMakerSimulatorAdapter", "SoftAccelMixer"]


def __getattr__(name: str):
    """Lazily import pycarmaker-dependent classes on first access."""
    if name == "CarMakerSimulatorAdapter":
        from infrastructure.simulator.carmaker.carmaker_simulator_adapter import (
            CarMakerSimulatorAdapter,
        )

        return CarMakerSimulatorAdapter
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
