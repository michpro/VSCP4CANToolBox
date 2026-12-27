"""Alarm state of the panel (mirrors AlarmManager, vscpCallbacks.cpp).

A small bitmask of active system alarms, mirrored to VSCP standard
register 0x80. Bit values come from SystemRegisters::SystemAlarms:

    TEMP_HIGH      1 << 0   temperature above the alarm threshold
    WATCHDOG       1 << 1   last reset was a watchdog reset
    ...            (CAN init fault, EEPROM fault, ...)

The firmware keeps a RAM copy because the VSCP core clears its own
register on a network read; the twin does the same.

@file alarm_manager.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations


class AlarmManager:
    """Active alarm bits, settable and clearable by mask."""

    TEMP_HIGH = 1 << 0
    WATCHDOG = 1 << 1
    EEPROM_FAULT = 1 << 2
    CAN_INIT_FAULT = 1 << 3

    def __init__(self) -> None:
        """Starts with no active alarm (fresh boot / reset)."""
        self._active: int = 0

    def update(self, mask: int, active: bool) -> int:
        """
        Sets or clears the bits of mask (firmware AlarmManager::update).

        Args:
            mask: Alarm bit(s), e.g. AlarmManager.TEMP_HIGH.
            active: True sets them, False clears them.

        Returns:
            int: The new active mask.
        """
        if True is active:
            self._active |= mask & 0xFF
        else:
            self._active &= ~mask & 0xFF
        return self._active

    def reset(self) -> None:
        """Clears every alarm (idempotent init, like the firmware)."""
        self._active = 0

    def get_active(self) -> int:
        """Current active alarm mask (VSCP standard register 0x80)."""
        return self._active
