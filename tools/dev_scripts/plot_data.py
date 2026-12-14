import csv

import matplotlib.pyplot as plt


def plot_telemetry(filename):
    times, angles, dts = [], [], []
    raw_vels, ema_vels, sma_vels, ab_vels, event_vels = [], [], [], [], []

    print(f"Reading data from {filename}...")

    try:
        with open(filename) as file:
            reader = csv.DictReader(file)
            for row in reader:
                times.append(float(row['Time_s']))
                angles.append(float(row['Angle_deg']))
                dts.append(float(row['dt_s']) * 1000) 
                raw_vels.append(float(row['Raw_Velocity']))
                ema_vels.append(float(row['Dirty_Derivative']))
                sma_vels.append(float(row['SMA_Velocity']))
                ab_vels.append(float(row['AB_Velocity']))
                event_vels.append(float(row['Event_Velocity']))
    except FileNotFoundError:
        print(f"Error: Could not find {filename}.")
        return

    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, sharex=True, figsize=(14, 10))
    fig.canvas.manager.set_window_title('Ultimate Velocity Comparison')

    # --- TOP: Angle ---
    ax1.plot(times, angles, color='blue', linewidth=1.5)
    ax1.set_ylabel('Angle (Deg)', fontweight='bold')
    ax1.set_title('Wheel Position')
    ax1.grid(True, linestyle='--', alpha=0.7)
    ax1.axhline(y=0, color='black', linewidth=1) 

    # --- MIDDLE: Velocities ---
    ax2.plot(times, raw_vels, color='lightgray', linewidth=0.8, alpha=0.3, label='Raw (Ignored)')
    ax2.plot(times, ema_vels, color='red', linewidth=1, alpha=0.6, label='DD')
    ax2.plot(times, sma_vels, color='green', linewidth=1, alpha=0.6, label='SMA')
    
    # The heavy hitters
    ax2.plot(times, ab_vels, color='purple', linewidth=2, alpha=0.8, label='Alpha-Beta (Est)')
    ax2.plot(times, event_vels, color='deepskyblue', linewidth=2, label='Event-Driven (Physical)')
    
    ax2.set_ylabel('Velocity (Deg/s)', fontweight='bold')
    ax2.set_title('Filter vs. Estimator vs. Event-Driven')
    ax2.grid(True, linestyle='--', alpha=0.7)
    ax2.axhline(y=0, color='black', linewidth=1)
    ax2.legend()

    # --- BOTTOM: Time Delta (dt) ---
    ax3.plot(times, dts, color='darkorange', linewidth=1)
    ax3.set_xlabel('Time (Seconds)', fontweight='bold')
    ax3.set_ylabel('Loop dt (ms)', fontweight='bold')
    ax3.set_title('Loop Execution Jitter')
    ax3.grid(True, linestyle='--', alpha=0.7)
    ax3.axhline(y=10.0, color='red', linestyle='--', label='10ms Target')
    ax3.set_ylim(bottom=0) 
    ax3.legend()

    plt.tight_layout()
    plt.show()

if __name__ == "__main__":
    plot_telemetry('sdl2_wheel_telemetry.csv')