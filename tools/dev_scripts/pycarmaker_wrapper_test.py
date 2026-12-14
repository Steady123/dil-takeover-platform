from __future__ import annotations

import csv
import time
from dataclasses import dataclass

import matplotlib.pyplot as plt
import numpy as np
from pycarmaker import CarMaker, Quantity

# ============================================================
# Configuration
# ============================================================

@dataclass(slots=True)
class BenchmarkConfig:
    host: str = "localhost"
    port: int = 16660

    # Use ONLY verified quantities from your setup
    quantities: tuple[tuple[str, object], ...] = (
        ("Time", Quantity.FLOAT),
        ("Car.v", Quantity.FLOAT),
        ("DM.Steer.Ang", Quantity.FLOAT),
        ("Steer.Ang", Quantity.FLOAT),
    )

    warmup_reads: int = 5

    # Burst benchmark: back-to-back read() calls
    burst_cycles: int = 500

    # Periodic benchmark: fixed-rate loop
    periodic_duration_s: float = 10.0
    periodic_target_hz: float = 100.0

    # Busy-wait for final stretch before target deadline
    busy_wait_tail_s: float = 0.002

    # Plot/export
    show_plot: bool = True
    export_csv: bool = True
    csv_prefix: str = "pycarmaker_benchmark"


# ============================================================
# Data models
# ============================================================

@dataclass(slots=True)
class Sample:
    index: int
    timestamp_s: float
    value_ms: float
    ok: bool = True


@dataclass(slots=True)
class PeriodicSample:
    index: int
    rel_time_s: float
    read_duration_ms: float
    loop_interval_ms: float | None
    deadline_missed: bool
    ok: bool = True


@dataclass(slots=True)
class Stats:
    count: int
    valid_count: int
    failed_count: int
    min_ms: float
    max_ms: float
    mean_ms: float
    median_ms: float
    std_ms: float
    p95_ms: float
    p99_ms: float
    jitter_peak_to_peak_ms: float


# ============================================================
# Helper functions
# ============================================================

def precise_sleep(target_end: float, busy_wait_tail_s: float = 0.002) -> None:
    """More precise alternative to plain time.sleep() on Windows."""
    sleep_until = target_end - busy_wait_tail_s
    remaining = sleep_until - time.perf_counter()
    if remaining > 0:
        time.sleep(remaining)

    while time.perf_counter() < target_end:
        pass


def compute_stats(samples_ms: list[float], valid_flags: list[bool] | None = None) -> Stats:
    if not samples_ms:
        return Stats(
            count=0,
            valid_count=0,
            failed_count=0,
            min_ms=0.0,
            max_ms=0.0,
            mean_ms=0.0,
            median_ms=0.0,
            std_ms=0.0,
            p95_ms=0.0,
            p99_ms=0.0,
            jitter_peak_to_peak_ms=0.0,
        )

    if valid_flags is None:
        valid_flags = [True] * len(samples_ms)

    valid_values = [v for v, ok in zip(samples_ms, valid_flags) if ok]
    failed_count = len(samples_ms) - len(valid_values)

    if not valid_values:
        return Stats(
            count=len(samples_ms),
            valid_count=0,
            failed_count=failed_count,
            min_ms=0.0,
            max_ms=0.0,
            mean_ms=0.0,
            median_ms=0.0,
            std_ms=0.0,
            p95_ms=0.0,
            p99_ms=0.0,
            jitter_peak_to_peak_ms=0.0,
        )

    arr = np.array(valid_values, dtype=float)

    return Stats(
        count=len(samples_ms),
        valid_count=len(valid_values),
        failed_count=failed_count,
        min_ms=float(np.min(arr)),
        max_ms=float(np.max(arr)),
        mean_ms=float(np.mean(arr)),
        median_ms=float(np.median(arr)),
        std_ms=float(np.std(arr)),
        p95_ms=float(np.percentile(arr, 95)),
        p99_ms=float(np.percentile(arr, 99)),
        jitter_peak_to_peak_ms=float(np.max(arr) - np.min(arr)),
    )


def print_stats(title: str, stats: Stats) -> None:
    print(f"\n--- {title} ---")
    print(f"count:               {stats.count}")
    print(f"valid:               {stats.valid_count}")
    print(f"failed:              {stats.failed_count}")
    print(f"min:                 {stats.min_ms:.3f} ms")
    print(f"max:                 {stats.max_ms:.3f} ms")
    print(f"mean:                {stats.mean_ms:.3f} ms")
    print(f"median:              {stats.median_ms:.3f} ms")
    print(f"std:                 {stats.std_ms:.3f} ms")
    print(f"p95:                 {stats.p95_ms:.3f} ms")
    print(f"p99:                 {stats.p99_ms:.3f} ms")
    print(f"jitter peak-to-peak: {stats.jitter_peak_to_peak_ms:.3f} ms")


# ============================================================
# Main benchmark class
# ============================================================

class UnifiedPyCarMakerBenchmark:
    def __init__(self, config: BenchmarkConfig):
        """Store benchmark config and initialise runtime buffers."""
        self.cfg = config
        self.cm = CarMaker(config.host, config.port)
        self.quantities = [Quantity(name, qtype) for name, qtype in config.quantities]

        self.connect_latency_ms: float | None = None
        self.subscribe_latency_ms: float | None = None

        self.burst_samples: list[Sample] = []
        self.periodic_samples: list[PeriodicSample] = []

    # --------------------------------------------------------
    # Setup
    # --------------------------------------------------------

    def connect(self) -> None:
        t0 = time.perf_counter()
        self.cm.connect()
        t1 = time.perf_counter()
        self.connect_latency_ms = (t1 - t0) * 1000.0

    def subscribe(self) -> None:
        t0 = time.perf_counter()
        for q in self.quantities:
            self.cm.subscribe(q)
        t1 = time.perf_counter()
        self.subscribe_latency_ms = (t1 - t0) * 1000.0

    def warmup(self) -> None:
        print(f"Warmup: {self.cfg.warmup_reads} reads")
        for i in range(self.cfg.warmup_reads):
            try:
                t0 = time.perf_counter()
                self.cm.read()
                dt_ms = (time.perf_counter() - t0) * 1000.0
                print(f"  warmup {i + 1}/{self.cfg.warmup_reads}: {dt_ms:.3f} ms")
            except Exception as e:
                print(f"  warmup {i + 1}/{self.cfg.warmup_reads}: FAILED ({e})")

    # --------------------------------------------------------
    # Benchmark 1: Burst read latency
    # --------------------------------------------------------

    def run_burst_benchmark(self) -> Stats:
        print(f"\nRunning burst benchmark: {self.cfg.burst_cycles} back-to-back read() calls")
        self.burst_samples.clear()

        for i in range(self.cfg.burst_cycles):
            t0 = time.perf_counter()
            ok = True
            try:
                self.cm.read()
            except Exception:
                ok = False
            dt_ms = (time.perf_counter() - t0) * 1000.0

            self.burst_samples.append(
                Sample(
                    index=i,
                    timestamp_s=time.time(),
                    value_ms=dt_ms,
                    ok=ok,
                )
            )

        stats = compute_stats(
            samples_ms=[s.value_ms for s in self.burst_samples],
            valid_flags=[s.ok for s in self.burst_samples],
        )
        return stats

    # --------------------------------------------------------
    # Benchmark 2: Periodic loop jitter
    # --------------------------------------------------------

    def run_periodic_benchmark(self) -> tuple[Stats, Stats, float]:
        print(
            f"\nRunning periodic benchmark: "
            f"{self.cfg.periodic_duration_s:.1f}s @ {self.cfg.periodic_target_hz:.1f} Hz"
        )

        self.periodic_samples.clear()

        target_loop_time_s = 1.0 / self.cfg.periodic_target_hz
        target_loop_time_ms = target_loop_time_s * 1000.0

        start_test_time = time.perf_counter()
        next_loop_time = start_test_time
        prev_loop_start: float | None = None
        i = 0

        while (time.perf_counter() - start_test_time) < self.cfg.periodic_duration_s:
            loop_start = time.perf_counter()
            rel_time_s = loop_start - start_test_time

            if prev_loop_start is None:
                loop_interval_ms = None
                deadline_missed = False
            else:
                loop_interval_ms = (loop_start - prev_loop_start) * 1000.0
                deadline_missed = loop_interval_ms > target_loop_time_ms

            prev_loop_start = loop_start

            read_t0 = time.perf_counter()
            ok = True
            try:
                self.cm.read()
            except Exception:
                ok = False
            read_dt_ms = (time.perf_counter() - read_t0) * 1000.0

            self.periodic_samples.append(
                PeriodicSample(
                    index=i,
                    rel_time_s=rel_time_s,
                    read_duration_ms=read_dt_ms,
                    loop_interval_ms=loop_interval_ms,
                    deadline_missed=deadline_missed,
                    ok=ok,
                )
            )

            i += 1
            next_loop_time += target_loop_time_s
            precise_sleep(next_loop_time, self.cfg.busy_wait_tail_s)

        read_stats = compute_stats(
            samples_ms=[s.read_duration_ms for s in self.periodic_samples],
            valid_flags=[s.ok for s in self.periodic_samples],
        )

        interval_values = [s.loop_interval_ms for s in self.periodic_samples if s.loop_interval_ms is not None]
        interval_ok_flags = [s.ok for s in self.periodic_samples if s.loop_interval_ms is not None]
        interval_stats = compute_stats(
            samples_ms=interval_values,
            valid_flags=interval_ok_flags,
        )

        valid_deadline_flags = [s.deadline_missed for s in self.periodic_samples if s.loop_interval_ms is not None]
        deadline_miss_rate = (
            100.0 * sum(valid_deadline_flags) / len(valid_deadline_flags)
            if valid_deadline_flags else 0.0
        )

        return read_stats, interval_stats, deadline_miss_rate

    # --------------------------------------------------------
    # Export
    # --------------------------------------------------------

    def export_csv(self) -> None:
        if not self.cfg.export_csv:
            return

        burst_path = f"{self.cfg.csv_prefix}_burst.csv"
        periodic_path = f"{self.cfg.csv_prefix}_periodic.csv"

        with open(burst_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["index", "timestamp_s", "read_duration_ms", "ok"])
            for s in self.burst_samples:
                writer.writerow([s.index, f"{s.timestamp_s:.6f}", f"{s.value_ms:.6f}", int(s.ok)])

        with open(periodic_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "index",
                "rel_time_s",
                "read_duration_ms",
                "loop_interval_ms",
                "deadline_missed",
                "ok",
            ])
            for s in self.periodic_samples:
                writer.writerow([
                    s.index,
                    f"{s.rel_time_s:.6f}",
                    f"{s.read_duration_ms:.6f}",
                    "" if s.loop_interval_ms is None else f"{s.loop_interval_ms:.6f}",
                    int(s.deadline_missed),
                    int(s.ok),
                ])

        print("\nCSV exported:")
        print(f"  {burst_path}")
        print(f"  {periodic_path}")

    # --------------------------------------------------------
    # Plot
    # --------------------------------------------------------

    def plot(self) -> None:
        if not self.cfg.show_plot:
            return

        if not self.periodic_samples:
            print("No periodic samples available for plotting.")
            return

        target_ms = 1000.0 / self.cfg.periodic_target_hz

        times = [s.rel_time_s for s in self.periodic_samples]
        read_ms = [s.read_duration_ms for s in self.periodic_samples]
        interval_times = [s.rel_time_s for s in self.periodic_samples if s.loop_interval_ms is not None]
        interval_ms = [s.loop_interval_ms for s in self.periodic_samples if s.loop_interval_ms is not None]
        misses = [s.deadline_missed for s in self.periodic_samples if s.loop_interval_ms is not None]

        burst_ms = [s.value_ms for s in self.burst_samples if s.ok]

        fig, axes = plt.subplots(3, 1, figsize=(14, 11))
        fig.suptitle("Unified PyCarMaker Benchmark", fontweight="bold")

        # Panel 1: Burst read latency
        ax = axes[0]
        if burst_ms:
            ax.plot(range(len(burst_ms)), burst_ms, linewidth=0.8, color="tab:blue", label="Burst read()")
            ax.axhline(np.mean(burst_ms), color="tab:green", linestyle=":", linewidth=1.0,
                       label=f"Mean ({np.mean(burst_ms):.2f} ms)")
            ax.axhline(np.percentile(burst_ms, 95), color="tab:orange", linestyle=":",
                       linewidth=1.0, label=f"p95 ({np.percentile(burst_ms, 95):.2f} ms)")
        ax.set_ylabel("Burst read() (ms)")
        ax.set_xlabel("Burst cycle")
        ax.grid(True)
        ax.legend(loc="upper right", fontsize=8)

        # Panel 2: Periodic read latency
        ax = axes[1]
        ax.plot(times, read_ms, linewidth=0.8, color="tab:red", label="Periodic read()")
        ax.axhline(np.mean(read_ms), color="tab:green", linestyle=":", linewidth=1.0,
                   label=f"Mean ({np.mean(read_ms):.2f} ms)")
        ax.axhline(np.percentile(read_ms, 95), color="tab:orange", linestyle=":", linewidth=1.0,
                   label=f"p95 ({np.percentile(read_ms, 95):.2f} ms)")
        ax.axhline(target_ms, color="black", linestyle="--", linewidth=1.2,
                   label=f"{target_ms:.1f} ms loop period")
        ax.set_ylabel("Periodic read() (ms)")
        ax.set_xlabel("Time (s)")
        ax.grid(True)
        ax.legend(loc="upper right", fontsize=8)

        # Panel 3: Actual loop interval
        ax = axes[2]
        ax.plot(interval_times, interval_ms, linewidth=0.8, color="tab:purple", label="Loop interval")
        ax.axhline(target_ms, color="black", linestyle="--", linewidth=1.2,
                   label=f"Target ({target_ms:.1f} ms)")
        ax.axhline(np.mean(interval_ms), color="tab:green", linestyle=":", linewidth=1.0,
                   label=f"Mean ({np.mean(interval_ms):.2f} ms)")
        ax.axhline(np.percentile(interval_ms, 95), color="tab:orange", linestyle=":", linewidth=1.0,
                   label=f"p95 ({np.percentile(interval_ms, 95):.2f} ms)")

        for t, missed in zip(interval_times, misses):
            if missed:
                ax.axvspan(
                    t,
                    t + (1.0 / self.cfg.periodic_target_hz),
                    color="red",
                    alpha=0.12
                )

        ax.set_ylabel("Loop interval (ms)")
        ax.set_xlabel("Time (s)")
        ax.grid(True)
        ax.legend(loc="upper right", fontsize=8)

        plt.tight_layout()
        plt.show()


# ============================================================
# Main
# ============================================================

def main() -> None:
    cfg = BenchmarkConfig(
        host="localhost",
        port=16660,

        # Keep these identical for both benchmarks!
        quantities=(
            ("Time", Quantity.FLOAT),
            ("Car.v", Quantity.FLOAT),
            ("DM.Steer.Ang", Quantity.FLOAT)
        ),

        warmup_reads=5,
        burst_cycles=500,
        periodic_duration_s=10.0,
        periodic_target_hz=100.0,
        busy_wait_tail_s=0.002,
        show_plot=True,
        export_csv=True,
        csv_prefix="pycarmaker_unified_benchmark",
    )

    print("============================================================")
    print("Unified PyCarMaker Benchmark")
    print("============================================================")
    print(f"Connecting to {cfg.host}:{cfg.port}")
    print("Quantities:")
    for qname, _ in cfg.quantities:
        print(f"  - {qname}")

    bench = UnifiedPyCarMakerBenchmark(cfg)

    # Connect + subscribe
    t0 = time.perf_counter()
    bench.connect()
    t1 = time.perf_counter()
    print(f"\nConnect latency:   {(t1 - t0) * 1000.0:.3f} ms")

    t0 = time.perf_counter()
    bench.subscribe()
    t1 = time.perf_counter()
    print(f"Subscribe latency: {(t1 - t0) * 1000.0:.3f} ms")

    # Warmup
    bench.warmup()

    # Run both benchmarks
    burst_stats = bench.run_burst_benchmark()
    periodic_read_stats, periodic_interval_stats, deadline_miss_rate = bench.run_periodic_benchmark()

    # Print results
    print_stats("Burst benchmark: read() latency", burst_stats)
    print_stats("Periodic benchmark: read() latency", periodic_read_stats)
    print_stats("Periodic benchmark: loop interval", periodic_interval_stats)

    print(f"\nDeadline miss rate: {deadline_miss_rate:.2f}%")

    # Export + plot
    bench.export_csv()
    bench.plot()

    print("\nDone.")


if __name__ == "__main__":
    main()
