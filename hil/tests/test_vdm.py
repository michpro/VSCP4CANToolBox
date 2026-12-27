r"""
HIL round-trip test: Decision Matrix seed on virtual node 0xDE (no HW).

Spins a VirtualNode with the standard + EXT + NG seed from
hil/profiles/vdm.py, reads back via python-can directly and decodes
with vscp/dm_codec (GET_MATRIX_INFO + indexed register rows + NG blob).

Run without hardware:
    .venv\Scripts\python.exe -m pytest hil/tests/test_vdm.py -q

@file test_vdm.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import can

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hil.profiles.vdm import (EXPECTED_EXT, EXPECTED_STD, MATRIX_INFO, NG_LOC,
                              PAGED_FLAT, PAGED_MATRIX_INFO, SEED)
from hil.virtual.node import VirtualNode

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vscp"))
from dm_codec import (  # noqa: E402
    NG_PAR_DATA,
    ROW_SIZE,
    decode_ext_row,
    decode_ng_ruleset,
    decode_std_row,
    detect_variants,
    ext_row_location,
    std_row_location,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vscp"))
from mdf_parser import MdfParser  # noqa: E402


def _ng_loc_from_mdf() -> dict:
    """Reads <dm-ng page size/> from hil/mdf/vdm.mdf (single source of truth)."""
    mdf_path = Path(__file__).resolve().parent.parent / "mdf" / "vdm.mdf"
    parser = MdfParser()
    parser.parse(mdf_path.read_text(encoding="utf-8"))
    info = parser.get_decision_matrix_info()
    loc = info.get('ng', None)
    assert isinstance(loc, dict), f"vdm.mdf declares no <dm-ng>: {info!r}"
    assert loc == NG_LOC, f"vdm.mdf <dm-ng> {loc!r} != hil profile NG_LOC {NG_LOC!r}"
    return loc

NICK = 0xDE


def _send_recv(bus, cls, typ, data, chunks=1, timeout=2.0):
    """Sends an extended frame and collects indexed type-39 responses."""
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


def _send_recv_single(bus, cls, typ, data, rtyp, timeout=2.0):
    """Sends an extended frame and waits for one response of type rtyp."""
    can_id = (3 << 26) | ((cls & 0x1FF) << 16) | ((typ & 0xFF) << 8) | NICK
    bus.send(can.Message(arbitration_id=can_id, data=bytes(data),
                         is_extended_id=True))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        msg = bus.recv(timeout=0.2)
        if msg is None or not msg.is_extended_id:
            continue
        rcls = (msg.arbitration_id >> 16) & 0x1FF
        got_typ = (msg.arbitration_id >> 8) & 0xFF
        if 0 == rcls and rtyp == got_typ:
            return list(msg.data)
    return None


def test_dm_matrix_info():
    """GET_MATRIX_INFO (33) answers [rows, offset, pageMSB, pageLSB]."""
    node = VirtualNode(interface="virtual", channel="vdm-test",
                       bitrate=100000, nickname=NICK)
    node.set_matrix_info(MATRIX_INFO['rows'], MATRIX_INFO['offset'], MATRIX_INFO['page'])
    node.start()
    try:
        bus = can.interface.Bus(interface="virtual", channel="vdm-test",
                                bitrate=100000, receive_own_messages=False)
        try:
            resp = _send_recv_single(bus, 0, 33, [NICK], 34)
            assert resp is not None, "no Type 34 response"
            assert [resp[0], resp[1]] == [MATRIX_INFO['rows'], MATRIX_INFO['offset']], resp
            assert (resp[2] << 8) | resp[3] == MATRIX_INFO['page'], resp
        finally:
            bus.shutdown()
    finally:
        node.stop()


def test_dm_std_ext_ng_roundtrip():
    """Reads seed rows + EXT row + NG blob and verifies the codec."""
    node = VirtualNode(interface="virtual", channel="vdm-test2",
                       bitrate=100000, nickname=NICK)
    node.set_matrix_info(MATRIX_INFO['rows'], MATRIX_INFO['offset'], MATRIX_INFO['page'])
    for (page, addr), value in SEED.items():
        node.write_reg(page, addr, value)
    node.start()
    try:
        bus = can.interface.Bus(interface="virtual", channel="vdm-test2",
                                bitrate=100000, receive_own_messages=False)
        try:
            # Standard rows (8 bytes = 2 chunks).
            std_rows = []
            for idx in range(MATRIX_INFO['rows']):
                loc_page, loc_off = std_row_location(idx, MATRIX_INFO['page'], MATRIX_INFO['offset'])
                resp = _send_recv(bus, 0, 37, [NICK, loc_page >> 8, loc_page & 0xFF,
                                               loc_off, ROW_SIZE], chunks=2)
                assert resp is not None, f"row {idx}: missing packets"
                raw = bytes([b for pkt in resp for b in pkt][:ROW_SIZE])
                std = decode_std_row(raw)
                assert std == EXPECTED_STD[idx], f"row {idx}: {std} != {EXPECTED_STD[idx]}"
                std_rows.append(std)
            # EXT row 1 exposed after the std block.
            loc_page, loc_off = ext_row_location(1, MATRIX_INFO['rows'],
                                                 MATRIX_INFO['page'], MATRIX_INFO['offset'])
            resp = _send_recv(bus, 0, 37, [NICK, loc_page >> 8, loc_page & 0xFF,
                                           loc_off, ROW_SIZE], chunks=2)
            assert resp is not None, "EXT: missing packets"
            ext = decode_ext_row(bytes([b for pkt in resp for b in pkt][:ROW_SIZE]))
            assert ext == EXPECTED_EXT, f"{ext} != {EXPECTED_EXT}"
            # Variant detection: std + ext present.
            variant = detect_variants(MATRIX_INFO, std_rows, None)
            assert True is variant['std'] and True is variant['ext'], variant
            assert False is variant['ng'], variant
            # NG blob (page from MDF <dm-ng>): count 1 + one 7-byte rule;
            # DATA alias check. Page comes from the MDF, never a hardcoded
            # default — the test asserts MDF == profile mirror first.
            ng_loc = _ng_loc_from_mdf()
            resp = _send_recv(bus, 0, 37, [NICK, ng_loc['page'] >> 8, ng_loc['page'] & 0xFF,
                                           0x00, 8], chunks=2)
            assert resp is not None, "NG: missing packets"
            blob = bytes([b for pkt in resp for b in pkt][:8])
            assert 1 == blob[0], blob
            info = decode_ng_ruleset(blob)
            assert [] == info['errors'], info
            rule = info['rules'][0]
            assert True is rule['valid'], rule
            assert 20 == rule['conditions'][0]['value'], rule
            assert NG_PAR_DATA != rule['conditions'][0]['par'], rule
        finally:
            bus.shutdown()
    finally:
        node.stop()


def test_dm_register_write_echoes_values():
    """A write ack carries the stored values (like the firmware).

    vscp_core_handleProtocolExtendedPageWriteRegister answers with the
    written register values in data[4..]; write_span treats an ack
    without them as a failed write and aborts the remaining chunks.
    """
    node = VirtualNode(interface="virtual", channel="vdm-test-ack",
                       bitrate=100000, nickname=NICK)
    node.set_matrix_info(MATRIX_INFO['rows'], MATRIX_INFO['offset'], MATRIX_INFO['page'])
    node.start()
    try:
        bus = can.interface.Bus(interface="virtual", channel="vdm-test-ack",
                                bitrate=100000, receive_own_messages=False)
        try:
            values = [0x11, 0x22, 0x33]
            resp = _send_recv_single(bus, 0, 38, [NICK, 0x00, 0x02, 0x10] + values, 39)
            assert resp is not None, "no ack"
            assert values == resp[4:4 + len(values)], resp
        finally:
            bus.shutdown()
    finally:
        node.stop()


def test_dm_ng_blob_write_persists():
    """A full NG blob written through the register protocol reads back.

    The ToolBox rewrites the whole rule set (count + rules) on save. This
    exercises the same path: write the blob bytes, read them back and
    decode, so a write that silently drops bytes fails here.
    """
    node = VirtualNode(interface="virtual", channel="vdm-test-ng-write",
                       bitrate=100000, nickname=NICK)
    node.set_matrix_info(MATRIX_INFO['rows'], MATRIX_INFO['offset'], MATRIX_INFO['page'])
    for (page, addr), value in SEED.items():
        node.write_reg(page, addr, value)
    node.start()
    try:
        bus = can.interface.Bus(interface="virtual", channel="vdm-test-ng-write",
                                bitrate=100000, receive_own_messages=False)
        try:
            ng_loc = _ng_loc_from_mdf()
            # count 1 + one rule built by the codec: action 0x06,
            # par 0x02, condition [EQUAL][TYPE][5].
            new_blob = bytes([1, 6, 6, 2, 1, 2, 5])
            # One register write carries 4 payload bytes: send the blob
            # in chunks like the ToolBox transport does.
            for offset in range(0, len(new_blob), 4):
                chunk = list(new_blob[offset:offset + 4])
                payload = [NICK, ng_loc['page'] >> 8, ng_loc['page'] & 0xFF,
                           offset] + chunk
                resp = _send_recv(bus, 0, 38, payload, chunks=1)
                assert resp is not None, f"NG write at {offset}: no response"
            read = _send_recv(bus, 0, 37,
                              [NICK, ng_loc['page'] >> 8, ng_loc['page'] & 0xFF,
                               0x00, len(new_blob)], chunks=2)
            assert read is not None, "NG read-back: missing packets"
            blob = bytes([b for pkt in read for b in pkt][:len(new_blob)])
            assert new_blob == blob, (new_blob, blob)
            info = decode_ng_ruleset(blob)
            assert [] == info['errors'], info
            rule = info['rules'][0]
            assert True is rule['valid'], rule
            assert 0x06 == rule['action'], rule
        finally:
            bus.shutdown()
    finally:
        node.stop()


def _paged_get_index(bus) -> int | None:
    """Reads the current paged index via 0x7E."""
    resp = _send_recv(bus, 0, 37, [NICK, 0, 0, 0x7E, 1])
    if resp is None:
        return None
    return int(resp[0][0]) & 0xFF


def _paged_set_index(bus, index: int) -> bool:
    """Sets the paged index via 0x7E (firmware clamps out-of-range)."""
    resp = _send_recv(bus, 0, 38, [NICK, 0, 0, 0x7E, index & 0xFF])
    return resp is not None


def _paged_read_value(bus) -> int | None:
    """Reads the DM byte at the current index via 0x7F."""
    resp = _send_recv(bus, 0, 37, [NICK, 0, 0, 0x7F, 1])
    if resp is None:
        return None
    return int(resp[0][0]) & 0xFF


def _paged_write_value(bus, value: int) -> bool:
    """Stores one DM byte at the current index via 0x7F."""
    resp = _send_recv(bus, 0, 38, [NICK, 0, 0, 0x7F, value & 0xFF])
    return resp is not None


def _paged_read_byte(bus, index: int) -> int | None:
    """One _read_paged_row cycle: index via 0x7E, value via 0x7F."""
    if not _paged_set_index(bus, index):
        return None
    return _paged_read_value(bus)


def _paged_write_byte(bus, index: int, value: int) -> bool:
    """One _write_paged_row cycle: index via 0x7E, value via 0x7F."""
    if not _paged_set_index(bus, index):
        return False
    return _paged_write_value(bus, value)


def test_dm_paged_roundtrip():
    """Paged 0x7E/0x7F window reads the flat DM image, writes persist."""
    node = VirtualNode(interface="virtual", channel="vdm-test-paged",
                       bitrate=100000, nickname=NICK)
    node.set_matrix_info(PAGED_MATRIX_INFO['rows'], PAGED_MATRIX_INFO['offset'],
                         PAGED_MATRIX_INFO['page'])
    node.set_paged_dm(PAGED_FLAT)
    node.start()
    try:
        bus = can.interface.Bus(interface="virtual", channel="vdm-test-paged",
                                bitrate=100000, receive_own_messages=False)
        try:
            resp = _send_recv_single(bus, 0, 33, [NICK], 34)
            assert resp is not None, "no Type 34 response"
            assert [resp[0], resp[1]] == [PAGED_MATRIX_INFO['rows'], 0x7E], resp
            assert 0 == ((resp[2] << 8) | resp[3]), resp
            for pos, want in enumerate(PAGED_FLAT):
                got = _paged_read_byte(bus, pos)
                assert want == got, f"byte {pos}: {got} != {want}"
            assert True is _paged_write_byte(bus, 6, 0x09)
            assert 0x09 == _paged_read_byte(bus, 6)
            assert True is _paged_write_byte(bus, 6, 0x05)
            assert 0x05 == _paged_read_byte(bus, 6)
            std = decode_std_row(bytes(
                _paged_read_byte(bus, pos) for pos in range(ROW_SIZE)))
            assert std == EXPECTED_STD[0], std
        finally:
            bus.shutdown()
    finally:
        node.stop()


def test_dm_paged_index_clamp():
    """Out-of-range 0x7E writes leave the index unchanged (firmware)."""
    node = VirtualNode(interface="virtual", channel="vdm-test-clamp",
                       bitrate=100000, nickname=NICK)
    node.set_matrix_info(PAGED_MATRIX_INFO['rows'], PAGED_MATRIX_INFO['offset'],
                         PAGED_MATRIX_INFO['page'])
    node.set_paged_dm(PAGED_FLAT)
    node.start()
    try:
        bus = can.interface.Bus(interface="virtual", channel="vdm-test-clamp",
                                bitrate=100000, receive_own_messages=False)
        try:
            assert True is _paged_set_index(bus, 3)
            assert 3 == _paged_get_index(bus)
            assert PAGED_FLAT[3] == _paged_read_value(bus)
            assert True is _paged_set_index(bus, 0xFF)
            assert 3 == _paged_get_index(bus)
            assert PAGED_FLAT[3] == _paged_read_value(bus)
        finally:
            bus.shutdown()
    finally:
        node.stop()


def test_dm_seed_rows_catch_single_class_only():
    """Seed rows use full 9-bit masks (spec: one class = all mask bits 1).

    Guards the HIL seed against an 8-bit mask without CLASS_MASK_BIT8:
    mask 0xFF + filter 20 would also catch class 276 (0x114), and the
    editor would rightly show Catches: C20, C276.
    """
    for idx, want in ((0, 20), (1, 30)):
        row = dict(EXPECTED_STD[idx])
        mask = row['class_mask'] & 0xFF
        filt = row['class_filter'] & 0xFF
        if 0 != row['flags'] & 0x02:
            mask |= 0x100
        if 0 != row['flags'] & 0x01:
            filt |= 0x100
        assert 0x1FF == mask, f"row {idx}: mask {mask:#05x} is not full 9-bit"
        caught = [cand for cand in range(512) if filt == (cand & mask)]
        assert [want] == caught, f"row {idx}: catches {caught}, want [{want}]"
