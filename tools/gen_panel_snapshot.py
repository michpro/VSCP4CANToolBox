r"""Regenerates the touch_switch profile snapshot (registers + schema).

The twin is self-contained: VSCP4CANToolBox never vendors firmware files, so
the panel data is embedded. This script is the only bridge to the firmware
checkout - run it after a register or MDF change and review the diff.

Sources (firmware project, not part of this repository):
    src/common/system_registers.h   -> hil/profiles/touch_switch/registers.py
    mdf/touch_switch.mdf            -> hil/profiles/touch_switch/schema.py

The firmware checkout is located with ``VSCP_FIRMWARE_ROOT`` or, when the
repository sits in the monorepo layout, the sibling ``firmware/`` directory
(two levels above this repository). ``VSCP_PANEL_MDF`` overrides the MDF path.

Usage:
    .venv\\Scripts\\python.exe tools/gen_panel_snapshot.py
    .venv\\Scripts\\python.exe tools/gen_panel_snapshot.py --check

@file gen_panel_snapshot.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PROFILE = REPO / "hil" / "profiles" / "touch_switch"


def _default_firmware_root() -> Path:
    """Firmware checkout root: env var, sibling firmware/ layout or cwd.

    Returns:
        Path: Candidate firmware checkout (missing source reported later).
    """
    env = os.environ.get("VSCP_FIRMWARE_ROOT")
    if env:
        return Path(env)
    sibling = REPO.parents[1] if 1 < len(REPO.parents) else Path(".")
    if (sibling / "src" / "common" / "system_registers.h").is_file():
        return sibling
    return Path(".")


FIRMWARE_ROOT = _default_firmware_root()
HEADER = FIRMWARE_ROOT / "src" / "common" / "system_registers.h"
MDF = Path(os.environ.get("VSCP_PANEL_MDF", FIRMWARE_ROOT / "mdf" / "touch_switch.mdf"))

_CONST = re.compile(
    r"constexpr\s+uint\d+_t\s+(\w+)\s*\{\s*(0x[0-9A-Fa-f]+|\d+)\s*\}")


def _parse_header(path: Path) -> dict[str, int]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return {name: int(value, 0) for name, value in _CONST.findall(text)}


def _registers_block(snapshot: dict[str, int]) -> str:
    items = sorted(snapshot.items())
    lines = []
    for i in range(0, len(items), 4):
        lines.append("    " + " ".join(f"{n!r}: 0x{v:X}," for n, v in items[i:i + 4]))
    return "\n".join(lines)


def _schema_from_mdf(path: Path):
    sys.path.insert(0, str(REPO))
    from vscp.mdf_parser import MdfParser
    parser = MdfParser()
    parser.parse(path.read_text(encoding="utf-8", errors="replace"))
    rows = []
    for page, regs in (parser.get_registers_info() or {}).items():
        for addr, rec in regs.items():
            name = rec.get('name') or ''
            if isinstance(name, dict):
                name = name.get('en', '') or next(iter(name.values()), '')
            rows.append((page, addr, str(name), rec))
    return rows


def _int(value):
    try:
        return int(str(value), 0)
    except (TypeError, ValueError):
        return None


def _schema_block(path: Path) -> tuple[str, str]:
    rows = _schema_from_mdf(path)
    names = sorted({name for _, _, name, _ in rows})
    index = {name: i for i, name in enumerate(names)}
    names_text = "\n".join(
        "    " + " ".join(f"{n!r}," for n in names[i:i + 2])
        for i in range(0, len(names), 2))
    row_lines = []
    for page, addr, name, rec in sorted(rows):
        default = _int(rec.get('default')) or 0
        low, high = _int(rec.get('min')), _int(rec.get('max'))
        access = str(rec.get('access', 'rw'))
        args = [str(page), f"0x{addr:02X}", str(index[name]), str(default)]
        if low is not None or high is not None or access != 'rw':
            args.append('None' if low is None else str(low))
            args.append('None' if high is None else str(high))
            if access != 'rw':
                args.append(repr(access))
        row_lines.append(f"    ({', '.join(args)}),")
    return names_text, "\n".join(row_lines)


def _replace_between(text: str, start_marker: str,
                     replacement: str) -> str:
    """Replaces the block that starts right after start_marker.

    The end is found by bracket balance from the marker's last character
    ('{' or '('), so glued closers (``0),)``) and nested literals are
    handled; quoted strings are skipped while counting.

    Args:
        text: Source text.
        start_marker: Marker ending with the opening bracket of the block.
        replacement: New block content (written with surrounding newlines).

    Returns:
        str: Text with the block replaced.
    """
    start = text.index(start_marker) + len(start_marker)
    opener = start_marker.rstrip()[-1]
    closer = {'{': '}', '(': ')'}[opener]
    depth = 1
    i = start
    quote = None
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == '\\':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if 0 == depth:
                break
        i += 1
    return text[:start] + "\n" + replacement + "\n" + text[i:]


def main(argv=None) -> int:
    """Regenerates (or checks, with --check) the touch_switch snapshot.

    Args:
        argv: Command-line arguments (None = sys.argv[1:]).

    Returns:
        int: Exit code (0 ok, 1 stale in --check mode, 2 missing source).
    """
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--check', action='store_true',
                    help='exit 1 when the snapshot is stale (CI gate)')
    args = ap.parse_args(argv)

    for path in (HEADER, MDF):
        if not path.is_file():
            print(f'missing source: {path}')
            return 2

    header = _parse_header(HEADER)
    names_text, rows_text = _schema_block(MDF)

    reg_path = PROFILE / 'registers.py'
    sch_path = PROFILE / 'schema.py'
    reg_new = _replace_between(reg_path.read_text(encoding='utf-8'),
                               'EMBEDDED: dict[str, int] = {\n',
                               _registers_block(header))
    sch_text = sch_path.read_text(encoding='utf-8')
    sch_new = _replace_between(sch_text, '_NAMES: tuple[str, ...] = (\n',
                               names_text)
    sch_new = _replace_between(sch_new, '_ROWS: tuple = (\n', rows_text)

    stale = []
    if reg_new != reg_path.read_text(encoding='utf-8'):
        stale.append('registers.py')
        if not args.check:
            reg_path.write_text(reg_new, encoding='utf-8')
    if sch_new != sch_text:
        stale.append('schema.py')
        if not args.check:
            sch_path.write_text(sch_new, encoding='utf-8')

    if args.check:
        if stale:
            print('STALE: ' + ', '.join(stale))
            return 1
        print('OK: snapshot in sync with the firmware sources')
        return 0
    print('updated: ' + (', '.join(stale) if stale else 'nothing changed'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
