# Cluster UI Usage

This folder contains the browser-based instrument cluster (entry points
`index.html` and `index_mirrored.html`, shared styles in `css/`, shared
scripts in `js/`) and PNG assets.
The current layout is a classic automatic/EV-style cluster with a left
analog speedometer, a small centre driving scene, and a right signed pedal
meter for acceleration versus braking.

The live data path is:

- Python app (`ClusterServer`) sends snapshots over **WebSocket** (`ws://<host>:<port>`, default port `8765`)
- Browser UI (`cluster_ui/index.html`) receives and renders them

The UI supports URL overrides:

- `?host=<ip-or-hostname>`
- `?port=<port>`
- `?lang=en|de` for the steering-warning text; without it, German browser locales
  use German and all other locales use English.

Example:

- `http://<some-host>/index.html?host=192.168.1.10&port=8765`

---

## Layout variants

Two HTML files are provided. Both connect to the same WebSocket server and
render identical data — only the left/right positions of the two gauges differ.

| File | Layout |
| --- | --- |
| `index.html` | **Standard** — speed gauge on the left, power/pedal gauge on the right |
| `index_mirrored.html` | **Mirrored** — power/pedal gauge on the left, speed gauge on the right |

To open the mirrored layout directly in a browser:

```
http://<host>/index_mirrored.html?host=<WINDOWS_IP>&port=8765
```

To use the mirrored layout with `setup_pi.py`:

```bash
python3 cluster_ui/setup_pi.py --win-ip 192.168.1.10 --layout mirrored
```

Both files are thin entry points with the same markup. They load the same
stylesheets and scripts and differ only by the `<title>` and the class on
`<body>`: `layout-standard` or `layout-mirrored`. The mirrored class swaps
the two dials through the `order` rules in `css/layout.css`.
`tests/cluster_ui/test_cluster_ui_layouts.py` fails if the two files drift
apart, so a markup change is made in `index.html` and copied to
`index_mirrored.html`.

---

## File layout

There is no build step, no npm and no bundler. All scripts are classic
`<script src>` files, because browsers block ES modules on `file://` (Option A
below). Each script is wrapped in a function and registers its API on the
global `Cluster` object, and the entry points load them in dependency order.

| File | Concern |
| --- | --- |
| `css/base.css` | Page reset and global typography |
| `css/dials.css` | Round dial panels: speed readout, limit sign, autopilot badge, gear selector, battery readout |
| `css/scene.css` | Centre scene panel and its header (indicators, temperature, clock, automation status) |
| `css/warning.css` | Warning-triangle overlay and the dimmed scene |
| `css/layout.css` | Three-column grid, mirrored-layout switch, narrow single-column fallback (loaded last) |
| `js/config.js` | `Cluster` namespace, URL parameters (`host`, `port`, `lang`), `DEFAULT_SNAPSHOT` (loaded first) |
| `js/util.js` | Math and canvas helpers |
| `js/gauge_common.js` | Tick geometry and needle drawing shared by both gauges |
| `js/speed_gauge.js` | Speed gauge, needle smoothing and digital km/h readout |
| `js/pedal_gauge.js` | POWER/REGEN pedal gauge and its smoothing |
| `js/scene.js` | Driving-scene canvas: lanes, ego sprite, per-lane lead vehicles |
| `js/warning.js` | Warning overlay driven by `warning_triangle_active`, German/English text |
| `js/indicators.js` | Turn-indicator blinking |
| `js/clock.js` | Payload clock with local-time fallback |
| `js/render.js` | Applies one payload: merges it over `DEFAULT_SNAPSHOT` and updates all widgets |
| `js/connection.js` | WebSocket connection and recovery (see "Connection recovery") |
| `js/main.js` | Start-up sequence (loaded last) |

A new payload field usually needs a change in `js/render.js` or in the widget
script that shows it. A new script or stylesheet must be added to both entry
points in the same position.

### Browser cache

A plain `python -m http.server` sends no cache headers, so a running browser
keeps `css/` and `js/` in its memory cache and may use the old files after an
update, even on reload. `setup_pi.py` therefore serves the folder itself with
`Cache-Control: no-cache` (`--serve-only` serves without the other setup
steps): the browser revalidates every file, unchanged files cost a
`304 Not Modified`, and updated files take effect on the next load, including
the page's automatic reload. With another server, restart the browser after
updating the files, or reload with Ctrl+F5 while developing.

---

## Demo mode without simulator

To work on the UI without CarMaker or a wheel, start the synthetic data feed
and open `cluster_ui/index.html` in a browser:

```bash
python tools/dev_scripts/cluster_demo.py
```

It serves changing speed, pedal, indicator, and steering-target values on
`ws://127.0.0.1:8765`. `index_mirrored_screenshot.png` shows the mirrored
layout for reference.

---

## Option A: Run and view on one Windows machine

Use this when Python and the browser are on the same PC.

1. Enable cluster output in your profile JSON:
   ```json
   {"display": {"mode": "CLUSTER", "cluster_host": "127.0.0.1", "cluster_port": 8765}}
   ```
   (`"mode": "BOTH"` keeps the console output as well; `127.0.0.1` is the
   default for browser and app on the same machine.)
2. Start the app:
   - `python main.py --profile my_profile.json`
3. Open `cluster_ui/index.html` in a browser.
   - If you open it via an HTTP server on the same machine, no URL override is needed.
   - If needed, force host/port with: `?host=127.0.0.1&port=8765`

---

## Option B: Python script on Windows, cluster screen on Raspberry Pi

Use this when Windows runs the control loop and the Raspberry Pi is only the display device.

### 1) Network and transport

- Windows and Raspberry Pi must be on the **same IP network** (or otherwise routable).
- Data is transmitted from Windows to Pi via **WebSocket over TCP** on port `8765`.
- Open/allow Windows firewall inbound for TCP `8765` (private LAN).

### 2) Windows setup (data sender)

#### Manual

1. Enable cluster output in your profile JSON:
   ```json
   {"display": {"mode": "CLUSTER", "cluster_host": "0.0.0.0", "cluster_port": 8765}}
   ```
   (`0.0.0.0` explicitly opts in to listening on all interfaces.)
2. Start the app:
   - `python main.py --profile my_profile.json`
3. Note the Windows LAN IP (example: `192.168.1.10`).

### 3) Raspberry Pi setup (display client)

#### Automated (recommended)

Copy or clone this repository on the Pi, then run:

```bash
python3 cluster_ui/setup_pi.py
```

This avoids any execute-bit issues on the Pi because the helper is launched
directly with Python. The helper will:
1. Stop a previous `cluster_ui` HTTP server on the selected port, if one exists.
2. Start a local HTTP server on port `8080` in the background
   (`setup_pi.py --serve-only`, see "Browser cache" below).
3. Open Chromium in kiosk mode pointing at the Windows WebSocket server.

Before running it, make sure the Pi network configuration is already in place
and that `python3`, Chromium, and optional `unclutter` are installed. The
helper does not edit static IP settings or install system packages.

Run `python3 cluster_ui/setup_pi.py --help` for all available options.

By default, `setup_pi.py` uses `--win-ip 192.168.1.10`.

If you only need the local server and want to open the browser yourself:

```bash
python3 cluster_ui/setup_pi.py --win-ip 192.168.1.10 --no-open
```

#### Manual

1. Copy or clone this repository on the Pi. At least the whole `cluster_ui/`
   folder is required, including `css/` and `js/`.
2. Serve `cluster_ui/` via a local HTTP server on the Pi (foreground, stop with Ctrl+C):
   - `python3 cluster_ui/setup_pi.py --serve-only --http-port 8080`
3. Open on the Pi browser:
   - `http://127.0.0.1:8080/index.html?host=<WINDOWS_IP>&port=8765`
   - Example: `http://127.0.0.1:8080/index.html?host=192.168.1.10&port=8765`

The `host` query parameter tells the Pi browser where to open the WebSocket connection (Windows machine).

---

## Quick connectivity check

If the UI stays static and does not receive live updates:

- Verify Windows app is running with `display_mode=CLUSTER` or `BOTH`
- Verify Windows firewall allows TCP `8765`
- Verify Pi can ping Windows IP
- Verify URL has correct `?host=<WINDOWS_IP>&port=8765`

## Connection recovery

The page keeps reconnecting on its own; a restart of `main.py` needs no
manual reload. The logic lives in `js/connection.js`. While `main.py` is not listening, the Windows firewall drops
connection attempts without an answer, so a browser attempt would otherwise
stay in the CONNECTING state for minutes.

- An attempt that is not open after 3 s is abandoned and a fresh one starts
  1 s later, so the page connects within about 4 s after the server listens.
- The server sends the idle snapshot from the moment it starts and repeats
  the current snapshot at least every 2 s. A connection without any message
  for 6 s is replaced.
- Last resort: after 30 s without data the page reloads itself, but only if
  its own HTTP server still answers. With the Windows PC switched off, the
  page therefore reloads about every 30 s.

---

## Cluster signal status

The cluster payload keeps stable field names while replacing mocked values incrementally.

| UI value | Source status | Notes |
| --- | --- | --- |
| Vehicle speed | Real | `Car.v`, converted to km/h. |
| Automation state | Real | `ControlLoopContext.flags.system_state`. |
| Safety reason | Real | `ControlLoopContext.flags.safety_reason`; shown in the status pill when not `NONE`. |
| Takeover level | Real | `ControlLoopContext.flags.takeover_level`; shown in the status pill when not `NONE`. |
| Re-engage progress | Real | `ControlLoopContext.flags.re_engage_progress`; shown during `RE_ENGAGING`. |
| Gear | CarMaker-derived with fallback | `VC.SelectorCtrl`: `-9=P`, `-1=R`, `0=N`, `1=D`; fallback is `P` when unavailable/unknown. |
| Indicator | CarMaker-derived with fallback | `VC.Lights.IndL` and `VC.Lights.IndR`; values `1` and `2` are active. |
| Neighbour lane availability | CarMaker-derived, gated by automation state | Ego lane is always rendered. Neighbour lanes require `AUTOMATED_DRIVING`, lane type `0`, and width `>= 2 m`. |
| Speed limit | CarMaker-derived with fallback | `DM.SpeedLimit`, converted from m/s to km/h; fallback buckets from current speed when unavailable/invalid. |
| SoC and range | Mock | Slowly drifting UI-only values. |
| Pedal meter | Derived | Uses the strongest available normalised accelerator/brake inputs from driver pedals and simulator/autopilot channels, clamped to percent. Positive values show acceleration; negative values show braking. |
| Lead vehicle distances | CarMaker-derived with fallback | Per-lane `lead_left_distance_m`, `lead_center_distance_m`, and `lead_right_distance_m` from `Sensor.ObjByLane.Vhcl.VehSensor_0.Lanes{L,C,R}.0.ObjF.0.sMax`; unavailable/invalid channels fall back to no object. |
| Lane offset | Compatibility field | Fixed at zero so the scene does not drift laterally. |
| Steering wheel angle | Proxy | Derived from simulator target steering angle for smooth wheel rotation during `AUTOMATED_DRIVING`. |
| Steering fault active | Real | `True` when the fault-injection steering fault is currently triggered. |
| Steering fault driver override | Real | `True` when a takeover was caused by fault-injection. |
| Ambient temperature | Mock | Static UI-only value. |

### Warning triangle overlay

When the profile's `fault_injection.steering.warning_triangle_enabled` is `true`
and the steering fault triggers at runtime, the centre scene canvas is replaced
by a large warning triangle. The triangle is shown for at most
`warning_triangle_max_duration_s` (default 5 s) or until a driver override
caused by the fault is detected, whichever comes first. Afterwards the normal
scene canvas is restored automatically.
