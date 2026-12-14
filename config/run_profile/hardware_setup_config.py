"""Hardware setup selector for a runtime profile."""

from enum import Enum

from config.hardware_config import CSL_DD_SETUP, DRIVING_SIMULATOR_HM


class HardwareSetupConfig(Enum):
    """Named hardware setup for SDL2 wheel and pedal routing."""

    DRIVING_SIMULATOR_HM = DRIVING_SIMULATOR_HM
    CSL_DD_SETUP = CSL_DD_SETUP
