"""
HIL virtual relay (TEST ONLY).

Virtual relay: ON/OFF/PULSE with timer.

CONTROL in: TURNON (close), TURNOFF (open), TIMED_PULSE_ON (close
for N x 100 ms, duration in bytes 3-4), TIMED_PULSE_OFF (open for N).
INFORMATION out: ON/OFF on every state change.

@file relay.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time

from hil.virtual.device import Device, Event


class Relay(Device):
    """
    Virtual relay: ON/OFF/PULSE with timer.

    CONTROL in: TURNON/TURNOFF/TIMED_PULSE_ON/TIMED_PULSE_OFF.
    INFORMATION out: ON/OFF on every state change.
    """

    handled_types = frozenset({"TURNON", "TURNOFF", "TIMED_PULSE_ON",
                               "TIMED_PULSE_OFF"})

    def __init__(self, pulse_100ms: int = 10, zone: int = 0,
                 subzone: int = 0, index: int = 0) -> None:
        """
        Initializes an open relay.

        Args:
            pulse_100ms: Default pulse length in 100 ms units.
            zone: Zone byte reported in INFORMATION payload.
            subzone: Subzone byte reported in INFORMATION payload.
            index: Channel index byte reported in INFORMATION payload.
        """
        super().__init__()
        self.closed = False
        self.pulse_100ms = pulse_100ms
        self.zone = zone
        self.subzone = subzone
        self.index = index
        self._pulse_until: float | None = None
        # Actuators always answer SYNC for their own triple (panel answers
        # CONTROL/SYNC with its state; SYNC type id is 26).
        self.follow(30, 26, index=index, zone=zone, subzone=subzone)

    def handle_control(self, type_name: str, index: int,
                       data: list[int]) -> list[Event]:
        """
        Applies a CONTROL event, emitting ON/OFF on change.

        Args:
            type_name: TURNON/TURNOFF/TIMED_PULSE_ON/TIMED_PULSE_OFF.
            index: Channel index (single-channel device, ignored).
            data: Payload (pulse duration in bytes 3-4 for timed).

        Returns:
            list: [ON/OFF event] when the relay flipped, else [].
        """
        before = self.closed
        if "TURNON" == type_name:
            self.closed = True
            self._pulse_until = None
        elif "TURNOFF" == type_name:
            self.closed = False
            self._pulse_until = None
        elif "TIMED_PULSE_ON" == type_name:
            self.closed = True
            self._pulse_until = time.monotonic() + self._pulse_duration(data)
        elif "TIMED_PULSE_OFF" == type_name:
            self.closed = False
            self._pulse_until = time.monotonic() + self._pulse_duration(data)
        else:
            return []
        if self.closed == before and self._pulse_until is None:
            return []
        return [Event(20, 3 if self.closed else 4,
                      [self.index, self.zone, self.subzone])]

    def _pulse_duration(self, data: list[int]) -> float:
        """
        Extracts pulse seconds from bytes 3-4 (100 ms units).

        Args:
            data: CONTROL payload.

        Returns:
            float: Pulse duration in seconds (default if absent).
        """
        if 4 < len(data):
            return ((data[3] << 8) | data[4]) * 0.1
        return self.pulse_100ms * 0.1

    def tick(self, now: float) -> list[Event]:
        """
        Expires timed pulses.

        Args:
            now: time.monotonic() timestamp.

        Returns:
            list: [ON/OFF event] when the relay flipped, else [].
        """
        if self._pulse_until is not None and now >= self._pulse_until:
            self._pulse_until = None
            self.closed = not self.closed
            return [Event(20, 3 if self.closed else 4,
                          [self.index, self.zone, self.subzone])]
        return []

    def handle_event(self, vscp_class: int, vscp_type: int, oaddr: int,
                     data: list[int]) -> list[Event]:
        """
        Answers CONTROL/SYNC with the current state (boot-sync pattern).

        The panel sends CONTROL/SYNC [idx, zone, sub] on boot to learn
        actuator states; a matching SYNC (same zone/sub, index or
        wildcard) gets an immediate ON/OFF report instead of waiting for
        the next edge. SYNC type id is 26 (panel ActionType::SYNC).

        Args:
            vscp_class: Frame class id.
            vscp_type: Frame type id.
            oaddr: Sender nickname (unused — any requester served).
            data: Payload ([idx, zone, sub, ...]).

        Returns:
            list: [ON/OFF state report] on matching SYNC, else [].
        """
        if 30 != vscp_class or 26 != vscp_type or 3 > len(data):
            return []
        want_index, want_zone, want_sub = data[0], data[1], data[2]
        if 0xFF != want_zone and want_zone != self.zone:
            return []
        if 0xFF != want_sub and want_sub != self.subzone:
            return []
        if 0xFF != want_index and want_index != self.index:
            return []
        return [Event(20, 3 if self.closed else 4,
                      [self.index, self.zone, self.subzone])]

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot.

        Returns:
            dict: {closed, pulse_s (remaining or None)}.
        """
        remaining = None
        if self._pulse_until is not None:
            remaining = max(0.0, self._pulse_until - time.monotonic())
        return {"closed": self.closed, "pulse_s": remaining,
                "zone": self.zone, "subzone": self.subzone,
                "index": self.index}
