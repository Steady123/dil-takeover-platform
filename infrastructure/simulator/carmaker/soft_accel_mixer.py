"""SoftAccelMixer: computes the final ``VC.Gas`` value for CarMaker.

Mixes the driver's pedal intensity with the IPGDriver throttle (DM.Gas)
using one of the configurable strategies:

  REPLACE:   driver replaces IPGDriver completely.
  ADDITIVE:  ``DM.Gas + (driver * factor)``, clamped to 0.0-1.0.
  MAX:       ``max(DM.Gas, driver)`` — the driver can only accelerate.

For ADDITIVE and MAX the last ``DM.Gas`` value seen *before* the DVA
channel became active is frozen as a shadow baseline. This prevents the
feedback-corruption artefact where CarMaker reduces ``DM.Gas`` toward
zero once ``VC.Gas`` is written via DVA, which would otherwise make both
strategies silently degrade to REPLACE.

Called from :meth:`CarMakerSimulatorAdapter.apply_command`. Kept as a
standalone class for isolated testability.
"""
from core.enums import SoftAccelStrategy


class SoftAccelMixer:
    """Mix driver throttle with IPGDriver throttle using a configurable strategy."""

    def __init__(
        self,
        strategy: SoftAccelStrategy = SoftAccelStrategy.ADDITIVE,
        additive_factor: float = 0.5,
    ):
        """Store the strategy and the ``additive_factor``."""
        self._strategy = strategy
        self._additive_factor = additive_factor
        # Shadow: the last ``DM.Gas`` value captured while DVA was NOT yet
        # active.  Frozen once DVA starts writing so ADDITIVE/MAX always
        # operate on a valid IPGDriver baseline, not the corrupted read-back.
        self._dm_gas_shadow: float = 0.0

    @property
    def strategy(self) -> SoftAccelStrategy:
        """Active mix strategy (read-only)."""
        return self._strategy

    @property
    def additive_factor(self) -> float:
        """Scaling factor for ``ADDITIVE`` (read-only)."""
        return self._additive_factor

    def mix(
        self,
        driver_intensity: float,
        dm_gas: float,
        dva_gas_active: bool = False,
    ) -> float:
        """Compute the final accelerator value for ``VC.Gas``.

        Args:
            driver_intensity: Driver pedal share (0.0 to 1.0); comes
                from ``soft_accel_intensity`` via :class:`PedalRouter`.
            dm_gas: IPGDriver throttle position (0.0 to 1.0); comes
                from the CarMaker worker snapshot.
            dva_gas_active: ``True`` when the DVA gas channel is already
                writing ``VC.Gas`` this cycle. When ``False`` the shadow
                is refreshed with the current ``dm_gas``; when ``True``
                the shadow is frozen so ADDITIVE/MAX use the last
                corruption-free IPGDriver baseline.

        Returns:
            Final accelerator value (0.0 to 1.0), clamped.
        """
        # Update or freeze the DM.Gas shadow baseline.
        if not dva_gas_active:
            self._dm_gas_shadow = dm_gas

        if self._strategy == SoftAccelStrategy.REPLACE:
            return max(0.0, min(1.0, driver_intensity))

        if self._strategy == SoftAccelStrategy.ADDITIVE:
            mixed = self._dm_gas_shadow + (driver_intensity * self._additive_factor)
            return max(0.0, min(1.0, mixed))

        if self._strategy == SoftAccelStrategy.MAX:
            return max(0.0, min(1.0, max(self._dm_gas_shadow, driver_intensity)))

        # Fallback: behave like REPLACE.
        return max(0.0, min(1.0, driver_intensity))