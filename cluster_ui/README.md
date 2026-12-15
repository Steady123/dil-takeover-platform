# Cluster UI

A browser page that shows the instrument cluster of the simulated vehicle: a
speedometer, a small driving scene with a takeover warning, and a meter for
accelerator and brake. The page runs on the same PC as the app or on a Raspberry
Pi.

The app sends its state as JSON over a WebSocket (`ws://<host>:<port>`, default
port 8765). The page only displays it and sends nothing back.

| File | Purpose |
|---|---|
| `index.html` | Standard layout: speed on the left, accelerator/brake on the right |
| `index_mirrored.html` | Same page with the two gauges swapped ([screenshot](index_mirrored_screenshot.png)) |
| `css/`, `js/` | Styles and scripts of both layouts, see [Files of the page](#files-of-the-page) |
| `setup_pi.py` | Starts the display on a Raspberry Pi |
| `*.png` | Images; the page uses `autopilot_wheel.png`, `ego.png` and `traffic_rear.png` |

The two HTML files load the same styles and scripts. They differ only in the title
and in the class of `<body>`. If you change the markup, make the same change in both;
`tests/cluster_ui/test_cluster_ui_layouts.py` checks this.

URL parameters of the page:

| Parameter | Default | Meaning |
|---|---|---|
| `host` | Host that served the page, or `localhost` if opened as a file | Computer that runs the app |
| `port` | `8765` | WebSocket port, equal to `display.cluster_port` in the profile |
| `lang` | Browser language | Language of the warning text: `de` for German, anything else for English |

## Demo without simulator or wheel

```bash
python tools/dev_scripts/cluster_demo.py
```

Then open `cluster_ui/index.html` in a browser. The demo sends changing speed,
pedal, indicator and lead-vehicle values on `ws://127.0.0.1:8765`. Stop it with
Ctrl+C before you start the app, because both use the same port.

## Option A: display on the same PC

1. Enable the cluster in your profile. `"BOTH"` keeps the console output,
   `"CLUSTER"` replaces it:

   ```json
   {"display": {"mode": "BOTH"}}
   ```

2. Start the app: `python main.py --profile my_profile.json`
3. Open `cluster_ui/index.html` in a browser (a double-click is enough).

The server listens on `127.0.0.1` by default, so only this PC can connect.

## Option B: display on a Raspberry Pi

The Windows PC runs the app, the Pi only runs the browser. Both must be in the
same network.

> **The WebSocket has no authentication and no encryption.** Anyone who can reach
> the port can read the data. Use this option only in a trusted, isolated network.

### 1) Windows PC

1. Make the server reachable from the network. With the default `127.0.0.1` the
   Pi cannot connect:

   ```json
   {"display": {"mode": "BOTH", "cluster_host": "0.0.0.0", "cluster_port": 8765}}
   ```

   `0.0.0.0` listens on all network interfaces. You can also enter the IP address
   of one interface.
2. Allow inbound TCP connections on port 8765 in the Windows firewall, only for
   the private network.
3. Find the IP address of the PC with `ipconfig`. The examples below use
   `192.168.1.10`.
4. Start the app: `python main.py --profile my_profile.json`

### 2) Raspberry Pi

The Pi needs Python 3, Chromium and a copy of the complete `cluster_ui/` folder,
including `css/` and `js/`. The
script installs nothing and does not change the network settings. Run it in a
terminal on the desktop of the Pi, because it opens a browser window:

```bash
python3 cluster_ui/setup_pi.py --win-ip 192.168.1.10
```

Always pass `--win-ip`. Without it, the script uses `192.168.1.10`, which may not
be your PC. The script

1. stops an earlier `cluster_ui` web server on the same port (only if `lsof` is
   installed),
2. starts a web server in the background on `127.0.0.1:8080`
   (log: `/tmp/cluster_http_server.log`),
3. opens Chromium in full-screen kiosk mode, and hides the mouse pointer if
   `unclutter` is installed.

| Option | Default | Meaning |
|---|---|---|
| `--win-ip` | `192.168.1.10` | IP address or host name of the Windows PC |
| `--ws-port` | `8765` | WebSocket port of the app |
| `--http-port` | `8080` | Port of the web server on the Pi |
| `--layout` | `standard` | `standard` or `mirrored` |
| `--no-open` | off | Start only the web server and print the URL |
| `--serve-only` | off | Run only the web server in the foreground, until Ctrl+C |

The script does not set up an automatic start; run it again after a reboot.

To open the browser yourself, run
`python3 cluster_ui/setup_pi.py --serve-only --http-port 8080` and open
`http://127.0.0.1:8080/index.html?host=192.168.1.10&port=8765` on the Pi.

**After an update of the files,** reload the page. The web server of the script tells
the browser to check every file for changes. Other web servers, for example
`python3 -m http.server`, do not, so the browser can keep using old scripts. Restart
the browser then, or press Ctrl+F5.

## If the display shows no live data

How to recognise a page without connection: speed 0, status text `init`, no
speed-limit sign, and one vehicle ahead that does not move. This vehicle is a
placeholder, not simulator data.

Check in this order:

1. Is the app running, with `display.mode` set to `CLUSTER` or `BOTH`?
2. Does the app print `Cluster WebSocket server failed to start`? Then another
   program, for example the demo, probably uses the port. The app continues
   without the display. There is no message when the server starts successfully.
3. Raspberry Pi only: is `display.cluster_host` set to `0.0.0.0`?
4. Are `host` and `port` in the page URL correct?
5. Can the display computer reach the port? This matters more than `ping`, which a
   firewall can block or allow independently of the port:

   ```bash
   nc -zv 192.168.1.10 8765                          # Raspberry Pi
   ```

   ```powershell
   Test-NetConnection 192.168.1.10 -Port 8765        # Windows
   ```

6. Does the browser console (F12) show `cluster websocket error, reconnecting` or
   `cluster websocket connect timeout, reconnecting`? Then the page is trying to
   connect without success.

## Timing and loss of connection

- The app sends a snapshot at most every 0.2 s, so about 5 per second. The page
  smooths the gauges between snapshots. The display is not suited for measuring
  reaction times; use the telemetry for that.
- If no new snapshot is available, the server repeats the last one about every
  2 s.
- The server sends default values from the moment it starts, so a page that
  connects while the app is still starting also receives data.
- If the page receives nothing for more than 6 s, it replaces the connection. After
  any loss of connection it shows the default view described above.
- The page reconnects by itself, also after a restart of the app. It gives up a
  connection attempt that is not open after 3 s and starts a new one 1 s later, so
  it connects within about 4 s after the server is ready. The time limit is needed
  because the Windows firewall can leave an attempt without an answer for minutes.
- After 30 s without data the page reloads itself, but only if the web server that
  delivered it still answers. While the app is not running, this repeats about
  every 30 s.
- A browser that does not accept data within 1 s is disconnected, so that it does
  not delay other displays.
- When the app ends, it sends a snapshot with default values.

## Takeover warning

With `fault_injection.steering.warning_triangle_enabled` set to `true` (default
`false`), an injected steering fault shows a red triangle and the text
"Take over steering!" over the dimmed driving scene.

- **Start:** `warn_delay_s` (default 0 s) after the fault is triggered. The delay
  continues during a takeover, so the warning can appear after the driver has
  already taken over.
- **End:** after `warning_triangle_max_duration_s` (default 5 s), or at once when
  the state becomes `INIT`, `IDLE` or `FAULT`.
- **A driver takeover does not end the warning.**
- It is shown once per fault. A duration of 0 disables it.

Both time settings are also in `fault_injection.steering`. The fault injection
itself is described in
[`config/run_profile/README.md`](../config/run_profile/README.md).

## Files of the page

There is no build step. The scripts are plain `<script src>` files and not ES modules,
because browsers block modules on pages that are opened from disk. Each script adds its
functions to the global object `Cluster`. The HTML files load them in the order in
which they depend on each other.

| File | Contents |
|---|---|
| `css/base.css` | Page defaults and fonts |
| `css/dials.css` | Round gauges, speed limit sign, gear, battery |
| `css/scene.css` | Driving scene and its header |
| `css/warning.css` | Warning triangle and dimmed scene |
| `css/layout.css` | Columns, mirrored layout, narrow screens; loaded last |
| `js/config.js` | `Cluster` object, URL parameters, `DEFAULT_SNAPSHOT`; loaded first |
| `js/util.js` | Math and drawing helpers |
| `js/gauge_common.js`, `js/speed_gauge.js`, `js/pedal_gauge.js` | The two gauges |
| `js/scene.js` | Lanes, own vehicle, vehicles ahead |
| `js/warning.js` | Warning triangle and its text |
| `js/indicators.js`, `js/clock.js` | Indicators, clock |
| `js/render.js` | Applies one snapshot to all parts of the page |
| `js/connection.js` | Connection and reconnect |
| `js/main.js` | Start; loaded last |

To show a new payload field, change `js/render.js` or the script of the widget. Add a
new script or stylesheet to both HTML files at the same position.

## Payload

Each message is one JSON object with the 33 fields of `ClusterSnapshot` in
[`application/cluster_snapshot.py`](../application/cluster_snapshot.py).
"Shown" states whether the two HTML pages use the field. Most values come from
CarMaker; with the mock simulator some of them use the fallback.

### Driving data

| Field | Type, unit | Source and conditions | Shown |
|---|---|---|---|
| `speed_kmh` | float, km/h | Simulator speed, never below 0 | yes, up to 240 |
| `speed_limit_kmh` | int, km/h | `DM.SpeedLimit`. Fallback: 50, 80, 100 or 130, chosen from the current speed | yes |
| `gear` | `P`, `R`, `N`, `D` | `VC.SelectorCtrl` (-9, -1, 0, 1). Fallback: `P`. `N` is sent as `D` in `AUTOMATED_DRIVING` | yes |
| `indicator` | `left`, `right`, `hazard`, `none` | `VC.Lights.IndL` and `VC.Lights.IndR`; 1 and 2 mean on. Fallback: `none` | yes |
| `accelerator_pct`, `brake_pct` | int, 0 to 100 % | In `MANUAL_DRIVING` and `DRIVER_OVERRIDE`: driver pedals. In all other states: the largest of driver pedal and simulator values | yes |
| `pedal_balance_pct` | int, -100 to 100 % | `accelerator_pct`, or `-brake_pct` if the brake value is larger | only if the two fields above are missing |
| `steering_target_deg` | float, deg | Steering angle requested by the simulator, positive to the left, limited to +/-540 | no |
| `is_sim_active` | bool | Simulator data is valid and current | no |

### Surroundings

| Field | Type, unit | Source and conditions | Shown |
|---|---|---|---|
| `lead_center_distance_m` | float or null, m | Nearest vehicle ahead in the own lane. Null if missing or at least 100 m away | yes, if more than 1 m |
| `lead_left_distance_m`, `lead_right_distance_m` | float or null, m | Same for the neighbouring lanes, but null outside `AUTOMATED_DRIVING` | yes, if more than 1 m and the lane is available |
| `neighbour_lane_left`, `neighbour_lane_right` | bool | True only in `AUTOMATED_DRIVING`, if the lane has type 0 and is at least 2 m wide | yes |
| `lane_offset_m` | float, m | Always 0 | no |

The distances come from `Sensor.ObjByLane.Vhcl.VehSensor_1` in CarMaker. All
channel names are in `config/carmaker_config.py`.

### System state

| Field | Type, unit | Source and conditions | Shown |
|---|---|---|---|
| `auto_state` | string | [System state](../docs/state_machine.md), for example `MANUAL_DRIVING` | yes, as status text; `AUTOMATED_DRIVING` is shown as "Autopilot" |
| `takeover_level` | `NONE`, `SOFT_ACCEL`, `HARD` | Result of the takeover detection | no |
| `re_engage_progress` | float, 0 to 1 | Progress of a re-engage | no |
| `safety_reason` | string | Reason for a watchdog fault, otherwise `NONE`. An emergency stop alone also gives `NONE` | no |

Safety reason, takeover level and re-engage progress do not appear on the
display. Use the console output (`"mode": "BOTH"`) to see them live.

### Steering-fault warning

| Field | Type, unit | Source and conditions | Shown |
|---|---|---|---|
| `warning_triangle_active` | bool | See [Takeover warning](#takeover-warning) | yes |
| `warning_triangle_max_duration_s` | float, s | Value from the profile | no |
| `steering_fault_active` | bool | Steering fault is active. Always false if the warning triangle is disabled or its duration is 0 | no |
| `steering_fault_driver_override` | bool | The injected fault itself triggered the takeover (mode `DRIVER_OVERRIDE`) in this cycle. Always false if the warning triangle is disabled | no |

### Placeholder values and metadata

| Field | Type, unit | Source and conditions | Shown |
|---|---|---|---|
| `soc_pct` | int, % | Invented battery level: starts at 62 and falls slowly while driving | yes |
| `range_km` | int, km | Invented: battery level times 5 km | yes |
| `ambient_temp_c` | int, degrees Celsius | Fixed at 12 | yes |
| `clock_hhmm` | string, `HH:MM` | Local time of the PC that runs the app | yes |
| `timestamp_ms` | int, ms | Unix time at which the snapshot was built | no |
| `gear_source`, `indicator_source`, `speed_limit_source`, `lead_distance_source` | `carmaker` or `fallback` | Whether the value came from the simulator | no |
| `lane_availability_source` | `carmaker`, `fallback` or `hidden` | Same; `hidden` outside `AUTOMATED_DRIVING` | no |

To add or change a field, follow the section on display and cluster changes in
[`docs/extending.md`](../docs/extending.md).
