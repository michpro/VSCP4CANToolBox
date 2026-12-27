"""
HIL virtual roller shutter (TEST ONLY).

Virtual shutter: % position with configurable course time.

CONTROL in: SHUTTER_UP (0%), SHUTTER_DOWN (100%), STOP (halt),
SHUTTER_MIDDLE (arg LSB % in a 5-byte payload), SHUTTER_PRESET (slot
in arg LSB of a 5-byte payload, or byte 0 in the legacy 3-byte form).
INFORMATION out: SHUTTER_END_TOP/BOTTOM/MIDDLE on arrival.

@file shutter.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time

from hil.virtual.device import Device, Event

#: VSCP class/type ids shared by shutter actuators and panel controllers.
CONTROL_CLASS = 30
INFORMATION_CLASS = 20
SYNC_TYPE = 26
ACTION_OPEN = 3
ACTION_CLOSE = 4
ACTION_STOP = 8
ACTION_SHUTTER_UP = 34
ACTION_SHUTTER_DOWN = 35
ACTION_SHUTTER_MIDDLE = 38
ACTION_SHUTTER_PRESET = 39
INFO_BUSY = 34
INFO_LEVEL_CHANGED = 40
INFO_SHUTTER_UP = 59
INFO_SHUTTER_DOWN = 60
INFO_SHUTTER_END_TOP = 63
INFO_SHUTTER_END_BOTTOM = 64
INFO_SHUTTER_END_MIDDLE = 65


class Shutter(Device):
    """
    Generic virtual roller shutter actuator: position 0-100% with course time.

    Reusable by any shutter actuator (builder/vactuator or a subclass that
    overrides the CONTROL/tick hooks). Product panel controllers such as
    PanelShutter emit CONTROL shutter commands to an actuator endpoint or
    drive local relays; they are controllers, not actuator devices, so they
    do not inherit this class.

    CONTROL in: SHUTTER_UP/DOWN/STOP/MIDDLE/PRESET.
    INFORMATION out: SHUTTER_END_TOP/BOTTOM/MIDDLE on arrival.
    """

    handled_types = frozenset({"SHUTTER_UP", "SHUTTER_DOWN", "STOP",
                               "SHUTTER_MIDDLE", "SHUTTER_PRESET"})

    _END_IDS = {"SHUTTER_END_TOP": INFO_SHUTTER_END_TOP,
                "SHUTTER_END_BOTTOM": INFO_SHUTTER_END_BOTTOM,
                "SHUTTER_END_MIDDLE": INFO_SHUTTER_END_MIDDLE}

    def __init__(self, course_s: float = 20.0, zone: int = 0,
                 subzone: int = 0, index: int = 0) -> None:
        """
        Initializes a shutter at unknown position (None = needs homing).

        Args:
            course_s: Full-travel time in seconds.
            zone: Zone byte reported in INFORMATION payloads.
            subzone: Subzone byte reported in INFORMATION payloads.
            index: Channel index byte reported in payloads.
        """
        super().__init__()
        self.course_s = course_s
        self.zone = zone
        self.subzone = subzone
        self.index = index
        self.position: float | None = None
        self.target: float | None = None
        self.presets: dict[int, int] = {1: 0, 2: 100}
        self._last_tick = time.monotonic()
        # Actuators always answer SYNC for their own triple (SHUTTER_END_*
        # state report; SYNC type id is 26).
        self.follow(CONTROL_CLASS, SYNC_TYPE, index=index, zone=zone,
                    subzone=subzone)

    def handle_control(self, type_name: str, index: int,
                       data: list[int]) -> list[Event]:
        """
        Applies a CONTROL event (movement start/stop, preset select).

        Args:
            type_name: SHUTTER_UP/DOWN/STOP/MIDDLE/PRESET.
            index: Channel index (single-channel device, ignored).
            data: Payload — byte 0 is the channel index; the panel sends
                5-byte payloads [idx, zone, sub, argMsb, argLsb] where the
                target percent (MIDDLE) or preset slot (PRESET) is byte 4.
                The legacy 3-byte PRESET (slot in byte 0) still works.

        Returns:
            list: Always [] — arrival reports go out on tick().
        """
        if "SHUTTER_UP" == type_name:
            if None is self.position:
                self.position = 100.0  # homing assumption
            self.target = 0.0
        elif "SHUTTER_DOWN" == type_name:
            if None is self.position:
                self.position = 0.0
            self.target = 100.0
        elif "STOP" == type_name:
            self.target = None
        elif "SHUTTER_MIDDLE" == type_name:
            pct = max(0, min(100, data[4] if 4 < len(data) else 50))
            if None is self.position:
                self.position = 0.0
            self.target = float(pct)
        elif "SHUTTER_PRESET" == type_name and data:
            slot = data[4] if 4 < len(data) else data[0]
            if slot in self.presets:
                if None is self.position:
                    self.position = 0.0
                self.target = float(self.presets[slot])
            else:
                return []
        else:
            return []
        return []

    def tick(self, now: float) -> list[Event]:
        """
        Advances movement toward the target.

        Args:
            now: time.monotonic() timestamp.

        Returns:
            list: [SHUTTER_END_* event] on arrival, else [].
        """
        dt = now - self._last_tick
        self._last_tick = now
        if None is self.position or None is self.target:
            return []
        step = dt / self.course_s * 100.0 if 0 < self.course_s else 100.0
        if self.target > self.position:
            self.position = min(self.target, self.position + step)
        else:
            self.position = max(self.target, self.position - step)
        if abs(self.position - self.target) < 0.5:
            self.position = self.target
            self.target = None
            pos = int(self.position)
            if 0 == pos:
                end = "SHUTTER_END_TOP"
            elif 100 == pos:
                end = "SHUTTER_END_BOTTOM"
            else:
                end = "SHUTTER_END_MIDDLE"
            return [Event(INFORMATION_CLASS, self._END_IDS[end],
                          [pos, self.zone, self.subzone])]
        return []

    def handle_event(self, vscp_class: int, vscp_type: int, oaddr: int,
                     data: list[int]) -> list[Event]:
        """
        Answers CONTROL/SYNC with the current position (boot-sync pattern).

        A matching SYNC (same zone/sub, index or wildcard) reports the
        shutter end state for the current position (TOP at 0, BOTTOM at
        100, MIDDLE otherwise; unknown position reports nothing — homing
        is still required, like real hardware).

        Args:
            vscp_class: Frame class id.
            vscp_type: Frame type id.
            oaddr: Sender nickname (unused — any requester served).
            data: Payload ([idx, zone, sub, ...]).

        Returns:
            list: [SHUTTER_END_* state report] on matching SYNC, else [].
        """
        if CONTROL_CLASS != vscp_class or SYNC_TYPE != vscp_type \
                or 3 > len(data):
            return []
        want_index, want_zone, want_sub = data[0], data[1], data[2]
        if 0xFF != want_zone and want_zone != self.zone:
            return []
        if 0xFF != want_sub and want_sub != self.subzone:
            return []
        if 0xFF != want_index and want_index != self.index:
            return []
        if self.position is None:
            return []
        pos = int(self.position)
        if 0 == pos:
            end = "SHUTTER_END_TOP"
        elif 100 == pos:
            end = "SHUTTER_END_BOTTOM"
        else:
            end = "SHUTTER_END_MIDDLE"
        return [Event(INFORMATION_CLASS, self._END_IDS[end],
                      [pos, self.zone, self.subzone])]

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot.

        Returns:
            dict: {position, target, moving, presets}.
        """
        return {"position": None if None is self.position else round(self.position, 1),
                "target": self.target, "moving": None is not self.target,
                "presets": dict(self.presets),
                "zone": self.zone, "subzone": self.subzone,
                "index": self.index}
