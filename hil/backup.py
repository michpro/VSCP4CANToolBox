r"""HIL register backup — full EEPROM-backed map dump to JSON (TEST ONLY).

Reads all R/W app registers (page 0/1/2, 0x00-0x7F) in blocks and stores
{name, page, addr, value} plus firmware version. Skips live read-only
registers (temp 0x0E-0x0F, metadata 0x40-0x43) — those are re-read, not
restored. Output goes to temp/ (panel-specific, never committed).

Usage:
    .venv\Scripts\python.exe hil/backup.py --panel 1
        --interface pcan --channel PCAN_USBBUS1
        --out ../../temp/panel-backup-YYYYMMDD-HHMMSS.json
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hil  # noqa: F401  (bootstrap)
from hil.core.session import open as open_session
from hil.core.node import Node

# Live read-only registers: re-read on demand, never restored.
SKIP = {(0, 0x0E), (0, 0x0F), (0, 0x40), (0, 0x41), (0, 0x42), (0, 0x43)}
PAGES = (0, 1, 2)
CHUNK = 16


def main(argv=None) -> int:
    """CLI entry: reads the panel registers and writes them as JSON.

    Args:
        argv: Command-line arguments (None = sys.argv[1:]).

    Returns:
        int: Process exit code (0 ok, 2 harness error).
    """
    parser = argparse.ArgumentParser(description="HIL register backup")
    parser.add_argument("--panel", type=int, default=1)
    parser.add_argument("--interface", default="pcan")
    parser.add_argument("--channel", default="PCAN_USBBUS1")
    parser.add_argument("--bitrate", type=int, default=100000)
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    try:
        session = open_session(interface=args.interface,
                               channel=args.channel, bitrate=args.bitrate)
        node = Node(session, nickname=args.panel, profile=None)
    except Exception as exc:
        print(f"HIL: harness error: {type(exc).__name__}: {exc}")
        return 2

    try:
        if not session.probe(args.panel):
            print(f"HIL: panel {args.panel:#04x} absent")
            return 1
        regs = []
        for page in PAGES:
            addr = 0x00
            while addr <= 0x7F:
                end = min(addr + CHUNK, 0x80)
                # Shrink the chunk around skipped addresses so one live
                # register does not split an otherwise contiguous block.
                while addr < end and (page, addr) in SKIP:
                    addr += 1
                if addr >= end:
                    continue
                stop = addr
                while stop < end and (page, stop) not in SKIP:
                    stop += 1
                values = node.read_raw(page, addr, stop - addr)
                if values is None:
                    print(f"HIL: read failed page {page} addr {addr:#04x}")
                    return 1
                for off, val in enumerate(values):
                    regs.append({"page": page, "addr": addr + off,
                                 "value": val})
                addr = stop
        fw = node.read_raw(0, 0x94, 3)
        struct_ver = node.read_raw(0, 0x40, 1)
        data = {
            "panel": args.panel,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "firmware": fw,
            "struct_version": struct_ver,
            "registers": regs,
        }
    finally:
        try:
            session.close()
        except Exception:
            pass

    out = args.out or str(Path(__file__).resolve().parents[2] / ".." / "temp" /
                          f"panel-backup-{datetime.now():%Y%m%d-%H%M%S}.json")
    Path(out).write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"HIL: backup {len(regs)} registers -> {out} "
          f"(fw={fw} struct={struct_ver})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
