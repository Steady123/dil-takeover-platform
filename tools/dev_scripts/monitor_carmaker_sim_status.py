"""Live-monitor for CarMaker's ``SimStatus`` stream.

Connects to CarMaker through pycarmaker, subscribes only to the ``SimStatus``
quantity and prints every change with a timestamp and the name of the value
(see :class:`CarMakerSimStatus`).

Use it to check which status values CarMaker really sends when you start, pause
and stop a simulation in the GUI, and whether "RUNNING == 1" holds.

Usage:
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
    print("Known SimStatus values (from core.enums.CarMakerSimStatus):")
    print(f"  {'Value':>5}  Name")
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
    print(f"Connecting to CarMaker at {host}:{port} ...")
    cm = CarMaker(host, port)
    cm.connect()

    q_status = Quantity(CarMakerConfig.READ_SIM_STATUS, Quantity.INT, True)
    cm.subscribe(q_status)

    print(f"Connected. Polling SimStatus at {rate_hz:.0f} Hz for {duration_s:.0f}s.")
    print("Now press Start/Pause/Stop in the CarMaker GUI and watch the output.")
    print("Stop with Ctrl+C.\n")

    period = 1.0 / max(rate_hz, 1.0)
    deadline = time.perf_counter() + duration_s
    start_wall = time.perf_counter()

    last_status: int | None = None
    transitions = 0
    seen_values: dict[int, int] = {}

    print(f"{'Time':<13} {'dt[s]':>8} {'Value':>6}  Meaning")
    print(f"{'-'*13} {'-'*8} {'-'*6}  {'-'*22}")

    try:
        while time.perf_counter() < deadline:
            try:
                cm.read()
            except Exception as e:
                print(f"{_now_ts():<13} {'':>8} {'':>6}  read() error: {e}")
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
        print("\nStopped by user.")
    finally:
        try:
            cm.disconnect()
        except Exception:
            pass

    # ---------------------------------------------------------------
    # Summary
    # ---------------------------------------------------------------
    print()
    print("=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"  Observation time:  {time.perf_counter() - start_wall:.1f}s")
    print(f"  Status changes:    {transitions}")
    print(f"  Last status:       {last_status}  ({_status_label(last_status)})")
    print()
    print("  Value histogram (value: number of reads):")
    if not seen_values:
        print("    (no values received)")
    else:
        for value in sorted(seen_values.keys(), reverse=True):
            print(f"    {value:>4}  ({_status_label(value):<22})  "
                  f"x {seen_values[value]}")
    print()
    print("  How to read the result:")
    print("  - Expected after 'Start' in the CarMaker GUI:")
    print("        IDLE(-2) -> PREPROCESSING(-1) -> INIT_DONE(0) -> RUNNING(1)")
    print("  - Expected after 'Stop':")
    print("        RUNNING(1) -> POSTPROCESSING(-3) -> IDLE(-2)")
    print("  - If 0 (INIT_DONE) persists during an active drive, CarMaker does not")
    print("    switch to 1 (RUNNING) as expected. The platform accepts this:")
    print("    domain/orchestration/state_machine.py treats every status >= INIT_DONE")
    print("    as a running simulation.")
    print()


def main() -> None:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(
        description="Live monitor for CarMaker SimStatus transitions.",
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
        help="Maximum observation time in seconds (default: 120).",
    )
    parser.add_argument(
        "--rate", "-r",
        type=float,
        default=20.0,
        help="Polling rate in Hz (default: 20).",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Print every read, not only transitions (very verbose).",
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
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()