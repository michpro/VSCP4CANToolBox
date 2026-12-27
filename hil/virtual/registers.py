"""
HIL virtual register map — device configuration via extended-page (TEST ONLY).

Page 0 (global): device type, edge mode, ramp, course, pulse defaults.
Page 1 (channel 1): per-channel overrides (dimmer level, shutter presets,
relay pulse). Mirrors the panel's system_registers.h layout philosophy:
global defaults + per-channel values.

@file registers.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations


class Map:
    """Name -> (page, addr, default) for virtual devices."""

    # Page 0 — global device config
    DEVICE_TYPE = (0, 0x00, 0x00)      # 1=dimmer, 2=shutter, 3=relay
    EDGE_MODE = (0, 0x01, 0x01)        # 0=leading, 1=trailing (dimmer)
    RAMP_100MS = (0, 0x02, 15)         # full 0-100 ramp in 100 ms units
    COURSE_S = (0, 0x03, 20)           # shutter full travel in seconds
    PULSE_100MS = (0, 0x04, 10)        # relay default pulse in 100 ms units
    PRESET_1 = (0, 0x05, 0)            # shutter preset 1 (%)
    PRESET_2 = (0, 0x06, 100)          # shutter preset 2 (%)

    # Page 1 — channel live values (read-only-ish, written by behavior)
    CH_LEVEL = (1, 0x00, 0)            # dimmer level / shutter % / relay 0-1
    CH_TARGET = (1, 0x01, 0)           # motion target

    @classmethod
    def all_defaults(cls) -> dict[tuple[int, int], int]:
        """
        Returns {(page, addr): default} for factory init.

        Returns:
            dict: Default register values.
        """
        out: dict[tuple[int, int], int] = {}
        for name in dir(cls):
            if name.isupper():
                page, addr, default = getattr(cls, name)
                out[(page, addr)] = default
        return out

    @classmethod
    def names(cls) -> list[str]:
        """
        Returns all register names.

        Returns:
            list: Uppercase attribute names.
        """
        return [n for n in dir(cls) if n.isupper()]
