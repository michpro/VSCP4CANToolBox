r"""Register map of the CAN Touch Switch panel (self-contained snapshot).

The twin lives in VSCP4CANToolBox and must run without any firmware file:
the firmware is a separate project that is never vendored here. This module
therefore carries the `SystemRegisters` symbols as data, generated from
`src/common/system_registers.h` of the firmware checkout.

Drift: the header stays the authoritative source. When the firmware
checkout is available (`VSCP_FIRMWARE_ROOT` or the sibling `firmware/`
layout), `drift()` compares the snapshot with it and reports renamed,
moved or new symbols; the twin itself never reads the header to run.

Regenerate after a firmware register change::

    .venv\\Scripts\\python.exe tools/gen_panel_snapshot.py

Usage::

    from hil.profiles.touch_switch.registers import REG
    REG['PAGE0_FEEDBACK_TIMEOUT']            # 0x16
    REG['PAGE_GLOBAL'], REG['PAGE_BUTTON_1'] # 0x00, 0x01

@file registers.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import os
import re
from pathlib import Path

#: Snapshot of the SystemRegisters symbols (from system_registers.h).
#: Do not edit by hand: regenerate with tools/gen_panel_snapshot.py.
EMBEDDED: dict[str, int] = {

    'ALWAYS_OFF': 0x1, 'BTN_CTRL_BIT_DBL_CLICK_EN': 0x2, 'BTN_CTRL_BIT_ENABLE': 0x0, 'BTN_CTRL_BIT_LED_FEEDBACK': 0x1,
    'BTN_CTRL_BIT_LNG_CLICK_EN': 0x4, 'BTN_CTRL_BIT_REPEAT_EN': 0x5, 'BTN_CTRL_BIT_TPL_CLICK_EN': 0x3, 'BTN_EVT_CLICK_OFF': 0x5,
    'BTN_EVT_CLICK_ON': 0xD, 'BTN_EVT_DOUBLE_OFF': 0x15, 'BTN_EVT_DOUBLE_ON': 0x1D, 'BTN_EVT_LONG_OFF': 0x35,
    'BTN_EVT_LONG_ON': 0x3D, 'BTN_EVT_TRIPLE_OFF': 0x25, 'BTN_EVT_TRIPLE_ON': 0x2D, 'BTN_REG_CONTROL': 0x0,
    'BTN_REG_MODE': 0x1, 'COLOR_OFFSET_B': 0x2, 'COLOR_OFFSET_G': 0x1, 'COLOR_OFFSET_R': 0x0,
    'CONFIG_STRUCT_VERSION_CURRENT': 0x1, 'CONFIG_STRUCT_VERSION_EMPTY': 0xFF, 'CTRL_BIT_AUTO_DAY_NIGHT': 0x4, 'CTRL_BIT_GLOBAL_ERROR_EN': 0x0,
    'CTRL_BIT_LED_ERROR_EN': 0x1, 'CTRL_BIT_LOG_DIMMING': 0x7, 'CTRL_BIT_STANDALONE': 0x6, 'CTRL_BIT_SYNC_ON_BOOT': 0x5,
    'CTRL_BIT_TEMP_ALARM_EN': 0x2, 'CTRL_BIT_TEMP_UNIT': 0x3, 'DETACHED': 0x0, 'DISABLED': 0x0,
    'EVT_OFFSET_ARG_LSB': 0x5, 'EVT_OFFSET_ARG_MSB': 0x4, 'EVT_OFFSET_DUAL': 0x6, 'EVT_OFFSET_FEEDBACK': 0x7,
    'EVT_OFFSET_IDX': 0x3, 'EVT_OFFSET_SUBZONE': 0x2, 'EVT_OFFSET_TYPE': 0x0, 'EVT_OFFSET_ZONE': 0x1,
    'FOLLOW': 0x1, 'GENERIC_BUTTON': 0x1, 'OUT_REG_MODE': 0x2, 'OUT_REG_PULSE_TIME': 0x3,
    'PAGE0_CAN_BUS_OFF_COUNT': 0x8, 'PAGE0_CAN_REC': 0x7, 'PAGE0_CAN_TEC': 0x6, 'PAGE0_COLOR_CRIT_ERROR': 0x42,
    'PAGE0_COLOR_DOUBLE_ACK': 0x36, 'PAGE0_COLOR_IDLE_OFF': 0x30, 'PAGE0_COLOR_IDLE_ON': 0x33, 'PAGE0_COLOR_LONG_ACK': 0x3C,
    'PAGE0_COLOR_SYS_ACTION': 0x3F, 'PAGE0_COLOR_TRIPLE_ACK': 0x39, 'PAGE0_CONFIG_STRUCT_VERSION': 0x5, 'PAGE0_DAY_BRIGHTNESS': 0x10,
    'PAGE0_DEBOUNCE_TIME': 0x12, 'PAGE0_DOUBLE_CLICK_TIME': 0x13, 'PAGE0_FACTORY_STEP': 0xE, 'PAGE0_FACTORY_TEST_ENTRY': 0xF,
    'PAGE0_FEEDBACK_TIMEOUT': 0x16, 'PAGE0_GLOBAL_CONTROL': 0x2, 'PAGE0_HW_VARIANT': 0x9, 'PAGE0_LONG_CLICK_INT': 0x15,
    'PAGE0_LONG_CLICK_TIME': 0x14, 'PAGE0_NIGHT_BRIGHTNESS': 0x11, 'PAGE0_SHUTTER_COURSE_DOWN_LSB': 0x54, 'PAGE0_SHUTTER_COURSE_DOWN_MSB': 0x53,
    'PAGE0_SHUTTER_COURSE_UP_LSB': 0x52, 'PAGE0_SHUTTER_COURSE_UP_MSB': 0x51, 'PAGE0_SHUTTER_DEAD_TIME': 0x50, 'PAGE0_SHUTTER_PRESET_1': 0x55,
    'PAGE0_SHUTTER_PRESET_2': 0x56, 'PAGE0_SUBZONE': 0x1, 'PAGE0_TEMP_ALARM_LSB': 0x19, 'PAGE0_TEMP_ALARM_MSB': 0x18,
    'PAGE0_TEMP_CURRENT_LSB': 0x1F, 'PAGE0_TEMP_CURRENT_MSB': 0x1E, 'PAGE0_TEMP_HYSTERESIS': 0x1A, 'PAGE0_TEMP_REPORT_INT': 0x17,
    'PAGE0_ZONE': 0x0, 'PAGE_BUTTON_1': 0x1, 'PAGE_BUTTON_2': 0x2, 'PAGE_GLOBAL': 0x0,
    'PULSE': 0x3, 'SHUTTER': 0x4, 'SMART_TOGGLE': 0x0, 'SPECIFIC_CLICK': 0x2,
    'TOGGLE': 0x2,
}

#: Convenience alias used by the twin code.
REG: dict[str, int] = dict(EMBEDDED)

def _default_root() -> Path:
    """Firmware checkout root: env var, sibling firmware/ layout or cwd.

    Returns:
        Path: Candidate firmware checkout (drift() no-ops when absent).
    """
    env = os.environ.get("VSCP_FIRMWARE_ROOT")
    if env:
        return Path(env)
    toolbox_root = Path(__file__).resolve().parents[3]
    sibling = toolbox_root.parents[1] if 1 < len(toolbox_root.parents) \
        else Path(".")
    if (sibling / "src" / "common" / "system_registers.h").is_file():
        return sibling
    return Path(".")


DEFAULT_ROOT = _default_root()
HEADER = Path("src") / "common" / "system_registers.h"

_CONST = re.compile(
    r"constexpr\s+uint\d+_t\s+(\w+)\s*\{\s*(0x[0-9A-Fa-f]+|\d+)\s*\}")


def parse_header(path: str | Path) -> dict[str, int]:
    """All `constexpr` integer symbols of the header, by name.

    Args:
        path: Header file of the firmware checkout.

    Returns:
        dict: symbol name -> integer value.
    """
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    return {name: int(value, 0) for name, value in _CONST.findall(text)}


def drift(root: str | Path | None = None) -> dict[str, list[str]]:
    """Differences between the snapshot and the firmware header (if present).

    Args:
        root: Firmware checkout (default: VSCP_FIRMWARE_ROOT or DEFAULT_ROOT).

    Returns:
        dict: 'missing' (in the header, not here), 'stale' (different value),
        'extra' (here, no longer in the header). Empty lists when in sync;
        all lists empty when the checkout is absent (nothing to compare).
    """
    header = Path(root or DEFAULT_ROOT) / HEADER
    if not header.is_file():
        return {"missing": [], "stale": [], "extra": []}
    live = parse_header(header)
    return {
        "missing": sorted(set(live) - set(EMBEDDED)),
        "stale": sorted(n for n in live if n in EMBEDDED and live[n] != EMBEDDED[n]),
        "extra": sorted(set(EMBEDDED) - set(live)),
    }


def page_addr(name: str) -> tuple[int, int]:
    """(page, addr) of a page-0 register symbol.

    Args:
        name: Symbol of the SystemRegisters namespace (e.g. 'PAGE0_ZONE').

    Returns:
        tuple: (PAGE_GLOBAL, REG[name]).
    """
    return REG['PAGE_GLOBAL'], REG[name]
