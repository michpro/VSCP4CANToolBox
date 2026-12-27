r"""
HIL launcher: virtual measurement node (TEST ONLY).

Four sine-driven sensors, each as class 10 MEASUREMENT + class 65
MEASUREZONE, so plain and zoned decoders can be compared in the log.

Usage (run from the toolbox root):
    .venv\Scripts\python.exe hil/vmeasurement.py --channel PCAN_USBBUS2
    .venv\Scripts\python.exe hil/vmeasurement.py --channel vcan0
        --interface socketcan --bitrate 100000 --node-id 0x20 --no-gui

@file vmeasurement.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hil  # noqa: F401  (bootstrap)
from hil.virtual.deps import require as require_dep

require_dep("can")
from hil.virtual.measurement_sensor import MeasurementSensor
from hil.virtual.node import VirtualNode

DEFAULT_NODE_ID = 0x20
BITRATE = 100000

_SENSORS = [
    # name, kind, unit, base, amplitude, hysteresis, poll_s,
    # device_index, zone, subzone (class-65 header bytes 0-2)
    ("temperature", 6, 1, 21.5, 2.0, 0.5, 60.0, 0, 1, 0),
    ("pressure", 12, 2, 14.7, 1.0, 0.2, 60.0, 0, 1, 0),
    ("speed", 32, 1, 50.0, 10.0, 2.0, 60.0, 0, 1, 0),
    ("light", 8, 0, 500.0, 100.0, 5.0, 60.0, 0, 2, 0),
]


def _parse_node_id(text: str) -> int:
    """Parses a VSCP nickname 1..254 (dec or 0x hex).

    Args:
        text: Nickname as decimal or 0x-prefixed hex.

    Returns:
        int: Validated nickname.

    Raises:
        ValueError: Out of range or not a number.
    """
    value = int(text, 0)
    if not 1 <= value <= 254:
        raise ValueError(f"node id out of range 1..254: {text!r}")
    return value


def build(node_id: int, interface: str, channel: str,
          bitrate: int) -> tuple[VirtualNode, list[MeasurementSensor]]:
    """Builds the node; each sensor registered as class 10 + class 65.

    Args:
        node_id: VSCP nickname.
        interface: python-can interface name.
        channel: Interface channel.
        bitrate: CAN bitrate in bit/s.

    Returns:
        tuple: (node, sensor pairs) sharing one value per pair.
    """
    node = VirtualNode(interface=interface, channel=channel,
                       bitrate=bitrate, nickname=node_id)
    sensors = []
    for _name, kind, unit, _base, _amp, hyst, poll, dev_idx, zone, sub in _SENSORS:
        plain = MeasurementSensor(kind=kind, unit=unit, hysteresis=hyst,
                                  poll_interval_s=poll, event_class=10)
        zoned = MeasurementSensor(kind=kind, unit=unit, hysteresis=hyst,
                                  poll_interval_s=poll, event_class=65,
                                  device_index=dev_idx, zone=zone,
                                  subzone=sub)
        node.add_device(plain)
        node.add_device(zoned)
        sensors.append((plain, zoned))
    node.start(announce=True, heartbeat_s=30.0)
    return node, sensors


def main(argv: list[str] | None = None) -> int:
    """Parses args, builds the node, runs the sine loop."""
    parser = argparse.ArgumentParser(description="HIL virtual measurement node")
    parser.add_argument("--node-id", type=_parse_node_id,
                        default=DEFAULT_NODE_ID,
                        help="VSCP nickname 1..254 (default: 0x20)")
    parser.add_argument("--channel", default="PCAN_USBBUS2",
                        help="python-can channel (default: PCAN_USBBUS2)")
    parser.add_argument("--interface", default="pcan",
                        help="python-can interface (default: pcan)")
    parser.add_argument("--bitrate", type=int, default=BITRATE,
                        help="CAN bitrate (default: 100000)")
    parser.add_argument("--no-gui", action="store_true",
                        help="Headless loop (no GUI in this launcher anyway)")
    args = parser.parse_args(argv)

    try:
        node, sensors = build(args.node_id, args.interface,
                              args.channel, args.bitrate)
    except Exception as exc:  # noqa: BLE001 — no adapter, exit 2
        print(f"HIL 0x{args.node_id:02X}: cannot open "
              f"{args.interface}/{args.channel}: {exc}")
        return 2

    print(f"HIL 0x{args.node_id:02X}: virtual measurements on "
          f"{args.interface}/{args.channel} {args.bitrate} bit/s: "
          + ", ".join(n for n, *_ in _SENSORS)
          + " (each as class 10 MEASUREMENT + class 65 MEASUREZONE)")
    print(f"HIL 0x{args.node_id:02X}: Ctrl+C to stop.")
    t0 = time.monotonic()
    try:
        while True:
            now = time.monotonic()
            for pair, (name, _k, _u, base, amp, _h, _p, _d, _z, _s) in zip(sensors, _SENSORS):
                value = base + amp * math.sin((now - t0) / 60.0)
                for sensor in pair:
                    sensor.set_value(value, now)
            node.tick_devices(now)
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        node.stop()
    print(f"HIL 0x{args.node_id:02X}: stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
