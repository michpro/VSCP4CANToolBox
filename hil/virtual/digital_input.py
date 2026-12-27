"""
HIL virtual digital input (TEST ONLY).

Simulates a binary sensor (door contact, PIR, button): level set from
code/scenario, reported as INFORMATION ON/OFF on change (edge events).

CONTROL in: none (sensor is read-only from the bus side; level is driven
by drive_high()/drive_low() from a scenario or a linked output).
INFORMATION out: ON (type 3) on rising edge, OFF (type 4) on falling edge.

@file digital_input.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from hil.virtual.device import Device, Event


class DigitalInput(Device):
    """
    Virtual binary input with edge reporting.

    Level changes come from drive_high()/drive_low() (scenario, linked
    relay, timer). Each edge emits one INFORMATION frame.
    """

    handled_types = frozenset()

    def __init__(self, zone: int = 0, subzone: int = 0,
                 index: int = 0) -> None:
        """
        Initializes the input low (no events until first edge).

        Args:
            zone: Zone byte reported in INFORMATION payload.
            subzone: Subzone byte reported in INFORMATION payload.
            index: Channel index byte reported in INFORMATION payload.
        """
        super().__init__()
        self.zone = zone
        self.subzone = subzone
        self.index = index
        self.level = False
        self._pending: list[Event] = []

    def follow(self, vscp_class: int = 20,
               vscp_type: int | None = None,
               index: int = 0xFF, zone: int = 0xFF,
               subzone: int = 0xFF, oaddr: int | None = None) -> "DigitalInput":
        """
        Subscribes to bus events driving this input (panel RX-rule style).

        A matching INFORMATION ON (type 3) drives the input high, OFF
        (type 4) drives it low — the input mirrors a remote actuator
        through the real CAN bus instead of drive_high()/drive_low()
        calls. Defaults listen to any ON/OFF of the class; narrow with
        the (index, zone, subzone) triple (0xFF = don't care, like the
        panel) and oaddr to pin one sender node (CHECK_OADDR
        equivalent, off by default).

        Args:
            vscp_class: VSCP class id (20 = INFORMATION default).
            vscp_type: Type id (None = ON/OFF pair: 3 and 4).
            index: Index byte (0xFF = any).
            zone: Zone byte (0xFF = any).
            subzone: Subzone byte (0xFF = any).
            oaddr: Sender nickname (None = any sender).

        Returns:
            DigitalInput: Self, for chaining.
        """
        for typ in ((3, 4) if vscp_type is None else (vscp_type,)):
            super().follow(vscp_class, typ, index=index, zone=zone,
                           subzone=subzone, oaddr=oaddr)
        return self

    def handle_event(self, vscp_class: int, vscp_type: int, oaddr: int,
                     data: list[int]) -> list[Event]:
        """
        Mirrors a subscribed remote ON/OFF as a local edge.

        INFORMATION ON (3) drives high, OFF (4) drives low; the edge is
        queued and re-emitted on tick() as this input's own report, so
        downstream links see one clean edge per remote change.

        Args:
            vscp_class: Frame class id (unused — filter did match).
            vscp_type: Frame type id (3 = high, 4 = low).
            oaddr: Sender nickname (unused — filter did match).
            data: Frame payload (unused — filter did match).

        Returns:
            list: Always [] — the edge report goes out on tick().
        """
        if 3 == vscp_type:
            self.drive_high()
        elif 4 == vscp_type:
            self.drive_low()
        return []

    def drive_high(self) -> None:
        """Drives the input high (queues ON on rising edge)."""
        if not self.level:
            self.level = True
            self._pending.append(
                Event(20, 3, [self.index, self.zone, self.subzone]))

    def drive_low(self) -> None:
        """Drives the input low (queues OFF on falling edge)."""
        if self.level:
            self.level = False
            self._pending.append(
                Event(20, 4, [self.index, self.zone, self.subzone]))

    def tick(self, now: float) -> list[Event]:
        """
        Flushes queued edge events.

        Args:
            now: time.monotonic() timestamp (unused).

        Returns:
            list: Pending ON/OFF events (empties the queue).
        """
        out, self._pending = self._pending, []
        return out

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot.

        Returns:
            dict: {level, zone, subzone, index}.
        """
        return {"level": self.level, "zone": self.zone,
                "subzone": self.subzone, "index": self.index}
