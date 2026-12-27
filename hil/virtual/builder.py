"""
HIL virtual node builder — compose a node from YAML (TEST ONLY).

YAML layout:
    nickname: 0x20
    channel: PCAN_USBBUS2
    devices:
      - type: dimmer
        channel: 0
        edge: trailing
        ramp_s: 1.5
      - type: relay
        channel: 1
        pulse_100ms: 10
      - type: digital_input
        channel: 2
        zone: 0
        subzone: 0
        index: 2
      - type: led_panel
        leds: 8
        bind:
          - {led: 0, source: relay_1, rule: relay}
          - {led: 1, source: dimmer_0, rule: level}

Device names default to "<type>_<channel>" and are addressable from
LedPanel bindings and scenario hooks. A device spec may carry a "follow"
list of bus subscriptions (class, type, index, zone, subzone, oaddr —
see Device.follow); the builder attaches them so YAML declares bus
links without Python:

    - type: digital_input
      channel: 2
      zone: 1
      subzone: 2
      index: 2
      follow:
        - {class: 20, index: 0, zone: 1, subzone: 2}

@file builder.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from pathlib import Path

from hil.virtual.deps import require as require_dep

require_dep("yaml")

import yaml

from hil.virtual.node import VirtualNode
from hil.virtual.actuator_bank import ActuatorBank
from hil.virtual.dimmer import Dimmer
from hil.virtual.shutter import Shutter
from hil.virtual.relay import Relay
from hil.virtual.digital_input import DigitalInput
from hil.virtual.analog_input import AnalogInput
from hil.virtual.onewire import OneWire
from hil.virtual.led_panel import LedPanel

_TYPES = {
    "actuator_bank": ActuatorBank,
    "dimmer": Dimmer,
    "shutter": Shutter,
    "relay": Relay,
    "digital_input": DigitalInput,
    "analog_input": AnalogInput,
    "onewire": OneWire,
    "led_panel": LedPanel,
}

_CONTROL_NAMES = {
    5: "TURNON", 6: "TURNOFF", 20: "DIM_LAMPS", 30: "TIMED_PULSE_ON",
    31: "TIMED_PULSE_OFF", 34: "SHUTTER_UP", 35: "SHUTTER_DOWN",
    8: "STOP", 38: "SHUTTER_MIDDLE", 39: "SHUTTER_PRESET",
}


def _make_device(spec: dict):
    """
    Instantiates one device from a YAML spec dict.

    Args:
        spec: Device spec (type + constructor kwargs).

    Returns:
        Device instance.

    Raises:
        ValueError: On unknown device type.
    """
    kind = spec.get("type", "")
    cls = _TYPES.get(kind)
    if cls is None:
        raise ValueError(f"HIL builder: unknown device type {kind!r}")
    kwargs = {k: v for k, v in spec.items()
              if k not in ("type", "channel", "name", "bind", "follow")}
    dev = cls(**kwargs)
    for sub in spec.get("follow", []):
        dev.follow(int(sub.get("class", 20)),
                   sub.get("type", None),
                   index=int(sub.get("index", 0xFF)),
                   zone=int(sub.get("zone", 0xFF)),
                   subzone=int(sub.get("subzone", 0xFF)),
                   oaddr=sub.get("oaddr", None))
    return dev


def build(path: str | Path, interface: str = "pcan",
          bitrate: int = 100000) -> tuple[VirtualNode, dict]:
    """
    Builds a virtual node plus named devices from a YAML file.

    Args:
        path: YAML composition file.
        interface: python-can interface name.
        bitrate: CAN bus bitrate in bit/s.

    Returns:
        tuple: (VirtualNode (started on .start()), {name: device}).
    """
    with open(path, encoding="utf-8") as handle:
        spec = yaml.safe_load(handle)
    node = VirtualNode(interface=interface,
                       channel=spec.get("channel", ""),
                       bitrate=bitrate,
                       nickname=spec.get("nickname", 0x20))
    node.set_type_names(_CONTROL_NAMES)
    named: dict = {}
    panels: list = []
    for dev_spec in spec.get("devices", []):
        dev = _make_device(dev_spec)
        channel = int(dev_spec.get("channel", 0))
        name = dev_spec.get("name", f"{dev_spec.get('type')}_{channel}")
        named[name] = dev
        node.add_device(dev, channel=channel)
        if isinstance(dev, LedPanel):
            panels.append((dev, dev_spec.get("bind", [])))
    for panel, binds in panels:
        for item in binds:
            rule_name = item.get("rule", "")
            if "relay" == rule_name:
                rule = LedPanel.relay_rule
            elif "digital" == rule_name:
                rule = LedPanel.digital_rule
            elif "level" == rule_name:
                rule = LedPanel.level_rule(
                    float(item.get("threshold", 50.0)))
            else:
                continue
            panel.bind(int(item.get("led", 0)), item.get("source", ""), rule)
    return node, named
