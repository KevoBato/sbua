from __future__ import annotations

from ..eglantine.eglantineGenerator import Switch2Generator


# configgen generator for Orchid: the Switch 2 add-on's shared generator
# (eglantine/eglantineGenerator.py) with Orchid as the emulator
class OrchidGenerator(Switch2Generator):
    switch2_emulator = 'orchid'
