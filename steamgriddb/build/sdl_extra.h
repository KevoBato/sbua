/* Batocera patched SDL2 (board/batocera/patches/sdl2/sdl2_input_p003_extra_functions.patch) */
#pragma once
#include <SDL2/SDL_joystick.h>
#ifdef __cplusplus
extern "C" {
#endif
extern DECLSPEC const char *SDLCALL SDL_JoystickDevicePathById(int device_instance_id);
extern DECLSPEC int SDLCALL SDL_JoystickButtonEventCodeById(int device_instance_id, int button);
extern DECLSPEC int SDLCALL SDL_JoystickAxisEventCodeById(int device_instance_id, int axis);
extern DECLSPEC int SDLCALL SDL_JoystickHatEventCodeById(int device_instance_id, int hat);
#ifdef __cplusplus
}
#endif
