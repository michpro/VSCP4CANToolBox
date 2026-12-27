"""
HIL VSCP Class 1 CONTROL type-name registry (TEST ONLY).

Single shared mapping between numeric CONTROL type ids and the names
used by Device.handle_control() dispatch. Keeping it in hil/virtual lets
generic modules and product launchers share one protocol vocabulary.

@file control_names.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

#: CONTROL type id -> name used by Device.handle_control().
CONTROL_NAMES: dict[int, str] = {
    5: "TURNON",
    6: "TURNOFF",
    8: "STOP",
    20: "DIM_LAMPS",
    26: "SYNC",
    30: "TIMED_PULSE_ON",
    31: "TIMED_PULSE_OFF",
    34: "SHUTTER_UP",
    35: "SHUTTER_DOWN",
    38: "SHUTTER_MIDDLE",
    39: "SHUTTER_PRESET",
}

#: CONTROL name -> numeric type id.
CONTROL_TYPES: dict[str, int] = {
    name: type_id for type_id, name in CONTROL_NAMES.items()
}
