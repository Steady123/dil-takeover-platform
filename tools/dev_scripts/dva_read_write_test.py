"""DVA Read/Write/Release Diagnose-Tool."""
from __future__ import annotations

import csv
import math
import time
from dataclasses import dataclass

from pycarmaker import CarMaker, Quantity

# =================================================================
# Konfiguration
# =================================================================

@dataclass
class TestConfig:
    host: str = "localhost"
    port: int = 16660

    # Quantity die gelesen UND geschrieben wird (das Problem-Quantity)
    shared_quantity_name: str = "DM.Steer.Ang"

    # Zusaetzliche Read-Only Quantities (als Referenz / Vergleich)
    extra_read_quantities: tuple[str, ...] = (
        "DM.Steer.AngVel",
        "Car.v",
        "Time",
    )

    # Phasen-Dauer in Sekunden
    phase1_read_only_s: float = 5.0
    phase2_write_and_read_s: float = 5.0
    phase3_release_and_read_s: float = 5.0

    # Write-Wert in Phase 2 (rad, 0.0 = Geradeaus)
    write_value_rad: float = 0.01

    # Loop-Rate
    loop_sleep_s: float = 0.01

    # Ausgabedatei
    csv_file: str = "dva_read_write_test.csv"

    # Ob separate Quantity-Objekte fuer Read und Write verwendet werden
    # True  = 2 Objekte (wie im aktuellen Fix)
    # False = 1 Objekt (Shared, wie vorher)
    use_separate_objects: bool = True

    warmup_reads: int = 5


# =================================================================
# Hauptlogik
# =================================================================

class DVAReadWriteTest:

    def __init__(self, cfg: TestConfig):
        """Initialisiert den Testlauf inklusive Quantity-Objekten."""
        self.cfg = cfg
        self.cm = CarMaker(cfg.host, cfg.port)

        # Read-Quantity (subscribed)
        self.q_read = Quantity(cfg.shared_quantity_name, Quantity.FLOAT)

        # Write-Quantity (NICHT subscribed)
        if cfg.use_separate_objects:
            self.q_write = Quantity(cfg.shared_quantity_name, Quantity.FLOAT)
        else:
            self.q_write = self.q_read  # Shared!

        # Extra Read-Quantities
        self.q_extras: list[Quantity] = []
        for name in cfg.extra_read_quantities:
            q = Quantity(name, Quantity.FLOAT)
            self.q_extras.append(q)

        # SimStatus
        self.q_status = Quantity("SimStatus", Quantity.INT, True)

        # CSV-Daten
        self._rows: list[dict] = []

    def connect(self) -> None:
        print(f"Verbinde mit CarMaker auf {self.cfg.host}:{self.cfg.port}...")
        self.cm.connect()
        print("Verbunden.")

        # Subscribe: Read-Quantities
        self.cm.subscribe(self.q_read)
        for q in self.q_extras:
            self.cm.subscribe(q)
        self.cm.subscribe(self.q_status)

        obj_info = "SEPARATE" if self.cfg.use_separate_objects else "SHARED"
        print(f"Quantity-Objekte: {obj_info}")
        print(f"  q_read  id={id(self.q_read)}")
        print(f"  q_write id={id(self.q_write)}")
        print(f"  Gleich? {self.q_read is self.q_write}")

        # Warmup
        print(f"Warmup: {self.cfg.warmup_reads} reads...")
        for _ in range(self.cfg.warmup_reads):
            try:
                self.cm.read()
            except Exception:
                pass
        print("Warmup abgeschlossen.\n")

    def run(self) -> None:
        self._run_phase("1_READ_ONLY", self.cfg.phase1_read_only_s, write=False, released=True)
        self._run_phase("2_WRITE_AND_READ", self.cfg.phase2_write_and_read_s, write=True, released=False)
        self._run_phase("3_RELEASE_AND_READ", self.cfg.phase3_release_and_read_s, write=False, released=False)

    def save_csv(self) -> None:
        if not self._rows:
            print("Keine Daten zum Speichern.")
            return

        filepath = self.cfg.csv_file
        keys = self._rows[0].keys()
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            writer.writerows(self._rows)
        print(f"\n{len(self._rows)} Zeilen gespeichert in {filepath}")

    def disconnect(self) -> None:
        try:
            self.cm.DVA_release()
        except Exception:
            pass
        try:
            self.cm.disconnect()
        except Exception:
            pass
        print("Verbindung getrennt.")

    # =================================================================
    # Phasen-Runner
    # =================================================================

    def _run_phase(self, phase_name: str, duration_s: float, write: bool, released: bool) -> None:
        print(f"{'=' * 60}")
        print(f"  PHASE: {phase_name}  ({duration_s:.1f}s)")
        if write:
            print(f"  DVA_write({self.cfg.shared_quantity_name}, {self.cfg.write_value_rad})")
        elif not released:
            print("  DVA_release()")
        else:
            print("  Nur cm.read() – kein Write")
        print(f"{'=' * 60}")

        # DVA_release am Anfang von Phase 3 – ohne Argument!
        if not write and not released:
            try:
                self.cm.DVA_release()
                print("  >>> DVA_release ausgefuehrt")
            except Exception as e:
                print(f"  >>> DVA_release fehlgeschlagen: {e}")

        start = time.perf_counter()
        cycle = 0

        while (time.perf_counter() - start) < duration_s:
            elapsed = time.perf_counter() - start
            cycle += 1

            # Optional: Write
            written_val = None
            if write:
                try:
                    self.cm.DVA_write(self.q_write, self.cfg.write_value_rad)
                    written_val = self.cfg.write_value_rad
                except Exception as e:
                    written_val = f"ERR:{e}"

            # Read
            read_val = None
            read_deg = None
            q_write_data = None
            extras_deg: dict[str, float] = {}
            sim_status = None

            try:
                self.cm.read()

                read_val = self.q_read.data
                read_deg = _safe_rad_to_deg(read_val)

                q_write_data = self.q_write.data
                sim_status = self.q_status.data

                for i, q in enumerate(self.q_extras):
                    name = self.cfg.extra_read_quantities[i]
                    extras_deg[name] = _safe_float(q.data)

            except Exception as e:
                read_val = f"ERR:{e}"

            # Console-Ausgabe (jede 50. Zeile oder erste 5)
            if cycle <= 5 or cycle % 50 == 0:
                w_str = f"W:{written_val}" if written_val is not None else "W:---"
                r_str = f"R.data={read_val}"
                rd_str = f"R.deg={read_deg:.2f}" if read_deg is not None else "R.deg=???"
                qw_str = f"q_write.data={q_write_data}"
                extras_str = " | ".join(f"{k}={v:.3f}" for k, v in extras_deg.items())
                print(f"  [{phase_name}] cyc={cycle:4d} t={elapsed:.2f}s | "
                      f"{w_str} | {r_str} | {rd_str} | {qw_str} | {extras_str}")

            # CSV-Zeile
            row = {
                "phase": phase_name,
                "cycle": cycle,
                "elapsed_s": round(elapsed, 4),
                "written_rad": written_val if isinstance(written_val, int | float) else None,
                "q_read_data_raw": _safe_float(read_val) if not isinstance(read_val, str) else None,
                "q_read_deg": read_deg,
                "q_write_data_raw": _safe_float(q_write_data) if not isinstance(q_write_data, str) else None,
                "q_write_deg": _safe_rad_to_deg(q_write_data),
                "same_object": self.q_read is self.q_write,
                "sim_status": sim_status,
            }
            for name in self.cfg.extra_read_quantities:
                row[name] = extras_deg.get(name)
            self._rows.append(row)

            time.sleep(self.cfg.loop_sleep_s)

        print(f"  Phase {phase_name} abgeschlossen: {cycle} Zyklen\n")


# =================================================================
# Hilfsfunktionen
# =================================================================

def _safe_float(data, default=0.0) -> float:
    if data is None:
        return default
    try:
        return float(data)
    except (ValueError, TypeError):
        return default


def _safe_rad_to_deg(data) -> float | None:
    if data is None:
        return None
    try:
        return float(data) * (180.0 / math.pi)
    except (ValueError, TypeError):
        return None


# =================================================================
# Entry Point
# =================================================================

def main():
    print("=" * 60)
    print("  DVA Read/Write/Release Diagnose-Tool")
    print("=" * 60)
    print()

    # --- Test 1: Separate Objekte (der aktuelle Fix) ---
    print(">>> TEST A: Separate Quantity-Objekte (Read ≠ Write)")
    cfg_separate = TestConfig(use_separate_objects=True, csv_file="dva_test_separate.csv")
    test_a = DVAReadWriteTest(cfg_separate)
    try:
        test_a.connect()
        test_a.run()
        test_a.save_csv()
    finally:
        test_a.disconnect()

    print("\n\n")

    # --- Test 2: Shared Objekt (wie vorher) ---
    print(">>> TEST B: Shared Quantity-Objekt (Read == Write)")
    cfg_shared = TestConfig(use_separate_objects=False, csv_file="dva_test_shared.csv")
    test_b = DVAReadWriteTest(cfg_shared)
    try:
        test_b.connect()
        test_b.run()
        test_b.save_csv()
    finally:
        test_b.disconnect()

    print("\n" + "=" * 60)
    print("  Beide Tests abgeschlossen.")
    print("  Vergleiche dva_test_separate.csv und dva_test_shared.csv")
    print("  Phase 3 (RELEASE) zeigt ob .data nach DVA_release frisch wird.")
    print("=" * 60)


if __name__ == "__main__":
    main()
