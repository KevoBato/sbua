from __future__ import annotations

import importlib.util
from typing import TYPE_CHECKING

from ... import Command
from ..Generator import Generator

if TYPE_CHECKING:
    from ...types import HotkeysContext

_ADDON = '/userdata/system/add-ons/eglantine'


def switch2_config():
    """The add-on's eglantine_config.py, shared with the batocera-launch
    emulators (Batocera 44 and later)."""
    spec = importlib.util.spec_from_file_location('eglantine_config', f'{_ADDON}/eglantine_config.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# configgen generators for the Switch 2 emulators (Batocera 43 and earlier).
# Before the game starts, they write the emulator's qt-config.ini from what
# Batocera resolved: the options chosen in ES, the players' controllers and
# the saves folder (/userdata/saves/switch2). eglantine-launch.sh then starts
# the emulator with the game's exefs/main inside its .sw2 folder and logs to
# /userdata/system/logs/eglantine.log
class Switch2Generator(Generator):
    switch2_emulator = 'eglantine'

    def getHotkeysContext(self) -> HotkeysContext:
        return {
            "name": self.switch2_emulator,
            "keys": { "exit": ["KEY_LEFTALT", "KEY_F4"] }
        }

    def generate(self, system, rom, playersControllers, metadata, guns, wheels, gameResolution):
        emulator, env = switch2_config().configure(self.switch2_emulator, system.config, playersControllers, rom)
        return Command.Command(array=[f'{_ADDON}/eglantine-launch.sh', emulator, str(rom)], env=env)


class EglantineGenerator(Switch2Generator):
    switch2_emulator = 'eglantine'
