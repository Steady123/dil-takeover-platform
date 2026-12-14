"""List SDL2 devices or monitor live input values for one device."""
import argparse
import ipaddress
import json
import platform
import re
import socket
import subprocess
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed

warnings.filterwarnings("ignore", message="Using SDL2 binaries")
sdl2 = None

_RELAY04_BAUDRATE = 9600

# Common Raspberry Pi OUI prefixes (first 3 MAC bytes, uppercase with ':').
_PI_OUI_PREFIXES = {
    "B8:27:EB",
    "DC:A6:32",
    "E4:5F:01",
    "D8:3A:DD",
    "2C:CF:67",
    "28:CD:C1",
}


def discover_system_hardware(
    scan_pi: bool,
    pi_ping_timeout_ms: int,
) -> None:
    """Print serial/network discovery for relay and cluster networking setup."""
    print(f"\n{'='*60}")
    print("  SERIAL + NETWORK DISCOVERY")
    print(f"{'='*60}\n")

    _print_seat_relay_discovery()

    adapters = _print_usb_ethernet_discovery()
    _print_raspberry_pi_discovery(
        adapters=adapters,
        scan_pi=scan_pi,
        pi_ping_timeout_ms=pi_ping_timeout_ms,
    )


def _print_seat_relay_discovery() -> None:
    """List COM ports and identify likely seat relay ports.

    No bytes are written to any port: the USB-RELAY04 board does not answer
    identification commands and interprets written bytes as relay control,
    which would switch relays ON unintentionally.
    """
    print(f"{'-'*60}")
    print("  Seat relay (USB-RELAY04) COM port detection")
    print(f"{'-'*60}")

    try:
        from serial.tools import list_ports
    except ModuleNotFoundError:
        print("  pyserial is not installed; cannot enumerate COM ports.")
        print("  Install dependencies via setup.bat or: pip install pyserial")
        print()
        return

    ports = list(list_ports.comports())
    if not ports:
        print("  No serial ports detected.")
        print()
        return

    print(f"  Found {len(ports)} serial port(s).")
    print("  Showing likely relay candidates (no bytes are sent to the ports).")

    likely_ports: list[str] = []

    for port_info in ports:
        device = getattr(port_info, "device", "") or ""
        description = getattr(port_info, "description", "") or ""
        manufacturer = getattr(port_info, "manufacturer", "") or ""
        hwid = getattr(port_info, "hwid", "") or ""
        vid = getattr(port_info, "vid", None)
        pid = getattr(port_info, "pid", None)

        likely_relay = _is_likely_relay_serial_port(description, manufacturer, hwid, vid, pid)

        if likely_relay:
            likely_ports.append(device)

        vid_pid = ""
        if vid is not None and pid is not None:
            vid_pid = f" VID:PID={vid:04X}:{pid:04X}"

        print(
            f"  - {device:<8} | {description or 'Unknown'}"
            f"{vid_pid}"
        )
        if manufacturer:
            print(f"      Manufacturer: {manufacturer}")
        if likely_relay:
            print("      Relay candidate: yes")
        else:
            print("      Relay candidate: no")

    print()
    if likely_ports:
        print(f"  Likely relay port(s): {', '.join(likely_ports)}")
        print(f"  Expected relay baudrate: {_RELAY04_BAUDRATE}.")
    else:
        print("  No likely seat relay COM ports found.")
    print()


def _is_likely_relay_serial_port(
    description: str,
    manufacturer: str,
    hwid: str,
    vid: int | None,
    pid: int | None,
) -> bool:
    """Heuristic match for USB relay UART adapters (PL2303/CH340/CP210x variants)."""
    text = " ".join((description, manufacturer, hwid)).upper()
    keywords = (
        "RELAY",
        "PL2303",
        "PROLIFIC",
        "USB-SERIAL",
        "CH340",
        "CH341",
        "CP210",
        "HL-340",
    )
    if any(k in text for k in keywords):
        return True

    if vid is None or pid is None:
        return False

    known_vid_pid = {
        (0x067B, 0x2303),  # PL2303
        (0x1A86, 0x7523),  # CH340
        (0x10C4, 0xEA60),  # CP210x
    }
    return (vid, pid) in known_vid_pid


def _print_usb_ethernet_discovery() -> list[dict]:
    """List Ethernet adapters, highlight USB Ethernet candidates and IPv4 info."""
    print(f"{'-'*60}")
    print("  Ethernet adapters and IPv4 addresses")
    print(f"{'-'*60}")

    adapters = _collect_windows_net_adapters()
    if not adapters:
        print("  Could not read network adapters (requires Windows PowerShell Get-NetAdapter).")
        print()
        return []

    ethernet_adapters = [a for a in adapters if _looks_like_ethernet_adapter(a)]
    usb_ethernet_adapters = [a for a in ethernet_adapters if _looks_like_usb_ethernet_adapter(a)]

    if not ethernet_adapters:
        print("  No Ethernet-style adapters detected.")
        print()
        return adapters

    for adapter in ethernet_adapters:
        ips = adapter.get("IPv4", [])
        ip_text = ", ".join(ips) if ips else "(no IPv4 assigned)"
        print(
            f"  - {adapter.get('Name', 'Unknown')} | {adapter.get('Status', 'Unknown')} "
            f"| {adapter.get('LinkSpeed', 'n/a')}"
        )
        print(f"      Desc: {adapter.get('InterfaceDescription', 'n/a')}")
        print(f"      IPv4: {ip_text}")

    print()
    if usb_ethernet_adapters:
        print("  USB Ethernet candidate adapters:")
        for adapter in usb_ethernet_adapters:
            ips = adapter.get("IPv4", [])
            ip_text = ", ".join(ips) if ips else "(no IPv4 assigned)"
            print(f"  - {adapter.get('Name', 'Unknown')}: {ip_text}")
    else:
        print("  No USB Ethernet adapter candidates found.")
    print()

    return adapters


def _collect_windows_net_adapters() -> list[dict]:
    """Collect physical adapter metadata and IPv4 addresses via PowerShell JSON."""
    if platform.system().lower() != "windows":
        return []

    ps_script = (
        "$items = Get-NetAdapter -Physical -ErrorAction SilentlyContinue | "
        "ForEach-Object {"
        "$cfg = Get-NetIPConfiguration -InterfaceIndex $_.ifIndex -ErrorAction SilentlyContinue;"
        "$ipv4 = @();"
        "if($cfg -and $cfg.IPv4Address){"
        "$ipv4 = $cfg.IPv4Address | ForEach-Object { $_.IPAddress }"
        "};"
        "[PSCustomObject]@{"
        "Name=$_.Name;"
        "Status=$_.Status;"
        "MacAddress=$_.MacAddress;"
        "LinkSpeed=$_.LinkSpeed;"
        "MediaType=$_.MediaType;"
        "InterfaceDescription=$_.InterfaceDescription;"
        "IfIndex=$_.ifIndex;"
        "IPv4=$ipv4"
        "}"
        "};"
        "$items | ConvertTo-Json -Depth 4 -Compress"
    )

    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_script],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:  # noqa: BLE001
        return []

    if not out:
        return []

    try:
        parsed = json.loads(out)
    except json.JSONDecodeError:
        return []

    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        return []

    normalized: list[dict] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        ipv4 = item.get("IPv4", [])
        if isinstance(ipv4, str):
            ipv4 = [ipv4]
        if not isinstance(ipv4, list):
            ipv4 = []
        item["IPv4"] = [str(v) for v in ipv4 if v]
        normalized.append(item)
    return normalized


def _looks_like_ethernet_adapter(adapter: dict) -> bool:
    """Best-effort Ethernet adapter classification."""
    media = str(adapter.get("MediaType", "")).lower()
    name = str(adapter.get("Name", "")).lower()
    desc = str(adapter.get("InterfaceDescription", "")).lower()
    text = f"{name} {desc}"
    if "802.3" in media:
        return True
    return any(word in text for word in ("ethernet", "lan", "rndis", "usb gbe", "gigabit"))


def _looks_like_usb_ethernet_adapter(adapter: dict) -> bool:
    """Heuristic USB Ethernet adapter detection."""
    name = str(adapter.get("Name", "")).lower()
    desc = str(adapter.get("InterfaceDescription", "")).lower()
    text = f"{name} {desc}"
    usb_markers = ("usb", "rndis", "asix", "ax88", "rtl815", "cdc ecm", "dock")
    return any(marker in text for marker in usb_markers)


def _print_raspberry_pi_discovery(
    adapters: list[dict],
    scan_pi: bool,
    pi_ping_timeout_ms: int,
) -> None:
    """Print best-effort Raspberry Pi candidates on local network."""
    print(f"{'-'*60}")
    print("  Raspberry Pi network detection (best effort)")
    print(f"{'-'*60}")

    local_ipv4s: list[str] = []
    for adapter in adapters:
        status = str(adapter.get("Status", "")).lower()
        if status != "up":
            continue
        for ip in adapter.get("IPv4", []):
            if _is_private_ipv4(ip):
                local_ipv4s.append(ip)

    if not local_ipv4s:
        print("  No local private IPv4 addresses found; cannot infer Pi subnet.")
        print()
        return

    if scan_pi:
        subnets = {_to_slash24(ip) for ip in local_ipv4s}
        print(
            f"  Active scan enabled (--scan-pi). Pinging {len(subnets)} /24 subnet(s) "
            f"with timeout {pi_ping_timeout_ms} ms ..."
        )
        for subnet in sorted(subnets):
            _ping_sweep_slash24(subnet, pi_ping_timeout_ms)

    entries = _read_arp_entries()
    if not entries:
        print("  ARP cache is empty; no Pi candidate could be inferred.")
        print("  Tip: use --scan-pi to actively ping the local subnet first.")
        print()
        return

    candidates = [e for e in entries if _looks_like_pi_mac(e.get("mac", ""))]
    if not candidates:
        print("  No Raspberry Pi OUIs found in ARP cache.")
        print("  Tip: use --scan-pi to refresh ARP and re-run discovery.")
        print()
        return

    print("  Possible Raspberry Pi hosts:")
    for entry in candidates:
        hostname = _resolve_host_name(entry["ip"])
        host_text = hostname if hostname else "(hostname unresolved)"
        print(f"  - {entry['ip']}  |  MAC {entry['mac']}  |  {host_text}")
    print()


def _read_arp_entries() -> list[dict]:
    """Parse `arp -a` output into IPv4/MAC entries."""
    try:
        out = subprocess.check_output(["arp", "-a"], text=True, stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001
        return []

    entries: list[dict] = []
    for line in out.splitlines():
        line = line.strip()
        match = re.match(
            r"^(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F\-]{17})\s+(dynamic|static)$",
            line,
            flags=re.IGNORECASE,
        )
        if not match:
            continue
        ip, mac, kind = match.groups()
        entries.append({"ip": ip, "mac": mac.replace("-", ":").upper(), "type": kind.lower()})
    return entries


def _looks_like_pi_mac(mac: str) -> bool:
    """Return True when MAC address starts with a known Raspberry Pi OUI."""
    mac = (mac or "").upper().replace("-", ":")
    prefix = ":".join(mac.split(":")[:3])
    return prefix in _PI_OUI_PREFIXES


def _resolve_host_name(ip: str) -> str | None:
    """Best-effort reverse DNS lookup (returns None on failure)."""
    try:
        host, _, _ = socket.gethostbyaddr(ip)
        return host
    except Exception:  # noqa: BLE001
        return None


def _is_private_ipv4(value: str) -> bool:
    """Return whether a string is a private IPv4 address."""
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return isinstance(ip, ipaddress.IPv4Address) and ip.is_private and not ip.is_link_local


def _to_slash24(ip_str: str) -> str:
    """Convert one IPv4 host address to its /24 network string."""
    ip = ipaddress.ip_address(ip_str)
    net = ipaddress.ip_network(f"{ip}/24", strict=False)
    return str(net)


def _ping_sweep_slash24(subnet: str, timeout_ms: int) -> None:
    """Ping sweep one /24 network to populate ARP cache for host detection."""
    network = ipaddress.ip_network(subnet, strict=False)
    hosts = [str(host) for host in network.hosts()]

    # Parallel ping to keep scan time reasonable.
    max_workers = 64
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(_ping_once_windows, ip, timeout_ms): ip
            for ip in hosts
        }
        for future in as_completed(futures):
            try:
                future.result()
            except Exception:
                continue


def _ping_once_windows(ip: str, timeout_ms: int) -> None:
    """One-shot ICMP ping on Windows (best-effort, ignores failures)."""
    if platform.system().lower() != "windows":
        return
    try:
        subprocess.run(
            ["ping", "-n", "1", "-w", str(timeout_ms), ip],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception:  # noqa: BLE001
        return


def _get_sdl2_module():
    """Import SDL2 lazily so system-only mode works without SDL2 installed."""
    global sdl2
    if sdl2 is not None:
        return sdl2
    try:
        import sdl2 as sdl2_module
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "SDL2 Python bindings are not installed. Install dependencies via setup.bat "
            "or run only system discovery with --system-only."
        ) from exc
    sdl2 = sdl2_module
    return sdl2


def list_all_devices() -> int:
    """List every detected SDL2 joystick device and return the device count."""
    sdl2 = _get_sdl2_module()
    if sdl2.SDL_Init(sdl2.SDL_INIT_JOYSTICK | sdl2.SDL_INIT_HAPTIC) != 0:
        print(f"SDL2 init failed: {sdl2.SDL_GetError()}")
        return 0

    num_joysticks = sdl2.SDL_NumJoysticks()
    print(f"\n{'='*60}")
    print(f"  SDL2 Hardware Discovery - {num_joysticks} device(s) found")
    print(f"{'='*60}\n")

    for i in range(num_joysticks):
        name = sdl2.SDL_JoystickNameForIndex(i)
        name_str = name.decode("utf-8") if name else "Unknown"

        # Open temporarily to query details.
        joy = sdl2.SDL_JoystickOpen(i)
        if joy:
            num_axes = sdl2.SDL_JoystickNumAxes(joy)
            num_buttons = sdl2.SDL_JoystickNumButtons(joy)
            num_hats = sdl2.SDL_JoystickNumHats(joy)

            # Check whether this device can drive force feedback / haptics.
            haptic = sdl2.SDL_HapticOpenFromJoystick(joy)
            has_ffb = bool(haptic)
            if haptic:
                sdl2.SDL_HapticClose(haptic)

            sdl2.SDL_JoystickClose(joy)

            ffb_str = "YES" if has_ffb else "NO"
            print(f"  [{i}] {name_str}")
            print(f"      Axes: {num_axes}  |  Buttons: {num_buttons}  |  Hats: {num_hats}  |  FFB: {ffb_str}")
            print()
        else:
            print(f"  [{i}] {name_str} (could not be opened)")
            print()

    sdl2.SDL_Quit()
    return num_joysticks


def discover_device(device_index: int, duration_s: float = 5.0) -> None:
    """Open one SDL2 device and print live values for each input."""
    sdl2 = _get_sdl2_module()
    if sdl2.SDL_Init(sdl2.SDL_INIT_JOYSTICK | sdl2.SDL_INIT_HAPTIC) != 0:
        print(f"SDL2 init failed: {sdl2.SDL_GetError()}")
        return

    joy = sdl2.SDL_JoystickOpen(device_index)
    if not joy:
        print(f"Could not open device {device_index}: {sdl2.SDL_GetError()}")
        sdl2.SDL_Quit()
        return

    name = sdl2.SDL_JoystickName(joy)
    name_str = name.decode("utf-8") if name else "Unknown"
    num_axes = sdl2.SDL_JoystickNumAxes(joy)
    num_buttons = sdl2.SDL_JoystickNumButtons(joy)
    num_hats = sdl2.SDL_JoystickNumHats(joy)

    print(f"\n{'='*60}")
    print(f"  Live-Monitor: [{device_index}] {name_str}")
    print(f"  Axes: {num_axes}  |  Buttons: {num_buttons}  |  Hats: {num_hats}")
    print(f"  Duration: {duration_s}s  |  Stop: Ctrl+C")
    print(f"{'='*60}")
    print()
    print("  Move the wheel and pedals, then press buttons during the capture window.")
    print()

    # Track min/max per axis for automatic suggestions.
    axis_min = [32767] * num_axes
    axis_max = [-32768] * num_axes
    button_ever_pressed = [False] * num_buttons

    start = time.perf_counter()

    try:
        while (time.perf_counter() - start) < duration_s:
            sdl2.SDL_JoystickUpdate()

            # --- Axes ---
            axis_line = "  Axes: "
            for a in range(num_axes):
                val = sdl2.SDL_JoystickGetAxis(joy, a)
                axis_min[a] = min(axis_min[a], val)
                axis_max[a] = max(axis_max[a], val)
                axis_line += f"[{a}]:{val:+6d}  "

            # --- Buttons ---
            button_line = "  Buttons: "
            for b in range(num_buttons):
                pressed = sdl2.SDL_JoystickGetButton(joy, b)
                if pressed:
                    button_ever_pressed[b] = True
                button_line += f"[{b}]:{'X' if pressed else '.'}  "

            # --- Hats ---
            hat_line = "  Hats: "
            for h in range(num_hats):
                hat_val = sdl2.SDL_JoystickGetHat(joy, h)
                hat_x, hat_y = _hat_to_xy(hat_val)
                hat_line += f"[{h}]:({hat_x:+d},{hat_y:+d})  "

            # Timer.
            remaining = duration_s - (time.perf_counter() - start)

            # Output.
            sys.stdout.write(f"\r  Time: {remaining:4.1f}s  ")
            sys.stdout.flush()
            print(f"\n{axis_line}")
            print(button_line)
            if num_hats > 0:
                print(hat_line)

            # Move the cursor back up so the next sample overwrites this block.
            lines_up = 2 + (1 if num_hats > 0 else 0) + 1
            sys.stdout.write(f"\033[{lines_up}A")

            time.sleep(0.05)  # 20 Hz display refresh.

    except KeyboardInterrupt:
        print("\n\n  Stopped by user.")

    # --- Summary ---
    sdl2.SDL_JoystickClose(joy)
    sdl2.SDL_Quit()

    print("\n" * (3 + (1 if num_hats > 0 else 0)))
    print(f"\n{'='*60}")
    print("  SUMMARY - Detected inputs")
    print(f"{'='*60}\n")

    print("  AXES (min/max during capture):")
    print(f"  {'Index':<8} {'Min':>8} {'Max':>8} {'Range':>10}  {'Guess'}")
    print(f"  {'-'*55}")

    for a in range(num_axes):
        range_val = axis_max[a] - axis_min[a]
        guess = _guess_axis_function(a, axis_min[a], axis_max[a], range_val)
        print(f"  {a:<8} {axis_min[a]:>8} {axis_max[a]:>8} {range_val:>10}  {guess}")

    print()
    print("  BUTTONS (pressed during capture):")
    active_buttons = [i for i, pressed in enumerate(button_ever_pressed) if pressed]
    if active_buttons:
        print(f"  Active buttons: {active_buttons}")
    else:
        print("  No button was pressed.")

    if num_hats > 0:
        print(f"\n  HAT SWITCHES: {num_hats} present")

    # --- Config suggestion ---
    print(f"\n{'='*60}")
    print("  SUGGESTED HARDWARE CONFIG")
    print(f"{'='*60}\n")
    _print_config_suggestion(num_axes, axis_min, axis_max, num_buttons, num_hats)


def _hat_to_xy(hat_val: int) -> tuple[int, int]:
    """Convert an SDL2 hat bitmask into an (x, y) direction."""
    sdl2 = _get_sdl2_module()
    x, y = 0, 0
    if hat_val & sdl2.SDL_HAT_UP:
        y = 1
    if hat_val & sdl2.SDL_HAT_DOWN:
        y = -1
    if hat_val & sdl2.SDL_HAT_LEFT:
        x = -1
    if hat_val & sdl2.SDL_HAT_RIGHT:
        x = 1
    return x, y


def _guess_axis_function(index: int, min_val: int, max_val: int, range_val: int) -> str:
    """Guess the axis function from the observed movement range."""
    # Full range symmetric around 0 -> likely steering.
    if range_val > 50000 and min_val < -20000 and max_val > 20000:
        return "<-- STEERING (symmetric)"

    # Large one-sided range -> likely pedal.
    if range_val > 30000:
        if min_val < -25000 and max_val < 5000:
            return "<-- PEDAL (inverted: rest=max, pressed=min)"
        if max_val > 25000 and min_val > -5000:
            return "<-- PEDAL (normal: rest=min, pressed=max)"
        return "<-- PEDAL (moved)"

    # Minimal movement -> not used or not connected.
    if range_val < 1000:
        return "    (not moved / not connected)"

    return "    (unknown)"


def _print_config_suggestion(
    num_axes: int,
    axis_min: list[int],
    axis_max: list[int],
    num_buttons: int,
    num_hats: int,
) -> None:
    """Print a copyable hardware-config suggestion."""
    # Find steering (largest symmetric range).
    steering_idx = 0
    best_range = 0
    for a in range(num_axes):
        r = axis_max[a] - axis_min[a]
        is_symmetric = axis_min[a] < -10000 and axis_max[a] > 10000
        if r > best_range and is_symmetric:
            best_range = r
            steering_idx = a

    # Find pedals (large one-sided ranges, excluding steering).
    pedal_candidates = []
    for a in range(num_axes):
        if a == steering_idx:
            continue
        r = axis_max[a] - axis_min[a]
        if r > 20000:
            inverted = axis_min[a] < -20000 and axis_max[a] < 10000
            pedal_candidates.append((a, inverted))

    accel_idx = pedal_candidates[0][0] if len(pedal_candidates) > 0 else -1
    brake_idx = pedal_candidates[1][0] if len(pedal_candidates) > 1 else -1
    clutch_idx = pedal_candidates[2][0] if len(pedal_candidates) > 2 else -1
    pedals_inverted = pedal_candidates[0][1] if pedal_candidates else False

    has_steering = best_range > 0
    pedals_only = (not has_steering) and bool(pedal_candidates)

    print("  # Paste these assignments inside the HardwareConfig class body in")
    print("  # config/hardware_config.py if they differ from the current values")
    print("  # for your selected HardwareConfig.HARDWARE_SETUP.")
    print("  # The assignments below include class-body indentation.")
    print("  # The wheel device must support FFB/haptics; a dedicated pedal")
    print("  # device may be input-only. Re-run discovery after replugging USB devices")
    print("  # because SDL2 device indices can change.")
    print()
    if pedals_only:
        print("    # This device looks like a dedicated PEDAL device")
        print("    # (no symmetric steering axis detected).")
        print("    # For the default University of Applied Science Munich setup:")
        print('    HARDWARE_SETUP = "DRIVING_SIMULATOR_HM"')
        print("    # Set PEDALS_DEVICE_INDEX to this device index.")
        print("    # WHEEL_DEVICE_INDEX remains the wheel/FFB device index.")
        print()
        print("    PEDALS_DEVICE_INDEX = <this device index>")
        if accel_idx >= 0:
            print(f"    ACCELERATOR_AXIS = {accel_idx}")
        if brake_idx >= 0:
            print(f"    BRAKE_AXIS = {brake_idx}")
        if clutch_idx >= 0:
            print(f"    CLUTCH_AXIS = {clutch_idx}")
        print(f"    PEDAL_AXIS_INVERTED = {pedals_inverted}")
    else:
        print("    # This device looks like a wheel or combined wheel+pedal device.")
        print('    # Use HARDWARE_SETUP = "CSL_DD_SETUP" for pedals on the wheel base.')
        print("    WHEEL_DEVICE_INDEX = <this device index>")
        print("    PEDALS_DEVICE_INDEX = -1   # -1 = pedals on wheel; otherwise dedicated pedal device index")
        print(f"    STEERING_AXIS = {steering_idx}")
        if accel_idx >= 0:
            print(f"    ACCELERATOR_AXIS = {accel_idx}")
        if brake_idx >= 0:
            print(f"    BRAKE_AXIS = {brake_idx}")
        if clutch_idx >= 0:
            print(f"    CLUTCH_AXIS = {clutch_idx}")
        print(f"    PEDAL_AXIS_INVERTED = {pedals_inverted}")
        print(f"    NUM_BUTTONS = {num_buttons}")
        print(f"    HAS_HAT_SWITCH = {num_hats > 0}")
    print()


def main():
    parser = argparse.ArgumentParser(description="SDL2 hardware discovery tool")
    parser.add_argument(
        "--system-only",
        action="store_true",
        help="Only run serial/network discovery (skip SDL2 joystick listing)",
    )
    parser.add_argument(
        "--scan-pi",
        action="store_true",
        help="Actively ping each local /24 subnet before checking ARP for Raspberry Pi hosts",
    )
    parser.add_argument(
        "--pi-ping-timeout-ms",
        type=int,
        default=120,
        help="Per-host ping timeout for --scan-pi in milliseconds (default: 120)",
    )
    parser.add_argument(
        "--device", "-d",
        type=int,
        default=None,
        help="Device index for the live monitor (from the device list)",
    )
    parser.add_argument(
        "--duration", "-t",
        type=float,
        default=10.0,
        help="Live monitor duration in seconds (default: 10)",
    )
    args = parser.parse_args()

    discover_system_hardware(
        scan_pi=args.scan_pi,
        pi_ping_timeout_ms=max(20, args.pi_ping_timeout_ms),
    )

    if args.system_only:
        return

    try:
        num_devices = list_all_devices()
    except RuntimeError as exc:
        print(f"  {exc}")
        return

    if num_devices == 0:
        print("  No devices found. Check the USB connection.")
        return

    if args.device is not None:
        if args.device >= num_devices:
            print(f"  Device {args.device} does not exist (max: {num_devices - 1})")
            return
        discover_device(args.device, args.duration)
    else:
        print("  Tip: run with --device <index> for the live monitor:")
        print("    python tools/hardware/discover_hardware.py --device 0 --duration 15")
        print("  System-only scan:")
        print("    python tools/hardware/discover_hardware.py --system-only")
        print("  Include active Raspberry Pi ping sweep:")
        print("    python tools/hardware/discover_hardware.py --system-only --scan-pi")
        print()


if __name__ == "__main__":
    main()
