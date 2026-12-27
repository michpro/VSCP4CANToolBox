r"""
HIL virtual actuator — relay + dimmer + shutter (TEST ONLY).

Driven by the ToolBox like hardware: scan finds it, Configure Node
shows hil/mdf/vactuator.mdf (zones + per-channel triples), register
writes re-map zones live. Answers panel CONTROL frames with actuator
INFORMATION, including CONTROL/SYNC (boot-sync pattern: the panel
learns states without waiting for the next edge).

Channel layout (defaults, toolbox-editable via registers page 1):
    ch0: relay  (zone 1, sub 2, idx 0)
    ch1: dimmer (zone 1, sub 2, idx 1)
    ch2: shutter (zone 1, sub 2, idx 2)

Usage (run from the toolbox root):
    .venv\Scripts\python.exe hil/vactuator.py --channel PCAN_USBBUS2
    .venv\Scripts\python.exe hil/vactuator.py --node-id 0x20 --interface gs_usb --channel 00000001:00000002 --store hil/panels/actuator-salon.json --no-gui

@file vactuator.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hil  # noqa: F401  (bootstrap)
from hil.virtual.deps import require as require_dep

require_dep("yaml", "can")

from hil.virtual.dashboard import Dashboard
from hil.virtual.dimmer import Dimmer
from hil.virtual.node import VirtualNode
from hil.virtual.relay import Relay
from hil.virtual.shutter import Shutter
from hil.virtual.store import Store

MDF_NAME = "vactuator.mdf"
DEFAULT_NODE_ID = 0x20
BITRATE = 100000

_CONTROL_NAMES = {
    5: "TURNON", 6: "TURNOFF", 8: "STOP", 20: "DIM_LAMPS", 26: "SYNC",
    30: "TIMED_PULSE_ON", 31: "TIMED_PULSE_OFF",
    34: "SHUTTER_UP", 35: "SHUTTER_DOWN",
    38: "SHUTTER_MIDDLE", 39: "SHUTTER_PRESET",
}

# Channel -> (kind, defaults). Register page 1 overrides per channel
# (type at 0/4/8, zone at 1/5/9, sub at 2/6/10, index at 3/7/11).
_CHANNEL_DEFAULTS = {
    0: ("relay", {}),
    1: ("dimmer", {"edge": Dimmer.TRAILING_EDGE, "ramp_s": 1.5}),
    2: ("shutter", {"course_s": 20.0}),
}
_TYPE_IDS = {"relay": 1, "dimmer": 2, "shutter": 3}
_TYPES_BY_ID = {v: k for k, v in _TYPE_IDS.items()}


def _parse_node_id(text: str) -> int:
    """
    Parse a node id in decimal or 0x-prefixed hex.

    Args:
        text: User input (e.g. "32" or "0x20").

    Returns:
        int: Nickname 1..254.

    Raises:
        argparse.ArgumentTypeError: When out of range or malformed.
    """
    try:
        value = int(text, 0)
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError(
            f"invalid node id {text!r} (use 1..254 or 0x01..0xFE)")
    if not 1 <= value <= 254:
        raise argparse.ArgumentTypeError(
            f"node id {value} out of range 1..254")
    return value


def _publish_mdf() -> Path:
    """Copies the HIL MDF into the ToolBox served mdf/ directory."""
    src = Path(__file__).resolve().parent / "mdf" / MDF_NAME
    dst = Path(__file__).resolve().parents[1] / "mdf" / MDF_NAME
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return dst


def _channel_triple(store: Store, channel: int) -> tuple[str, int, int, int]:
    """
    Reads one channel mapping from registers (page 1 block).

    Args:
        store: Register store (get((page, addr), default)).
        channel: Channel index 0..2.

    Returns:
        tuple: (kind, zone, subzone, index) with node-zone fallback
        for 0xFF overrides.
    """
    base = channel * 4
    kind = _TYPES_BY_ID.get(store.get((1, base), 0) or 0, "relay")
    zone = store.get((0, 0), 1)
    subzone = store.get((0, 1), 2)
    ch_zone = store.get((1, base + 1), zone)
    ch_sub = store.get((1, base + 2), subzone)
    index = store.get((1, base + 3), channel)
    zone = zone if 0xFF == ch_zone else ch_zone
    subzone = subzone if 0xFF == ch_sub else ch_sub
    return kind, zone, subzone, index


def build_actuator(interface: str, channel: str, bitrate: int,
                   nickname: int, store_path: str,
                   heartbeat_s: float) -> tuple[VirtualNode, dict, Store]:
    """
    Builds a VirtualNode with relay+dimmer+shutter from the store.

    Seeds factory defaults for missing registers (zones, per-channel
    triples mirroring corridor-test), publishes the MDF, and wires
    devices by channel index (data[0] dispatch like real actuators).

    Args:
        interface: python-can interface name.
        channel: Interface channel.
        bitrate: CAN bus bitrate in bit/s.
        nickname: VSCP nickname to claim.
        store_path: JSON register file.
        heartbeat_s: Heartbeat period (0 disables).

    Returns:
        tuple: (node (unstarted), {name: device}, store).
    """
    served = _publish_mdf()
    print(f"HIL 0x{nickname:02X}: MDF published to {served}")
    store = Store(store_path, device=f"actuator-0x{nickname:02X}")
    defaults = {(0, 0): 1, (0, 1): 2,
                (1, 0): 1, (1, 1): 1, (1, 2): 2, (1, 3): 0,
                (1, 4): 2, (1, 5): 1, (1, 6): 2, (1, 7): 1,
                (1, 8): 3, (1, 9): 1, (1, 10): 2, (1, 11): 2}
    for (page, addr), value in defaults.items():
        if store.get((page, addr), None) is None:
            store.write(page, addr, value)
    store.save()
    node = VirtualNode(interface=interface, channel=channel,
                       bitrate=bitrate, nickname=nickname,
                       mdf_url=f"vscp.local/mdf/{MDF_NAME}",
                       store_path=store_path)
    node.set_type_names(_CONTROL_NAMES)
    named: dict = {}
    for ch in sorted(_CHANNEL_DEFAULTS):
        kind_default, kwargs = _CHANNEL_DEFAULTS[ch]
        kind, zone, subzone, index = _channel_triple(store, ch)
        if kind not in ("relay", "dimmer", "shutter"):
            kind = kind_default
        if "relay" == kind:
            dev = Relay(zone=zone, subzone=subzone, index=index)
        elif "dimmer" == kind:
            dev = Dimmer(zone=zone, subzone=subzone, index=index,
                         **kwargs)
        else:
            dev = Shutter(zone=zone, subzone=subzone, index=index,
                          **kwargs)
        node.add_device(dev, channel=ch)
        named[f"{kind}_{ch}"] = dev
    return node, named, store


def main(argv: list[str] | None = None) -> int:
    """Parses args, builds the actuator, runs dashboard or headless."""
    parser = argparse.ArgumentParser(description="HIL virtual actuator")
    parser.add_argument("--node-id", type=_parse_node_id,
                        default=DEFAULT_NODE_ID,
                        help="VSCP nickname 1..254 (default: 0x20)")
    parser.add_argument("--channel", default="PCAN_USBBUS2",
                        help="python-can channel (default: PCAN_USBBUS2)")
    parser.add_argument("--interface", default="pcan",
                        help="python-can interface: pcan, gs_usb, slcan, "
                             "socketcan, ... (default: pcan)")
    parser.add_argument("--bitrate", type=int, default=BITRATE,
                        help="CAN bitrate (default: 100000)")
    parser.add_argument("--store", default=None,
                        help="JSON register file "
                             "(default: hil/panels/actuator-0xNN.json)")
    parser.add_argument("--heartbeat", type=float, default=30.0,
                        help="NODE_HEARTBEAT period in seconds, 0 disables "
                             "(default: 30)")
    parser.add_argument("--no-gui", action="store_true",
                        help="Headless loop (CI/system tests)")
    args = parser.parse_args(argv)

    toolbox_root = Path(__file__).resolve().parents[1]
    store_path = args.store
    if store_path is None:
        store_path = f"hil/panels/actuator-0x{args.node_id:02X}.json"
    store_file = Path(store_path)
    if not store_file.is_absolute():
        store_file = toolbox_root / store_file
    store_path = str(store_file)

    try:
        node, named, _store = build_actuator(
            args.interface, args.channel, args.bitrate, args.node_id,
            store_path, args.heartbeat)
    except Exception as exc:  # noqa: BLE001 — no adapter, exit 2
        print(f"HIL 0x{args.node_id:02X}: cannot open "
              f"{args.interface}/{args.channel}: {exc}")
        return 2

    print(f"HIL 0x{args.node_id:02X}: virtual actuator on "
          f"{args.interface}/{args.channel} {args.bitrate} bit/s, "
          f"{len(named)} channels, store {store_path}")
    print(f"HIL 0x{args.node_id:02X}: Ctrl+C to stop.")
    try:
        node.start(heartbeat_s=args.heartbeat)
    except Exception as exc:  # noqa: BLE001 — no adapter, exit 2
        print(f"HIL 0x{args.node_id:02X}: cannot open "
              f"{args.interface}/{args.channel}: {exc}")
        return 2
    if args.no_gui:
        try:
            while True:
                time.sleep(0.05)
                node.tick_devices(time.monotonic())
        except KeyboardInterrupt:
            pass
        finally:
            node.stop()
        print(f"HIL 0x{args.node_id:02X}: stopped.")
        return 0

    dash = Dashboard(named)
    dash.log(f"vactuator up (0x{args.node_id:02X}). Ctrl+C to stop.")
    try:
        last = time.monotonic()
        while True:
            time.sleep(0.05)
            node.tick_devices(time.monotonic())
            if 0.1 <= time.monotonic() - last:
                last = time.monotonic()
                dash.update()
    except KeyboardInterrupt:
        pass
    finally:
        node.stop()
        dash.log("vactuator down.")
    print(f"HIL 0x{args.node_id:02X}: stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
