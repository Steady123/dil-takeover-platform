"""Analyse-Tool fuer die DVA Read/Write/Release Test-Ergebnisse."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np

# =================================================================
# Daten laden
# =================================================================

def load_csv(filepath: str) -> list[dict]:
    """Laedt eine CSV-Datei als Liste von Dicts."""
    path = Path(filepath)
    if not path.exists():
        print(f"FEHLER: {filepath} nicht gefunden.")
        print("Zuerst dva_read_write_test.py ausfuehren!")
        return []

    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = []
        for row in reader:
            # Numerische Felder konvertieren
            for key in row:
                if row[key] == "" or row[key] is None:
                    row[key] = None
                else:
                    try:
                        row[key] = float(row[key])
                    except ValueError:
                        pass  # String bleibt String
            rows.append(row)
    return rows


# =================================================================
# Analyse-Funktionen
# =================================================================

def analyze_release_latency(rows: list[dict]) -> dict:
    """Analysiert wie viele Zyklen nach DVA_release vergehen."""
    # Phase 3 Zeilen finden
    phase3_rows = [r for r in rows if r.get("phase") == "3_RELEASE_AND_READ"]

    if not phase3_rows:
        return {"error": "Keine Phase-3 Daten gefunden"}

    # Erster Wert in Phase 3 (sollte noch stale sein)
    first_val = phase3_rows[0].get("q_read_deg")

    # Suche den ersten Zyklus wo sich der Wert signifikant aendert
    cycles_until_fresh = None
    fresh_value = None

    for i, row in enumerate(phase3_rows):
        val = row.get("q_read_deg")
        if val is None:
            continue
        if first_val is not None and abs(val - first_val) > 0.5:
            cycles_until_fresh = i
            fresh_value = val
            break

    # Phase 2 letzter Wert (Write-Wert als Referenz)
    phase2_rows = [r for r in rows if r.get("phase") == "2_WRITE_AND_READ"]
    last_write_val = phase2_rows[-1].get("q_read_deg") if phase2_rows else None

    # Phase 1 Statistik (Referenz: Wie sieht ein "normaler" Wert aus?)
    phase1_rows = [r for r in rows if r.get("phase") == "1_READ_ONLY"]
    phase1_vals = [r["q_read_deg"] for r in phase1_rows if r.get("q_read_deg") is not None]
    phase1_mean = np.mean(phase1_vals) if phase1_vals else None
    phase1_std = np.std(phase1_vals) if phase1_vals else None
    phase1_range = (min(phase1_vals), max(phase1_vals)) if phase1_vals else None

    return {
        "phase1_mean_deg": phase1_mean,
        "phase1_std_deg": phase1_std,
        "phase1_range_deg": phase1_range,
        "phase2_last_read_deg": last_write_val,
        "phase3_first_read_deg": first_val,
        "cycles_until_fresh": cycles_until_fresh,
        "fresh_value_deg": fresh_value,
        "total_phase3_cycles": len(phase3_rows),
        "never_recovered": cycles_until_fresh is None,
    }


def print_analysis(name: str, analysis: dict) -> None:
    """Gibt die Analyse formatiert aus."""
    print(f"\n{'=' * 50}")
    print(f"  ANALYSE: {name}")
    print(f"{'=' * 50}")

    if "error" in analysis:
        print(f"  FEHLER: {analysis['error']}")
        return

    print("  Phase 1 (Read Only):")
    print(f"    Mittelwert:  {analysis['phase1_mean_deg']:.2f} deg")
    print(f"    Std:         {analysis['phase1_std_deg']:.3f} deg")
    print(f"    Range:       {analysis['phase1_range_deg']}")
    print("")
    print("  Phase 2 (Write + Read):")
    print(f"    Letzter q_read_deg: {analysis['phase2_last_read_deg']}")
    print("")
    print("  Phase 3 (Release + Read):")
    print(f"    Erster q_read_deg:  {analysis['phase3_first_read_deg']}")
    if analysis["never_recovered"]:
        print(f"    >>> .data hat sich NIE erholt! ({analysis['total_phase3_cycles']} Zyklen)")
        print("    >>> BESTAETIGT: pycarmaker liefert nach DVA_release keinen frischen Wert.")
    else:
        print(f"    Zyklen bis frisch: {analysis['cycles_until_fresh']}")
        print(f"    Latenz:            ~{analysis['cycles_until_fresh'] * 10} ms (bei 10ms/Zyklus)")
        print(f"    Frischer Wert:     {analysis['fresh_value_deg']:.2f} deg")


# =================================================================
# Plot
# =================================================================

def plot_results(rows_separate: list[dict], rows_shared: list[dict]) -> None:
    """Plottet beide Testergebnisse uebereinander."""
    fig, axes = plt.subplots(2, 1, figsize=(14, 8), sharex=False)
    fig.suptitle("DVA Read/Write/Release: .data Verhalten", fontweight="bold")

    datasets = [
        ("Test A: Separate Objekte", rows_separate, axes[0]),
        ("Test B: Shared Objekt", rows_shared, axes[1]),
    ]

    phase_colors = {
        "1_READ_ONLY": "#2ecc71",       # Gruen
        "2_WRITE_AND_READ": "#e74c3c",  # Rot
        "3_RELEASE_AND_READ": "#3498db", # Blau
    }

    for title, rows, ax in datasets:
        if not rows:
            ax.set_title(f"{title} – KEINE DATEN")
            continue

        # Daten extrahieren
        elapsed = []
        q_read_deg = []
        q_write_deg = []
        phases = []

        for row in rows:
            e = row.get("elapsed_s")
            r = row.get("q_read_deg")
            w = row.get("q_write_deg")
            p = row.get("phase", "")

            if e is None:
                continue

            elapsed.append(float(e))
            q_read_deg.append(float(r) if r is not None else None)
            q_write_deg.append(float(w) if w is not None else None)
            phases.append(str(p))

        # Zeitachse fortlaufend machen (Phase 2 und 3 sind relativ)
        # Phasen-Grenzen finden
        phase_starts = {}
        offset = 0.0
        prev_phase = None
        adjusted_elapsed = []

        for i, (e, p) in enumerate(zip(elapsed, phases)):
            if p != prev_phase:
                if prev_phase is not None:
                    offset = adjusted_elapsed[-1] + 0.01 if adjusted_elapsed else 0.0
                phase_starts[p] = offset
                prev_phase = p
            adjusted_elapsed.append(offset + e)

        # Plot: q_read_deg
        for phase_name, color in phase_colors.items():
            xs = [adjusted_elapsed[i] for i in range(len(phases)) if phases[i] == phase_name]
            ys = [q_read_deg[i] for i in range(len(phases)) if phases[i] == phase_name]
            # None-Werte filtern
            valid = [(x, y) for x, y in zip(xs, ys) if y is not None]
            if valid:
                vx, vy = zip(*valid)
                ax.plot(vx, vy, color=color, linewidth=1.0, alpha=0.8)

        # Phase-Hintergruende
        for phase_name, color in phase_colors.items():
            xs = [adjusted_elapsed[i] for i in range(len(phases)) if phases[i] == phase_name]
            if xs:
                ax.axvspan(min(xs), max(xs), alpha=0.1, color=color)

        # Phase-Grenzen markieren
        for phase_name, start in phase_starts.items():
            ax.axvline(x=start, color="gray", linestyle="--", linewidth=0.5)

        ax.set_title(title)
        ax.set_ylabel("q_read.data (deg)")
        ax.grid(True, alpha=0.3)

        # Legende
        patches = [
            mpatches.Patch(color=c, alpha=0.5, label=n.replace("_", " "))
            for n, c in phase_colors.items()
        ]
        ax.legend(handles=patches, loc="upper right", fontsize=8)

    axes[-1].set_xlabel("Zeit (s, fortlaufend)")
    plt.tight_layout()
    plt.show()


# =================================================================
# Main
# =================================================================

def main():
    print("=" * 50)
    print("  DVA Test-Ergebnis Analyse")
    print("=" * 50)

    # CSVs laden
    rows_sep = load_csv("dva_test_separate.csv")
    rows_shared = load_csv("dva_test_shared.csv")

    if not rows_sep and not rows_shared:
        print("\nKeine Daten gefunden. Zuerst ausfuehren:")
        print("  python tools/test/dva_read_write_test.py")
        sys.exit(1)

    # Analyse
    if rows_sep:
        analysis_sep = analyze_release_latency(rows_sep)
        print_analysis("Separate Objekte (q_read ≠ q_write)", analysis_sep)

    if rows_shared:
        analysis_shared = analyze_release_latency(rows_shared)
        print_analysis("Shared Objekt (q_read == q_write)", analysis_shared)

    # Vergleich
    if rows_sep and rows_shared:
        print(f"\n{'=' * 50}")
        print("  VERGLEICH")
        print(f"{'=' * 50}")

        sep_ok = not analysis_sep.get("never_recovered", True)
        shared_ok = not analysis_shared.get("never_recovered", True)

        if sep_ok and not shared_ok:
            print("  ✅ Separate Objekte: .data erholt sich nach DVA_release")
            print("  ❌ Shared Objekt:    .data bleibt stale")
            print("")
            print("  FAZIT: Separate Quantity-Objekte loesen das Problem!")
            print("         carmaker_connection.py ist korrekt konfiguriert.")
        elif sep_ok and shared_ok:
            print("  ✅ Beide erholen sich – das Problem lag woanders!")
            lat_sep = analysis_sep.get("cycles_until_fresh", "?")
            lat_shared = analysis_shared.get("cycles_until_fresh", "?")
            print(f"     Latenz Separate: {lat_sep} Zyklen")
            print(f"     Latenz Shared:   {lat_shared} Zyklen")
        elif not sep_ok and not shared_ok:
            print("  ❌ BEIDE bleiben stale – pycarmaker hat ein grundlegendes Problem")
            print("     mit DVA_release auf subscribed Quantities!")
            print("")
            print("  NAECHSTER SCHRITT:")
            print("     Read-Quantity auf eine ANDERE Quantity umstellen:")
            print("     z.B. READ_STEER_ANGLE = 'Steer.WhlAng' oder 'Car.Steer.Ang'")
        else:
            print(f"  Separate erholt: {sep_ok}")
            print(f"  Shared erholt:   {shared_ok}")

    # Plot
    if rows_sep or rows_shared:
        print("\nPlot wird angezeigt...")
        plot_results(rows_sep, rows_shared)


if __name__ == "__main__":
    main()
