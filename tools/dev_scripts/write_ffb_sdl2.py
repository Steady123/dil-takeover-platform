import time

import sdl2

SDL2_DEVICE_INDEX = 1


def main():
    print("--- Fanatec Native Hardware Spring Test & Diagnostic ---")

    if sdl2.SDL_Init(sdl2.SDL_INIT_JOYSTICK | sdl2.SDL_INIT_HAPTIC) != 0:
        return
        
    joystick = sdl2.SDL_JoystickOpen(SDL2_DEVICE_INDEX) 
    haptic = sdl2.SDL_HapticOpenFromJoystick(joystick)

    if not haptic:
        print("Failed to open haptic device.")
        return

    # --- DIAGNOSTIC: Ask the wheel what it actually supports ---
    supported = sdl2.SDL_HapticQuery(haptic)
    
    print("\n--- Hardware Support Check ---")
    print(f"Constant Force Supported: {'YES' if (supported & sdl2.SDL_HAPTIC_CONSTANT) else 'NO'}")
    print(f"Sine Wave Supported:      {'YES' if (supported & sdl2.SDL_HAPTIC_SINE) else 'NO'}")
    print(f"Hardware Spring Supported:{'YES' if (supported & sdl2.SDL_HAPTIC_SPRING) else 'NO'}")
    print(f"Hardware Damper Supported:{'YES' if (supported & sdl2.SDL_HAPTIC_DAMPER) else 'NO'}")
    print("------------------------------\n")

    if not (supported & sdl2.SDL_HAPTIC_SPRING):
        print("Mystery solved: Your Fanatec driver does not allow SDL2 to use Hardware Springs!")
        print("This is completely normal for high-end sim racing gear.")
        # We will still try to create it below just in case, but it will likely fail.

    # Create the Spring Effect
    effect = sdl2.SDL_HapticEffect()
    effect.type = sdl2.SDL_HAPTIC_SPRING
    
    # THE MISSING PIECE: We still have to define the cartesian direction!
    effect.condition.direction.type = sdl2.SDL_HAPTIC_CARTESIAN
    effect.condition.direction.dir[0] = 1
    
    effect.condition.length = sdl2.SDL_HAPTIC_INFINITY
    
    effect.condition.right_coeff[0] = 10000 
    effect.condition.left_coeff[0] = 10000
    effect.condition.right_sat[0] = 20000 
    effect.condition.left_sat[0] = 20000
    effect.condition.center[0] = 0
    effect.condition.deadband[0] = 0 

    effect_id = sdl2.SDL_HapticNewEffect(haptic, effect)
    if effect_id < 0:
        print(f"Failed to create Spring effect: {sdl2.SDL_GetError()}")
        sdl2.SDL_HapticClose(haptic)
        sdl2.SDL_JoystickClose(joystick)
        sdl2.SDL_Quit()
        return

    print("Hardware Spring is ACTIVE! Turn the wheel.")
    print("Press Ctrl+C to stop.")

    sdl2.SDL_HapticRunEffect(haptic, effect_id, 1)

    try:
        while True:
            time.sleep(1)
            
    except KeyboardInterrupt:
        print("\nReleasing spring...")
    finally:
        sdl2.SDL_HapticStopAll(haptic)
        sdl2.SDL_HapticClose(haptic)
        sdl2.SDL_JoystickClose(joystick)
        sdl2.SDL_Quit()

if __name__ == "__main__":
    main()
