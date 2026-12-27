"""
HIL virtual dimmer (TEST ONLY).

Virtual dimmer: level 0-100 with ramp and edge mode.

CONTROL in: DIM_LAMPS (level in byte 0), TURNON (recall), TURNOFF (0).
INFORMATION out: LEVEL_CHANGED with current level on every change.

Modes: LEADING_EDGE (TRIAC, inductive), TRAILING_EDGE (MOSFET, LED, default).

@file dimmer.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time

from hil.virtual.device import Device, Event

#: VSCP class/type ids shared by dimmer actuators and panel controllers.
CONTROL_CLASS = 30
INFORMATION_CLASS = 20
SYNC_TYPE = 26
DIM_LAMPS_TYPE = 20
LEVEL_CHANGED_TYPE = 40
LEVEL_MIN = 0
LEVEL_MAX = 100


def clamp_level(level: int) -> int:
    """
    Clamps a dimmer level to the shared 0..100 range.

    Args:
        level: Requested brightness/level.

    Returns:
        int: Level clamped to LEVEL_MIN..LEVEL_MAX.
    """
    return max(LEVEL_MIN, min(LEVEL_MAX, int(level)))


class Dimmer(Device):
    """
    Generic virtual dimmer actuator: level 0-100 with ramp and edge mode.

    Reusable by any dimmer actuator (builder/vactuator or a subclass that
    overrides the CONTROL/tick hooks). Product panel controllers such as
    PanelDimmer emit CONTROL DIM_LAMPS to an actuator endpoint; they are
    controllers, not actuator devices, so they do not inherit this class.

    CONTROL in: DIM_LAMPS (level in byte 0), TURNON (recall), TURNOFF (0).
    INFORMATION out: LEVEL_CHANGED with current level on every change.
    """

    LEADING_EDGE = "leading"
    TRAILING_EDGE = "trailing"

    handled_types = frozenset({"DIM_LAMPS", "TURNON", "TURNOFF"})

    def __init__(self, edge: str = TRAILING_EDGE,
                 ramp_s: float = 1.5, zone: int = 0, subzone: int = 0,
                 index: int = 0) -> None:
        """
        Initializes a dimmer at level 0 (off).

        Args:
            edge: 'leading' (TRIAC) or 'trailing' (MOSFET/LED).
            ramp_s: Full 0-100 ramp time in seconds.
            zone: Zone byte reported in INFORMATION payloads.
            subzone: Subzone byte reported in INFORMATION payloads.
            index: Channel index byte reported in payloads.
        """
        if edge not in (self.LEADING_EDGE, self.TRAILING_EDGE):
            raise ValueError(f"HIL dimmer: unknown edge {edge!r}")
        super().__init__()
        self.edge = edge
        self.ramp_s = ramp_s
        self.zone = zone
        self.subzone = subzone
        self.index = index
        self.level = 0
        self.target = 0
        self._last_tick = time.monotonic()
        # Actuators always answer SYNC for their own triple (panel answers
        # CONTROL/SYNC with its state; SYNC type id is 26).
        self.follow(CONTROL_CLASS, SYNC_TYPE, index=index, zone=zone,
                    subzone=subzone)

    def handle_control(self, type_name: str, index: int,
                       data: list[int]) -> list[Event]:
        """
        Applies a CONTROL event. Sets a new level target on change.

        Args:
            type_name: CONTROL type name (DIM_LAMPS/TURNON/TURNOFF).
            index: Channel index (single-channel device, ignored).
            data: Payload (DIM_LAMPS level in byte 0).

        Returns:
            list: Always [] — level reports go out on tick().
        """
        if "DIM_LAMPS" == type_name and data:
            self.target = clamp_level(data[0])
        elif "TURNON" == type_name:
            self.target = LEVEL_MAX
        elif "TURNOFF" == type_name:
            self.target = LEVEL_MIN
        else:
            return []
        return []

    def tick(self, now: float) -> list[Event]:
        """
        Advances the ramp toward the target.

        Args:
            now: time.monotonic() timestamp.

        Returns:
            list: [LEVEL_CHANGED event] when the level moved, else [].
        """
        dt = now - self._last_tick
        self._last_tick = now
        if self.level == self.target:
            return []
        step = dt / self.ramp_s * 100.0 if 0 < self.ramp_s else 100.0
        if self.target > self.level:
            self.level = min(self.target, int(self.level + max(1.0, step)))
        else:
            self.level = max(self.target, int(self.level - max(1.0, step)))
        return [Event(INFORMATION_CLASS, LEVEL_CHANGED_TYPE,
                      [self.level, self.zone, self.subzone])]

    def handle_event(self, vscp_class: int, vscp_type: int, oaddr: int,
                     data: list[int]) -> list[Event]:
        """
        Answers CONTROL/SYNC with the current level (boot-sync pattern).

        A matching SYNC (same zone/sub, index or wildcard) reports
        LEVEL_CHANGED with the live level, so the panel learns the
        dimmer state without waiting for the next ramp step.

        Args:
            vscp_class: Frame class id.
            vscp_type: Frame type id.
            oaddr: Sender nickname (unused — any requester served).
            data: Payload ([idx, zone, sub, ...]).

        Returns:
            list: [LEVEL_CHANGED state report] on matching SYNC, else [].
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
        return [Event(INFORMATION_CLASS, LEVEL_CHANGED_TYPE,
                      [self.level, self.zone, self.subzone])]

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot.

        Returns:
            dict: {level, target, edge, on}.
        """
        return {"level": self.level, "target": self.target,
                "edge": self.edge, "on": 0 < self.level,
                "zone": self.zone, "subzone": self.subzone,
                "index": self.index}
