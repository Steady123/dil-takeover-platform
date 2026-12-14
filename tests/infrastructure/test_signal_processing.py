"""Tests for wheel input signal-processing helpers."""
import math

from infrastructure.hardware.input.signal_processing import DirtyDerivativeFilter


class TestDerivativeWithMeasuredDt:
    """Prueft dass ein bekanntes Sinus-Signal korrekt abgeleitet wird."""

    def test_filter_tracks_direction_correctly(self):
        """Filter muss die RICHTUNG der Velocity korrekt erkennen.

        Bei steigendem Sinus (0 -> Peak) muss velocity positiv sein.
        """
        filt = DirtyDerivativeFilter(tau=0.05)

        amplitude = 45.0
        freq = 0.5
        dt = 0.01
        omega = 2.0 * math.pi * freq

        # 300 Zyklen = 3s = 1.5 Perioden, genug zum Einschwingen
        for i in range(300):
            t = i * dt
            angle = amplitude * math.sin(omega * t)
            filt.update(angle, dt)

        # t=3.0s -> sin(3*pi) = 0, cos(3*pi) = -1
        # Velocity sollte negativ sein (Sinus faellt)
        assert filt.velocity < 0, (
            f"Velocity={filt.velocity:.1f} sollte negativ sein bei t=3.0s"
        )

    def test_correct_dt_beats_wrong_dt(self):
        """KERNTEST: Korrekter dt liefert bessere Ableitung als falscher dt."""
        import random
        random.seed(42)

        amplitude = 45.0
        freq = 0.5
        n_cycles = 500

        # Realistische dt-Werte mit Windows-Jitter generieren
        dt_real_values = [0.008 + random.random() * 0.004 for _ in range(n_cycles)]
        dt_wrong_values = [0.01] * n_cycles  # Konstante Luege

        filt_correct = DirtyDerivativeFilter(tau=0.05)
        filt_wrong = DirtyDerivativeFilter(tau=0.05)

        omega = 2.0 * math.pi * freq
        t = 0.0
        errors_correct = []
        errors_wrong = []

        for i in range(n_cycles):
            dt_real = dt_real_values[i]
            angle = amplitude * math.sin(omega * t)

            filt_correct.update(angle, dt_real)
            filt_wrong.update(angle, dt_wrong_values[i])

            if i > 100:  # Nach Einschwingphase
                expected_vel = amplitude * omega * math.cos(omega * t)
                if abs(expected_vel) > 5.0:
                    errors_correct.append(abs(filt_correct.velocity - expected_vel))
                    errors_wrong.append(abs(filt_wrong.velocity - expected_vel))

            t += dt_real  # Echte Zeit schreitet mit dt_real voran

        avg_correct = sum(errors_correct) / len(errors_correct)
        avg_wrong = sum(errors_wrong) / len(errors_wrong)

        assert avg_correct < avg_wrong, (
            f"Korrekter dt (err={avg_correct:.2f} deg/s) sollte besser sein "
            f"als falscher dt (err={avg_wrong:.2f} deg/s)"
        )
