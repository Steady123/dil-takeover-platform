"""CarMaker adapter configuration."""
from dataclasses import dataclass

from config.carmaker_config import CarMakerConfig


@dataclass
class CarMakerAdapterConfig:
    """Connection and timing for :class:`CarMakerSimulatorAdapter`."""

    worker_sleep_s: float = 0.001
    warmup_reads: int = 3
    stale_timeout_s: float = CarMakerConfig.STALE_TIMEOUT_S
    testrun_name: str | None = None  # Optional TestRun to load and start (e.g., "Maneuvers/MyScenario")
    auto_start: bool = True  # Automatically start simulation after loading TestRun
    auto_start_delay_s: float = 5.0  # Delay after Python-side readiness before StartSim
