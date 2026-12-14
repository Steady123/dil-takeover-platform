"""Tests fuer den SoftAccelMixer: Alle 3 Strategien + Edge Cases + Shadow Behaviour.

Rein deterministisch, keine Hardware oder CarMaker noetig.
"""
import pytest

from core.enums import SoftAccelStrategy
from infrastructure.simulator.carmaker.soft_accel_mixer import SoftAccelMixer

# =================================================================
# REPLACE Strategie
# =================================================================

class TestReplaceStrategy:
    """REPLACE: Fahrer ersetzt IPGDriver komplett."""

    def test_driver_replaces_dm_gas(self):
        """Fahrer-Wert wird direkt durchgereicht, DM.Gas ignoriert."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.REPLACE)
        assert mixer.mix(driver_intensity=0.7, dm_gas=0.3) == pytest.approx(0.7)

    def test_zero_driver_returns_zero(self):
        """Kein Fahrer-Gas -> 0, egal was DM.Gas sagt."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.REPLACE)
        assert mixer.mix(driver_intensity=0.0, dm_gas=0.8) == pytest.approx(0.0)

    def test_full_driver_returns_one(self):
        """Vollgas -> 1.0."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.REPLACE)
        assert mixer.mix(driver_intensity=1.0, dm_gas=0.0) == pytest.approx(1.0)

    def test_clamped_above_one(self):
        """Werte ueber 1.0 werden geclamped."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.REPLACE)
        assert mixer.mix(driver_intensity=1.5, dm_gas=0.0) == pytest.approx(1.0)

    def test_clamped_below_zero(self):
        """Negative Werte werden auf 0.0 geclamped."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.REPLACE)
        assert mixer.mix(driver_intensity=-0.1, dm_gas=0.5) == pytest.approx(0.0)


# =================================================================
# ADDITIVE Strategie
# =================================================================

class TestAdditiveStrategy:
    """ADDITIVE: DM.Gas + (Fahrer * Faktor)."""

    def test_basic_additive(self):
        """50% Fahrer mit Faktor 0.5 + 30% DM.Gas -> 55%."""
        mixer = SoftAccelMixer(
            strategy=SoftAccelStrategy.ADDITIVE,
            additive_factor=0.5,
        )
        result = mixer.mix(driver_intensity=0.5, dm_gas=0.3)
        assert result == pytest.approx(0.55)

    def test_zero_driver_passes_dm_gas(self):
        """Kein Fahrer-Gas -> DM.Gas wird durchgereicht."""
        mixer = SoftAccelMixer(
            strategy=SoftAccelStrategy.ADDITIVE,
            additive_factor=0.5,
        )
        assert mixer.mix(driver_intensity=0.0, dm_gas=0.4) == pytest.approx(0.4)

    def test_clamped_at_one(self):
        """Mischung ueber 1.0 wird geclamped."""
        mixer = SoftAccelMixer(
            strategy=SoftAccelStrategy.ADDITIVE,
            additive_factor=1.0,
        )
        result = mixer.mix(driver_intensity=0.8, dm_gas=0.5)
        assert result == pytest.approx(1.0)

    def test_factor_zero_equals_dm_gas(self):
        """Faktor 0.0 -> DM.Gas wird durchgereicht."""
        mixer = SoftAccelMixer(
            strategy=SoftAccelStrategy.ADDITIVE,
            additive_factor=0.0,
        )
        assert mixer.mix(driver_intensity=1.0, dm_gas=0.6) == pytest.approx(0.6)

    def test_factor_one_full_addition(self):
        """Faktor 1.0 -> volle Addition."""
        mixer = SoftAccelMixer(
            strategy=SoftAccelStrategy.ADDITIVE,
            additive_factor=1.0,
        )
        result = mixer.mix(driver_intensity=0.3, dm_gas=0.2)
        assert result == pytest.approx(0.5)

    def test_both_zero_returns_zero(self):
        """Beide Inputs 0 -> Ergebnis 0."""
        mixer = SoftAccelMixer(
            strategy=SoftAccelStrategy.ADDITIVE,
            additive_factor=0.5,
        )
        assert mixer.mix(driver_intensity=0.0, dm_gas=0.0) == pytest.approx(0.0)


# =================================================================
# MAX Strategie
# =================================================================

class TestMaxStrategy:
    """MAX: Fahrer kann nur beschleunigen, nie bremsen."""

    def test_driver_wins_when_higher(self):
        """Fahrer 80% > DM.Gas 30% -> 80%."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.MAX)
        assert mixer.mix(driver_intensity=0.8, dm_gas=0.3) == pytest.approx(0.8)

    def test_dm_gas_wins_when_higher(self):
        """DM.Gas 70% > Fahrer 20% -> 70%."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.MAX)
        assert mixer.mix(driver_intensity=0.2, dm_gas=0.7) == pytest.approx(0.7)

    def test_equal_values(self):
        """Gleichstand -> Wert bleibt."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.MAX)
        assert mixer.mix(driver_intensity=0.5, dm_gas=0.5) == pytest.approx(0.5)

    def test_both_zero(self):
        """Beide 0 -> 0."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.MAX)
        assert mixer.mix(driver_intensity=0.0, dm_gas=0.0) == pytest.approx(0.0)

    def test_clamped_above_one(self):
        """Werte ueber 1.0 werden geclamped."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.MAX)
        assert mixer.mix(driver_intensity=1.2, dm_gas=0.5) == pytest.approx(1.0)


# =================================================================
# Properties & Defaults
# =================================================================

class TestMixerProperties:
    """Prueft Konfiguration und Read-Only Properties."""

    def test_default_strategy_is_additive(self):
        """Default: ADDITIVE."""
        mixer = SoftAccelMixer()
        assert mixer.strategy == SoftAccelStrategy.ADDITIVE

    def test_default_factor_is_half(self):
        """Default: 0.5."""
        mixer = SoftAccelMixer()
        assert mixer.additive_factor == pytest.approx(0.5)

    def test_strategy_property_matches_init(self):
        """Property gibt die konfigurierte Strategie zurueck."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.MAX)
        assert mixer.strategy == SoftAccelStrategy.MAX

    def test_factor_property_matches_init(self):
        """Property gibt den konfigurierten Faktor zurueck."""
        mixer = SoftAccelMixer(additive_factor=0.8)
        assert mixer.additive_factor == pytest.approx(0.8)


# =================================================================
# Shadow Baseline Behaviour
# =================================================================

class TestShadowBehaviour:
    """Shadow baseline: DM.Gas wird eingefroren, wenn DVA aktiv ist.

    Hintergrund: Sobald VC.Gas via DVA geschrieben wird, reduziert
    CarMaker den IPGDriver und DM.Gas faellt auf 0.  Die letzten gueltigen
    DM.Gas-Werte vor der DVA-Aktivierung werden daher als Shadow
    gespeichert und fuer ADDITIVE/MAX als Baseline verwendet.
    """

    def test_additive_shadow_captured_before_dva_active(self):
        """Erster Aufruf ohne DVA -> Shadow speichert DM.Gas, Ergebnis korrekt."""
        mixer = SoftAccelMixer(
            strategy=SoftAccelStrategy.ADDITIVE,
            additive_factor=1.0,
        )
        # dva_gas_active=False (default): shadow should be set to dm_gas=0.4
        result = mixer.mix(driver_intensity=0.3, dm_gas=0.4, dva_gas_active=False)
        assert result == pytest.approx(0.7)  # 0.4 + 0.3 * 1.0

    def test_additive_shadow_frozen_while_dva_active(self):
        """Shadow bleibt eingefroren wenn DVA aktiv; korrupter dm_gas-Wert wird ignoriert."""
        mixer = SoftAccelMixer(
            strategy=SoftAccelStrategy.ADDITIVE,
            additive_factor=1.0,
        )
        # Step 1: capture valid DM.Gas before DVA
        mixer.mix(driver_intensity=0.0, dm_gas=0.5, dva_gas_active=False)
        # Step 2: DVA now active; dm_gas has decayed to 0.0 (feedback corruption)
        result = mixer.mix(driver_intensity=0.2, dm_gas=0.0, dva_gas_active=True)
        # Should use frozen shadow (0.5), not the corrupted live value (0.0)
        assert result == pytest.approx(0.7)  # 0.5 + 0.2 * 1.0

    def test_additive_shadow_refreshed_after_dva_releases(self):
        """Nach DVA-Release wird Shadow beim naechsten Aufruf aktualisiert."""
        mixer = SoftAccelMixer(
            strategy=SoftAccelStrategy.ADDITIVE,
            additive_factor=1.0,
        )
        # Capture initial shadow
        mixer.mix(driver_intensity=0.0, dm_gas=0.5, dva_gas_active=False)
        # DVA active cycle (shadow stays at 0.5)
        mixer.mix(driver_intensity=0.0, dm_gas=0.0, dva_gas_active=True)
        # DVA released: new valid DM.Gas is 0.3; shadow must update
        result = mixer.mix(driver_intensity=0.1, dm_gas=0.3, dva_gas_active=False)
        assert result == pytest.approx(0.4)  # 0.3 + 0.1 * 1.0

    def test_max_shadow_frozen_while_dva_active(self):
        """MAX nutzt eingefrorenen Shadow als Baseline wenn DVA aktiv."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.MAX)
        # Capture valid DM.Gas
        mixer.mix(driver_intensity=0.0, dm_gas=0.6, dva_gas_active=False)
        # DVA active; dm_gas decays to 0.0
        result = mixer.mix(driver_intensity=0.3, dm_gas=0.0, dva_gas_active=True)
        # max(shadow=0.6, driver=0.3) -> 0.6
        assert result == pytest.approx(0.6)

    def test_max_shadow_refreshed_after_dva_releases(self):
        """MAX aktualisiert Shadow nach DVA-Release korrekt."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.MAX)
        mixer.mix(driver_intensity=0.0, dm_gas=0.6, dva_gas_active=False)
        mixer.mix(driver_intensity=0.0, dm_gas=0.0, dva_gas_active=True)
        # Released: new DM.Gas is 0.2; driver is 0.5 -> max wins
        result = mixer.mix(driver_intensity=0.5, dm_gas=0.2, dva_gas_active=False)
        assert result == pytest.approx(0.5)

    def test_replace_unaffected_by_shadow(self):
        """REPLACE ignoriert DM.Gas / Shadow komplett."""
        mixer = SoftAccelMixer(strategy=SoftAccelStrategy.REPLACE)
        # Capture a shadow (irrelevant for REPLACE)
        mixer.mix(driver_intensity=0.0, dm_gas=0.9, dva_gas_active=False)
        # Active: driver value should be returned regardless
        result = mixer.mix(driver_intensity=0.4, dm_gas=0.0, dva_gas_active=True)
        assert result == pytest.approx(0.4)

    def test_shadow_initial_value_is_zero(self):
        """Shadow startet bei 0.0; erster DVA-aktiver Aufruf verwendet 0.0 als Baseline."""
        mixer = SoftAccelMixer(
            strategy=SoftAccelStrategy.ADDITIVE,
            additive_factor=1.0,
        )
        # No prior inactive call; shadow defaults to 0.0
        result = mixer.mix(driver_intensity=0.5, dm_gas=0.8, dva_gas_active=True)
        # Shadow is 0.0 (never captured), so result = 0.0 + 0.5 * 1.0
        assert result == pytest.approx(0.5)
