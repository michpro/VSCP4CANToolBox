r"""HIL register restore — v1 backup to v2 layout (TEST ONLY).

Translates a backup JSON (page/addr/value, layout v1) to the v2 family
template and writes it to the panel. Run AFTER flashing v2 firmware and
a factory reset (restoreFactoryDefaults stamps STRUCT_VERSION=1).

Mapping v1 -> v2 (page 0):
  0x00,0x01 zone/subzone : unchanged
  0x02 control           : unchanged (bit 6 free -> STANDALONE)
  0x03-0x0D values       : +0x0D (0x03->0x10 ... 0x0D->0x1A)
  0x0E-0x0F temp RO      : skipped (live readout)
  0x10-0x24 palette      : +0x20 (0x10->0x30 ... 0x24->0x44)
  0x40+ metadata/diag    : skipped (firmware-managed)
Pages 1-2: identical layout, copied verbatim.

Usage:
    .venv\Scripts\python.exe hil/restore.py --panel 1
        --interface pcan --channel PCAN_USBBUS1
        --backup ../../temp/panel-backup-YYYYMMDD-HHMMSS.json
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hil  # noqa: F401  (bootstrap)
from hil.core.session import open as open_session
from hil.core.node import Node

# (page, v1addr) -> v2addr. None = skip (RO / firmware-managed).
V1_TO_V2 = {}
for _a in (0x00, 0x01, 0x02):
    V1_TO_V2[(0, _a)] = _a
for _v1 in range(0x03, 0x0E):
    V1_TO_V2[(0, _v1)] = _v1 + 0x0D
for _v1 in range(0x10, 0x25):
    V1_TO_V2[(0, _v1)] = _v1 + 0x20


def translate(regs):
    """Map v1 backup entries to (page, v2addr, value); skip RO/managed.

    Args:
        regs: Backup entries [{'page', 'addr', 'value'}, ...].

    Returns:
        list: [(page, v2_addr, value), ...] for writable registers only.
    """
    out = []
    for r in regs:
        page, addr, val = r["page"], r["addr"], r["value"]
        if 1 == page or 2 == page:
            out.append((page, addr, val))
        elif (page, addr) in V1_TO_V2:
            out.append((page, V1_TO_V2[(page, addr)], val))
    return out


def main(argv=None) -> int:
    """CLI entry: translates a v1 backup and restores it on a v2 panel.

    Args:
        argv: Command-line arguments (None = sys.argv[1:]).

    Returns:
        int: Process exit code (0 ok, 2 harness error).
    """
    parser = argparse.ArgumentParser(description="HIL register restore v1->v2")
    parser.add_argument("--panel", type=int, default=1)
    parser.add_argument("--interface", default="pcan")
    parser.add_argument("--channel", default="PCAN_USBBUS1")
    parser.add_argument("--bitrate", type=int, default=100000)
    parser.add_argument("--backup", required=True)
    parser.add_argument("--dry-run", action="store_true",
                        help="print translation, write nothing")
    args = parser.parse_args(argv)

    data = json.loads(Path(args.backup).read_text(encoding="utf-8"))
    plan = translate(data["registers"])
    print(f"HIL: restore plan {len(plan)} writes "
          f"(from {len(data['registers'])} backup entries)")

    if args.dry_run:
        for page, addr, val in plan:
            print(f"  p{page} {addr:#04x} <- {val}")
        return 0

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
        fails = 0
        for page, addr, val in plan:
            ok = node.write_raw(page, addr, [val])
            if not ok:
                print(f"HIL: write failed p{page} {addr:#04x} <- {val}")
                fails += 1
            time.sleep(0.02)
        # Verify: read back and compare.
        mism = 0
        for page, addr, val in plan:
            back = node.read_raw(page, addr, 1)
            if back is None or back[0] != val:
                print(f"HIL: verify mismatch p{page} {addr:#04x}: "
                      f"wrote {val}, read {back}")
                mism += 1
        print(f"HIL: restore done: {len(plan)} writes, "
              f"{fails} failures, {mism} mismatches")
        return 1 if (0 != fails or 0 != mism) else 0
    finally:
        try:
            session.close()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
