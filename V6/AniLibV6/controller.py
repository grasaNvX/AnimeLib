"""Nintendo Switch Pro input through SDL2, without a Python dependency."""
from __future__ import annotations

import ctypes as C
from pathlib import Path
import sys
import time

from AniLibV6.config import UPDATES_DIR

# SDL_GameControllerButton and SDL_GameControllerAxis values.
_BUTTONS = {"A": 0, "B": 1, "X": 2, "Y": 3, "Minus": 4, "Plus": 6,
            "Left Stick": 7, "Right Stick": 8, "L": 9, "R": 10,
            "D-pad Up": 11, "D-pad Down": 12, "D-pad Left": 13, "D-pad Right": 14}
_TRIGGERS = {"ZL": 4, "ZR": 5}
BUTTON_NAMES = tuple(_BUTTONS) + tuple(_TRIGGERS)
ACTIONS = {
    "slower": ("Speed −0.1×", "ZL"),
    "faster": ("Speed +0.1×", "ZR"),
    "seek_back": ("Skip backward", "L"),
    "seek_forward": ("Skip forward", "R"),
    "play_pause": ("Play / Pause", "X"),
    "reset_speed": ("Reset speed to 1×", "A"),
    "previous": ("Previous episode", "D-pad Left"),
    "next": ("Next episode", "D-pad Right"),
    "volume_up": ("Volume up", "D-pad Up"),
    "volume_down": ("Volume down", "D-pad Down"),
}
DEFAULT_BINDINGS = {action: button for action, (_, button) in ACTIONS.items()}
REPEATABLE_ACTIONS = frozenset({
    "slower", "faster", "seek_back", "seek_forward", "volume_up", "volume_down",
})
REPEAT_DELAY_SECONDS = 0.420
REPEAT_INTERVAL_SECONDS = 0.150


def bindings_from_config(value) -> dict[str, str]:
    result = DEFAULT_BINDINGS.copy()
    if isinstance(value, dict):
        for action in ACTIONS:
            button = value.get(action)
            if button in BUTTON_NAMES:
                result[action] = button
    return result if len(set(result.values())) == len(result) else DEFAULT_BINDINGS.copy()


def rebind(bindings: dict[str, str], action: str, button: str) -> dict[str, str]:
    """Swap on conflicts so a button never runs two playback actions."""
    result = bindings.copy()
    old_button = result[action]
    for other in result:
        if result[other] == button:
            result[other] = old_button
            break
    result[action] = button
    return result


def skip_milliseconds(ui: dict) -> int:
    sec = ui.get("skip_seconds", 5)
    return int(sec) * 1000 if sec in (3, 5, 10) else 5000


class SwitchProInput:
    """One native Pro Controller; poll on the Qt main thread only."""
    _INIT_GAMECONTROLLER = 0x2000
    _SWITCH_PRO_TYPE = 5
    _NINTENDO_VID = 0x057E
    _SWITCH_PRO_PID = 0x2009

    def __init__(self) -> None:
        self.api = None
        self.pad = None
        self.attempted = False
        self._next_scan = 0.0
        self._held: set[str] = set()
        self._repeat_at: dict[str, float] = {}

    @property
    def connected(self) -> bool:
        return self.pad is not None

    def start(self) -> bool:
        if self.attempted:
            return self.api is not None
        self.attempted = True
        try:
            if sys.platform == "win32":
                relative = Path("vendor/sdl2/SDL2.dll")
                dll = Path(__file__).resolve().parent / relative
                if not dll.is_file():
                    # Older source-mode updaters only copied Python files to
                    # the checkout, but preserved assets in their OTA folder.
                    dll = UPDATES_DIR / "current" / "AniLibV6" / relative
                library = str(dll)
            elif sys.platform.startswith("linux"):
                library = "libSDL2-2.0.so.0"
            else:
                return False
            api = C.CDLL(library)
            signatures = {
                "SDL_SetHintWithPriority": (C.c_int, C.c_char_p, C.c_char_p, C.c_int),
                "SDL_InitSubSystem": (C.c_int, C.c_uint32),
                "SDL_QuitSubSystem": (None, C.c_uint32),
                "SDL_NumJoysticks": (C.c_int,),
                "SDL_IsGameController": (C.c_int, C.c_int),
                "SDL_GameControllerTypeForIndex": (C.c_int, C.c_int),
                "SDL_JoystickGetDeviceVendor": (C.c_uint16, C.c_int),
                "SDL_JoystickGetDeviceProduct": (C.c_uint16, C.c_int),
                "SDL_GameControllerOpen": (C.c_void_p, C.c_int),
                "SDL_GameControllerClose": (None, C.c_void_p),
                "SDL_GameControllerGetAttached": (C.c_int, C.c_void_p),
                "SDL_GameControllerUpdate": (None,),
                "SDL_GameControllerEventState": (C.c_int, C.c_int),
                "SDL_JoystickEventState": (C.c_int, C.c_int),
                "SDL_GameControllerGetButton": (C.c_uint8, C.c_void_p, C.c_int),
                "SDL_GameControllerGetAxis": (C.c_int16, C.c_void_p, C.c_int),
            }
            for name, (restype, *args) in signatures.items():
                func = getattr(api, name)
                func.restype, func.argtypes = restype, args
            # Qt owns the window. SDL must deliver input even without an SDL
            # window; the Qt player gates commands by real app focus separately.
            for hint in (b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS",
                         b"SDL_JOYSTICK_HIDAPI",
                         b"SDL_JOYSTICK_HIDAPI_SWITCH",
                         b"SDL_GAMECONTROLLER_USE_BUTTON_LABELS"):
                api.SDL_SetHintWithPriority(hint, b"1", 2)
            if api.SDL_InitSubSystem(self._INIT_GAMECONTROLLER) != 0:
                return False
            api.SDL_GameControllerEventState(0)
            api.SDL_JoystickEventState(0)
            self.api = api
            return True
        except (OSError, AttributeError):
            return False

    def close(self) -> None:
        if self.api is not None:
            if self.pad:
                self.api.SDL_GameControllerClose(self.pad)
            self.api.SDL_QuitSubSystem(self._INIT_GAMECONTROLLER)
        self.api, self.pad, self.attempted = None, None, False
        self._next_scan = 0.0
        self._held.clear()
        self._repeat_at.clear()

    def poll(self, *, dispatch: bool = True,
             repeat_buttons: frozenset[str] = frozenset()) -> tuple[str, ...]:
        api = self.api
        if api is None:
            return ()
        api.SDL_GameControllerUpdate()
        now = time.monotonic()
        if self.pad and not api.SDL_GameControllerGetAttached(self.pad):
            api.SDL_GameControllerClose(self.pad)
            self.pad = None
            self._held.clear()
            self._repeat_at.clear()
        just_connected = False
        if not self.pad and now >= self._next_scan:
            self._next_scan = now + 0.6
            for index in range(api.SDL_NumJoysticks()):
                is_switch = api.SDL_GameControllerTypeForIndex(index) == self._SWITCH_PRO_TYPE
                is_nintendo = (api.SDL_JoystickGetDeviceVendor(index) == self._NINTENDO_VID
                               and api.SDL_JoystickGetDeviceProduct(index) == self._SWITCH_PRO_PID)
                if (is_switch or is_nintendo) and api.SDL_IsGameController(index):
                    self.pad = api.SDL_GameControllerOpen(index)
                    if self.pad:
                        api.SDL_GameControllerUpdate()
                        just_connected = True
                        break
        if not self.pad:
            return ()
        pressed = {name for name, index in _BUTTONS.items()
                   if api.SDL_GameControllerGetButton(self.pad, index)}
        pressed.update(name for name, index in _TRIGGERS.items()
                       if api.SDL_GameControllerGetAxis(self.pad, index)
                       > (8000 if name in self._held else 16000))
        new = pressed - self._held
        self._held = pressed
        if not dispatch or just_connected:
            self._repeat_at.clear()
            return ()

        repeating = pressed & repeat_buttons
        for button in tuple(self._repeat_at):
            if button not in repeating:
                del self._repeat_at[button]
        for button in new & repeating:
            self._repeat_at[button] = now + REPEAT_DELAY_SECONDS

        due = {button for button, deadline in self._repeat_at.items() if now >= deadline}
        for button in due:
            # Drop missed repeats instead of jumping through several steps after a stall.
            self._repeat_at[button] = now + REPEAT_INTERVAL_SECONDS
        return tuple(button for button in BUTTON_NAMES if button in new or button in due)
