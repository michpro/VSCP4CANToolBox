"""Temperature alarm with hysteresis (stage 7).

Mirrors firmware task_temperature.cpp:
- threshold from PAGE0_TEMP_ALARM_MSB/LSB (0.1 C units, signed int16),
- hysteresis from PAGE0_TEMP_HYSTERESIS (0.1 C): the alarm clears only
  when the temperature drops below threshold - hysteresis,
- TEMP_ALARM_EN (0x02 bit 2) gates the bus telegram, not the local latch,
- the active bit is mirrored to the system alarm mask (register 0x80).

@file temperature_alarm.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations


class TemperatureAlarm:
    """Alarm latch for one temperature reading stream."""

    def __init__(self) -> None:
        """Starts with no active alarm."""
        self.active: bool = False

    def update(self, temp_tenths: int, threshold_tenths: int,
               hysteresis_tenths: int, enabled: bool) -> str | None:
        """
        Evaluates one reading (firmware main loop).

        Args:
            temp_tenths: Current temperature in 0.1 C units.
            threshold_tenths: Alarm threshold in 0.1 C units.
            hysteresis_tenths: Hysteresis in 0.1 C units.
            enabled: True when the alarm telegram is enabled (bit 2).

        Returns:
            str | None: 'alarm' on an alarm transition, 'clear' on a clear
            transition, None when the state did not change. The latch
            changes even when the telegram is disabled.
        """
        result = None
        if not self.active:
            if threshold_tenths <= temp_tenths:
                self.active = True
                result = 'alarm' if enabled else None
        else:
            if (threshold_tenths - hysteresis_tenths) >= temp_tenths:
                self.active = False
                result = 'clear' if enabled else None
        return result

    def mask(self) -> int:
        """Alarm mask contribution (firmware SystemAlarms::TEMP_HIGH)."""
        return (1 << 0) if self.active else 0
