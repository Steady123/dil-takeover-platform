"""CarMaker connection, filter and timing constants."""

from core.enums import SoftAccelStrategy


class CarMakerConfig:
    """CarMaker TCP / DVA bridge constants."""
    # --- Connection ---
    IP_ADDRESS = "localhost"
    PORT = 16660

    # --- Filter Tuning ---
    # EMA low-pass: tau=0.02s -> fc~8 Hz, suppresses sensor spikes below
    # configured loop rate while preserving human-driver bandwidth (< 4 Hz).
    ANG_LOWPASS_TAU = 0.02            # 20 ms tau (~7.96 Hz)
    ANGVEL_LOWPASS_TAU = 0.02         # 20 ms tau (~7.96 Hz)

    # --- Adapter timing ---
    # Max age (s) before sample is flagged stale (watchdog STALE_SIMULATOR).
    STALE_TIMEOUT_S = 0.1

    # --- CarMaker quantities with own rules in the code ---
    # All others: infrastructure/simulator/carmaker/carmaker_channels.py.
    READ_SIM_TIME = "Time"                      # s
    READ_SIM_STATUS = "SimStatus"               # see CarMakerSimStatus in core/enums.py
    DVA_SELECTOR_CTRL = "VC.SelectorCtrl"       # D=1, N=0, R=-1, P=-9

    # --- Soft-accel mixing ---
    # REPLACE: driver replaces IPGDriver. ADDITIVE: shadow + driver*factor. MAX: max().
    SOFT_ACCEL_STRATEGY = SoftAccelStrategy.REPLACE
    SOFT_ACCEL_ADDITIVE_FACTOR = 0.5
