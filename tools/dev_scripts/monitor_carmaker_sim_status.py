"""Live-monitor for CarMaker's ``SimStatus`` stream.

============================================================
Diagnoseskript: verbindet sich ueber pyCarMaker mit CarMaker,
abonniert ausschliesslich die ``SimStatus``-Quantity und
loggt jede Aenderung mit Zeitstempel + Klartext-Bedeutung
(siehe :class:`CarMakerSimStatus`).

Damit laesst sich pruefen, welche Status-Werte CarMaker
tatsaechlich sendet, wenn man im GUI eine Simulation
startet, pausiert und beendet -- und ob unsere Annahme
"RUNNING == 1" korrekt ist.

Nutzung:
    python tools/dev_scripts/monitor_carmaker_sim_status.py
    python tools/dev_scripts/monitor_carmaker_sim_status.py --duration 120
    python tools/dev_scripts/monitor_carmaker_sim_status.py --rate 50 --raw
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

# Ensure project root is in PYTHONPATH so imports work regardless of CWD
_project_root = Path(__file__).resolve().parents[2]
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from pycarmaker.pycarmaker import CarMaker, Quantity

from config import CarMakerConfig
from core.enums import CarMakerSimStatus


def _status_label(value: int | None) -> str:
    """Map an integer ``SimStatus`` to its enum name (or ``UNKNOWN``)."""
    if value is None:
        return "NO_DATA"
    try:
        return CarMakerSimStatus(int(value)).name
    except ValueError:
        return f"UNKNOWN({value})"


def _now_ts() -> str:
    """Wall-clock timestamp with millisecond precision."""
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


def _print_legend() -> None:
    """Print the known SimStatus values from the codebase."""
    print()
    print("Bekannte SimStatus-Werte (aus core.enums.CarMakerSimStatus):")
    print(f"  {'Wert':>5}  Name")
    print(f"  {'-'*5}  {'-'*22}")
    for member in sorted(CarMakerSimStatus, key=lambda m: m.value, reverse=True):
        print(f"  {member.value:>5}  {member.name}")
    print()


def monitor(
    host: str,
    port: int,
    duration_s: float,
    rate_hz: float,
    show_raw: bool,
) -> None:
    """Open the connection, poll ``SimStatus`` and log every transition."""
    print(f"Verbinde mit CarMaker auf {host}:{port} ...")
    cm = CarMaker(host, port)
    cm.connect()

    q_status = Quantity(CarMakerConfig.READ_SIM_STATUS, Quantity.INT, True)
    cm.subscribe(q_status)

    print(f"Verbunden. Polle SimStatus mit {rate_hz:.0f} Hz fuer {duration_s:.0f}s.")
    print("Druecke jetzt im CarMaker GUI Start/Pause/Stop und beobachte die Ausgabe.")
    print("Abbruch mit Ctrl+C.\n")

    period = 1.0 / max(rate_hz, 1.0)
    deadline = time.perf_counter() + duration_s
    start_wall = time.perf_counter()

    last_status: int | None = None
    transitions = 0
    seen_values: dict[int, int] = {}

    print(f"{'Zeit':<13} {'dt[s]':>8} {'Wert':>6}  Bedeutung")
    print(f"{'-'*13} {'-'*8} {'-'*6}  {'-'*22}")

    try:
        while time.perf_counter() < deadline:
            try:
                cm.read()
            except Exception as e:
                print(f"{_now_ts():<13} {'':>8} {'':>6}  read() Fehler: {e}")
                time.sleep(period)
                continue

            raw = q_status.data
            try:
                current = int(raw) if raw is not None else None
            except (TypeError, ValueError):
                current = None

            if current is not None:
                seen_values[current] = seen_values.get(current, 0) + 1

            if show_raw:
                t_rel = time.perf_counter() - start_wall
                print(f"{_now_ts():<13} {t_rel:>8.3f} {str(current):>6}  "
                      f"{_status_label(current)}")

            if current != last_status:
                t_rel = time.perf_counter() - start_wall
                arrow = (
                    f"{_status_label(last_status)} -> {_status_label(current)}"
                    if last_status is not None
                    else f"(initial) -> {_status_label(current)}"
                )
                print(f"{_now_ts():<13} {t_rel:>8.3f} {str(current):>6}  "
                      f"TRANSITION  {arrow}")
                last_status = current
                transitions += 1

            time.sleep(period)
    except KeyboardInterrupt:
        print("\nAbgebrochen durch Benutzer.")
    finally:
        try:
            cm.disconnect()
        except Exception:
            pass

    # ---------------------------------------------------------------
    # Zusammenfassung
    # ---------------------------------------------------------------
    print()
    print("=" * 60)
    print("ZUSAMMENFASSUNG")
    print("=" * 60)
    print(f"  Beobachtungsdauer: {time.perf_counter() - start_wall:.1f}s")
    print(f"  Statuswechsel:     {transitions}")
    print(f"  Letzter Status:    {last_status}  ({_status_label(last_status)})")
    print()
    print("  Werte-Histogramm (Wert: Anzahl Reads):")
    if not seen_values:
        print("    (keine Werte empfangen)")
    else:
        for value in sorted(seen_values.keys(), reverse=True):
            print(f"    {value:>4}  ({_status_label(value):<22})  "
                  f"x {seen_values[value]}")
    print()
    print("  Hinweise zur Auswertung:")
    print("  - Erwartet beim 'Start' im CarMaker GUI:")
    print("        IDLE(-2) -> PREPROCESSING(-1) -> INIT_DONE(0) -> RUNNING(1)")
    print("  - Erwartet beim 'Stop':")
    print("        RUNNING(1) -> POSTPROCESSING(-3) -> IDLE(-2)")
    print("  - Falls 0 (INIT_DONE) waehrend einer aktiven Fahrt persistiert,")
    print("    sendet CarMaker entgegen der Annahme keinen Wechsel auf 1 (RUNNING)")
    print("    -> dann muss das Telemetrie-Gate in ControlLoop._is_sim_running")
    print("       angepasst werden (z.B. status >= INIT_DONE).")
    print()


def main() -> None:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(
        description="Live-Monitor fuer CarMaker SimStatus-Transitions.",
    )
    parser.add_argument(
        "--host",
        default=CarMakerConfig.IP_ADDRESS,
        help=f"CarMaker host (default: {CarMakerConfig.IP_ADDRESS})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=CarMakerConfig.PORT,
        help=f"CarMaker port (default: {CarMakerConfig.PORT})",
    )
    parser.add_argument(
        "--duration", "-t",
        type=float,
        default=120.0,
        help="Maximale Beobachtungsdauer in Sekunden (default: 120).",
    )
    parser.add_argument(
        "--rate", "-r",
        type=float,
        default=20.0,
        help="Polling-Rate in Hz (default: 20).",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Jeden Read ausgeben, nicht nur Transitions (sehr gespraechig).",
    )
    args = parser.parse_args()

    _print_legend()

    try:
        monitor(
            host=args.host,
            port=args.port,
            duration_s=args.duration,
            rate_hz=args.rate,
            show_raw=args.raw,
        )
    except Exception as e:
        print(f"Fehler: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()