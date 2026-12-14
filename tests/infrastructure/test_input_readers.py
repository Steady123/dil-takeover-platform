"""Unit-Tests fuer AxisReader und ButtonReader.

Rein deterministisch, keine Hardware noetig.
"""
import pytest

from core.context import ButtonState
from infrastructure.hardware.input.axis_reader import AxisReader
from infrastructure.hardware.input.button_reader import ButtonReader

# =================================================================
# AxisReader: Symmetrische Normalisierung (Lenkrad)
# =================================================================

class TestAxisReaderSymmetric:
    """Lenkrad: Raw -> -1.0 bis +1.0."""

    def test_center_returns_zero(self):
        reader = AxisReader(axis_index=0, symmetric=True)
        assert reader.read_normalized(0) == pytest.approx(0.0)

    def test_full_left(self):
        reader = AxisReader(axis_index=0, symmetric=True)
        assert reader.read_normalized(-32768) == pytest.approx(-1.0, abs=0.01)

    def test_full_right(self):
        reader = AxisReader(axis_index=0, symmetric=True)
        assert reader.read_normalized(32767) == pytest.approx(1.0)

    def test_deadzone_filters_center(self):
        reader = AxisReader(axis_index=0, symmetric=True, deadzone=0.05)
        assert reader.read_normalized(500) == 0.0  # ~1.5%, unter 5%

    def test_deadzone_passes_large_values(self):
        reader = AxisReader(axis_index=0, symmetric=True, deadzone=0.05)
        result = reader.read_normalized(16000)
        assert abs(result) > 0.4


# =================================================================
# AxisReader: Unipolare Normalisierung (Pedale)
# =================================================================

class TestAxisReaderUnipolar:
    """Pedale: Raw -> 0.0 bis 1.0."""

    def test_normal_rest_position(self):
        """Nicht-invertiert: -32768 = Ruhe (0.0)."""
        reader = AxisReader(axis_index=1, inverted=False)
        assert reader.read_normalized(-32768) == pytest.approx(0.0)

    def test_normal_full_press(self):
        """Nicht-invertiert: +32767 = Voll (1.0)."""
        reader = AxisReader(axis_index=1, inverted=False)
        assert reader.read_normalized(32767) == pytest.approx(1.0)

    def test_inverted_rest_position(self):
        """Fanatec invertiert: +32767 = Ruhe (0.0)."""
        reader = AxisReader(axis_index=1, inverted=True)
        assert reader.read_normalized(32767) == pytest.approx(0.0)

    def test_inverted_full_press(self):
        """Fanatec invertiert: -32768 = Voll (1.0)."""
        reader = AxisReader(axis_index=1, inverted=True)
        assert reader.read_normalized(-32768) == pytest.approx(1.0)

    def test_inverted_half_press(self):
        """Fanatec invertiert: ~0 = ca. 50%."""
        reader = AxisReader(axis_index=1, inverted=True)
        result = reader.read_normalized(0)
        assert result == pytest.approx(0.5, abs=0.01)

    def test_deadzone_filters_noise(self):
        """Kleines Signal unter Deadzone muss 0.0 sein."""
        reader = AxisReader(axis_index=1, inverted=True, deadzone=0.02)
        # Knapp unter 2% Auslenkung
        result = reader.read_normalized(32500)
        assert result == 0.0

    def test_deadzone_compensation(self):
        """Nach Deadzone muss 0.0-1.0 voll genutzt werden."""
        reader = AxisReader(axis_index=1, inverted=True, deadzone=0.10)
        # Voll getreten muss weiterhin 1.0 sein
        assert reader.read_normalized(-32768) == pytest.approx(1.0, abs=0.01)

    def test_clamped_output(self):
        """Werte ausserhalb des Bereichs muessen geclamped werden."""
        reader = AxisReader(axis_index=1, inverted=False)
        assert reader.read_normalized(-40000) == pytest.approx(0.0, abs=0.01)
        assert reader.read_normalized(40000) == pytest.approx(1.0, abs=0.01)


# =================================================================
# ButtonReader
# =================================================================

class TestButtonReader:
    """Prueft Button-Mapping und Hat-Verarbeitung."""

    def test_update_writes_states(self):
        reader = ButtonReader(num_buttons=12, has_hat=True)
        state = ButtonState()

        reader.update(state, {2: True, 5: True}, (1, 0))

        assert state.states == {2: True, 5: True}
        assert state.hat == (1, 0)

    def test_is_pressed_true(self):
        reader = ButtonReader(num_buttons=12)
        pressed = {4: True, 7: True}

        assert reader.is_pressed(pressed, 4) is True
        assert reader.is_pressed(pressed, 7) is True

    def test_is_pressed_false_for_missing(self):
        reader = ButtonReader(num_buttons=12)
        pressed = {4: True}

        assert reader.is_pressed(pressed, 0) is False
        assert reader.is_pressed(pressed, 11) is False

    def test_get_pressed_names(self):
        reader = ButtonReader(num_buttons=27)
        pressed = {2: True, 5: True, 10: True}
        button_map = {"WARN": 2, "SHIFT_DOWN": 5, "PLUS": 3, "RIGHT_UP": 10}

        names = reader.get_pressed_names(pressed, button_map)

        assert "WARN" in names
        assert "SHIFT_DOWN" in names
        assert "RIGHT_UP" in names
        assert "PLUS" not in names

    def test_hat_not_updated_without_flag(self):
        """Ohne has_hat darf der Hat-Wert nicht ueberschrieben werden."""
        reader = ButtonReader(num_buttons=12, has_hat=False)
        state = ButtonState()
        state.hat = (1, 1)  # Vorgaengerwert

        reader.update(state, {}, (0, -1))

        assert state.hat == (1, 1)  # Unveraendert