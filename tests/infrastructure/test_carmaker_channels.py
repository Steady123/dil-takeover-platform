"""Tests for the CarMaker channels: names, units and defaults, DVA write order, error handling.

A fake CarMaker replaces pycarmaker. The worker thread is not started; the tests run its loop for an exact
number of passes instead, with a fake clock. ``TestWorkerThread`` is the exception and uses the real thread.
"""
from __future__ import annotations

import math
import sys
import threading
import time
from dataclasses import fields
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.context import ControlLoopContext, SimulatorState
from core.results import ControlCommand

with pytest.MonkeyPatch().context() as _mp:
    _mp.setitem(sys.modules, "pycarmaker", MagicMock())
    _mp.setitem(sys.modules, "pycarmaker.pycarmaker", MagicMock())

    from infrastructure.simulator.carmaker import (
        carmaker_connection,
        carmaker_simulator_adapter,
        carmaker_worker,
    )
    from infrastructure.simulator.carmaker.carmaker_channels import READ_CHANNELS, WRITE_CHANNELS

STEER, GAS, BRAKE, SELECTOR = "DM.Steer.Ang", "VC.Gas", "VC.Brake", "VC.SelectorCtrl"
OBJ = "Sensor.ObjByLane.Vhcl.VehSensor_1.Lanes{}.0.ObjF.0.sMax"
DEG = 180.0 / math.pi
TCL_ERROR = "ERROR: no such quantity"

# CarMaker name, type, field in context.sim, value for the raw value 2, value for an unreadable quantity.
READ_QUANTITIES = [
    ("DM.Steer.Ang", "FLOAT", "target_angle_raw", 2 * DEG, 0.0),
    ("Driver.Steer.AngVel", "FLOAT", "target_velocity_raw", 2 * DEG, 0.0),
    ("Car.v", "FLOAT", "vehicle_speed", 7.2, 0.0),
    ("Car.Road.sRoad", "FLOAT", "distance_from_start_m", 2.0, 0.0),
    ("SimStatus", "INT", "status", 1, -2),
    ("VC.Gas", "FLOAT", "vehicle_gas", 2.0, 0.0),
    ("DM.Gas", "FLOAT", "autopilot_gas", 2.0, 0.0),
    ("DM.Brake", "FLOAT", "autopilot_brake", 2.0, 0.0),
    ("VC.SelectorCtrl", "INT", "selector_ctrl", 2, None),
    ("Car.YawRate", "FLOAT", "vehicle_yaw_rate", 2 * DEG, 0.0),
    ("Car.ay", "FLOAT", "vehicle_ay", 2.0, 0.0),
    ("Car.ax", "FLOAT", "vehicle_ax", 2.0, 0.0),
    ("Car.Road.Path.DevDist", "FLOAT", "lateral_deviation_m", 2.0, 0.0),
    ("VC.Steer.Trq", "FLOAT", "steering_torque_nm", 2.0, 0.0),
    ("VC.Lights.IndL", "INT", "indicator_left", 2, None),
    ("VC.Lights.IndR", "INT", "indicator_right", 2, None),
    ("DM.SpeedLimit", "FLOAT", "speed_limit_m_s", 2.0, None),
    ("Car.Road.Lane.OnRight.Type", "INT", "lane_right_type", 2, None),
    ("Car.Road.Lane.OnRight.Width", "FLOAT", "lane_right_width_m", 2.0, None),
    ("Car.Road.Lane.OnLeft.Type", "INT", "lane_left_type", 2, None),
    ("Car.Road.Lane.OnLeft.Width", "FLOAT", "lane_left_width_m", 2.0, None),
    ("Car.Road.Path.DevAng", "FLOAT", "heading_error_rad", 2.0, 0.0),
    ("Car.Road.Path.LatSlope", "FLOAT", "road_lat_slope_rad", 2.0, 0.0),
    (OBJ.format("L"), "FLOAT", "obj_left_dist_m", 2.0, None),
    (OBJ.format("C"), "FLOAT", "obj_center_dist_m", 2.0, None),
    (OBJ.format("R"), "FLOAT", "obj_right_dist_m", 2.0, None),
]
read_quantities = pytest.mark.parametrize(
    ("name", "kind", "field", "expected", "default"), READ_QUANTITIES, ids=[row[2] for row in READ_QUANTITIES]
)


class FakeQuantity:
    """Replacement for ``pycarmaker.Quantity``."""

    FLOAT = "FLOAT"
    INT = "INT"

    def __init__(self, name: str, kind: str, monitor: bool = False):
        """Start without a value, like a quantity that was never read."""
        self.name = name
        self.kind = kind
        self.monitor = monitor
        self.data = None


class FakeCarMaker:
    """Replacement for ``pycarmaker.CarMaker``; records the order of all calls."""

    def __init__(self, *_address):
        """Start with an empty call list and an initialised simulation."""
        self.quantities: list[FakeQuantity] = []
        self.calls: list[tuple] = []
        self.failing: set[str] = set()      # "release" or the name of a quantity
        self.before_io = lambda: None
        self.next_frame = lambda: {"SimStatus": 0}

    def connect(self) -> None:
        """Do nothing."""

    def subscribe(self, quantity: FakeQuantity) -> None:
        self.quantities.append(quantity)

    def read(self) -> None:
        self.before_io()
        self.calls.append(("read",))
        frame = self.next_frame()
        if isinstance(frame, Exception):
            raise frame
        for quantity in self.quantities:
            quantity.data = frame.get(quantity.name)

    def DVA_write(self, quantity: FakeQuantity, value: float) -> None:
        self.before_io()
        self.calls.append(("write", quantity.name, value))
        if quantity.name in self.failing:
            raise OSError(f"no answer for {quantity.name}")

    def DVA_release(self) -> None:
        self.before_io()
        self.calls.append(("release",))
        if "release" in self.failing:
            raise OSError("no answer for release")


class Rig:
    """CarMaker adapter on a fake CarMaker, with the worker loop driven pass by pass."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch):
        """Build the adapter without its thread and with a fake clock."""
        self.now_s = 100.0
        self.read_duration_s = 0.0
        self.sleeps: list[float] = []
        self.seq_before_read: list[int] = []
        clock = SimpleNamespace(perf_counter=lambda: self.now_s, sleep=self.sleeps.append)
        idle_thread = SimpleNamespace(start=lambda: None, is_alive=lambda: False)
        monkeypatch.setattr(carmaker_connection, "CarMaker", FakeCarMaker)
        monkeypatch.setattr(carmaker_connection, "Quantity", FakeQuantity)
        for module in (carmaker_connection, carmaker_worker, carmaker_simulator_adapter):
            monkeypatch.setattr(module, "time", clock)
        monkeypatch.setattr(carmaker_worker, "threading", SimpleNamespace(
            Lock=threading.Lock, Event=threading.Event, Thread=lambda **_kwargs: idle_thread,
        ))

        self.adapter = carmaker_simulator_adapter.CarMakerSimulatorAdapter(warmup_reads=0)
        self.worker = self.adapter._worker
        self.cm = self.adapter._conn.cm
        self.cm.before_io = self._assert_lock_is_free
        self.cm.calls.clear()

    def _assert_lock_is_free(self) -> None:
        assert not self.worker._lock.locked(), "the worker must not hold its lock during TCP I/O"

    def run(self, *frames: dict | Exception) -> SimulatorState:
        """Run one worker pass per frame (raw values by CarMaker name) and return the new context values."""
        remaining = list(frames)

        def next_frame() -> dict | Exception:
            self.seq_before_read.append(self.sim().update_seq)
            self.now_s += self.read_duration_s
            frame = remaining.pop(0)
            if not remaining:
                self.worker._stop_event.set()
            return frame

        self.cm.next_frame = next_frame
        self.worker._stop_event.clear()
        self.worker._run()
        return self.sim()

    def sim(self) -> SimulatorState:
        """Return the values that the control loop would see now."""
        context = ControlLoopContext()
        self.adapter.update_context(context)
        return context.sim

    def command(self, **fields: float | int | None) -> list[tuple]:
        """Send one ``ControlCommand``, run one pass and return the DVA calls of this pass."""
        self.adapter.apply_command(ControlCommand(**fields))
        self.cm.calls.clear()
        self.run({})
        return [call for call in self.cm.calls if call != ("read",)]

    def active(self) -> list[str]:
        """Return the DVA channels that are overridden at the moment."""
        return [
            name for name in ("steer", "gas", "brake", "selector")
            if getattr(self.worker, f"dva_{name}_active")
        ]


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch) -> Rig:
    """Adapter on a fake CarMaker."""
    return Rig(monkeypatch)


ALL_CHANNELS = {"sim_steering_cmd": 180.0, "sim_accel_cmd": 0.5, "sim_brake_cmd": 0.25, "sim_selector_cmd": 1}
WRITE_STEER = ("write", STEER, pytest.approx(math.pi))
WRITE_GAS = ("write", GAS, 0.5)
WRITE_BRAKE = ("write", BRAKE, 0.25)
WRITE_SELECTOR = ("write", SELECTOR, 1)


class TestTables:
    """READ_CHANNELS and WRITE_CHANNELS fit to the code around them."""

    def test_every_read_channel_fills_its_own_context_field(self):
        # setattr() would silently create a misspelled field.
        channel_fields = [channel.field for channel in READ_CHANNELS]
        assert set(channel_fields) <= {field.name for field in fields(SimulatorState)}
        assert len(channel_fields) == len(set(channel_fields))

    def test_every_read_channel_is_listed_in_read_quantities(self):
        # The list above is the second, independent statement of name, unit factor and default.
        explicit = {"status", "selector_ctrl"}
        assert {channel.field for channel in READ_CHANNELS} == {row[2] for row in READ_QUANTITIES} - explicit

    def test_default_does_not_depend_on_the_factor(self):
        # The factor is applied to the default as well, but only after a read.
        assert all(channel.factor == 1.0 or not channel.default for channel in READ_CHANNELS)

    def test_read_channels_leave_the_other_fields_of_the_adapter_alone(self):
        set_by_adapter = {
            "target_angle", "target_velocity", "effective_target_angle", "effective_target_velocity",
            "selector_ctrl", "status", "is_active", "update_seq", "sample_age_s",
            "cmd_queue_age_s", "snapshot_age_at_cmd_s",
        }
        assert {channel.field for channel in READ_CHANNELS}.isdisjoint(set_by_adapter)

    def test_every_write_channel_gets_a_value_from_the_adapter(self, rig):
        # A channel without a value would never be written, without any message.
        rig.adapter.apply_command(ControlCommand(**ALL_CHANNELS))
        values = rig.worker._pending_command.values
        assert list(values) == [channel.command for channel in WRITE_CHANNELS]
        assert None not in values.values()

    def test_read_and_write_do_not_share_a_quantity_object(self, rig):
        written = {id(quantity) for quantity in rig.adapter._conn.write_quantities.values()}
        assert written.isdisjoint(id(quantity) for quantity in rig.cm.quantities)


class TestReadPath:
    """CarMaker quantity -> ``context.sim``."""

    @read_quantities
    def test_value_is_converted_and_copied(self, rig, name, kind, field, expected, default):
        assert getattr(rig.run({name: 2}), field) == pytest.approx(expected)

    @read_quantities
    @pytest.mark.parametrize("raw", [None, TCL_ERROR])
    def test_unreadable_quantity_gives_default(self, rig, name, kind, field, expected, default, raw):
        rig.run({name: 2} if field != "selector_ctrl" else {})
        assert getattr(rig.run({name: raw}), field) == default

    @read_quantities
    def test_quantity_is_subscribed_once_with_its_type(self, rig, name, kind, field, expected, default):
        subscribed = [(q.kind, q.monitor) for q in rig.cm.quantities if q.name == name]
        assert subscribed == [(kind, name == "SimStatus")]

    def test_simulation_time_is_subscribed(self, rig):
        assert "Time" in [quantity.name for quantity in rig.cm.quantities]

    def test_context_before_first_read(self, rig):
        sim = rig.sim()
        assert (sim.status, sim.update_seq, sim.is_active) == (0, 0, True)
        for _name, _kind, field, _expected, default in READ_QUANTITIES:
            if field != "status":
                assert getattr(sim, field) == default, field

    def test_selector_keeps_last_valid_value(self, rig):
        assert rig.run({SELECTOR: -9}).selector_ctrl == -9
        assert rig.run({SELECTOR: TCL_ERROR}).selector_ctrl == -9
        assert rig.run({SELECTOR: None}).selector_ctrl == -9
        assert rig.run({SELECTOR: 1}).selector_ctrl == 1

    @pytest.mark.parametrize(("raw", "status"), [(-6, -6), (-1, -1), (0, 0), (1, 1), (2, 1), (9, 1)])
    def test_status_above_one_means_running(self, rig, raw, status):
        assert rig.run({"SimStatus": raw}).status == status

    def test_target_is_filtered_and_prefills_effective_target(self, rig):
        rig.run({STEER: 0.0, "Driver.Steer.AngVel": 0.0})
        sim = rig.run({STEER: 1.0, "Driver.Steer.AngVel": 1.0})
        assert 0.0 < sim.target_angle < sim.target_angle_raw
        assert 0.0 < sim.target_velocity < sim.target_velocity_raw
        assert sim.effective_target_angle == sim.target_angle
        assert sim.effective_target_velocity == sim.target_velocity

    def test_failed_read_keeps_previous_values(self, rig):
        rig.run({"Car.v": 10.0, SELECTOR: 1})
        sim = rig.run({"Car.v": 10.0, SELECTOR: 1}, OSError("connection lost"))
        assert (sim.vehicle_speed, sim.selector_ctrl) == (36.0, 1)
        diagnostics = rig.adapter.get_debug_info()
        assert (diagnostics["read_fails"], diagnostics["last_read_err"]) == (1, "connection lost")

    def test_value_that_breaks_parsing_publishes_nothing(self, rig):
        # int(inf) raises an OverflowError, which the safe conversion does not catch.
        sim = rig.run({"Car.v": 10.0}, {"Car.v": 20.0, "VC.Lights.IndL": math.inf})
        assert (sim.vehicle_speed, sim.update_seq) == (36.0, 1)
        assert rig.adapter.get_debug_info()["read_fails"] == 1

    def test_sequence_rises_only_after_successful_read(self, rig):
        # The watchdog detects a stalled simulator by this number.
        sim = rig.run({}, OSError("lost"), OSError("lost"), {}, {})
        assert rig.seq_before_read == [0, 1, 1, 1, 2]
        assert sim.update_seq == 3

    def test_sample_age_includes_the_read(self, rig):
        rig.read_duration_s = 0.05
        sim = rig.run({})
        assert sim.sample_age_s == pytest.approx(0.05)
        assert sim.is_active

    def test_old_sample_is_not_active(self, rig):
        rig.run({"Car.v": 10.0})
        rig.now_s += 0.2
        sim = rig.sim()
        assert not sim.is_active
        assert sim.vehicle_speed == 36.0


class TestWritePath:
    """``ControlCommand`` -> DVA calls."""

    def test_all_channels_are_written_in_fixed_order(self, rig):
        assert rig.command(**ALL_CHANNELS) == [WRITE_STEER, WRITE_GAS, WRITE_BRAKE, WRITE_SELECTOR]
        assert rig.active() == ["steer", "gas", "brake", "selector"]

    @pytest.mark.parametrize(("value", "written"), [(-0.5, 0.0), (0.0, 0.0), (0.7, 0.7), (1.5, 1.0)])
    def test_pedals_are_limited(self, rig, value, written):
        calls = rig.command(sim_accel_cmd=value, sim_brake_cmd=value)
        assert calls == [("write", GAS, written), ("write", BRAKE, written)]

    def test_empty_command_without_active_channel_does_nothing(self, rig):
        assert rig.command() == []

    @pytest.mark.parametrize(
        ("dropped", "channel", "rewritten"),
        [
            ("sim_steering_cmd", "steer", [WRITE_GAS, WRITE_BRAKE, WRITE_SELECTOR]),
            ("sim_accel_cmd", "gas", [WRITE_STEER, WRITE_BRAKE, WRITE_SELECTOR]),
            ("sim_brake_cmd", "brake", [WRITE_STEER, WRITE_GAS, WRITE_SELECTOR]),
            ("sim_selector_cmd", "selector", [WRITE_STEER, WRITE_GAS, WRITE_BRAKE]),
        ],
    )
    def test_dropped_channel_releases_all_and_rewrites_the_rest(self, rig, dropped, channel, rewritten):
        rig.command(**ALL_CHANNELS)
        remaining = {**ALL_CHANNELS, dropped: None}

        assert rig.command(**remaining) == [("release",), *rewritten]
        assert channel not in rig.active()
        assert len(rig.active()) == 3
        assert rig.command(**remaining) == rewritten, "the release must not be repeated"

    def test_failed_release_writes_nothing_and_is_retried(self, rig):
        rig.command(**ALL_CHANNELS)
        remaining = {**ALL_CHANNELS, "sim_steering_cmd": None}

        rig.cm.failing = {"release"}
        assert rig.command(**remaining) == [("release",)]
        assert rig.active() == ["steer", "gas", "brake", "selector"]
        diagnostics = rig.adapter.get_debug_info()
        assert (diagnostics["write_fails"], diagnostics["last_write_err"]) == (1, "no answer for release")

        rig.cm.failing = set()
        assert rig.command(**remaining) == [("release",), WRITE_GAS, WRITE_BRAKE, WRITE_SELECTOR]
        assert rig.active() == ["gas", "brake", "selector"]

    @pytest.mark.parametrize(
        ("name", "channel"), [(STEER, "steer"), (GAS, "gas"), (BRAKE, "brake"), (SELECTOR, "selector")]
    )
    def test_failed_write_affects_only_its_channel(self, rig, name, channel):
        rig.cm.failing = {name}
        assert rig.command(**ALL_CHANNELS) == [WRITE_STEER, WRITE_GAS, WRITE_BRAKE, WRITE_SELECTOR]
        assert rig.active() == [other for other in ("steer", "gas", "brake", "selector") if other != channel]
        assert rig.adapter.get_debug_info()["write_fails"] == 1

        rig.cm.failing = set()
        rig.command(**ALL_CHANNELS)
        assert channel in rig.active()

    def test_failed_write_keeps_an_active_channel_active(self, rig):
        rig.command(sim_steering_cmd=180.0)
        rig.cm.failing = {STEER}
        rig.command(sim_steering_cmd=180.0)
        assert rig.active() == ["steer"]

    def test_newest_command_wins_and_is_sent_once_before_the_read(self, rig):
        rig.adapter.apply_command(ControlCommand(sim_brake_cmd=0.1))
        rig.adapter.apply_command(ControlCommand(sim_brake_cmd=0.25))
        rig.run({}, {})
        assert rig.cm.calls == [WRITE_BRAKE, ("read",), ("read",)]

    def test_worker_sleeps_only_when_idle(self, rig):
        rig.adapter.apply_command(ControlCommand(sim_brake_cmd=0.25))
        rig.run({})
        assert rig.sleeps == []
        rig.run({})
        assert rig.sleeps == [0.001]

    def test_latency_values(self, rig):
        rig.run({})
        rig.adapter.apply_command(ControlCommand(sim_brake_cmd=0.25))
        rig.now_s += 0.003
        sim = rig.run({})
        assert sim.cmd_queue_age_s == pytest.approx(0.003)
        assert sim.snapshot_age_at_cmd_s == pytest.approx(0.003)

    def test_driver_throttle_is_held_back_while_autopilot_brakes(self, rig):
        # Gas 0.0 instead of None, because None would release all channels.
        rig.run({"DM.Brake": 0.3})
        rig.adapter.apply_command(ControlCommand(sim_accel_override=0.6))
        rig.run({"DM.Brake": 0.0})
        rig.adapter.apply_command(ControlCommand(sim_accel_override=0.6))
        rig.run({})
        writes = [call for call in rig.cm.calls if call[0] == "write"]
        assert writes == [("write", GAS, 0.0), ("write", GAS, 0.6)]


def test_debug_info(rig):
    """The summary after shutdown names status, gas, selector and the active channels."""
    rig.command(sim_steering_cmd=1.0)
    rig.run({"SimStatus": 1, "VC.Gas": 0.4, SELECTOR: 1})
    info = rig.adapter.get_debug_info()
    assert (info["sim_status"], info["veh_gas"], info["selector_ctrl"]) == (1, 0.4, 1)
    assert [key for key, value in info.items() if key.startswith("dva_") and value] == ["dva_steer_active"]


class TestWorkerThread:
    """The same adapter with its real thread."""

    def test_start_command_and_shutdown(self, monkeypatch):
        monkeypatch.setattr(carmaker_connection, "CarMaker", FakeCarMaker)
        monkeypatch.setattr(carmaker_connection, "Quantity", FakeQuantity)
        adapter = carmaker_simulator_adapter.CarMakerSimulatorAdapter(worker_sleep_s=0.0001, warmup_reads=0)
        thread, cm = adapter._worker._thread, adapter._conn.cm
        assert thread.is_alive()

        adapter.apply_command(ControlCommand(sim_brake_cmd=0.25))
        deadline = time.perf_counter() + 5.0
        while not adapter._worker.dva_brake_active and time.perf_counter() < deadline:
            time.sleep(0.001)
        assert adapter._worker.dva_brake_active

        adapter.shutdown()
        assert not thread.is_alive()
        assert cm.calls[-1] == ("release",)
