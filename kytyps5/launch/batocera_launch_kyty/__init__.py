from __future__ import annotations

import json

from batocera_common.dataclasses import cached_dataclass, cached_property
from batocera_launch import Command, Emulator, HotkeysContext


def es_options(config) -> str:
    """The game's kyty_* options from EmulationStation (es_features_ps5.cfg),
    as JSON for kyty-args.py, which puts them in place of the same settings
    from Kyty's launcher window."""
    options = {}
    for key in sorted(config):
        if isinstance(key, str) and key.startswith('kyty_'):
            value = str(config.get_str(key) or '').strip()
            if value:
                options[key] = value
    return json.dumps(options)


# batocera-launch emulator for KytyPS5 (Batocera 44 and later, which have no
# configgen). kytyps5.sh registers it as the "kyty" entry point.
# Kyty gives its players the controllers in the order they were plugged in;
# needs_sdl_game_controller_config gives it EmulationStation's mapping of
# each one (SDL_GAMECONTROLLERCONFIG). SDL's HIDAPI drivers stay on: Kyty
# needs them for the DualSense's haptics and lightbar.
@cached_dataclass
class Kyty(Emulator):
    needs_sdl_game_controller_config = True

    @cached_property
    def hotkeygen_context(self) -> HotkeysContext:
        return {
            'name': 'kyty',
            'keys': {'exit': ['KEY_LEFTALT', 'KEY_F4']},
        }

    async def configure(self) -> Command:
        # kyty.sh finds the X display, resolves game folders to their eboot.bin
        # and logs to /userdata/system/logs/kyty.log
        return Command(
            ['/userdata/system/add-ons/kytyps5/kyty.sh', self.rom],
            env={'KYTY_ES_OPTIONS': es_options(self.config)},
        )
