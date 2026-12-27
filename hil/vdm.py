r"""
HIL launcher: Decision Matrix virtual node (default 0XDD) (TEST ONLY).

Starts a VirtualNode seeded with 2 standard rows (row 1 selects EXT),
1 EXT row and 1 NG rule, and answers GET_MATRIX_INFO with rows=2,
offset=0, page=1. Serves hil/mdf/vdm.mdf over the ToolBox local HTTP
server path (mdf/vdm.mdf) so "Configure Node" loads the matching MDF.

Hardware layout (single PCAN-USB adapter):
- PCAN_USBBUS1: ToolBox / HIL master session (Node handle).
- PCAN_USBBUS2: this virtual node (slave answers).

Both channels must sit on the SAME physical CAN bus.

Usage:
    cd <toolbox-root>
    .venv\Scripts\python.exe hil/vdm.py --channel PCAN_USBBUS2

Keep running, then in the ToolBox: scan -> Configure Node on the node id ->
Decision Matrix tab shows standard rows + extension + NG rule.

@file vdm.py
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
from hil.profiles.vdm import MATRIX_INFO, SEED, matrix_info_for, seed_for
from hil.virtual.node import VirtualNode

MDF_NAME = "vdm.mdf"
DEFAULT_NODE_ID = 0xDE
BITRATE = 100000


def _parse_node_id(text: str) -> int:
    """
    Parse a node id in decimal or 0x-prefixed hex.

    Args:
        text: User input (e.g. "222" or "0XDD").

    Returns:
        int: Nickname 0..254.

    Raises:
        argparse.ArgumentTypeError: When out of range or malformed.
    """
    try:
        value = int(text, 0)
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError(f"invalid node id {text!r} (use 1..254 or 0x01..0xFE)")
    if not 1 <= value <= 254:
        raise argparse.ArgumentTypeError(f"node id {value} out of range 1..254")
    return value


def _publish_mdf() -> Path:
    """Copies the HIL MDF into the ToolBox served mdf/ directory."""
    src = Path(__file__).resolve().parent / "mdf" / MDF_NAME
    dst = Path(__file__).resolve().parents[1] / "mdf" / MDF_NAME
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return dst


def main(argv: list[str] | None = None) -> int:
    """Parses args, seeds and starts the virtual node."""
    parser = argparse.ArgumentParser(description="HIL Decision Matrix virtual node")
    parser.add_argument("--node-id", type=_parse_node_id, default=DEFAULT_NODE_ID,
                        help="VSCP nickname to claim 1..254, decimal or 0x hex (default: 0XDD)")
    parser.add_argument("--channel", default="PCAN_USBBUS2",
                        help="python-can channel for the slave (default: PCAN_USBBUS2)")
    parser.add_argument("--interface", default="pcan",
                        help="python-can interface: pcan, gs_usb, slcan, socketcan, ... (default: pcan)")
    parser.add_argument("--bitrate", type=int, default=BITRATE,
                        help="CAN bitrate (default: 100000)")
    parser.add_argument("--heartbeat", type=float, default=30.0,
                        help="NODE_HEARTBEAT period in seconds, 0 disables (default: 30)")
    parser.add_argument("--variant", choices=("std", "ext", "ng", "all"), default="all",
                        help="DM blocks to seed: std (2 standard rows), ext (std row 1 selects EXT + 1 EXT row), "
                             "ng (1 NG rule at the MDF-declared <dm-ng> page), "
                             "all (default: like a full-featured node)")
    args = parser.parse_args(argv)

    served = _publish_mdf()
    print(f"HIL 0x{args.node_id:02X}: MDF published to {served}")

    node = VirtualNode(interface=args.interface, channel=args.channel,
                       bitrate=args.bitrate, nickname=args.node_id,
                       mdf_url="vscp.local/mdf/vdm.mdf")
    info = matrix_info_for(args.variant)
    node.set_matrix_info(info['rows'], info['offset'], info['page'])
    for (page, addr), value in seed_for(args.variant).items():
        node.write_reg(page, addr, value)

    try:
        node.start(heartbeat_s=args.heartbeat)
    except Exception as exc:  # noqa: BLE001 — no adapter, exit 2
        print(f"HIL 0x{args.node_id:02X}: cannot open {args.interface}/{args.channel}: {exc}")
        return 2

    hb = f"heartbeat {args.heartbeat:g}s" if 0.0 < args.heartbeat else "heartbeat off"
    print(f"HIL 0x{args.node_id:02X}: virtual node running on {args.interface}/{args.channel} "
          f"{args.bitrate} bit/s, nickname 0x{args.node_id:02X}, {hb}")
    print("HIL 0x%02X: Ctrl+C to stop." % args.node_id)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        node.stop()
    print(f"HIL 0x{args.node_id:02X}: stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
