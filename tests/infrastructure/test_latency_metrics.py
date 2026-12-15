"""Tests for latency-related dependencies, state fields and telemetry columns."""
from __future__ import annotations

import sys
import time
from unittest.mock import MagicMock

import pytest

# ---------------------------------------------------------------------------
# Stub out the pycarmaker C-extension so tests run without the real library.
# Install the stub only while importing CarMaker submodules.
# ---------------------------------------------------------------------------
_pycarmaker_stub = MagicMock()
with pytest.MonkeyPatch().context() as _mp:
    _mp.setitem(sys.modules, "pycarmaker", _pycarmaker_stub)
    _mp.setitem(sys.modules, "pycarmaker.pycarmaker", _pycarmaker_stub)

    from core.context import ControlLoopContext, SimulatorState  # noqa: E402
    from core.results import ControlCommand, FFBCommand  # noqa: E402
    from infrastructure.simulator.carmaker.carmaker_worker import CarMakerWorker, PendingCommand  # noqa: E402
    from infrastructure.telemetry.data_logger import DataLogger  # noqa: E402
    from infrastructure.timing import LoopTimer  # noqa: E402

UNREADABLE_SELECTOR_SENTINEL = "selector-unreadable"

# =====================================================================
# PendingCommand dataclass
# =====================================================================

class TestPendingCommand:
    """PendingCommand must carry enqueue_time_s."""

    def test_enqueue_time_s_field_exists(self):
        cmd = PendingCommand()
        assert hasattr(cmd, "enqueue_time_s")

    def test_enqueue_time_s_default_is_zero(self):
        cmd = PendingCommand()
        assert cmd.enqueue_time_s == 0.0


# =====================================================================
# SimulatorState latency fields
# =====================================================================

class TestSimulatorStateLatencyFields:
    """SimulatorState must carry cmd_queue_age_s and snapshot_age_at_cmd_s."""

    def test_cmd_queue_age_s_default(self):
        sim = SimulatorState()
        assert sim.cmd_queue_age_s == 0.0

    def test_snapshot_age_at_cmd_s_default(self):
        sim = SimulatorState()
        assert sim.snapshot_age_at_cmd_s == 0.0

    def test_fields_are_mutable(self):
        sim = SimulatorState()
        sim.cmd_queue_age_s = 0.005
        sim.snapshot_age_at_cmd_s = 0.012
        assert sim.cmd_queue_age_s == pytest.approx(0.005)
        assert sim.snapshot_age_at_cmd_s == pytest.approx(0.012)

    def test_distance_from_start_default(self):
        sim = SimulatorState()
        assert sim.distance_from_start_m == 0.0

    def test_speed_limit_default(self):
        sim = SimulatorState()
        assert sim.speed_limit_m_s is None


# =====================================================================
# CarMakerWorker latency diagnostics (unit-level, no real connection)
# =====================================================================

def _make_worker() -> CarMakerWorker:
    """Build a CarMakerWorker with a fully mocked connection."""
    conn = MagicMock()
    conn.initial_status = 1
    qty = MagicMock()
    qty.data = 0.0
    for attr in (
        "q_target_steer_angle", "q_target_steer_vel", "q_veh_speed",
        "q_distance", "q_vehicle_gas", "q_sim_time", "q_yaw_rate", "q_lateral_accel",
        "q_selector_ctrl", "q_indicator_left", "q_indicator_right", "q_speed_limit",
        "q_lane_right_type",
        "q_lane_right_width", "q_lane_left_type", "q_lane_left_width",
        "q_obj_left_dist", "q_obj_center_dist", "q_obj_right_dist",
        "q_sim_status", "q_steer_cmd", "q_gas_cmd", "q_brake_cmd",
        "q_selector_cmd",
    ):
        setattr(conn, attr, qty)
    conn.cm = MagicMock()
    conn.cm.read = MagicMock(return_value=None)
    conn.cm.DVA_write = MagicMock(return_value=None)
    conn.cm.DVA_release = MagicMock(return_value=None)
    return CarMakerWorker(conn, sleep_s=0.0001, verbose=False)


def _wait_for_positive_diagnostic(
    worker: CarMakerWorker,
    key: str,
    *,
    timeout_s: float = 1.0,
) -> dict:
    """Poll until a latency diagnostic proves the command was processed."""
    deadline = time.perf_counter() + timeout_s
    diag: dict | None = None
    while time.perf_counter() < deadline:
        diag = worker.get_diagnostics()
        if diag[key] > 0.0:
            return diag
        time.sleep(0.001)
    pytest.fail(f"{key} did not become positive before timeout; last diagnostics={diag}")


def _wait_for_snapshot_seq(
    worker: CarMakerWorker,
    seq: int,
    *,
    timeout_s: float = 1.0,
):
    """Poll until the worker publishes a newer snapshot."""
    deadline = time.perf_counter() + timeout_s
    snapshot = None
    while time.perf_counter() < deadline:
        snapshot = worker.get_snapshot()
        if snapshot.seq > seq:
            return snapshot
        time.sleep(0.001)
    pytest.fail(f"snapshot seq did not advance beyond {seq}; last snapshot={snapshot}")


def _wait_for_fresh_snapshot(worker: CarMakerWorker):
    """Poll until a read that started after this call is published.

    The next snapshot can come from a pass that had already converted its values when the test changed them.
    The one after that cannot.
    """
    return _wait_for_snapshot_seq(worker, worker.get_snapshot().seq + 1)


def _wait_for_selector_value(
    worker: CarMakerWorker,
    selector_ctrl: int,
    *,
    timeout_s: float = 1.0,
):
    """Poll until the worker publishes the requested selector value."""
    deadline = time.perf_counter() + timeout_s
    snapshot = None
    while time.perf_counter() < deadline:
        snapshot = worker.get_snapshot()
        if snapshot.selector_ctrl == selector_ctrl:
            return snapshot
        time.sleep(0.001)
    pytest.fail(f"selector_ctrl did not become {selector_ctrl}; last snapshot={snapshot}")


class TestCarMakerWorkerLatencyDiagnostics:
    """Worker must record queue-age and snapshot-age when processing a command."""

    def test_diagnostics_has_latency_keys(self):
        worker = _make_worker()
        try:
            diag = worker.get_diagnostics()
            assert "last_cmd_queue_age_s" in diag
            assert "last_snapshot_age_at_cmd_s" in diag
        finally:
            worker.stop()

    def test_latency_defaults_are_zero(self):
        worker = _make_worker()
        try:
            diag = worker.get_diagnostics()
            assert diag["last_cmd_queue_age_s"] == 0.0
            assert diag["last_snapshot_age_at_cmd_s"] == 0.0
        finally:
            worker.stop()

    def test_queue_age_becomes_positive_after_command(self):
        """After send_command, queue age must become positive."""
        worker = _make_worker()
        try:
            worker.send_command(10.0, None, None)
            diag = _wait_for_positive_diagnostic(worker, "last_cmd_queue_age_s")
            assert diag["last_cmd_queue_age_s"] > 0.0
        finally:
            worker.stop()

    def test_snapshot_age_at_cmd_becomes_positive(self):
        """Snapshot age at command apply time must become positive."""
        worker = _make_worker()
        try:
            worker.send_command(5.0, None, None)
            diag = _wait_for_positive_diagnostic(worker, "last_snapshot_age_at_cmd_s")
            assert diag["last_snapshot_age_at_cmd_s"] > 0.0
        finally:
            worker.stop()

    def test_enqueue_time_stamped_on_send_command(self):
        """send_command must stamp enqueue_time_s; queue age is non-negative after processing."""
        worker = _make_worker()
        try:
            worker.send_command(1.0, None, None)
            diag = _wait_for_positive_diagnostic(worker, "last_cmd_queue_age_s")
            assert diag["last_cmd_queue_age_s"] > 0.0
        finally:
            worker.stop()

    def test_selector_command_is_written_to_dva(self):
        """Selector commands must use the selector DVA quantity."""
        worker = _make_worker()
        try:
            worker.stop()
            conn = worker._conn
            selector_quantity = object()
            steer_quantity = object()
            gas_quantity = object()
            brake_quantity = object()
            conn.q_selector_cmd = selector_quantity
            conn.q_steer_cmd = steer_quantity
            conn.q_gas_cmd = gas_quantity
            conn.q_brake_cmd = brake_quantity
            conn.cm.DVA_write.reset_mock()

            worker._apply_dva_commands(conn.cm, conn, None, None, None, -9)

            conn.cm.DVA_write.assert_called_once_with(selector_quantity, -9)
            assert worker.dva_selector_active is True
        finally:
            worker.stop()

    def test_invalid_selector_read_preserves_last_valid_snapshot_value(self):
        """Unreadable selector samples must not fall back to Neutral."""
        worker = _make_worker()
        try:
            conn = worker._conn
            _wait_for_snapshot_seq(worker, worker.get_snapshot().seq)
            conn.q_selector_ctrl.data = 1
            snapshot = _wait_for_selector_value(worker, 1)
            assert snapshot.selector_ctrl == 1

            conn.q_selector_ctrl.data = UNREADABLE_SELECTOR_SENTINEL
            preserved = _wait_for_fresh_snapshot(worker)
            assert preserved.selector_ctrl == 1

            conn.q_selector_ctrl.data = 2
            recovered = _wait_for_selector_value(worker, 2)
            assert recovered.selector_ctrl == 2
        finally:
            worker.stop()

    def test_speed_limit_read_is_copied_to_snapshot(self):
        """The worker must expose ``DM.SpeedLimit`` in m/s without unit conversion."""
        worker = _make_worker()
        try:
            conn = worker._conn
            conn.q_speed_limit.data = 22.222
            snapshot = _wait_for_fresh_snapshot(worker)
            assert snapshot.speed_limit_m_s == pytest.approx(22.222)
        finally:
            worker.stop()


# =====================================================================
# DataLogger: new columns present in logged rows
# =====================================================================

def _make_command() -> ControlCommand:
    ffb = FFBCommand()
    return ControlCommand(ffb=ffb)


class TestDataLoggerLatencyColumns:
    """DataLogger must emit sim_cmd_queue_age_ms and sim_snapshot_age_at_cmd_ms."""

    def _make_context(self, cmd_queue_age_s: float = 0.0,
                      snapshot_age_at_cmd_s: float = 0.0) -> ControlLoopContext:
        ctx = ControlLoopContext()
        ctx.sim.cmd_queue_age_s = cmd_queue_age_s
        ctx.sim.snapshot_age_at_cmd_s = snapshot_age_at_cmd_s
        return ctx

    def test_columns_present_in_buffer(self):
        logger = DataLogger()
        ctx = self._make_context()
        logger.log_frame(ctx, _make_command())
        row = logger.data_buffer[0]
        assert "sim_cmd_queue_age_ms" in row
        assert "sim_snapshot_age_at_cmd_ms" in row
        assert "sim_distance_from_start_m" in row
        assert "sim_selector_ctrl" in row
        assert "sim_selector_ctrl_label" in row
        assert "sim_selector_cmd" in row
        assert "sim_selector_cmd_label" in row

    def test_target_loop_rate_is_logged_from_timer(self):
        logger = DataLogger()
        ctx = self._make_context()

        logger.log_frame(ctx, _make_command(), timer=LoopTimer(target_hz=200))

        assert logger.data_buffer[0]["target_loop_hz"] == pytest.approx(200.0)

    def test_selector_labels_are_logged(self):
        logger = DataLogger()
        ctx = self._make_context()
        ctx.sim.selector_ctrl = -9
        cmd = _make_command()
        cmd.sim_selector_cmd = 1

        logger.log_frame(ctx, cmd)

        row = logger.data_buffer[0]
        assert row["sim_selector_ctrl_label"] == "P"
        assert row["sim_selector_cmd_label"] == "D"

    def test_selector_none_keeps_value_and_label_consistent(self):
        logger = DataLogger()
        ctx = self._make_context()
        ctx.sim.selector_ctrl = None

        logger.log_frame(ctx, _make_command())

        row = logger.data_buffer[0]
        assert row["sim_selector_ctrl"] is None
        assert row["sim_selector_ctrl_label"] == "NONE"

    def test_ffb_command_and_quantized_snapshot_are_separate(self):
        logger = DataLogger()
        ctx = self._make_context()
        cmd = ControlCommand(ffb=FFBCommand(constant_force=1234.9))

        logger.log_frame(ctx, cmd, extra_metrics={"ffbq": {"last_constant_force": 1234}})

        row = logger.data_buffer[0]
        assert row["ffb_constant_force"] == pytest.approx(1234.9)
        assert row["ffbq_last_constant_force"] == 1234

    def test_zero_latency_logs_zero(self):
        logger = DataLogger()
        ctx = self._make_context(cmd_queue_age_s=0.0, snapshot_age_at_cmd_s=0.0)
        logger.log_frame(ctx, _make_command())
        row = logger.data_buffer[0]
        assert row["sim_cmd_queue_age_ms"] == 0.0
        assert row["sim_snapshot_age_at_cmd_ms"] == 0.0

    def test_nonzero_latency_converted_to_ms(self):
        logger = DataLogger()
        ctx = self._make_context(cmd_queue_age_s=0.005, snapshot_age_at_cmd_s=0.012)
        logger.log_frame(ctx, _make_command())
        row = logger.data_buffer[0]
        assert row["sim_cmd_queue_age_ms"] == pytest.approx(5.0, abs=0.01)
        assert row["sim_snapshot_age_at_cmd_ms"] == pytest.approx(12.0, abs=0.01)

    def test_existing_sim_age_ms_still_present(self):
        """Ensure the pre-existing sim_age_ms column is not removed."""
        logger = DataLogger()
        ctx = self._make_context()
        logger.log_frame(ctx, _make_command())
        row = logger.data_buffer[0]
        assert "sim_age_ms" in row

    def test_csv_contains_latency_headers(self, tmp_path):
        logger = DataLogger()
        ctx = self._make_context(cmd_queue_age_s=0.003, snapshot_age_at_cmd_s=0.008)
        cmd = _make_command()
        cmd.sim_selector_cmd = -1
        logger.log_frame(ctx, cmd, timer=LoopTimer(target_hz=200))
        out = tmp_path / "tele.csv"
        logger.save_to_csv(str(out))
        content = out.read_text(encoding="utf-8")
        assert "sim_cmd_queue_age_ms" in content
        assert "sim_snapshot_age_at_cmd_ms" in content
        assert "target_loop_hz" in content
        assert "sim_selector_ctrl" in content
        assert "sim_selector_ctrl_label" in content
        assert "sim_selector_cmd" in content
        assert "sim_selector_cmd_label" in content
