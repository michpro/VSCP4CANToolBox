"""
HIL virtual analog input (TEST ONLY).

Simulates a measurement sensor (temperature, voltage, current): value set
from code/scenario, reported as Class 10 MEASUREMENT on change beyond
hysteresis or on poll interval expiry.

CONTROL in: none (read-only from the bus side).
MEASUREMENT out: class 10, type per kind (e.g. 6 = TEMPERATURE),
payload [index, zone, sub, data...] per VSCP measurement coding.

@file analog_input.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from hil.virtual.device import Device, Event


class AnalogInput(Device):
    """
    Virtual analog sensor with hysteresis + interval reporting.

    Value changes come from set_value() (scenario, profile curve, noise).
    A MEASUREMENT frame goes out when |value - last_sent| >= hysteresis
    or poll_interval_s elapsed since the last report.
    """

    handled_types = frozenset()

    def __init__(self, kind: int = 6, zone: int = 0, subzone: int = 0,
                 index: int = 0, hysteresis: float = 0.5,
                 poll_interval_s: float = 60.0) -> None:
        """
        Initializes the sensor (no report until first set_value).

        Args:
            kind: Class-10 type id (6 = TEMPERATURE, 1 = COUNT...).
            zone: Zone byte reported in payload.
            subzone: Subzone byte reported in payload.
            index: Channel index byte reported in payload.
            hysteresis: Min change triggering a report.
            poll_interval_s: Max silence between reports.
        """
        super().__init__()
        self.kind = kind
        self.zone = zone
        self.subzone = subzone
        self.index = index
        self.hysteresis = hysteresis
        self.poll_interval_s = poll_interval_s
        self.value: float | None = None
        self._last_sent: float | None = None
        self._last_time: float | None = None

    def set_value(self, value: float, now: float) -> None:
        """
        Sets the sensed value (drives future reports on tick).

        Args:
            value: New sensor reading.
            now: time.monotonic() timestamp.
        """
        self.value = value
        if self._last_time is None:
            self._last_time = now

    def _encode(self, value: float) -> list[int]:
        """
        Encodes a float as VSCP normalized integer (x100, big-endian).

        Args:
            value: Reading to encode.

        Returns:
            list: [index, zone, sub, hi, lo] payload bytes.
        """
        raw = int(round(value * 100)) & 0xFFFF
        return [self.index, self.zone, self.subzone,
                (raw >> 8) & 0xFF, raw & 0xFF]

    def tick(self, now: float) -> list[Event]:
        """
        Emits MEASUREMENT on hysteresis breach or poll expiry.

        Args:
            now: time.monotonic() timestamp.

        Returns:
            list: [MEASUREMENT event] or [].
        """
        if self.value is None:
            return []
        if self._last_sent is None:
            self._last_sent = self.value
            self._last_time = now
            return [Event(10, self.kind, self._encode(self.value))]
        if abs(self.value - self._last_sent) >= self.hysteresis:
            self._last_sent = self.value
            self._last_time = now
            return [Event(10, self.kind, self._encode(self.value))]
        if self._last_time is not None and \
                now - self._last_time >= self.poll_interval_s:
            self._last_time = now
            return [Event(10, self.kind, self._encode(self.value))]
        return []

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot.

        Returns:
            dict: {value, kind, zone, subzone, index}.
        """
        return {"value": self.value, "kind": self.kind,
                "zone": self.zone, "subzone": self.subzone,
                "index": self.index}
