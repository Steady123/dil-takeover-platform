"""CarMaker TCP connection: connect, subscribe, warm-up.

Separates the connection setup from the running I/O loop.
"""
from __future__ import annotations

import logging
import threading
import time

from pycarmaker.pycarmaker import CarMaker, Quantity

from config import CarMakerConfig

logger = logging.getLogger(__name__)


class CarMakerConnection:
    """Manages the TCP connection to CarMaker and all Quantity subscriptions.

    Blocks during ``__init__`` until ``SimStatus`` has been received.
    """

    # Shared throttle state limits repeated conversion warnings.
    _CONVERSION_WARNING_EVERY = 100
    _conversion_warning_counts: dict[tuple[str, str, str], int] = {}
    _conversion_warning_lock = threading.Lock()

    def __init__(
        self,
        host: str = CarMakerConfig.IP_ADDRESS,
        port: int = CarMakerConfig.PORT,
        warmup_reads: int = 3,
        testrun_name: str | None = None,
        auto_start: bool = True,
    ):
        """Open the TCP connection, optionally load a TestRun, then subscribe.
        
        Args:
            host: CarMaker host IP address.
            port: CarMaker TCP port.
            warmup_reads: Number of initial reads to discard.
            testrun_name: Optional TestRun name to load (e.g., "Maneuvers/MyScenario").
                         If None, expects a simulation to already be running.
            auto_start: If True and testrun_name is provided, allow delayed automatic
                       start after Python-side startup is ready.
        """
        self.cm = CarMaker(host, port)
        self._testrun_name = testrun_name
        self._auto_start = auto_start
        self._simulation_started = False
        self.cm.connect()
        logger.info("Connected to CarMaker on %s:%s", host, port)
        
        # Load the TestRun early so invalid names fail before the full runtime starts.
        if testrun_name is not None:
            self._load_testrun(testrun_name)

        # =============================================================
        # Read Quantities (CarMaker -> Python)
        # =============================================================
        self.q_sim_time = Quantity(CarMakerConfig.READ_SIM_TIME, Quantity.FLOAT)
        self.q_target_steer_angle = Quantity(CarMakerConfig.READ_STEER_ANGLE, Quantity.FLOAT)
        self.q_target_steer_vel = Quantity(CarMakerConfig.READ_STEER_VEL, Quantity.FLOAT)
        self.q_veh_speed = Quantity(CarMakerConfig.READ_VEHICLE_SPEED, Quantity.FLOAT)
        self.q_distance = Quantity(CarMakerConfig.READ_DISTANCE, Quantity.FLOAT)
        self.q_sim_status = Quantity(CarMakerConfig.READ_SIM_STATUS, Quantity.INT, True)
        self.q_vehicle_gas = Quantity(CarMakerConfig.READ_VC_GAS, Quantity.FLOAT)
        self.q_dm_gas = Quantity(CarMakerConfig.READ_DM_GAS, Quantity.FLOAT)
        self.q_dm_brake = Quantity(CarMakerConfig.READ_DM_BRAKE, Quantity.FLOAT)
        self.q_selector_ctrl = Quantity(CarMakerConfig.READ_SELECTOR_CTRL, Quantity.INT)
        self.q_yaw_rate = Quantity(CarMakerConfig.READ_YAW_RATE, Quantity.FLOAT)
        self.q_lateral_accel = Quantity(CarMakerConfig.READ_LATERAL_ACCEL, Quantity.FLOAT)
        # Phase 4A additions: longitudinal accel (Car.ax), lateral deviation
        # (Car.Road.Path.DevDist, +left), and steering torque (VC.Steer.Trq)
        # are subscribed here and logged to telemetry.csv.
        self.q_longitudinal_accel = Quantity(CarMakerConfig.READ_LONGITUDINAL_ACCEL, Quantity.FLOAT)
        self.q_lateral_deviation = Quantity(CarMakerConfig.READ_LATERAL_DEVIATION, Quantity.FLOAT)
        self.q_steering_torque = Quantity(CarMakerConfig.READ_STEERING_TORQUE, Quantity.FLOAT)
        self.q_indicator_left = Quantity(CarMakerConfig.READ_INDICATOR_LEFT, Quantity.INT)
        self.q_indicator_right = Quantity(CarMakerConfig.READ_INDICATOR_RIGHT, Quantity.INT)
        self.q_speed_limit = Quantity(CarMakerConfig.READ_SPEED_LIMIT, Quantity.FLOAT)
        self.q_lane_right_type = Quantity(CarMakerConfig.READ_LANE_RIGHT_TYPE, Quantity.INT)
        self.q_lane_right_width = Quantity(CarMakerConfig.READ_LANE_RIGHT_WIDTH, Quantity.FLOAT)
        self.q_lane_left_type = Quantity(CarMakerConfig.READ_LANE_LEFT_TYPE, Quantity.INT)
        self.q_lane_left_width = Quantity(CarMakerConfig.READ_LANE_LEFT_WIDTH, Quantity.FLOAT)
        self.q_heading_error = Quantity(CarMakerConfig.READ_HEADING_ERROR, Quantity.FLOAT)
        self.q_lateral_slope = Quantity(CarMakerConfig.READ_LATERAL_SLOPE, Quantity.FLOAT)
        self.q_obj_left_dist = Quantity(CarMakerConfig.READ_OBJ_LEFT_DIST, Quantity.FLOAT)
        self.q_obj_center_dist = Quantity(CarMakerConfig.READ_OBJ_CENTER_DIST, Quantity.FLOAT)
        self.q_obj_right_dist = Quantity(CarMakerConfig.READ_OBJ_RIGHT_DIST, Quantity.FLOAT)

        self.cm.subscribe(self.q_sim_time)
        self.cm.subscribe(self.q_target_steer_angle)
        self.cm.subscribe(self.q_target_steer_vel)
        self.cm.subscribe(self.q_veh_speed)
        self.cm.subscribe(self.q_distance)
        self.cm.subscribe(self.q_sim_status)
        self.cm.subscribe(self.q_vehicle_gas)
        self.cm.subscribe(self.q_dm_gas)
        self.cm.subscribe(self.q_dm_brake)
        self.cm.subscribe(self.q_selector_ctrl)
        self.cm.subscribe(self.q_yaw_rate)
        self.cm.subscribe(self.q_lateral_accel)
        self.cm.subscribe(self.q_longitudinal_accel)
        self.cm.subscribe(self.q_lateral_deviation)
        self.cm.subscribe(self.q_steering_torque)
        self.cm.subscribe(self.q_indicator_left)
        self.cm.subscribe(self.q_indicator_right)
        self.cm.subscribe(self.q_speed_limit)
        self.cm.subscribe(self.q_lane_right_type)
        self.cm.subscribe(self.q_lane_right_width)
        self.cm.subscribe(self.q_lane_left_type)
        self.cm.subscribe(self.q_lane_left_width)
        self.cm.subscribe(self.q_heading_error)
        self.cm.subscribe(self.q_lateral_slope)
        self.cm.subscribe(self.q_obj_left_dist)
        self.cm.subscribe(self.q_obj_center_dist)
        self.cm.subscribe(self.q_obj_right_dist)

        # =============================================================
        # Write Quantities (Python -> CarMaker)
        # =============================================================
        self.q_steer_cmd = Quantity(CarMakerConfig.DVA_STEERING_ANGLE, Quantity.FLOAT)
        self.q_gas_cmd = Quantity(CarMakerConfig.DVA_GAS_PEDAL, Quantity.FLOAT)
        self.q_brake_cmd = Quantity(CarMakerConfig.DVA_BRAKE_PEDAL, Quantity.FLOAT)
        self.q_selector_cmd = Quantity(CarMakerConfig.DVA_SELECTOR_CTRL, Quantity.INT)

        # =============================================================
        # Blocking wait for the simulation to start
        # =============================================================
        self.initial_status = self._wait_for_sim_start()
        self._warmup(warmup_reads)

    def _wait_for_sim_start(self, max_attempts: int = 50) -> int:
        """Block until CarMaker delivers a valid SimStatus."""
        logger.info("Waiting for CarMaker Stream...")
        initial_status = -2

        for _ in range(max_attempts):
            try:
                self.cm.read()
                raw_status = self.q_sim_status.data
                if raw_status is not None:
                    try:
                        initial_status = int(raw_status)
                        if initial_status >= -2:
                            logger.info("CarMaker Simulation is active! SimStatus: %s", initial_status)
                            return initial_status
                    except ValueError:
                        logger.warning(
                            "Ignoring invalid CarMaker SimStatus during startup: %r",
                            raw_status,
                        )
            except Exception as exc:
                logger.warning("CarMaker read failed while waiting for stream: %s", exc)
            time.sleep(0.1)

        logger.error(
            "CarMaker stream did not provide a valid SimStatus after %d attempts; "
            "falling back to %d",
            max_attempts,
            initial_status,
        )
        return initial_status

    def _warmup(self, count: int) -> None:
        """Discard the first reads (drain the buffer)."""
        for index in range(count):
            try:
                self.cm.read()
            except Exception as exc:
                logger.warning("CarMaker warm-up read %d/%d failed: %s", index + 1, count, exc)

    def disconnect(self) -> None:
        """Release DVA channels and close the TCP connection safely."""
        try:
            self.cm.DVA_release()
        except Exception as exc:
            logger.warning("Failed to release CarMaker DVA channels during disconnect: %s", exc)

        disconnect_fn = getattr(self.cm, "disconnect", None)
        if callable(disconnect_fn):
            try:
                disconnect_fn()
                return
            except Exception as exc:
                logger.warning("CarMaker.disconnect() failed, falling back to socket close: %s", exc)

        socket_obj = getattr(self.cm, "socket", None)
        if socket_obj is not None:
            try:
                socket_obj.close()
            except Exception as exc:
                logger.warning("Failed to close CarMaker socket cleanly: %s", exc)

    def _load_testrun(self, testrun_name: str) -> None:
        """Load a TestRun using CarMaker Tcl command.
        
        Args:
            testrun_name: Name/path of the TestRun (e.g., "Maneuvers/MyScenario").
                         
        Raises:
            RuntimeError: If loading the TestRun fails.
        """
        logger.info("Loading TestRun: %s", testrun_name)
        # Validate testrun_name to prevent Tcl injection
        _FORBIDDEN = set(';\n\r[]{}$"\\')
        if any(ch in _FORBIDDEN for ch in testrun_name):
            raise ValueError(
                f"testrun_name contains forbidden characters: {testrun_name!r}"
            )
        try:
            # Use CarMaker Tcl command to load the TestRun
            response = self.cm.send(f'LoadTestRun "{testrun_name}"\r')
            response_str = (
                response.decode().strip()
                if isinstance(response, bytes | bytearray)
                else str(response).strip()
            )
            logger.info("LoadTestRun response: %s", response_str)

            # Check for error indicators in response
            if "error" in response_str.lower() or "failed" in response_str.lower():
                msg = f"Failed to load TestRun '{testrun_name}': {response_str}"
                logger.error(msg)
                raise RuntimeError(msg)

            logger.info("Successfully loaded TestRun: %s", testrun_name)
        except (RuntimeError, ValueError):
            raise
        except Exception as exc:
            msg = f"Error loading TestRun '{testrun_name}': {exc}"
            logger.error(msg)
            raise RuntimeError(msg) from exc

    def start_simulation(self, delay_s: float = 0.0) -> None:
        """Start the loaded TestRun after an optional readiness delay."""
        if self._testrun_name is None or not self._auto_start:
            return
        if self._simulation_started:
            logger.info("CarMaker simulation was already started; skipping StartSim")
            return
        if delay_s > 0.0:
            logger.info("Waiting %.1fs before starting CarMaker simulation", delay_s)
            time.sleep(delay_s)
        self._start_simulation()
        self._simulation_started = True

    def _start_simulation(self) -> None:
        """Start the CarMaker simulation using Tcl command.
        
        Raises:
            RuntimeError: If starting the simulation fails.
        """
        logger.info("Starting CarMaker simulation...")
        try:
            # Use CarMaker Tcl command to start the simulation
            response = self.cm.send("StartSim\r")
            response_str = (
                response.decode().strip()
                if isinstance(response, bytes | bytearray)
                else str(response).strip()
            )
            logger.info("StartSim response: %s", response_str)

            # Check for error indicators in response
            if "error" in response_str.lower() or "failed" in response_str.lower():
                msg = f"Failed to start simulation: {response_str}"
                logger.error(msg)
                raise RuntimeError(msg)

            logger.info("Successfully started simulation")
        except RuntimeError:
            raise
        except Exception as exc:
            msg = f"Error starting simulation: {exc}"
            logger.error(msg)
            raise RuntimeError(msg) from exc

    # =================================================================
    # Safe Type Conversion
    # =================================================================

    @classmethod
    def _log_conversion_fallback(cls, kind: str, data, default, exc: Exception) -> None:
        """Warn on conversion fallbacks without logging at loop frequency."""
        key = (kind, repr(data), repr(default))
        with cls._conversion_warning_lock:
            count = cls._conversion_warning_counts.get(key, 0) + 1
            cls._conversion_warning_counts[key] = count
            warning_every = cls._CONVERSION_WARNING_EVERY
            should_log = count == 1 or count % warning_every == 0
        if should_log:
            suffix = "" if count == 1 else f" (seen {count} times)"
            logger.warning(
                "Invalid CarMaker %s value %r; using default %s%s: %s",
                kind,
                data,
                default,
                suffix,
                exc,
            )

    @classmethod
    def clear_conversion_warning_counts(cls) -> None:
        """Reset conversion fallback warning throttle state."""
        with cls._conversion_warning_lock:
            cls._conversion_warning_counts.clear()

    @classmethod
    def safe_float(cls, data, default=0.0) -> float | None:
        """Safe conversion. Catches CarMaker Tcl error strings.

        Returns:
            The converted ``float`` value, or ``default`` when conversion
            fails or ``data`` is ``None``. The return type is ``float | None``
            because callers may pass ``default=None`` for optional channels.
        """
        if data is None:
            return default
        try:
            return float(data)
        except (ValueError, TypeError) as exc:
            cls._log_conversion_fallback("float", data, default, exc)
            return default

    @classmethod
    def safe_int(cls, data, default=-1) -> int | None:
        """Safe conversion. Catches CarMaker Tcl error strings.

        Returns:
            The converted ``int`` value, or ``default`` when conversion
            fails or ``data`` is ``None``. The return type is ``int | None``
            because callers may pass ``default=None`` for optional channels.
        """
        if data is None:
            return default
        try:
            return int(data)
        except (ValueError, TypeError) as exc:
            cls._log_conversion_fallback("int", data, default, exc)
            return default
