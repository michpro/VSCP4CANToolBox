"""
HIL virtual device contract (TEST ONLY).

Every pluggable component of a virtual node implements Device:
CONTROL in (by type name + channel index), VSCP events out, periodic
tick, renderable state snapshot, and an optional register block served
through the node's extended-page handler.

Routing model (one node = one nickname, like a real multi-channel VSCP
actuator): the node dispatches a CONTROL frame to the first device that
handles its type name; data[0] is the sender's channel/button INDEX, not
a routing channel (see VirtualNode._handle_control). Each device declares
the CONTROL type names it handles; unclaimed frames are ignored.

Event model (any VSCP class, like the panel RX rules in task_vscp.cpp
matchRxRules): a device may ALSO subscribe to bus events via follow().
The node forwards every non-PROTOCOL frame to handle_event(); the
subscription triple (index, zone, subzone) with 0xFF wildcards decides
the match, oaddr optionally pins the sender (panel CHECK_OADDR
equivalent, off by default). handle_control() and handle_event() both
return lists of Event (vscp_class, vscp_type, data). The NODE sends
them — devices never touch the bus. This keeps devices unit-testable
without CAN hardware.

@file device.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from dataclasses import dataclass, field


#: Wildcard matching any value (panel VscpProtocolConfig::WILDCARD).
WILDCARD = 0xFF


@dataclass
class Event:
    """
    One outbound VSCP frame produced by a device.

    Attributes:
        vscp_class (int): VSCP class id (e.g. 20 for INFORMATION).
        vscp_type (int): VSCP type id (e.g. 40 for LEVEL_CHANGED).
        data (list): Payload bytes (max 8, truncated on send).
        source (int | None): Triggering input id, when the frame comes from
            a Junction rule (used to re-arm LED feedback on a dropped TX).
        gesture (str | None): Triggering gesture name, same purpose.
        priority (int): VSCP CAN priority (3 = Normal high, 0 = High).
    """

    vscp_class: int
    vscp_type: int
    data: list[int] = field(default_factory=list)
    source: int | None = None
    gesture: str | None = None
    priority: int = 3


@dataclass
class Subscription:
    """
    One bus-event subscription (panel RX-rule equivalent).

    Matches a frame when the class and (optionally) type agree, the
    sender agrees (unless oaddr is None), and the (index, zone, subzone)
    triple agrees at the configured payload offsets. A subscription
    value of 0xFF means "don't care"; an incoming payload byte of 0xFF
    also matches (panel matchPayloadField semantics: a wildcard on the
    wire matches any filter).

    Most VSCP Level I events carry [index, zone, subzone] in bytes
    0..2 (panel TX builds exactly this layout for CONTROL and
    INFORMATION); the offsets stay configurable for exotic layouts.

    Attributes:
        vscp_class (int): VSCP class id to match.
        vscp_type (int | None): VSCP type id to match (None = any type).
        index (int): Channel/sensor index (0xFF = any).
        zone (int): Zone byte (0xFF = any).
        subzone (int): Subzone byte (0xFF = any).
        oaddr (int | None): Sender nickname (None = any sender;
            set to pin one node, like panel CHECK_OADDR).
        index_offset (int | None): Payload offset of index (None = skip).
        zone_offset (int | None): Payload offset of zone (None = skip).
        subzone_offset (int | None): Payload offset of subzone (None = skip).
    """

    vscp_class: int
    vscp_type: int | None = None
    index: int = WILDCARD
    zone: int = WILDCARD
    subzone: int = WILDCARD
    oaddr: int | None = None
    index_offset: int | None = 0
    zone_offset: int | None = 1
    subzone_offset: int | None = 2

    def matches(self, vscp_class: int, vscp_type: int, oaddr: int,
                data: list[int]) -> bool:
        """
        Checks a frame against this subscription.

        Args:
            vscp_class: Frame class id.
            vscp_type: Frame type id.
            oaddr: Sender nickname (CAN-ID low byte).
            data: Frame payload bytes.

        Returns:
            bool: True when every configured field matches.
        """
        if self.vscp_class != vscp_class:
            return False
        if self.vscp_type is not None and self.vscp_type != vscp_type:
            return False
        if self.oaddr is not None and self.oaddr != oaddr:
            return False
        for want, offset in ((self.index, self.index_offset),
                             (self.zone, self.zone_offset),
                             (self.subzone, self.subzone_offset)):
            if want is None or WILDCARD == want or offset is None:
                continue
            if len(data) <= offset:
                return False
            incoming = data[offset]
            if WILDCARD != incoming and want != incoming:
                return False
        return True


class Device:
    """
    Base class for virtual node components (dimmer, shutter, relay...).

    Subclasses override the hooks they need; the base provides safe
    no-op defaults so a minimal device only implements handle_control().
    """

    #: CONTROL type names this device claims (e.g. {"TURNON", "TURNOFF"}).
    handled_types: set[str] = frozenset()

    #: First register page served through extended-page (None = none).
    register_page: int | None = None

    def __init__(self) -> None:
        """Creates the device with an empty subscription list (follow() adds)."""
        self._subscriptions: list[Subscription] = []

    def follow(self, vscp_class: int, vscp_type: int | None = None,
               index: int = WILDCARD, zone: int = WILDCARD,
               subzone: int = WILDCARD, oaddr: int | None = None,
               index_offset: int | None = 0, zone_offset: int | None = 1,
               subzone_offset: int | None = 2) -> "Device":
        """
        Subscribes to bus events (panel RX-rule equivalent).

        A frame reaches handle_event() only through a matching
        subscription. Defaults match any event of the class from any
        sender; narrow with type, the (index, zone, subzone) triple
        (0xFF = don't care on either side, like the panel), and oaddr
        to pin one sender (panel CHECK_OADDR equivalent, off by default).

        Args:
            vscp_class: VSCP class id to match.
            vscp_type: VSCP type id (None = any type).
            index: Index byte (0xFF = any).
            zone: Zone byte (0xFF = any).
            subzone: Subzone byte (0xFF = any).
            oaddr: Sender nickname (None = any sender).
            index_offset: Payload offset of index (None = skip).
            zone_offset: Payload offset of zone (None = skip).
            subzone_offset: Payload offset of subzone (None = skip).

        Returns:
            Device: Self, for chaining.
        """
        self._subscriptions.append(Subscription(
            vscp_class=vscp_class, vscp_type=vscp_type, index=index,
            zone=zone, subzone=subzone, oaddr=oaddr,
            index_offset=index_offset, zone_offset=zone_offset,
            subzone_offset=subzone_offset))
        return self

    def handle_event(self, vscp_class: int, vscp_type: int, oaddr: int,
                     data: list[int]) -> list[Event]:
        """
        Applies a subscribed bus event (any VSCP class).

        Called by the node for every non-PROTOCOL frame matching one of
        this device's follow() subscriptions. CONTROL frames ALSO arrive
        here (after the legacy handle_control dispatch), so actuators
        answering SYNC or cross-class triggers implement one hook.

        Args:
            vscp_class: Frame class id.
            vscp_type: Frame type id.
            oaddr: Sender nickname (CAN-ID low byte).
            data: Full payload bytes.

        Returns:
            list: Outbound events to send immediately.
        """
        return []

    def handle_control(self, type_name: str, index: int,
                       data: list[int]) -> list[Event]:
        """
        Applies a CONTROL event addressed to a channel index.

        Args:
            type_name: CONTROL type name (e.g. 'TURNON').
            index: Channel index (payload byte 0).
            data: Full payload bytes.

        Returns:
            list: Outbound events to send immediately (usually [] —
                most devices emit on tick, not on command).
        """
        return []

    def tick(self, now: float) -> list[Event]:
        """
        Advances time-driven behavior (ramps, pulses, polls).

        Args:
            now: time.monotonic() timestamp.

        Returns:
            list: Outbound events produced by time passing.
        """
        return []

    def measurement_report(self, sensor: int, zone: int,
                            subzone: int) -> list[Event]:
        """
        Immediate measurement report for a MEASUREMENT_REQUEST (CONTROL 24).

        Mirrors the firmware: the request is answered with the same
        INFORMATION payload as the cyclic report, but only when the sensor
        index and the zone/subzone filter match (0xFF = wildcard).

        Args:
            sensor: Requested sensor index (0 = all, 1 = first sensor).
            zone: Requested zone (0xFF = any).
            subzone: Requested subzone (0xFF = any).

        Returns:
            list: Outbound events (empty when the device does not match).
        """
        return []

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot for the dashboard.

        Returns:
            dict: Plain-data snapshot (must be dashboard-safe).
        """
        return {}

    def read_register(self, addr: int) -> int:
        """
        Serves an extended-page read from this device's block.

        Args:
            addr: Register address within the block.

        Returns:
            int: Byte value (0x00 default for unmapped).
        """
        return 0x00

    def write_register(self, addr: int, value: int) -> bool:
        """
        Applies an extended-page write to this device's block.

        Args:
            addr: Register address within the block.
            value: Byte value to store.

        Returns:
            bool: True if accepted (stored), False if rejected.
        """
        return False
