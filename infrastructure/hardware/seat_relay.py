"""USB-RELAY04 seat vibration motor driver (Windows serial, PL-2303HX).

This driver is the single source of truth for the relay byte protocol and is
modelled 1:1 on the hardware-verified ``tools/hardware/relay_selftest.py``
sequence (K1 and K2 vibrate correctly with it):

  1. Open the serial port (9600 baud).
  2. Wait ``SETTLE_S`` for the board to settle, then reset both buffers.
  3. Write a single active-low command byte per state change.

Protocol summary (from hardware documentation):
  - Relay control byte: active-low bitmask (bit=0 -> relay ON, bit=1 -> relay OFF)
  - Bit 0 = K1, Bit 1 = K2, Bit 2 = K3, Bit 3 = K4
  - 0xFF = all relays OFF
  - 0xFE = K1 ON only
  - 0xFD = K2 ON only
  - 0xFC = K1+K2 ON
  - 0xF0 = K1+K2+K3+K4 ON

Note: No identification/handshake bytes are sent on connect. The board does
not answer the 0x50/0x51 commands and instead interprets them as relay
control bytes, which would switch relays ON unintentionally.
"""

from __future__ import annotations

import logging
import time

from config.run_profile.fault_injection_config import SeatRelayVibrationConfig

logger = logging.getLogger(__name__)

#: Active-low command byte that switches every relay OFF.
ALL_OFF_BYTE = 0xFF

#: Wait after opening the port before sending any bytes (board settle time).
SETTLE_S = 1.0

#: Valid relay channel range on the USB-RELAY04 board (1-based).
MIN_CHANNEL = 1
MAX_CHANNEL = 4


def build_command_mask(channels_on: list[int]) -> int:
    """Return the active-low command byte for the given list of channels.

    Channels are 1-based (K1 = bit 0, K2 = bit 1, ...). All remaining bits
    stay HIGH (relay OFF). An empty list yields :data:`ALL_OFF_BYTE`.

    Raises:
        SeatRelayError: If a channel is outside ``1..4``.
    """
    value = ALL_OFF_BYTE
    for ch in channels_on:
        if not MIN_CHANNEL <= ch <= MAX_CHANNEL:
            raise SeatRelayError(
                f"SeatRelay: channel {ch} is out of range {MIN_CHANNEL}..{MAX_CHANNEL}"
            )
        value &= ~(1 << (ch - 1))
    return value & 0xFF


class SeatRelayError(RuntimeError):
    """Fatal error from the seat relay hardware — session must stop."""


class SeatRelay:
    """Low-level driver for the USB-RELAY04 serial relay board.

    Manages the serial lifecycle and provides ON/OFF control for
    configurable relay channels used to drive seat vibration motors.
    """

    def __init__(self, config: SeatRelayVibrationConfig) -> None:
        """Store configuration; serial port is opened in :meth:`connect`."""
        self._config = config
        self._ser: object | None = None
        self._connected = False

    @property
    def connected(self) -> bool:
        """Return whether the relay board is connected and ready."""
        return self._connected

    def connect(self) -> None:
        """Open the serial port and ensure all relays are OFF.

        Mirrors the verified self-test sequence: open, settle, reset
        buffers, then write the all-OFF byte. No identification handshake
        is performed (the board would interpret it as relay control bytes).

        Raises:
            SeatRelayError: If the serial port cannot be opened or
                initialised.
        """
        try:
            import serial
        except ModuleNotFoundError as exc:
            raise SeatRelayError(
                "SeatRelay: pyserial is not installed. Install the 'hardware' "
                "dependencies or run setup.bat before enabling seat relay vibration."
            ) from exc

        cfg = self._config
        # Validate configured channels up front, before touching hardware.
        build_command_mask(sorted(set(cfg.channels)))

        port = cfg.port
        logger.info("SeatRelay: connecting to %s @ %d baud", port, cfg.baudrate)

        try:
            ser = serial.Serial(port, cfg.baudrate, timeout=cfg.timeout_s)
        except Exception as exc:
            raise SeatRelayError(
                f"SeatRelay: failed to open serial port '{port}': {exc}"
            ) from exc

        self._ser = ser
        try:
            time.sleep(SETTLE_S)
            ser.reset_input_buffer()
            ser.reset_output_buffer()
        except Exception as exc:
            self._close_port()
            raise SeatRelayError(f"SeatRelay: serial initialisation failed: {exc}") from exc

        # Ensure all relays are OFF initially.
        try:
            self._write_state(ALL_OFF_BYTE)
        except SeatRelayError:
            self._close_port()
            raise
        self._connected = True
        logger.info("SeatRelay: connected successfully (USB-RELAY04, port=%s)", port)

    def set_channels(self, channels_on: list[int]) -> None:
        """Switch exactly the given channels ON and every other relay OFF.

        Raises:
            SeatRelayError: On invalid channel or write failure.
        """
        self._write_state(build_command_mask(channels_on))

    def channels_on(self) -> None:
        """Turn ON the configured relay channels (active-low: clear bits).

        Raises:
            SeatRelayError: On write failure.
        """
        self.set_channels(sorted(set(self._config.channels)))

    def all_off(self) -> None:
        """Turn OFF all relays (0xFF = all inactive).

        Raises:
            SeatRelayError: On write failure.
        """
        self._write_state(ALL_OFF_BYTE)

    def shutdown(self) -> None:
        """Best-effort: turn all relays OFF and close the serial port."""
        if self._ser is not None:
            try:
                self._write_state(ALL_OFF_BYTE)
            except Exception:  # noqa: BLE001 – best effort
                pass
            self._close_port()
        self._connected = False

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_on_mask(self) -> int:
        """Build the active-low command byte for the configured channels."""
        return build_command_mask(sorted(set(self._config.channels)))

    def _write_state(self, byte_value: int) -> None:
        """Write a single command byte to the relay board.

        Raises:
            SeatRelayError: If the serial write fails.
        """
        if self._ser is None:
            raise SeatRelayError("SeatRelay: serial port not open")
        try:
            self._ser.write(bytes([byte_value & 0xFF]))
        except Exception as exc:
            raise SeatRelayError(
                f"SeatRelay: failed to write command 0x{byte_value:02X}: {exc}"
            ) from exc
        logger.debug("SeatRelay: wrote command 0x%02X", byte_value & 0xFF)

    def _close_port(self) -> None:
        if self._ser is not None:
            try:
                is_open = getattr(self._ser, "is_open", True)
                if is_open and hasattr(self._ser, "close"):
                    self._ser.close()
            except Exception:  # noqa: BLE001 – best effort
                pass
            self._ser = None
        self._connected = False
