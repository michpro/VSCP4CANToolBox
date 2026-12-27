"""
HIL virtual measurement sensor (TEST ONLY).

Emits Class 10 / 65 MEASUREMENT frames with a normalized-integer payload
so the ToolBox unit selector can be exercised without hardware.

@file measurement_sensor.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import struct

from hil.virtual.device import Device, Event


class MeasurementSensor(Device):
    """Virtual measurement source, class 10 or 65 (see event_class)."""

    handled_types = frozenset()

    def __init__(self, kind: int = 6, unit: int = 1,
                 index: int = 0,
                 hysteresis: float = 0.5,
                 poll_interval_s: float = 60.0,
                 event_class: int = 10,
                 device_index: int = 0,
                 zone: int = 0,
                 subzone: int = 0) -> None:
        """Stores the sensor config (no report until first set_value).

        Args:
            kind: Type id (6 = TEMPERATURE, ...; same in class 65).
            unit: Unit id in coding byte bits 3-4 (0-3).
            index: Sensor index 0-7 (class 10 only).
            hysteresis: Min change triggering a report.
            poll_interval_s: Max silence between reports.
            event_class: 10 = MEASUREMENT, 65 = MEASUREZONE.
            device_index: Class-65 payload byte 0.
            zone: Class-65 payload byte 1 (255 = all zones).
            subzone: Class-65 payload byte 2.
        """
        super().__init__()
        self.kind = kind
        self.unit = unit & 0x03
        self.index = index & 0x07
        self.event_class = event_class
        self.device_index = device_index & 0xFF
        self.zone = zone & 0xFF
        self.subzone = subzone & 0xFF
        self.hysteresis = hysteresis
        self.poll_interval_s = poll_interval_s
        self.value: float | None = None
        self._last_sent: float | None = None
        self._last_time: float | None = None
        #: Optional temperature alarm (hil.virtual.temperature_alarm):
        #: when set, tick() also reports 'alarm'/'clear' transitions.
        self.alarm = None
        #: Threshold and hysteresis in 0.1 C units (from the registers).
        self.alarm_threshold = 0
        self.alarm_hysteresis = 0
        #: Whether the alarm telegram is enabled (0x02 bit 2).
        self.alarm_enabled = False

    def measurement_report(self, sensor: int, zone: int,
                            subzone: int) -> list[Event]:
        """
        Immediate report for CONTROL 24 (same payload as the cyclic one).

        Args:
            sensor: Requested sensor index (0 = all, 1 = first sensor).
            zone: Requested zone (0xFF = any).
            subzone: Requested subzone (0xFF = any).

        Returns:
            list: [INFORMATION] when the request matches, else [].
        """
        result = []
        zone_ok = 0xFF == zone or zone == self.zone
        sub_ok = 0xFF == subzone or subzone == self.subzone
        index_ok = 0 == sensor or (0 < sensor and sensor == self.index + 1)
        if zone_ok and sub_ok and index_ok and self.value is not None:
            data = ([self.device_index, self.zone, self.subzone]
                    if 65 == self.event_class else [])
            data += self._encode(self.value)
            result = [Event(self.event_class, self.kind, data)]
        return result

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
        """Encodes value as coding byte + normalized int (exp -2).

        Class 65 prefixes the payload with [device_index, zone, subzone];
        7 bytes total, fits CAN.

        Args:
            value: Engineering value (clamped to the 16-bit mantissa).

        Returns:
            list: Payload bytes.
        """
        coding = 0x80 | (self.unit << 3) | self.index
        mantissa = int(round(value * 100))
        packed = struct.pack('>h', max(-32768, min(32767, mantissa)))
        payload = [coding, 0x82, packed[0], packed[1]]
        if 65 == self.event_class:
            payload = [self.device_index, self.zone, self.subzone] + payload
        return payload

    def tick(self, now: float) -> list[Event]:
        """Emits on hysteresis breach or poll expiry.

        With an alarm attached (temperature), the alarm latch is updated
        on every reading and an alarm/clear transition emits the panel's
        CLASS1 alarm frame: type 2 ALARM / type 13 RESET, high priority,
        payload [active mask, zone, subzone].

        Args:
            now: time.monotonic() timestamp.

        Returns:
            list: [measurement event] or [].
        """
        if self.value is None:
            return []
        out: list[Event] = []
        if self.alarm is not None:
            transition = self.alarm.update(
                int(round(self.value * 10)), self.alarm_threshold,
                self.alarm_hysteresis, self.alarm_enabled)
            if transition == 'alarm':
                # CLASS1 ALARM (type 2), [mask, zone, subzone], prio 0.
                out.append(Event(1, 2, [self.alarm.mask(), self.zone,
                                        self.subzone], priority=0))
            elif transition == 'clear':
                # CLASS1 RESET (type 13), [mask, zone, subzone], prio 0.
                out.append(Event(1, 13, [self.alarm.mask(), self.zone,
                                         self.subzone], priority=0))
        if self._last_sent is None:
            self._last_sent = self.value
            self._last_time = now
            return out + [Event(self.event_class, self.kind,
                                self._encode(self.value))]
        if abs(self.value - self._last_sent) >= self.hysteresis:
            self._last_sent = self.value
            self._last_time = now
            return out + [Event(self.event_class, self.kind,
                                self._encode(self.value))]
        if self._last_time is not None and \
                now - self._last_time >= self.poll_interval_s:
            self._last_time = now
            return out + [Event(self.event_class, self.kind,
                                self._encode(self.value))]
        return out

    def get_state(self) -> dict:
        """Renderable state snapshot."""
        return {"value": self.value, "kind": self.kind,
                "unit": self.unit, "index": self.index,
                "event_class": self.event_class,
                "device_index": self.device_index, "zone": self.zone,
                "subzone": self.subzone}
