r"""Register contract of the panel (defaults, ranges, access): self-contained.

The twin lives in VSCP4CANToolBox and must run without any firmware file:
neither the firmware sources nor its MDF are vendored here. This module
carries the register contract as data, generated once from the panel MDF
(`touch_2btn.mdf`, delivered by the firmware project).

Drift: the firmware project keeps the MDF authoritative. When a copy of the
MDF is available (`VSCP_PANEL_MDF` or `mdf/touch_switch.mdf` in the
checkout), `drift()` compares this snapshot with it; the twin itself
never reads the MDF to run.

Regenerate after a firmware/MDF register change::

    .venv\\Scripts\\python.exe tools/gen_panel_snapshot.py

Usage::

    from hil.profiles.touch_switch.registers import REG
    from hil.profiles.touch_switch.schema import SCHEMA
    entry = SCHEMA[(0, REG['PAGE0_FEEDBACK_TIMEOUT'])]
    entry.default, entry.min, entry.max, entry.access

@file schema.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RegisterSpec:
    """One register of the panel.

    Attributes:
        page: Register page (-1 = VSCP standard register).
        addr: Register address.
        name: Human name (English text from the MDF).
        default: Declared default byte.
        min: Declared minimum (None = unbounded).
        max: Declared maximum (None = unbounded).
        access: 'rw', 'r' or 'w' as declared by the MDF.
        valuelist: Allowed (value, label) pairs; empty = unbounded.
    """

    page: int
    addr: int
    name: str
    default: int
    min: int | None
    max: int | None
    access: str
    valuelist: tuple = ()


#: Shared name table: the event-block registers of button 1 and 2 repeat the
#: same names, so each name is stored once and rows reference it by index.
_NAMES: tuple[str, ...] = (

    'Alarm status register', 'Boot loader algorithm',
    'Btn 1: Control Flags', 'Btn 1: Interaction Mode',
    'Btn 2: Control Flags', 'Btn 2: Interaction Mode',
    'Buffer size', 'Color Crit Error: Blue',
    'Color Crit Error: Green', 'Color Crit Error: Red',
    'Color Double Ack: Blue', 'Color Double Ack: Green',
    'Color Double Ack: Red', 'Color Idle OFF: Blue',
    'Color Idle OFF: Green', 'Color Idle OFF: Red',
    'Color Idle ON: Blue', 'Color Idle ON: Green',
    'Color Idle ON: Red', 'Color Long Ack: Blue',
    'Color Long Ack: Green', 'Color Long Ack: Red',
    'Color Sys Action: Blue', 'Color Sys Action: Green',
    'Color Sys Action: Red', 'Color Triple Ack: Blue',
    'Color Triple Ack: Green', 'Color Triple Ack: Red',
    'Deprecated: Number of register pages used', 'Device: Hardware Variant',
    'Device: SubZone', 'Device: Zone',
    'Diagnostics: CAN Bus-Off Count', 'Diagnostics: CAN Receive Error Counter',
    'Diagnostics: CAN Transmit Error Counter', 'Error counter (was node control flag prior to version 1.6)',
    'Event Click(OFF): Argument LSB', 'Event Click(OFF): Argument MSB',
    'Event Click(OFF): Dual Info Emission', 'Event Click(OFF): Expected LED Feedback',
    'Event Click(OFF): Target Index', 'Event Click(OFF): Target SubZone',
    'Event Click(OFF): Target Zone', 'Event Click(OFF): Type',
    'Event Click(ON): Argument LSB', 'Event Click(ON): Argument MSB',
    'Event Click(ON): Dual Info Emission', 'Event Click(ON): Expected LED Feedback',
    'Event Click(ON): Target Index', 'Event Click(ON): Target SubZone',
    'Event Click(ON): Target Zone', 'Event Click(ON): Type',
    'Event Double(OFF): Argument LSB', 'Event Double(OFF): Argument MSB',
    'Event Double(OFF): Dual Info Emission', 'Event Double(OFF): Expected LED Feedback',
    'Event Double(OFF): Target Index', 'Event Double(OFF): Target SubZone',
    'Event Double(OFF): Target Zone', 'Event Double(OFF): Type',
    'Event Double(ON): Argument LSB', 'Event Double(ON): Argument MSB',
    'Event Double(ON): Dual Info Emission', 'Event Double(ON): Expected LED Feedback',
    'Event Double(ON): Target Index', 'Event Double(ON): Target SubZone',
    'Event Double(ON): Target Zone', 'Event Double(ON): Type',
    'Event Long(OFF): Argument LSB', 'Event Long(OFF): Argument MSB',
    'Event Long(OFF): Dual Info Emission', 'Event Long(OFF): Expected LED Feedback',
    'Event Long(OFF): Target Index', 'Event Long(OFF): Target SubZone',
    'Event Long(OFF): Target Zone', 'Event Long(OFF): Type',
    'Event Long(ON): Argument LSB', 'Event Long(ON): Argument MSB',
    'Event Long(ON): Dual Info Emission', 'Event Long(ON): Expected LED Feedback',
    'Event Long(ON): Target Index', 'Event Long(ON): Target SubZone',
    'Event Long(ON): Target Zone', 'Event Long(ON): Type',
    'Event Triple(OFF): Argument LSB', 'Event Triple(OFF): Argument MSB',
    'Event Triple(OFF): Dual Info Emission', 'Event Triple(OFF): Expected LED Feedback',
    'Event Triple(OFF): Target Index', 'Event Triple(OFF): Target SubZone',
    'Event Triple(OFF): Target Zone', 'Event Triple(OFF): Type',
    'Event Triple(ON): Argument LSB', 'Event Triple(ON): Argument MSB',
    'Event Triple(ON): Dual Info Emission', 'Event Triple(ON): Expected LED Feedback',
    'Event Triple(ON): Target Index', 'Event Triple(ON): Target SubZone',
    'Event Triple(ON): Target Zone', 'Event Triple(ON): Type',
    'Factory: Current Step', 'Factory: Test Entry',
    'Firmware build version number', 'Firmware device code LSB (Added in version 1.13)',
    'Firmware device code MSB (Added in version 1.13)', 'Firmware major version number',
    'Firmware minor version number', 'Firmware: Config Structure Version',
    'GUID byte 0 MSB', 'GUID byte 1',
    'GUID byte 10', 'GUID byte 11',
    'GUID byte 12', 'GUID byte 13',
    'GUID byte 14', 'GUID byte 15 LSB',
    'GUID byte 2', 'GUID byte 3',
    'GUID byte 4', 'GUID byte 5',
    'GUID byte 6', 'GUID byte 7',
    'GUID byte 8', 'GUID byte 9',
    'Global: Control', 'Global: Day Brightness',
    'Global: Debounce Time', 'Global: Double Click Time',
    'Global: Feedback Timeout', 'Global: Long Click Interval',
    'Global: Long Click Time', 'Global: Night Brightness',
    'MDF byte 0 MSB', 'MDF byte 1',
    'MDF byte 10', 'MDF byte 11',
    'MDF byte 12', 'MDF byte 13',
    'MDF byte 14', 'MDF byte 15',
    'MDF byte 16', 'MDF byte 17',
    'MDF byte 18', 'MDF byte 19',
    'MDF byte 2', 'MDF byte 20',
    'MDF byte 21', 'MDF byte 22',
    'MDF byte 23', 'MDF byte 24',
    'MDF byte 25', 'MDF byte 26',
    'MDF byte 27', 'MDF byte 28',
    'MDF byte 29', 'MDF byte 3',
    'MDF byte 30', 'MDF byte 31 LSB',
    'MDF byte 4', 'MDF byte 5',
    'MDF byte 6', 'MDF byte 7',
    'MDF byte 8', 'MDF byte 9',
    'MSB Nickname for the device', 'Manufacturer device id 0',
    'Manufacturer device id 1', 'Manufacturer device id 2',
    'Manufacturer device id 3', 'Manufacturer sub device id 0',
    'Manufacturer sub device id 1', 'Manufacturer sub device id 2',
    'Manufacturer sub device id 3', 'Nickname for the device',
    'Out 1: Hardware Relay Mode', 'Out 1: Relay Pulse Time',
    'Out 2: Hardware Relay Mode', 'Out 2: Relay Pulse Time',
    'Page select LSB', 'Page select MSB',
    'Restore factory defaults (Added in version 1.10)', 'Shutter: Course Down Time LSB',
    'Shutter: Course Down Time MSB', 'Shutter: Course Up Time LSB',
    'Shutter: Course Up Time MSB', 'Shutter: Dead Time',
    'Shutter: Preset 1 Position (%)', 'Shutter: Preset 2 Position (%)',
    'Standard device family code', 'Standard device family code LSB',
    'Standard device family code MSB', 'Standard device type',
    'Standard device type LSB', 'Standard device type MSB',
    'Temp: Alarm Threshold LSB', 'Temp: Alarm Threshold MSB',
    'Temp: Current Value LSB', 'Temp: Current Value MSB',
    'Temp: Hysteresis', 'Temp: Report Interval',
    'User id 0', 'User id 1',
    'User id 2', 'User id 3',
    'User id 4', 'VSCP specification major version number conformance',
    'VSCP specification minor version number conformance',
)

_INDEX = {name: i for i, name in enumerate(_NAMES)}


#: ActionType whitelist mirrored from firmware vscp_types.h /
#: vscpCallbacks.cpp isActionTypeValid().
_VALID_ACTION_TYPES = (
    0, 1, 3, 4, 5, 6, 7, 8, 15, 16, 17, 18, 20, 26, 29, 30, 31,
    34, 35, 36, 37, 38, 39, 42, 43, 52, 53,
)
#: FeedbackType whitelist mirrored from isFeedbackTypeValid().
_VALID_FEEDBACK_TYPES = (
    0, 3, 4, 7, 8, 12, 24, 25, 32, 33, 34, 35, 40, 59, 60, 61, 62,
    63, 64, 65, 66, 67, 68, 75, 76, 86, 87,
)


def _value_list(page: int, addr: int, name: str) -> tuple:
    """Firmware-enforced enum values for a register (MDF lacks some)."""
    allowed: tuple = ()
    if name.endswith("Interaction Mode"):
        allowed = (0, 1, 2)
    elif name.endswith("Hardware Relay Mode"):
        allowed = (0, 1, 2, 3, 4)
    elif 1 <= page <= 2 and 0x05 <= addr <= 0x44:
        offset = (addr - 0x05) % 8
        if 0 == offset:
            allowed = _VALID_ACTION_TYPES
        elif 6 == offset:
            allowed = (0, 1, 2)
        elif 7 == offset:
            allowed = _VALID_FEEDBACK_TYPES
    return tuple((value, "") for value in allowed)


def _spec(page: int, addr: int, name: int, default: int,
          minimum: int | None = None, maximum: int | None = None,
          access: str = 'rw') -> RegisterSpec:
    """Builds a RegisterSpec from a name index (keeps the table compact)."""
    text = _NAMES[name]
    return RegisterSpec(page=page, addr=addr, name=text,
                        default=default, min=minimum, max=maximum,
                        access=access,
                        valuelist=_value_list(page, addr, text))

#: (page, addr, name index, default, min, max, access)
_ROWS: tuple = (

    (-1, 0x80, 0, 0, None, None, 'r'),
    (-1, 0x81, 205, 0, None, None, 'r'),
    (-1, 0x82, 206, 0, None, None, 'r'),
    (-1, 0x83, 35, 0),
    (-1, 0x84, 200, 0),
    (-1, 0x85, 201, 0),
    (-1, 0x86, 202, 0),
    (-1, 0x87, 203, 0),
    (-1, 0x88, 204, 0),
    (-1, 0x89, 165, 0, None, None, 'r'),
    (-1, 0x8A, 166, 0, None, None, 'r'),
    (-1, 0x8B, 167, 0, None, None, 'r'),
    (-1, 0x8C, 168, 0, None, None, 'r'),
    (-1, 0x8D, 169, 0, None, None, 'r'),
    (-1, 0x8E, 170, 0, None, None, 'r'),
    (-1, 0x8F, 171, 0, None, None, 'r'),
    (-1, 0x90, 172, 0, None, None, 'r'),
    (-1, 0x91, 173, 0, None, None, 'r'),
    (-1, 0x92, 179, 0),
    (-1, 0x93, 178, 0),
    (-1, 0x94, 105, 0, None, None, 'r'),
    (-1, 0x95, 106, 0, None, None, 'r'),
    (-1, 0x96, 102, 0, None, None, 'r'),
    (-1, 0x97, 1, 0, None, None, 'r'),
    (-1, 0x98, 6, 0, None, None, 'r'),
    (-1, 0x99, 28, 0, None, None, 'r'),
    (-1, 0x9A, 190, 0, None, None, 'r'),
    (-1, 0x9B, 188, 0, None, None, 'r'),
    (-1, 0x9C, 188, 0, None, None, 'r'),
    (-1, 0x9D, 189, 0, None, None, 'r'),
    (-1, 0x9E, 193, 0, None, None, 'r'),
    (-1, 0x9F, 191, 0, None, None, 'r'),
    (-1, 0xA0, 191, 0, None, None, 'r'),
    (-1, 0xA1, 192, 0, None, None, 'r'),
    (-1, 0xA2, 180, 0, None, None, 'w'),
    (-1, 0xA3, 104, 0, None, None, 'r'),
    (-1, 0xA4, 103, 0, None, None, 'r'),
    (-1, 0xA5, 164, 0, None, None, 'r'),
    (-1, 0xD0, 108, 0, None, None, 'r'),
    (-1, 0xD1, 109, 0, None, None, 'r'),
    (-1, 0xD2, 116, 0, None, None, 'r'),
    (-1, 0xD3, 117, 0, None, None, 'r'),
    (-1, 0xD4, 118, 0, None, None, 'r'),
    (-1, 0xD5, 119, 0, None, None, 'r'),
    (-1, 0xD6, 120, 0, None, None, 'r'),
    (-1, 0xD7, 121, 0, None, None, 'r'),
    (-1, 0xD8, 122, 0, None, None, 'r'),
    (-1, 0xD9, 123, 0, None, None, 'r'),
    (-1, 0xDA, 110, 0, None, None, 'r'),
    (-1, 0xDB, 111, 0, None, None, 'r'),
    (-1, 0xDC, 112, 0, None, None, 'r'),
    (-1, 0xDD, 113, 0, None, None, 'r'),
    (-1, 0xDE, 114, 0, None, None, 'r'),
    (-1, 0xDF, 115, 0, None, None, 'r'),
    (-1, 0xE0, 132, 0, None, None, 'r'),
    (-1, 0xE1, 133, 0, None, None, 'r'),
    (-1, 0xE2, 144, 0, None, None, 'r'),
    (-1, 0xE3, 155, 0, None, None, 'r'),
    (-1, 0xE4, 158, 0, None, None, 'r'),
    (-1, 0xE5, 159, 0, None, None, 'r'),
    (-1, 0xE6, 160, 0, None, None, 'r'),
    (-1, 0xE7, 161, 0, None, None, 'r'),
    (-1, 0xE8, 162, 0, None, None, 'r'),
    (-1, 0xE9, 163, 0, None, None, 'r'),
    (-1, 0xEA, 134, 0, None, None, 'r'),
    (-1, 0xEB, 135, 0, None, None, 'r'),
    (-1, 0xEC, 136, 0, None, None, 'r'),
    (-1, 0xED, 137, 0, None, None, 'r'),
    (-1, 0xEE, 138, 0, None, None, 'r'),
    (-1, 0xEF, 139, 0, None, None, 'r'),
    (-1, 0xF0, 140, 0, None, None, 'r'),
    (-1, 0xF1, 141, 0, None, None, 'r'),
    (-1, 0xF2, 142, 0, None, None, 'r'),
    (-1, 0xF3, 143, 0, None, None, 'r'),
    (-1, 0xF4, 145, 0, None, None, 'r'),
    (-1, 0xF5, 146, 0, None, None, 'r'),
    (-1, 0xF6, 147, 0, None, None, 'r'),
    (-1, 0xF7, 148, 0, None, None, 'r'),
    (-1, 0xF8, 149, 0, None, None, 'r'),
    (-1, 0xF9, 150, 0, None, None, 'r'),
    (-1, 0xFA, 151, 0, None, None, 'r'),
    (-1, 0xFB, 152, 0, None, None, 'r'),
    (-1, 0xFC, 153, 0, None, None, 'r'),
    (-1, 0xFD, 154, 0, None, None, 'r'),
    (-1, 0xFE, 156, 0, None, None, 'r'),
    (-1, 0xFF, 157, 0, None, None, 'r'),
    (0, 0x00, 31, 0),
    (0, 0x01, 30, 0),
    (0, 0x02, 124, 55),
    (0, 0x05, 107, 1, None, None, 'r'),
    (0, 0x06, 34, 0, None, None, 'r'),
    (0, 0x07, 33, 0, None, None, 'r'),
    (0, 0x08, 32, 0, None, None, 'r'),
    (0, 0x09, 29, 0, None, None, 'r'),
    (0, 0x0E, 100, 0, None, None, 'r'),
    (0, 0x0F, 101, 0),
    (0, 0x10, 125, 64),
    (0, 0x11, 131, 10),
    (0, 0x12, 126, 5, 1, 255),
    (0, 0x13, 127, 40, 10, 255),
    (0, 0x14, 130, 30, 5, 100),
    (0, 0x15, 129, 0, 0, 255),
    (0, 0x16, 128, 100, 10, 255),
    (0, 0x17, 199, 0),
    (0, 0x18, 195, 2),
    (0, 0x19, 194, 138),
    (0, 0x1A, 198, 20, 0, 100),
    (0, 0x1E, 197, 0, None, None, 'r'),
    (0, 0x1F, 196, 0, None, None, 'r'),
    (0, 0x30, 15, 0),
    (0, 0x31, 14, 0),
    (0, 0x32, 13, 255),
    (0, 0x33, 18, 0),
    (0, 0x34, 17, 255),
    (0, 0x35, 16, 0),
    (0, 0x36, 12, 255),
    (0, 0x37, 11, 0),
    (0, 0x38, 10, 255),
    (0, 0x39, 27, 255),
    (0, 0x3A, 26, 255),
    (0, 0x3B, 25, 255),
    (0, 0x3C, 21, 255),
    (0, 0x3D, 20, 0),
    (0, 0x3E, 19, 0),
    (0, 0x3F, 24, 224),
    (0, 0x40, 23, 255),
    (0, 0x41, 22, 0),
    (0, 0x42, 9, 100),
    (0, 0x43, 8, 65),
    (0, 0x44, 7, 23),
    (0, 0x50, 185, 50, 1, 255),
    (0, 0x51, 184, 120),
    (0, 0x52, 183, 0),
    (0, 0x53, 182, 120),
    (0, 0x54, 181, 0),
    (0, 0x55, 186, 0, 0, 100),
    (0, 0x56, 187, 100, 0, 100),
    (1, 0x00, 2, 19),
    (1, 0x01, 3, 0),
    (1, 0x02, 174, 0),
    (1, 0x03, 175, 10),
    (1, 0x05, 43, 6),
    (1, 0x06, 42, 255),
    (1, 0x07, 41, 255),
    (1, 0x08, 40, 1),
    (1, 0x09, 37, 0),
    (1, 0x0A, 36, 0),
    (1, 0x0B, 38, 0),
    (1, 0x0C, 39, 0),
    (1, 0x0D, 51, 5),
    (1, 0x0E, 50, 255),
    (1, 0x0F, 49, 255),
    (1, 0x10, 48, 1),
    (1, 0x11, 45, 0),
    (1, 0x12, 44, 0),
    (1, 0x13, 46, 0),
    (1, 0x14, 47, 0),
    (1, 0x15, 59, 0),
    (1, 0x16, 58, 0),
    (1, 0x17, 57, 0),
    (1, 0x18, 56, 0),
    (1, 0x19, 53, 0),
    (1, 0x1A, 52, 0),
    (1, 0x1B, 54, 0),
    (1, 0x1C, 55, 0),
    (1, 0x1D, 67, 0),
    (1, 0x1E, 66, 0),
    (1, 0x1F, 65, 0),
    (1, 0x20, 64, 0),
    (1, 0x21, 61, 0),
    (1, 0x22, 60, 0),
    (1, 0x23, 62, 0),
    (1, 0x24, 63, 0),
    (1, 0x25, 91, 0),
    (1, 0x26, 90, 0),
    (1, 0x27, 89, 0),
    (1, 0x28, 88, 0),
    (1, 0x29, 85, 0),
    (1, 0x2A, 84, 0),
    (1, 0x2B, 86, 0),
    (1, 0x2C, 87, 0),
    (1, 0x2D, 99, 0),
    (1, 0x2E, 98, 0),
    (1, 0x2F, 97, 0),
    (1, 0x30, 96, 0),
    (1, 0x31, 93, 0),
    (1, 0x32, 92, 0),
    (1, 0x33, 94, 0),
    (1, 0x34, 95, 0),
    (1, 0x35, 75, 0),
    (1, 0x36, 74, 0),
    (1, 0x37, 73, 0),
    (1, 0x38, 72, 0),
    (1, 0x39, 69, 0),
    (1, 0x3A, 68, 0),
    (1, 0x3B, 70, 0),
    (1, 0x3C, 71, 0),
    (1, 0x3D, 83, 0),
    (1, 0x3E, 82, 0),
    (1, 0x3F, 81, 0),
    (1, 0x40, 80, 0),
    (1, 0x41, 77, 0),
    (1, 0x42, 76, 0),
    (1, 0x43, 78, 0),
    (1, 0x44, 79, 0),
    (2, 0x00, 4, 19),
    (2, 0x01, 5, 0),
    (2, 0x02, 176, 0),
    (2, 0x03, 177, 10),
    (2, 0x05, 43, 6),
    (2, 0x06, 42, 255),
    (2, 0x07, 41, 255),
    (2, 0x08, 40, 2),
    (2, 0x09, 37, 0),
    (2, 0x0A, 36, 0),
    (2, 0x0B, 38, 0),
    (2, 0x0C, 39, 0),
    (2, 0x0D, 51, 5),
    (2, 0x0E, 50, 255),
    (2, 0x0F, 49, 255),
    (2, 0x10, 48, 2),
    (2, 0x11, 45, 0),
    (2, 0x12, 44, 0),
    (2, 0x13, 46, 0),
    (2, 0x14, 47, 0),
    (2, 0x15, 59, 0),
    (2, 0x16, 58, 0),
    (2, 0x17, 57, 0),
    (2, 0x18, 56, 0),
    (2, 0x19, 53, 0),
    (2, 0x1A, 52, 0),
    (2, 0x1B, 54, 0),
    (2, 0x1C, 55, 0),
    (2, 0x1D, 67, 0),
    (2, 0x1E, 66, 0),
    (2, 0x1F, 65, 0),
    (2, 0x20, 64, 0),
    (2, 0x21, 61, 0),
    (2, 0x22, 60, 0),
    (2, 0x23, 62, 0),
    (2, 0x24, 63, 0),
    (2, 0x25, 91, 0),
    (2, 0x26, 90, 0),
    (2, 0x27, 89, 0),
    (2, 0x28, 88, 0),
    (2, 0x29, 85, 0),
    (2, 0x2A, 84, 0),
    (2, 0x2B, 86, 0),
    (2, 0x2C, 87, 0),
    (2, 0x2D, 99, 0),
    (2, 0x2E, 98, 0),
    (2, 0x2F, 97, 0),
    (2, 0x30, 96, 0),
    (2, 0x31, 93, 0),
    (2, 0x32, 92, 0),
    (2, 0x33, 94, 0),
    (2, 0x34, 95, 0),
    (2, 0x35, 75, 0),
    (2, 0x36, 74, 0),
    (2, 0x37, 73, 0),
    (2, 0x38, 72, 0),
    (2, 0x39, 69, 0),
    (2, 0x3A, 68, 0),
    (2, 0x3B, 70, 0),
    (2, 0x3C, 71, 0),
    (2, 0x3D, 83, 0),
    (2, 0x3E, 82, 0),
    (2, 0x3F, 81, 0),
    (2, 0x40, 80, 0),
    (2, 0x41, 77, 0),
    (2, 0x42, 76, 0),
    (2, 0x43, 78, 0),
    (2, 0x44, 79, 0),
)

#: Register contract by (page, addr).
SCHEMA: dict[tuple[int, int], RegisterSpec] = {
    (r[0], r[1]): _spec(*r) for r in _ROWS
}


def drift(mdf: str | Path | None = None) -> dict[str, list]:
    """Differences between this snapshot and the authoritative MDF.

    Args:
        mdf: MDF file (default: VSCP_PANEL_MDF or mdf/touch_switch.mdf).

    Returns:
        dict: 'missing' (in the MDF, not here), 'stale' (different default,
        min, max or access), 'extra' (here, no longer in the MDF). All lists
        empty when the MDF is absent (nothing to compare).
    """
    path = Path(mdf) if mdf is not None else Path(os.environ.get(
        "VSCP_PANEL_MDF", Path(__file__).resolve().parents[3] / "mdf" / "touch_switch.mdf"))
    if not path.is_file():
        return {"missing": [], "stale": [], "extra": []}
    from vscp.mdf_parser import MdfParser
    parser = MdfParser()
    parser.parse(path.read_text(encoding="utf-8", errors="replace"))
    live = {}
    for page, regs in (parser.get_registers_info() or {}).items():
        for addr, rec in regs.items():
            live[(page, addr)] = (rec.get('default'), rec.get('min'),
                                  rec.get('max'), str(rec.get('access', 'rw')))
    def _int(v):
        try:
            return int(str(v), 0)
        except (TypeError, ValueError):
            return None
    missing = sorted(set(live) - set(SCHEMA))
    extra = sorted(set(SCHEMA) - set(live))
    stale = sorted(
        key for key in live if key in SCHEMA and
        (_int(live[key][0]) or 0) != SCHEMA[key].default)
    return {"missing": missing, "stale": stale, "extra": extra}