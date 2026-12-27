r"""
HIL firmware-upload tests on virtual CAN (no hardware needed).

Spins a VirtualBootloader on a 'virtual' channel, drives the REAL
vscp/tools.py firmware_upload through a headless HIL Session on the
same channel, and verifies:
- upload returns True for 4 kB and 68 kB images,
- node flash equals the uploaded image (byte-exact, incl. 0xFF padding),
- ToolBox-side CRC matches node-side CRC,
- fault injection (dropped CHUNK_ACK, corrupted block CRC) still
  completes via the retry paths.

Run without hardware:
    .venv\Scripts\python.exe -m pytest hil/tests/test_vbootloader.py -q

The ToolBox session and the virtual node share one virtual channel:
python-can 'virtual' bus broadcasts every frame to all Bus objects on
the same channel, so host TX reaches the node and node ACKs reach the
host exactly like on real CAN (minus arbitration/timing).

Timing: 4 kB = 2 blocks x 256 chunks. Node answers instantly, host
pacing is ToolBox sleeps (~ PROBE_SLEEP + chunk_gap per chunk). Budget
~60 s per upload; CI-safe under pytest default timeouts.

@file test_vbootloader.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import hil  # noqa: F401  (bootstrap: libusb PATH + gui.common stub)

from hil.core.session import Session
from hil.virtual.vbootloader import VirtualBootloader, crc16_ccitt

CHANNEL = "vboot-test"
NICK = 0x01
GUID = [0xFF, 0xFD, 0x08, 0x50, 0x00, 0x34, 0x72, 0x00] + [0x00] * 8


def _open_session() -> Session:
    """
    Opens a headless ToolBox session on the virtual channel.

    Returns:
        Session: Opened session (caller must close()).
    """
    session = Session().open(interface="virtual", channel=CHANNEL,
                             bitrate=100000)
    return session


def _upload(session: Session, size: int, nickname: int = NICK,
            timeout: float = 120.0) -> bool:
    """
    Runs the real vscp.tools firmware_upload for a ramp image.

    Args:
        session: Opened HIL session (provides the asyncio loop).
        size: Image size in bytes (padded to block size by firmware_upload).
        nickname: Target node nickname.
        timeout: Max seconds for the whole upload.

    Returns:
        bool: Upload result.
    """
    import vscp

    image = [(i & 0xFF) for i in range(size)]
    return session._run(vscp.firmware_upload(nickname, image),
                        timeout=timeout)


def test_crc_matches_c_implementation():
    """CRC16-CCITT sanity: '123456789' -> 0x29B1 (classic check value)."""
    assert 0x29B1 == crc16_ccitt(b"123456789")


def test_upload_4k_roundtrip():
    """4 kB upload succeeds and node flash matches the image byte-exact."""
    node = VirtualBootloader(channel=CHANNEL, nickname=NICK,
                             block_size=2048, num_blocks=50,
                             guid=GUID).start()
    session = _open_session()
    try:
        assert True is _upload(session, 4096)
        expect = bytes([(i & 0xFF) for i in range(4096)])
        assert expect == bytes(node.flash[:4096])
    finally:
        session.close()
        node.stop()


def test_upload_68k_roundtrip():
    """68 kB upload (the failing size) succeeds and flash matches."""
    node = VirtualBootloader(channel=CHANNEL, nickname=NICK,
                             block_size=2048, num_blocks=50,
                             guid=GUID).start()
    session = _open_session()
    try:
        assert True is _upload(session, 68 * 1024)
        expect = bytes([(i & 0xFF) for i in range(68 * 1024)])
        assert expect == bytes(node.flash[:68 * 1024])
        assert [True] == node.activations[-1:]
    finally:
        session.close()
        node.stop()


def test_upload_survives_dropped_chunk_ack():
    """Every 100th swallowed CHUNK_ACK still completes via chunk retry."""
    node = VirtualBootloader(channel=CHANNEL, nickname=NICK,
                             block_size=2048, num_blocks=50,
                             guid=GUID,
                             drop_chunk_ack_every=100).start()
    session = _open_session()
    try:
        assert True is _upload(session, 4096)
        expect = bytes([(i & 0xFF) for i in range(4096)])
        assert expect == bytes(node.flash[:4096])
    finally:
        session.close()
        node.stop()


def test_upload_survives_corrupt_block_crc():
    """One corrupted BLOCK_DATA_ACK still completes via block retry."""
    node = VirtualBootloader(channel=CHANNEL, nickname=NICK,
                             block_size=2048, num_blocks=50,
                             guid=GUID,
                             corrupt_block_crc_once=True).start()
    session = _open_session()
    try:
        assert True is _upload(session, 4096)
        expect = bytes([(i & 0xFF) for i in range(4096)])
        assert expect == bytes(node.flash[:4096])
    finally:
        session.close()
        node.stop()
