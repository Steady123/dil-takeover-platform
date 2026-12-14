import time

import matplotlib.pyplot as plt
import numpy as np
from pycarmaker import CarMaker, Quantity


def precise_sleep(target_end: float) -> None:
    """Genauerer Ersatz fuer time.sleep() auf Windows."""
    sleep_until = target_end - 0.002
    remaining = sleep_until - time.perf_counter()
    if remaining > 0:
        time.sleep(remaining)
    while time.perf_counter() < target_end:  # busy-wait fuer letzte ~2ms
        pass


def run_jitter_diagnostic(duration_s: float = 10.0, target_hz: float = 100.0):
    host = "localhost"
    port = 16660
    target_loop_time = 1.0 / target_hz

    print(f"--- Starte Jitter-Test fuer {duration_s}s @ {target_hz}Hz ---")

    try:
        cm = CarMaker(host, port)
        cm.connect()
        print("Verbunden mit CarMaker.")
    except Exception as e:
        print(f"Verbindungsfehler: {e}")
        return

    quantities_to_read = [
        Quantity("Time",         Quantity.FLOAT),
        Quantity("DM.Steer.Ang", Quantity.FLOAT),
        Quantity("Steer.Ang",    Quantity.FLOAT),
        Quantity("Steer.Trq",    Quantity.FLOAT),
        Quantity("Car.v",        Quantity.FLOAT),
        Quantity("Car.YawRate",  Quantity.FLOAT),
        Quantity("Car.ax",       Quantity.FLOAT),
        Quantity("Car.ay",       Quantity.FLOAT),
    ]

    for q in quantities_to_read:
        cm.subscribe(q)

    # Messspeicher
    read_durations_ms  = []   # wie lange dauert cm.read() alleine?
    loop_durations_ms  = []   # wie lange dauert der gesamte Loop-Zyklus?
    loop_timestamps    = []   # wann hat der Loop begonnen (relativ)?
    deadline_misses    = []   # Boolean: hat dieser Zyklus die Deadline gerissen?

    print("Sammle Daten... Bitte warten.")
    start_test_time = time.perf_counter()
    next_loop_time  = start_test_time  # absoluter Zeitpunkt des naechsten Loop-Starts

    prev_loop_start = None

    while (time.perf_counter() - start_test_time) < duration_s:
        loop_start = time.perf_counter()
        loop_timestamps.append(loop_start - start_test_time)

        # --- Tatsaechliches Loop-Intervall messen ---
        if prev_loop_start is not None:
            actual_interval_ms = (loop_start - prev_loop_start) * 1000.0
            loop_durations_ms.append(actual_interval_ms)
            deadline_misses.append(actual_interval_ms > target_loop_time * 1000.0)
        prev_loop_start = loop_start

        # --- cm.read() isoliert messen ---
        read_start = time.perf_counter()
        try:
            cm.read()
        except Exception:
            pass
        read_durations_ms.append((time.perf_counter() - read_start) * 1000.0)

        # --- Praeziser Sleep bis zum naechsten Zyklus ---
        next_loop_time += target_loop_time
        precise_sleep(next_loop_time)

    # --- Auswertung ---
    rd = np.array(read_durations_ms)
    ld = np.array(loop_durations_ms)
    deadline_miss_rate = sum(deadline_misses) / len(deadline_misses) * 100 if deadline_misses else 0

    print("\n--- cm.read() Dauer ---")
    print(f"  Avg:  {rd.mean():.2f} ms")
    print(f"  p95:  {np.percentile(rd, 95):.2f} ms")
    print(f"  p99:  {np.percentile(rd, 99):.2f} ms")
    print(f"  Max:  {rd.max():.2f} ms")

    print(f"\n--- Tatsaechliches Loop-Intervall (sollte ~{target_loop_time*1000:.0f}ms sein) ---")
    print(f"  Avg:  {ld.mean():.2f} ms")
    print(f"  p95:  {np.percentile(ld, 95):.2f} ms")
    print(f"  p99:  {np.percentile(ld, 99):.2f} ms")
    print(f"  Max:  {ld.max():.2f} ms")
    print(f"  Deadline-Misses: {deadline_miss_rate:.1f}%")

    # --- Plot ---
    deadline_ms = target_loop_time * 1000.0
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(13, 8), sharex=True)
    fig.suptitle("PyCarMaker TCP/IP Jitter Analyse", fontweight='bold')

    # Panel 1: cm.read() Dauer
    ax1.plot(loop_timestamps, read_durations_ms, color='red', linewidth=0.8, label='cm.read() Dauer')
    ax1.axhline(deadline_ms,          color='black', linestyle='--', linewidth=1.2, label=f'{deadline_ms:.0f}ms Deadline')
    ax1.axhline(rd.mean(),            color='blue',  linestyle=':',  linewidth=1.0, label=f'Avg ({rd.mean():.2f}ms)')
    ax1.axhline(np.percentile(rd,95), color='orange',linestyle=':',  linewidth=1.0, label=f'p95 ({np.percentile(rd,95):.2f}ms)')
    ax1.set_ylabel('cm.read() Dauer (ms)')
    ax1.legend(loc='upper right', fontsize=8)
    ax1.grid(True)

    # Panel 2: Tatsaechliches Loop-Intervall
    ax2.plot(loop_timestamps[1:], loop_durations_ms, color='darkorange', linewidth=0.8, label='Loop-Intervall')
    ax2.axhline(deadline_ms,          color='black', linestyle='--', linewidth=1.2, label=f'{deadline_ms:.0f}ms Ziel')
    ax2.axhline(ld.mean(),            color='blue',  linestyle=':',  linewidth=1.0, label=f'Avg ({ld.mean():.2f}ms)')
    ax2.axhline(np.percentile(ld,95), color='red',   linestyle=':',  linewidth=1.0, label=f'p95 ({np.percentile(ld,95):.2f}ms)')
    # Deadline-Misses rot markieren
    for i, missed in enumerate(deadline_misses):
        if missed:
            ax2.axvspan(loop_timestamps[i], loop_timestamps[i] + target_loop_time,
                        color='red', alpha=0.15)
    ax2.set_ylabel('Loop-Intervall (ms)')
    ax2.set_xlabel('Zeit (s)')
    ax2.legend(loc='upper right', fontsize=8)
    ax2.grid(True)

    plt.tight_layout()
    plt.show()


if __name__ == "__main__":
    run_jitter_diagnostic(duration_s=10.0, target_hz=100.0)
