import csv
import time
from collections import deque

import sdl2

# --- CONFIGURATION ---
SDL2_DEVICE_INDEX = 1
STEERING_AXIS_INDEX = 0  # Usually 0, but change to 1, 2, or 3 if the angle doesn't change
MAX_WHEEL_ROTATION = 540 

# Filter Configurations
DIRTY_DERIVATIVE_TAU = 0.05  
SMA_WINDOW_SIZE = 15

# Alpha-Beta Estimator Configurations
ALPHA = 0.85 
BETA = 0.1  

# Event-Driven Configurations
EVENT_TIMEOUT_SEC = 0.05
EVENT_SMOOTHING = 0.15

def main():
    # --- Initialize SDL2 ---
    if sdl2.SDL_Init(sdl2.SDL_INIT_JOYSTICK) != 0:
        print(f"SDL2 Initialization failed: {sdl2.SDL_GetError()}")
        return

    if sdl2.SDL_NumJoysticks() < 1:
        print("No joysticks/wheels detected by SDL2. Make sure it's on and in PC mode.")
        sdl2.SDL_Quit()
        return

    joystick = sdl2.SDL_JoystickOpen(SDL2_DEVICE_INDEX)
    if not joystick:
        print(f"Failed to open joystick: {sdl2.SDL_GetError()}")
        sdl2.SDL_Quit()
        return

    print(f"Connected to: {sdl2.SDL_JoystickName(joystick).decode('utf-8')}")

    # --- Setup Logging ---
    csv_file = open('sdl2_wheel_telemetry.csv', mode='w', newline='')
    csv_writer = csv.writer(csv_file)
    csv_writer.writerow(['Time_s', 'Angle_deg', 'dt_s', 'Raw_Velocity', 'Dirty_Derivative', 'SMA_Velocity', 'AB_Velocity', 'Event_Velocity'])

    print("Logging SDL2 velocity calculations...")
    print("Press Ctrl+C to stop.\n")

    # Time states
    start_time = time.perf_counter()
    previous_time = start_time
    
    # Angle states
    previous_angle = 0.0
    first_loop = True
    
    # Filter states
    dirty_derivative = 0.0
    sma_buffer = deque(maxlen=SMA_WINDOW_SIZE)
    
    # Alpha-Beta states
    est_position = 0.0
    est_velocity = 0.0
    
    # Event-Driven states
    last_change_time = start_time
    last_change_angle = 0.0
    event_velocity = 0.0
    filtered_event_velocity = 0.0
    
    try:
        while True:
            # 1. CRITICAL: Pump the SDL event loop to grab the latest USB data
            sdl2.SDL_JoystickUpdate()

            # 2. Decode Angle (SDL2 gives us -32768 to 32767)
            raw_axis_val = sdl2.SDL_JoystickGetAxis(joystick, STEERING_AXIS_INDEX)
            current_angle = (raw_axis_val / 32767.0) * (MAX_WHEEL_ROTATION / 2.0)

            current_time = time.perf_counter()
            delta_time = current_time - previous_time
            elapsed_time = current_time - start_time

            # Initialize variables on the very first read
            if first_loop:
                est_position = current_angle
                previous_angle = current_angle
                last_change_angle = current_angle
                first_loop = False

            # 3. Standard Raw Velocity
            if delta_time > 0:
                raw_velocity = (current_angle - previous_angle) / delta_time
            else:
                raw_velocity = 0.0

            # 4. Dirty Derivative & SMA
            if delta_time > 0:
                alpha_dd = DIRTY_DERIVATIVE_TAU / (DIRTY_DERIVATIVE_TAU + delta_time)
                beta_dd = delta_time / (DIRTY_DERIVATIVE_TAU + delta_time)
                dirty_derivative = (alpha_dd * dirty_derivative) + (beta_dd * raw_velocity)
            
            sma_buffer.append(raw_velocity)
            sma_velocity = sum(sma_buffer) / len(sma_buffer)

            # 5. Alpha-Beta Estimator
            if delta_time > 0:
                pred_position = est_position + (est_velocity * delta_time)
                pred_velocity = est_velocity
                error = current_angle - pred_position
                est_position = pred_position + (ALPHA * error)
                est_velocity = pred_velocity + ((BETA / delta_time) * error)

            # 6. Event-Driven Velocity
            if current_angle != last_change_angle:
                true_dt = current_time - last_change_time
                if true_dt > 0:
                    event_velocity = (current_angle - last_change_angle) / true_dt
                last_change_angle = current_angle
                last_change_time = current_time
            else:
                if (current_time - last_change_time) > EVENT_TIMEOUT_SEC:
                    event_velocity = 0.0

            filtered_event_velocity = (event_velocity * EVENT_SMOOTHING) + (filtered_event_velocity * (1.0 - EVENT_SMOOTHING))

            # 7. Log and Print
            csv_writer.writerow([
                round(elapsed_time, 4), 
                round(current_angle, 2), 
                round(delta_time, 5), 
                round(raw_velocity, 2), 
                round(dirty_derivative, 2), 
                round(sma_velocity, 2),
                round(est_velocity, 2),
                round(filtered_event_velocity, 2)
            ])
            
            print(f"Angle: {current_angle:7.2f}deg | AB: {est_velocity:5.0f} | Dirty: {dirty_derivative:5.0f}", end='\r', flush=True)

            previous_angle = current_angle
            previous_time = current_time

            time.sleep(0.01) 

    except KeyboardInterrupt:
        print("\n\nLogging stopped. Saving file...")
    finally:
        csv_file.close()
        if joystick:
            sdl2.SDL_JoystickClose(joystick)
        sdl2.SDL_Quit()
        print("SDL2 gracefully shut down.")

if __name__ == "__main__":
    main()
