"""Standalone harness that drives the cluster UI with mock telemetry.

Run as ``python tools/dev_scripts/cluster_demo.py`` and open ``cluster_ui/index.html``
in a browser. Used by the screenshot validation step.
"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from application.cluster_server import ClusterServer  # noqa: E402
from application.cluster_snapshot import ClusterSnapshot  # noqa: E402

# Indicator cycle: switch between none / left / right every few seconds.
_INDICATOR_SEQUENCE = ['none', 'none', 'none', 'left', 'left', 'right', 'right', 'none']
_INDICATOR_STEP_S = 3.0


def main() -> None:
    server = ClusterServer(host='127.0.0.1', port=8765)
    server.start()
    print(f'serving on {server.url}')
    t0 = time.monotonic()
    try:
        while True:
            t = time.monotonic() - t0
            # Sweep speed slowly between 60 and 90, lead distance pulses.
            speed = 76 + 4.0 * math.sin(t * 0.5)
            lead = 32 + 14.0 * math.sin(t * 0.3 + 1.0)
            pedal_wave = math.sin(t * 0.9)
            # Keep the demo asymmetric like the UI: broad accelerator sweep, shorter brake segment.
            accelerator_pct = int(max(0.0, pedal_wave) * 72)
            brake_pct = int(max(0.0, -pedal_wave) * 58)
            pedal_balance_pct = accelerator_pct if accelerator_pct >= brake_pct else -brake_pct
            soc = 62
            range_km = int(soc * 5.0)
            ind_idx = int(t / _INDICATOR_STEP_S) % len(_INDICATOR_SEQUENCE)
            snap = ClusterSnapshot(
                timestamp_ms=int(time.time() * 1000),
                speed_kmh=speed,
                speed_limit_kmh=80,
                gear='D',
                soc_pct=soc,
                range_km=range_km,
                auto_state='AUTOMATED_DRIVING',
                takeover_level='NONE',
                re_engage_progress=0.0,
                is_sim_active=True,
                safety_reason='NONE',
                lead_center_distance_m=lead,
                lane_offset_m=0.0,
                steering_target_deg=130.0 * math.sin(t * 0.7),
                neighbour_lane_right=True,
                neighbour_lane_left=False,
                indicator=_INDICATOR_SEQUENCE[ind_idx],
                accelerator_pct=accelerator_pct,
                brake_pct=brake_pct,
                pedal_balance_pct=pedal_balance_pct,
                ambient_temp_c=12,
                clock_hhmm='15:23',
            )
            server.publish(snap.to_json())
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()


if __name__ == '__main__':
    main()
