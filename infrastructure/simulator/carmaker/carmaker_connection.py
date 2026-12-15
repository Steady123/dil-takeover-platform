"""CarMaker TCP connection: connect, subscribe, warm-up.

Separates the connection setup from the running I/O loop.
"""
from __future__ import annotations

import logging
import threading
import time

from pycarmaker.pycarmaker import CarMaker, Quantity

from config import CarMakerConfig
from infrastructure.simulator.carmaker.carmaker_channels import (
    READ_CHANNELS,
    WRITE_CHANNELS,
    ReadChannel,
    WriteChannel,
)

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
        self.q_sim_status = Quantity(CarMakerConfig.READ_SIM_STATUS, Quantity.INT, True)
        self.q_selector_ctrl = Quantity(CarMakerConfig.DVA_SELECTOR_CTRL, Quantity.INT)
        self.read_quantities = {
            channel.field: self._quantity(channel) for channel in READ_CHANNELS
        }
        for quantity in (
            self.q_sim_time, self.q_sim_status, self.q_selector_ctrl, *self.read_quantities.values(),
        ):
            self.cm.subscribe(quantity)

        # =============================================================
        # Write Quantities (Python -> CarMaker)
        # =============================================================
        # Never reuse a read object here, although DM.Steer.Ang, VC.Gas and
        # VC.SelectorCtrl are read as well. The separation is deliberate: with a
        # shared object, the value read after DVA_release() was suspected to stay
        # at the written value. tools/dev_scripts/dva_read_write_test.py (tag
        # v1.0.0) compares both variants for DM.Steer.Ang; its result is not recorded.
        self.write_quantities = {
            channel.command: self._quantity(channel) for channel in WRITE_CHANNELS
        }

        # =============================================================
        # Blocking wait for the simulation to start
        # =============================================================
        self.initial_status = self._wait_for_sim_start()
        self._warmup(warmup_reads)

    @staticmethod
    def _quantity(channel: ReadChannel | WriteChannel) -> Quantity:
        """Return a new pycarmaker quantity for one line of a channel table."""
        return Quantity(channel.name, Quantity.INT if channel.kind is int else Quantity.FLOAT)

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
    def safe_float(cls, data, default=0.0, log_invalid: bool = True) -> float | None:
        """Safe conversion. Catches CarMaker Tcl error strings, and logs them if ``log_invalid`` is set.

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
            if log_invalid:
                cls._log_conversion_fallback("float", data, default, exc)
            return default

    @classmethod
    def safe_int(cls, data, default=-1, log_invalid: bool = True) -> int | None:
        """Safe conversion. Catches CarMaker Tcl error strings, and logs them if ``log_invalid`` is set.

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
            if log_invalid:
                cls._log_conversion_fallback("int", data, default, exc)
            return default
