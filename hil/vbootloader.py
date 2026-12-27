r"""
HIL launcher: VSCP bootloader virtual node (default 0xDD) (TEST ONLY).

Starts a VirtualBootloader that behaves like a regular app node
(NEW_NODE_ONLINE + heartbeat + registers) until the ToolBox sends
ENTER_BOOT_LOADER -- then it switches into bootloader mode and serves
the full firmware-upload sequence (START/DATA/PROGRAM/ACTIVATE).
A successful ACTIVATE returns it to app mode.

Hardware layout (single PCAN-USB adapter):
- PCAN_USBBUS1: ToolBox GUI (firmware upload target = this node id).
- PCAN_USBBUS2: this virtual node (slave answers).

Both channels must sit on the SAME physical CAN bus.

Usage:
    cd <toolbox-root>
    .venv\Scripts\python.exe hil/vbootloader.py --channel PCAN_USBBUS2
    .venv\Scripts\python.exe hil/vbootloader.py --node-id 0x01 --interface gs_usb --channel 00000001:00000002

Keep running, then in the ToolBox: scan -> node answers -> firmware
upload any .bin/.hex; the node stores it to RAM flash and ACTIVATE
returns it to app mode (upload again any time).

@file vbootloader.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hil  # noqa: F401  (bootstrap)
from hil.virtual.vbootloader import VirtualBootloader

DEFAULT_NODE_ID = 0xDD
BITRATE = 100000


def _parse_node_id(text: str) -> int:
    """
    Parse a node id in decimal or 0x-prefixed hex.

    Args:
        text: User input (e.g. "221" or "0xDD").

    Returns:
        int: Nickname 1..254.

    Raises:
        argparse.ArgumentTypeError: When out of range or malformed.
    """
    try:
        value = int(text, 0)
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError(f"invalid node id {text!r} (use 1..254 or 0x01..0xFE)")
    if not 1 <= value <= 254:
        raise argparse.ArgumentTypeError(f"invalid node id {value} (use 1..254 or 0x01..0xFE)")
    return value


def main(argv: list[str] | None = None) -> int:
    """Parses args, starts the virtual bootloader node."""
    parser = argparse.ArgumentParser(description="HIL VSCP bootloader virtual node")
    parser.add_argument("--node-id", type=_parse_node_id, default=DEFAULT_NODE_ID,
                        help="VSCP nickname to claim 1..254, decimal or 0x hex (default: 0xDD)")
    parser.add_argument("--channel", default="PCAN_USBBUS2",
                        help="python-can channel for the slave (default: PCAN_USBBUS2)")
    parser.add_argument("--interface", default="pcan",
                        help="python-can interface: pcan, gs_usb, slcan, socketcan, ... (default: pcan)")
    parser.add_argument("--bitrate", type=int, default=BITRATE,
                        help="CAN bitrate (default: 100000)")
    parser.add_argument("--block-size", type=int, default=2048,
                        help="Flash block size announced in ACK_BOOT_LOADER (default: 2048)")
    parser.add_argument("--num-blocks", type=int, default=50,
                        help="Block count announced in ACK_BOOT_LOADER (default: 50)")
    parser.add_argument("--heartbeat", type=float, default=30.0,
                        help="NODE_HEARTBEAT period in seconds, 0 disables (default: 30)")
    parser.add_argument("--drop-ack-every", type=int, default=0,
                        help="Fault: swallow every Nth CHUNK_ACK, 0 = off (default: 0)")
    parser.add_argument("--corrupt-crc-once", action="store_true",
                        help="Fault: first BLOCK_DATA_ACK carries a bad CRC (default: off)")
    parser.add_argument("--stall-program", type=float, default=0.0,
                        help="Fault: extra delay before PROGRAM ACK in seconds (default: 0)")
    args = parser.parse_args(argv)

    node = VirtualBootloader(interface=args.interface, channel=args.channel,
                             bitrate=args.bitrate, nickname=args.node_id,
                             block_size=args.block_size,
                             num_blocks=args.num_blocks,
                             drop_chunk_ack_every=args.drop_ack_every,
                             corrupt_block_crc_once=args.corrupt_crc_once,
                             stall_program_s=args.stall_program)
    try:
        node.start(announce=True, heartbeat_s=args.heartbeat)
    except Exception as exc:  # noqa: BLE001 -- no adapter, exit 2
        print(f"HIL 0x{args.node_id:02X}: cannot open {args.interface}/{args.channel}: {exc}")
        return 2

    hb = f"heartbeat {args.heartbeat:g}s" if 0.0 < args.heartbeat else "heartbeat off"
    print(f"HIL 0x{args.node_id:02X}: bootloader node on {args.interface}/{args.channel} "
          f"{args.bitrate} bit/s, block {args.block_size} x {args.num_blocks}, {hb}")
    print("HIL 0x%02X: app mode -- upload firmware via ToolBox to enter bootloader." % args.node_id)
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
