from pycarmaker import Quantity
from pycarmaker_wrapper_test import MeasurementConfig, PyCarMakerLatencyProbe


def main():
    config = MeasurementConfig(
        ip="localhost",
        port=16660,
        warmup_reads=2,
        read_cycles=100,
        read_sleep_s=0.01,
        verbose=True,
    )

    probe = PyCarMakerLatencyProbe(config)

    # Only use quantities you have verified in your setup.
    probe.define_quantities([
        ("Car.v", Quantity.FLOAT, False),
        ("SimStatus", Quantity.INT, True),
    ])

    probe.connect()
    probe.subscribe_quantities()
    probe.warmup_reads()
    probe.measure_read_cycles()
    probe.print_report()

    probe.export_read_samples_csv("pycarmaker_read_latency.csv")


if __name__ == "__main__":
    main()
