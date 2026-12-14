import time

import sdl2


def main():
    if sdl2.SDL_Init(sdl2.SDL_INIT_JOYSTICK) != 0:
        print(f"SDL2 Init failed: {sdl2.SDL_GetError()}")
        return

    num_joysticks = sdl2.SDL_NumJoysticks()
    print(f"Found {num_joysticks} joystick device(s) connected to SDL2.\n")

    joysticks = []
    
    # 1. Open and inspect all joysticks
    for i in range(num_joysticks):
        joy = sdl2.SDL_JoystickOpen(i)
        if joy:
            name = sdl2.SDL_JoystickName(joy).decode('utf-8')
            num_axes = sdl2.SDL_JoystickNumAxes(joy)
            num_buttons = sdl2.SDL_JoystickNumButtons(joy)
            print(f"Device Index {i}: {name}")
            print(f"  -> Axes: {num_axes} | Buttons: {num_buttons}")
            joysticks.append(joy)

    if not joysticks:
        print("No readable joysticks found.")
        sdl2.SDL_Quit()
        return

    print("\nReading ALL axes live. Turn your wheel and find which number changes!")
    print("Press Ctrl+C to stop.\n")

    try:
        while True:
            sdl2.SDL_JoystickUpdate()
            
            output_string = ""
            for i, joy in enumerate(joysticks):
                num_axes = sdl2.SDL_JoystickNumAxes(joy)
                if num_axes > 0:
                    output_string += f"Dev {i} ["
                    for a in range(num_axes):
                        val = sdl2.SDL_JoystickGetAxis(joy, a)
                        output_string += f"Ax{a}:{val:6d} | "
                    output_string += "]   "
                    
            # Print over the same line
            print(output_string, end='\r', flush=True)
            time.sleep(0.05) # 50ms is slow enough for human eyes to read

    except KeyboardInterrupt:
        print("\n\nExiting scanner...")
    finally:
        for joy in joysticks:
            sdl2.SDL_JoystickClose(joy)
        sdl2.SDL_Quit()

if __name__ == "__main__":
    main()