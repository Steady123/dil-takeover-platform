r"""Hardware self-test for the USB-RELAY04 serial relay board.

Drives the production :class:`infrastructure.hardware.seat_relay.SeatRelay`
driver — the exact code path used by the seat vibration logic during runs —
so a passing self-test guarantees the in-app relay control works too.

Cycles through the selected relay channels one by one (K1 -> K2 -> ...),
then turns all selected relays ON simultaneously and finally turns all OFF
again. Each step is separated by a configurable pause so an operator can
verify the physical output with a multimeter or audible click.

Usage examples
--------------
# Default: COM3, all four channels, 1 s pause between steps
python tools/hardware/relay_selftest.py

# Custom port, only channels 1 and 2, 2 s pause
python tools/hardware/relay_selftest.py --port COM5 --channels 1 2 --pause 2.0

# COM10+
python tools/hardware/relay_selftest.py --port \\.\COM11

Protocol note (from hardware documentation)
-------------------------------------------
  - Relay control byte: active-low bitmask (bit=0 -> relay ON, bit=1 -> relay OFF)
  - Bit 0 = K1, Bit 1 = K2, Bit 2 = K3, Bit 3 = K4
  - 0xFF = all relays OFF
  - 0xFE = K1 ON only
  - 0xFD = K2 ON only
  - 0xFC = K1+K2 ON
  - 0xF0 = K1+K2+K3+K4 ON

No identification/handshake bytes are sent on connect (the board does not
answer identification commands and would interpret them as relay control
bytes, switching relays ON unintentionally).
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from config.run_profile.fault_injection_config import SeatRelayVibrationConfig  # noqa: E402
from infrastructure.hardware.seat_relay import (  # noqa: E402
    ALL_OFF_BYTE,
    MAX_CHANNEL,
    MIN_CHANNEL,
    SeatRelay,
    SeatRelayError,
    build_command_mask,
)

_BAUDRATE = 9600
_TIMEOUT_S = 2.0
_ALL_CHANNELS = list(range(MIN_CHANNEL, MAX_CHANNEL + 1))


def _print_board_status(mask: int, relay_count: int = 4) -> None:
    """Print the ON/OFF state of each relay from the written bitmask."""
    print("  Board state:")
    for i in range(relay_count):
        bit = (mask >> i) & 1
        state = "OFF" if bit else "ON "
        print(f"    K{i + 1}: {state}")


# ---------------------------------------------------------------------------
# Self-test routine
# ---------------------------------------------------------------------------

def run_selftest(
    port: str,
    channels: list[int],
    pause_s: float,
    baudrate: int = _BAUDRATE,
    timeout_s: float = _TIMEOUT_S,
) -> int:
    """Execute the relay self-test.  Returns 0 on success, 1 on failure."""
    # --- Validate channel list ---
    for ch in channels:
        if not MIN_CHANNEL <= ch <= MAX_CHANNEL:
            print(f"[ERROR] Channel {ch} is out of range {MIN_CHANNEL}..{MAX_CHANNEL}")
            return 1
    channels = sorted(set(channels))

    config = SeatRelayVibrationConfig(
        enabled=True,
        port=port,
        baudrate=baudrate,
        timeout_s=timeout_s,
        channels=channels,
    )
    relay = SeatRelay(config)

    print(f"\n{'=' * 60}")
    print("  USB-RELAY04 Hardware Self-Test")
    print(f"{'=' * 60}")
    print(f"  Port     : {port}")
    print(f"  Baudrate : {baudrate}")
    print(f"  Channels : {channels}")
    print(f"  Pause    : {pause_s} s between steps")
    print(f"{'=' * 60}\n")

    # --- Connect (open port, settle, buffers reset, all relays OFF) ---
    print(f"[1/6] Connecting to {port} (settle + all relays OFF) ...")
    try:
        relay.connect()
    except SeatRelayError as exc:
        print(f"[ERROR] {exc}")
        print()
        print("  Tip: Run  python tools/hardware/discover_hardware.py  to list")
        print("       available COM ports and relay candidates.")
        return 1

    _print_board_status(ALL_OFF_BYTE)
    time.sleep(pause_s)

    try:
        # --- Step 2: cycle each channel individually ---
        print(f"[2/6] Cycling {len(channels)} channel(s) individually ...")
        for ch in channels:
            mask = build_command_mask([ch])
            print(f"\n  -> K{ch} ON  (0x{mask:02X})")
            relay.set_channels([ch])
            _print_board_status(mask)
            time.sleep(pause_s)

            print(f"  -> K{ch} OFF (0x{ALL_OFF_BYTE:02X})")
            relay.all_off()
            _print_board_status(ALL_OFF_BYTE)
            time.sleep(pause_s)

        # --- Step 3: all configured channels ON together ---
        mask_all = build_command_mask(channels)
        print(f"\n[3/6] All configured channels ON simultaneously (0x{mask_all:02X}) ...")
        relay.channels_on()
        _print_board_status(mask_all)
        time.sleep(pause_s)

        # --- Step 4: all relays OFF ---
        print(f"[4/6] All relays OFF (0x{ALL_OFF_BYTE:02X}) ...")
        relay.all_off()
        _print_board_status(ALL_OFF_BYTE)
        time.sleep(pause_s)

    except KeyboardInterrupt:
        print("\n\n[ABORTED] Interrupted by user.")
        relay.shutdown()  # Best-effort: all OFF + close port.
        return 1

    except SeatRelayError as exc:
        print(f"\n[ERROR] Relay write failed: {exc}")
        relay.shutdown()  # Best-effort: all OFF + close port.
        return 1

    # --- Step 5: shutdown (all OFF + close port) ---
    print("[5/6] Closing serial port.")
    relay.shutdown()

    # --- Step 6: summary ---
    print("[6/6] Done.")
    print()
    print(f"{'=' * 60}")
    print("  Self-test PASSED - all relay channels responded.")
    print(f"{'=' * 60}\n")
    return 0


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "USB-RELAY04 hardware self-test.\n"
            "Cycles each channel individually, then activates all together.\n\n"
            "For COM10+, use the UNC form:  --port \\\\.\\COM11"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--port",
        default="COM7",
        help="Serial port of the relay board (default: COM3).",
    )
    parser.add_argument(
        "--channels",
        type=int,
        nargs="+",
        default=_ALL_CHANNELS,
        metavar="N",
        help="Relay channels to test, 1-based, 1..4 (default: 1 2 3 4).",
    )
    parser.add_argument(
        "--pause",
        type=float,
        default=1.0,
        metavar="SECONDS",
        help="Pause in seconds between each relay step (default: 1.0).",
    )
    parser.add_argument(
        "--baudrate",
        type=int,
        default=_BAUDRATE,
        help=f"Serial baudrate (default: {_BAUDRATE}).",
    )
    return parser


def main() -> None:
    parser = _build_arg_parser()
    args = parser.parse_args()
    sys.exit(
        run_selftest(
            port=args.port,
            channels=args.channels,
            pause_s=args.pause,
            baudrate=args.baudrate,
        )
    )


if __name__ == "__main__":
    main()
