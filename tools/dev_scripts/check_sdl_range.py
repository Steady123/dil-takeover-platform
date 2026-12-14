import time

import sdl2

SDL2_DEVICE_INDEX = 1


def main():
    sdl2.SDL_Init(sdl2.SDL_INIT_JOYSTICK)
    joystick = sdl2.SDL_JoystickOpen(SDL2_DEVICE_INDEX) # Using your Dev1

    print("Turn the wheel: Full Left -> Center -> Full Right")
    print("Press Ctrl+C to stop.\n")

    try:
        while True:
            sdl2.SDL_JoystickUpdate()
            raw_axis = sdl2.SDL_JoystickGetAxis(joystick, 0) # Using your Ax0
            print(f"Raw SDL2 Axis Value: {raw_axis:6d}", end='\r', flush=True)
            time.sleep(0.05)
            
    except KeyboardInterrupt:
        pass
    finally:
        sdl2.SDL_JoystickClose(joystick)
        sdl2.SDL_Quit()

if __name__ == "__main__":
    main()
