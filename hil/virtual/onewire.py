"""
HIL virtual 1-Wire bus (TEST ONLY).

Simulates a 1-Wire master with DS18B20-style temperature sensors:
each sensor has a ROM id, a temperature value, and a conversion time.
CONTROL in: custom 'ONEWIRE_CONVERT' (broadcast convert, T-type) and
'ONEWIRE_READ' (read scratchpad of ROM in payload).
INFORMATION out: TEMPERATURE (class 10, type 6) per sensor after convert.

This is a behavioral stub (no bit-banging): convert takes convert_s,
then each sensor reports once.

@file onewire.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from hil.virtual.device import Device, Event


class OneWire(Device):
    """
    Virtual 1-Wire bus with temperature sensors.

    Sensors are added with add_sensor(rom, value). A convert cycle is
    started by CONTROL; readings come out as MEASUREMENT events.
    """

    handled_types = frozenset({"ONEWIRE_CONVERT", "ONEWIRE_READ"})

    def __init__(self, convert_s: float = 0.75) -> None:
        """
        Initializes an empty bus.

        Args:
            convert_s: Simulated DS18B20 conversion time.
        """
        super().__init__()
        self.convert_s = convert_s
        self.sensors: dict[tuple[int, ...], float] = {}
        self._convert_until: float | None = None
        self._reported: set[tuple[int, ...]] = set()

    def add_sensor(self, rom: tuple[int, ...], value: float) -> None:
        """
        Attaches a sensor to the bus.

        Args:
            rom: 8-byte ROM id.
            value: Temperature in degrees C.
        """
        self.sensors[tuple(rom)] = value

    def set_temperature(self, rom: tuple[int, ...], value: float) -> None:
        """
        Changes a sensor reading (scenario-driven).

        Args:
            rom: 8-byte ROM id (must exist).
            value: New temperature in degrees C.
        """
        if tuple(rom) in self.sensors:
            self.sensors[tuple(rom)] = value

    def handle_control(self, type_name: str, index: int,
                       data: list[int]) -> list[Event]:
        """
        Starts a convert cycle (broadcast or per-ROM read).

        Args:
            type_name: 'ONEWIRE_CONVERT' or 'ONEWIRE_READ'.
            index: Channel index (ignored, single bus).
            data: Payload (unused for convert).

        Returns:
            list: Always [] — readings go out on tick().
        """
        if type_name in ("ONEWIRE_CONVERT", "ONEWIRE_READ"):
            import time
            self._convert_until = time.monotonic() + self.convert_s
            self._reported = set()
        return []

    def tick(self, now: float) -> list[Event]:
        """
        Emits one TEMPERATURE per sensor after conversion completes.

        Args:
            now: time.monotonic() timestamp.

        Returns:
            list: Pending TEMPERATURE events (one per unreported sensor).
        """
        if self._convert_until is None or now < self._convert_until:
            return []
        out: list[Event] = []
        for rom, value in self.sensors.items():
            if rom in self._reported:
                continue
            self._reported.add(rom)
            raw = int(round(value * 100)) & 0xFFFF
            out.append(Event(10, 6, [0, 0, 0,
                                     (raw >> 8) & 0xFF, raw & 0xFF]))
        if len(self._reported) >= len(self.sensors):
            self._convert_until = None
        return out

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot.

        Returns:
            dict: {sensors: {rom_hex: value}, converting}.
        """
        return {"sensors": {bytes(r).hex(): v
                            for r, v in self.sensors.items()},
                "converting": self._convert_until is not None}
