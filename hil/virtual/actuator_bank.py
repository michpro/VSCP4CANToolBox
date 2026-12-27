"""
HIL generic multi-channel actuator bank (TEST ONLY).

One virtual VSCP node often represents a multi-output hardware module:
e.g. 8 outputs configured as 8 dimmers, 4 shutters or a mixed set of
relays/dimmers/shutters. ActuatorBank composes the generic actuator
devices (Relay/Dimmer/Shutter or custom Device subclasses) into one
Device, routes incoming CONTROL frames to the addressed channel and
forwards ticks, subscriptions and bus events to all channels.

Channel addressing can be customized with a selector callback:
``selector(bank, type_name, index, data) -> channel_id | list[id] | None``.
The default router matches:
- DIM_LAMPS by zone/subzone in payload bytes 1/2 (0xFF wildcard);
- relay/shutter CONTROL types by index (byte 0) and optional zone/sub.
A single channel of a given type is always selected, preserving the
legacy single-actuator behavior.

@file actuator_bank.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from collections.abc import Callable

from hil.virtual.device import Device, Event
from hil.virtual.dimmer import Dimmer
from hil.virtual.relay import Relay
from hil.virtual.shutter import Shutter

#: Logical channel kind -> default Device class.
_KIND_CLASSES: dict[str, type[Device]] = {
    "relay": Relay,
    "dimmer": Dimmer,
    "shutter": Shutter,
}

#: Device class -> default logical kind.
_KIND_BY_CLASS: dict[type, str] = {
    Relay: "relay",
    Dimmer: "dimmer",
    Shutter: "shutter",
}

#: Physical outputs consumed by one logical channel (shutter = 2 motors).
_PHYSICAL_OUTPUTS: dict[str, int] = {
    "relay": 1,
    "dimmer": 1,
    "shutter": 2,
}


class ActuatorBank(Device):
    """
    Multi-channel output device composed from generic actuator channels.

    Add channels programmatically with add_channel() or pass a list of
    channel specs to the constructor / YAML builder::

        - type: actuator_bank
          channels:
            - {kind: dimmer, index: 0, zone: 1, subzone: 2}
            - {kind: shutter, index: 1, zone: 1, subzone: 2}
    """

    def __init__(
        self,
        channels: list[dict | Device] | None = None,
        selector: Callable[
            ["ActuatorBank", str, int, list[int]], int | list[int] | None
        ] | None = None,
        max_outputs: int | None = None,
    ) -> None:
        """
        Creates an empty actuator bank or one from channel specs.

        Args:
            channels: Optional list of channel specs (dict with kind/type
                and device constructor kwargs) or prebuilt Device objects.
            selector: Optional custom CONTROL router; receives
                (bank, type_name, index, data) and returns a channel id,
                a list of channel ids, or None for no route.
            max_outputs: Optional physical-output budget (a shutter uses
                2 outputs, a relay/dimmer 1); adding beyond raises
                ValueError.
        """
        super().__init__()
        self._channels: dict[int, Device] = {}
        self._kinds: dict[int, str] = {}
        self._handled_types: set[str] = set()
        self._selector = selector
        self.max_outputs = max_outputs
        self.handled_types: frozenset[str] = frozenset()
        for spec in channels or []:
            if isinstance(spec, Device):
                self.add_channel(spec)
            else:
                self._add_spec(spec)

    @property
    def channels(self) -> dict[int, Device]:
        """
        Mapping of channel id -> actuator device.

        Returns:
            dict: Shallow copy of the channel table.
        """
        return dict(self._channels)

    @property
    def kinds(self) -> dict[int, str]:
        """
        Mapping of channel id -> logical channel kind.

        Returns:
            dict: Shallow copy of the kind table.
        """
        return dict(self._kinds)

    @property
    def outputs_used(self) -> int:
        """
        Physical outputs consumed by the configured channels.

        Returns:
            int: Sum of per-kind output usage (shutter = 2, others = 1).
        """
        return sum(_PHYSICAL_OUTPUTS.get(kind, 1)
                   for kind in self._kinds.values())

    def _add_spec(self, spec: dict) -> None:
        """
        Instantiates and adds one channel from a dict spec.

        Args:
            spec: Channel spec with kind/type, optional id/channel and
                constructor kwargs for the channel device.

        Raises:
            ValueError: On unknown kind or malformed spec.
        """
        if not isinstance(spec, dict):
            raise ValueError(f"HIL actuator bank: bad channel spec {spec!r}")
        kind = str(spec.get("kind", spec.get("type", ""))).lower()
        cls = _KIND_CLASSES.get(kind)
        if cls is None:
            raise ValueError(f"HIL actuator bank: unknown kind {kind!r}")
        channel_id = spec.get("id", spec.get("channel", None))
        if channel_id is None:
            channel_id = self._next_channel_id()
        kwargs = {key: value for key, value in spec.items()
                  if key not in ("kind", "type", "id", "channel")}
        kwargs.setdefault("index", int(channel_id))
        device = cls(**kwargs)
        self.add_channel(device, kind=kind, channel_id=int(channel_id))

    def _next_channel_id(self) -> int:
        """
        Returns the next free sequential channel id.

        Returns:
            int: Smallest unused non-negative channel id.
        """
        candidate = 0
        while candidate in self._channels:
            candidate += 1
        return candidate

    def add_channel(self, device: Device, kind: str | None = None,
                    channel_id: int | None = None) -> "ActuatorBank":
        """
        Adds one actuator channel to the bank.

        Args:
            device: Generic actuator device (Relay/Dimmer/Shutter or a
                custom Device subclass).
            kind: Logical kind label; inferred for known actuator classes.
            channel_id: Channel id (default: next free sequential id).

        Returns:
            ActuatorBank: Self, for chaining.

        Raises:
            ValueError: On duplicate id or exceeding max_outputs.
        """
        label = kind or _KIND_BY_CLASS.get(type(device),
                                          type(device).__name__.lower())
        cid = self._next_channel_id() if channel_id is None \
            else int(channel_id)
        if cid in self._channels:
            raise ValueError(f"HIL actuator bank: duplicate channel {cid}")
        used = _PHYSICAL_OUTPUTS.get(label, 1)
        if self.max_outputs is not None and \
                self.outputs_used + used > self.max_outputs:
            raise ValueError(
                f"HIL actuator bank: output budget {self.max_outputs} exceeded")
        self._channels[cid] = device
        self._kinds[cid] = label
        self._handled_types.update(getattr(device, "handled_types", ()))
        self.handled_types = frozenset(self._handled_types)
        self._subscriptions.extend(getattr(device, "_subscriptions", []))
        return self

    def handle_control(self, type_name: str, index: int,
                       data: list[int]) -> list[Event]:
        """
        Routes one CONTROL event to the addressed channel(s).

        Args:
            type_name: CONTROL type name.
            index: Channel/index argument (usually payload byte 0).
            data: Full payload bytes.

        Returns:
            list: Events returned immediately by the selected channels.
        """
        selected = self._select_channels(type_name, index, data)
        events: list[Event] = []
        for cid in selected:
            device = self._channels.get(cid)
            if device is None:
                continue
            events.extend(device.handle_control(type_name, index, data))
        return events

    def _select_channels(self, type_name: str, index: int,
                         data: list[int]) -> list[int]:
        """
        Resolves the channel ids addressed by one CONTROL frame.

        Args:
            type_name: CONTROL type name.
            index: Channel/index argument (usually payload byte 0).
            data: Full payload bytes.

        Returns:
            list: Selected channel ids (empty when no channel matches).
        """
        candidates = [
            cid for cid, device in self._channels.items()
            if type_name in getattr(device, "handled_types", ())
        ]
        if not candidates:
            return []
        if self._selector is not None:
            choice = self._selector(self, type_name, index, data)
            if choice is None:
                return []
            if isinstance(choice, int):
                return [choice] if choice in self._channels else []
            return [int(cid) for cid in choice if int(cid) in self._channels]
        if 1 == len(candidates):
            return candidates
        return self._route_default(type_name, data, candidates)

    def _route_default(self, type_name: str, data: list[int],
                       candidates: list[int]) -> list[int]:
        """
        Default multi-channel routing by zone/subzone or index.

        Args:
            type_name: CONTROL type name.
            data: Full payload bytes.
            candidates: Channel ids claiming the CONTROL type.

        Returns:
            list: Matching channel ids (empty when ambiguous).
        """
        payload = list(data)
        if "DIM_LAMPS" == type_name:
            if 3 > len(payload):
                return []
            zone, subzone = payload[1], payload[2]
            matched = [
                cid for cid in candidates
                if self._matches_triple(self._channels[cid], None,
                                        zone, subzone)
            ]
            return matched
        idx = payload[0] if payload else int(index)
        zone = payload[1] if 2 < len(payload) else 0xFF
        subzone = payload[2] if 3 <= len(payload) else 0xFF
        matched = [
            cid for cid in candidates
            if self._matches_triple(self._channels[cid], idx, zone, subzone)
        ]
        if not matched:
            # Payload without an address: use the explicit index argument.
            if not payload:
                matched = [
                    cid for cid in candidates
                    if self._matches_triple(self._channels[cid], index,
                                            0xFF, 0xFF)
                ]
        return matched

    @staticmethod
    def _matches_triple(device: Device, idx: int | None, zone: int,
                        subzone: int) -> bool:
        """
        Checks a channel device's (index, zone, subzone) against a frame.

        Args:
            device: Channel actuator device.
            idx: Requested index or None to skip the index check.
            zone: Requested zone (0xFF = wildcard).
            subzone: Requested subzone (0xFF = wildcard).

        Returns:
            bool: True when the device matches the requested triple.
        """
        if idx is not None and hasattr(device, "index"):
            if int(getattr(device, "index")) != int(idx):
                return False
        if 0xFF != zone and hasattr(device, "zone"):
            if int(getattr(device, "zone")) != int(zone):
                return False
        if 0xFF != subzone and hasattr(device, "subzone"):
            if int(getattr(device, "subzone")) != int(subzone):
                return False
        return True

    def handle_event(self, vscp_class: int, vscp_type: int, oaddr: int,
                     data: list[int]) -> list[Event]:
        """
        Forwards a subscribed bus event to every matching channel.

        Args:
            vscp_class: Frame class id.
            vscp_type: Frame type id.
            oaddr: Sender nickname.
            data: Payload bytes.

        Returns:
            list: Combined events returned by matching channels.
        """
        events: list[Event] = []
        for device in self._channels.values():
            subscriptions = getattr(device, "_subscriptions", [])
            if not any(sub.matches(vscp_class, vscp_type, oaddr, data)
                       for sub in subscriptions):
                continue
            events.extend(device.handle_event(vscp_class, vscp_type,
                                              oaddr, data))
        return events

    def tick(self, now: float) -> list[Event]:
        """
        Advances all channels and collects their outbound events.

        Args:
            now: Timestamp.

        Returns:
            list: Combined events from channel ticks.
        """
        events: list[Event] = []
        for device in self._channels.values():
            events.extend(device.tick(now))
        return events

    def measurement_report(self, sensor: int, zone: int,
                           subzone: int) -> list[Event]:
        """
        Forwards a measurement request report to all channels.

        Args:
            sensor: Requested sensor index.
            zone: Requested zone.
            subzone: Requested subzone.

        Returns:
            list: Combined measurement reports from channels.
        """
        events: list[Event] = []
        for device in self._channels.values():
            report = getattr(device, "measurement_report", None)
            if report is not None:
                events.extend(report(sensor, zone, subzone))
        return events

    def get_state(self) -> dict:
        """
        Returns the renderable multi-channel state snapshot.

        Returns:
            dict: {outputs_used, channels: {id: {kind, ...state}}}.
        """
        return {
            "outputs_used": self.outputs_used,
            "channels": {
                cid: {"kind": self._kinds[cid], **device.get_state()}
                for cid, device in self._channels.items()
            },
        }
