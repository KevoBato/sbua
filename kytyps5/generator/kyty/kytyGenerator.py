from __future__ import annotations

import json
from typing import TYPE_CHECKING

from ... import Command
from ...controller import generate_sdl_game_controller_config
from ..Generator import Generator

if TYPE_CHECKING:
    from ...types import HotkeysContext


def es_options(config) -> str:
    """The game's kyty_* options from EmulationStation (es_features_ps5.cfg),
    as JSON for kyty-args.py, which puts them in place of the same settings
    from Kyty's launcher window."""
    options = {}
    for key in sorted(config):
        if isinstance(key, str) and key.startswith('kyty_'):
            value = str(config.get(key, '') or '').strip()
            if value:
                options[key] = value
    return json.dumps(options)


# configgen generator for KytyPS5 (Batocera 43 and earlier; 44 and later use
# the batocera-launch emulator in launch/). Kyty gives its players the
# controllers in the order they were plugged in; SDL_GAMECONTROLLERCONFIG
# gives it EmulationStation's mapping of each one. SDL's HIDAPI drivers stay
# on: Kyty needs them for the DualSense's haptics and lightbar.
class KytyGenerator(Generator):

    def getHotkeysContext(self) -> HotkeysContext:
        return {
            "name": "kyty",
            "keys": { "exit": ["KEY_LEFTALT", "KEY_F4"] }
        }

    def generate(self, system, rom, playersControllers, metadata, guns, wheels, gameResolution):
        # kyty.sh finds the X display, resolves game folders to their eboot.bin
        # and logs to /userdata/system/logs/kyty.log
        commandArray = ['/userdata/system/add-ons/kytyps5/kyty.sh', str(rom)]

        return Command.Command(array=commandArray, env={
            'KYTY_ES_OPTIONS': es_options(system.config),
            'SDL_GAMECONTROLLERCONFIG': generate_sdl_game_controller_config(playersControllers),
        })
