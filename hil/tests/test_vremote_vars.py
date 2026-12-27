r"""
HIL round-trip test: Remote Variables seed on virtual node 0xDD (no HW).

Spins a VirtualNode on a virtual CAN bus, seeds every type, reads back
via python-can directly (extended-page protocol), decodes with
vscp/remote_vars and compares against EXPECTED.

Run without hardware:
    .venv\Scripts\python.exe -m pytest hil/tests/test_vremote_vars.py -q

@file test_vremote_vars.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import can

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hil.profiles.vremote_vars import EXPECTED, PROFILE_REGS, SEED
from hil.virtual.node import VirtualNode

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vscp"))
from remote_vars import decode_value, encode_value

from hil.profiles.vremote_vars import PROFILE_REGS as _REGS  # noqa: F401 (re-export check)

TYPE_OF = {
    "RV_BOOL": ("bool", 0, 2), "RV_INT8": ("int8_t", 0, 0),
    "RV_UINT8": ("uint8_t", 0, 0), "RV_INT16": ("int16_t", 0, 0),
    "RV_UINT16": ("uint16_t", 0, 0), "RV_INT32": ("int32_t", 0, 0),
    "RV_UINT32": ("uint32_t", 0, 0), "RV_INT64": ("int64_t", 0, 0),
    "RV_UINT64": ("uint64_t", 0, 0), "RV_FLOAT": ("float", 0, 0),
    "RV_DOUBLE": ("double", 0, 0), "RV_DATE": ("date", 0, 0),
    "RV_TIME": ("time", 0, 0), "RV_STRING": ("string", 8, 0),
    "RV_BLOCK": ("block", 4, 0),
}

NICK = 0xDD


def _span(rv_type):
    """Register span for a type (bool special-cased to 1)."""
    from remote_vars import type_size as _ts
    return 1 if "bool" == rv_type else _ts(rv_type, 0)


def _send_recv(bus, cls, typ, data, chunks=1, timeout=2.0):
    """Sends an extended frame and collects indexed slave responses."""
    can_id = (3 << 26) | ((cls & 0x1FF) << 16) | ((typ & 0xFF) << 8) | NICK
    bus.send(can.Message(arbitration_id=can_id, data=bytes(data),
                         is_extended_id=True))
    got = {}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and len(got) < chunks:
        msg = bus.recv(timeout=0.2)
        if msg is None or not msg.is_extended_id:
            continue
        rcls = (msg.arbitration_id >> 16) & 0x1FF
        rtyp = (msg.arbitration_id >> 8) & 0xFF
        if 0 == rcls and 39 == rtyp:
            got[msg.data[0]] = list(msg.data[4:8])
    if len(got) < chunks:
        return None
    return [got[i] for i in sorted(got)[:chunks]]


def test_remote_vars_roundtrip():
    """Seeds all types on a virtual bus and verifies decoded values."""
    node = VirtualNode(interface="virtual", channel="vremote-test",
                       bitrate=100000, nickname=NICK)
    for (page, addr), value in SEED.items():
        node.write_reg(page, addr, value)
    node.start()
    try:
        bus = can.interface.Bus(interface="virtual", channel="vremote-test",
                                bitrate=100000, receive_own_messages=False)
        try:
            for name, want in EXPECTED.items():
                page, addr = PROFILE_REGS[name]
                rv_type, size, bitpos = TYPE_OF[name]
                span = size if rv_type in ("string", "block") else _span(rv_type)
                chunks = (span + 3) // 4
                resp = _send_recv(bus, 0, 37, [NICK, page >> 8, page & 0xFF,
                                               addr, span], chunks=chunks)
                assert resp is not None, f"{name}: missing {chunks} packets"
                raw = bytes([b for pkt in resp for b in pkt][:span])
                got = decode_value(rv_type, raw, bitpos if "bool" == rv_type else 0)
                assert got == want, f"{name}: {got!r} != {want!r}"
                # write-back: encode the display form and verify echo
                enc = encode_value(rv_type, got, size, bitpos)
                assert enc is not None, f"{name}: encode failed"
                assert enc == raw[:len(enc)], f"{name}: round-trip mismatch"
        finally:
            bus.shutdown()
    finally:
        node.stop()


def test_date_time_invalid_rejected():
    """Invalid date/time inputs are rejected (None), never encoded."""
    from remote_vars import validate_value
    for bad in ["32-01-2024", "01-13-2024", "29-02-2023", "29-02-1900",
                "31-04-2024", "20/11/2026", "20-11-26", "2026-11-20",
                "24:00:00", "12:60:00", "12:00:60", "12-00-00"]:
        assert validate_value('date' if '-' in bad or '/' in bad else 'time',
                              bad) is not None, bad
    for good in ["29-02-2024", "29-02-2000", "31-12-9999", "01-01-0000",
                 "00:00:00", "23:59:59"]:
        assert validate_value('date' if '-' in good else 'time',
                              good) is None, good
