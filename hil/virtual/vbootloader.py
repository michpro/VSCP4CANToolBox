"""
HIL virtual bootloader -- VSCP algorithm 0x00 slave (TEST ONLY).

Composes hil.virtual.node.VirtualNode (bus, RX loop, probe, extended-page
read/write, WHO_IS_THERE) with a BootloaderDevice handling the firmware
sequence ENTER/START/DATA/PROGRAM/ACTIVATE. This reuses the proven
VirtualNode transport instead of duplicating it: the bootloader answers
ACK_BOOT_LOADER geometry, per-chunk CHUNK_ACK, per-block DATA_ACK with
CRC16-CCITT, PROGRAM ACK after a faithful flash delay, and ACTIVATE ACK
after verifying the image CRC -- mirroring
src/vscp-arduino/bootloader/core/vscp_bootloader.c.

Failure injection (fault=...): deterministic hooks to test ToolBox
recovery without hardware (drop CHUNK_ACK, corrupt block CRC, stall
PROGRAM ACK). All faults default to OFF (faithful device).

Transport: VirtualNode owns the bus and loop on the SAME virtual
channel as the ToolBox session (virtual bus broadcasts to all Bus
objects on the same channel). The device only sees already-dispatched
Class 0 frames via handle_protocol(); responses go out as Events.

@file vbootloader.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time
from collections.abc import Callable

from hil.virtual.device import Device, Event
from hil.virtual.node import VirtualNode


def crc16_ccitt(data: bytes) -> int:
    """
    CRC16-CCITT (init 0xFFFF, poly 0x1021) matching crc16ccitt.c.

    Args:
        data: Byte buffer to checksum.

    Returns:
        int: 16-bit CRC value.
    """
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


class BootloaderDevice(Device):
    """VSCP bootloader slave logic as a VirtualNode device plugin."""

    def __init__(self, block_size: int = 2048, num_blocks: int = 50,
                 guid: list[int] | None = None,
                 drop_chunk_ack_every: int = 0,
                 corrupt_block_crc_once: bool = False,
                 stall_program_s: float = 0.0,
                 program_delay_s: float = 0.04,
                 on_lamp: Callable[[bool], None] | None = None) -> None:
        """
        Initializes the bootloader state (not started).

        Args:
            block_size: Flash block size announced in ACK_BOOT_LOADER.
            num_blocks: Block count announced in ACK_BOOT_LOADER.
            guid: 16-byte GUID checked at ENTER like the C code.
            drop_chunk_ack_every: Fault: swallow every Nth CHUNK_ACK (0=off).
            corrupt_block_crc_once: Fault: first DATA_ACK has bad CRC.
            stall_program_s: Fault: extra delay before PROGRAM ACK.
            program_delay_s: Faithful flash erase+write time (~40 ms).
            on_lamp: Optional activity-lamp callback mirroring
                vscp_bl_adapter_enableLamp (blEnableLamp): True after a
                valid ENTER, toggled per BLOCK_DATA chunk, False on
                START_BLOCK / ACTIVATE. None when the target has no LED.
        """
        self.block_size = block_size
        self.num_blocks = num_blocks
        self.guid = list(guid) if guid else \
            [0xFF, 0xFD, 0x08, 0x50, 0x00, 0x34, 0x72, 0x00] + [0x00] * 8
        self.drop_chunk_ack_every = drop_chunk_ack_every
        self.corrupt_block_crc_once = corrupt_block_crc_once
        self.stall_program_s = stall_program_s
        self.program_delay_s = program_delay_s
        self.on_lamp = on_lamp
        self.lamp_state = False
        self.flash = bytearray([0xFF] * (block_size * num_blocks))
        self.received_blocks: list[bytes] = []
        self.activations: list[bool] = []
        self.in_bootloader = False
        self._buffer = bytearray()
        self._block_no = 0
        self._program_block_no = 0
        self._chunk_count = 0
        self._crc_corrupted = False
        self._prog_lamp = False

    def _set_lamp(self, active: bool) -> None:
        """Mirrors vscp_bl_adapter_enableLamp -> blEnableLamp."""
        self.lamp_state = bool(active)
        if callable(self.on_lamp):
            self.on_lamp(self.lamp_state)

    def attach(self, node: VirtualNode) -> None:
        """
        Binds to a VirtualNode (GUID window + protocol hook).

        Seeds the node register store with the 0xD0 GUID window the
        upload prelude reads, so ENTER carries the GUID the device
        checks. Registers the protocol hook for types 12/15/16/19/22.

        Args:
            node: Started VirtualNode answering for our nickname.
        """
        node.guid = list(self.guid)
        for i in range(8):
            node.write_reg(0x00, 0xD0 + i, self.guid[i])
        node._bootloader = self  # hooked in _handle_protocol

    def handle_protocol(self, typ: int, data: list[int]) -> list[Event]:
        """
        Handles bootloader Class 0 frames, returns outbound events.

        ENTER (12) is always accepted: it switches the node from normal
        app mode into bootloader mode (mirrors the app requesting
        vscp_bootloader_run() after ENTER). All other bootloader frames
        are served only in bootloader mode; in app mode they fall through
        (empty list) so the node behaves like a regular app node.

        Args:
            typ: PROTOCOL type id.
            data: Frame payload.

        Returns:
            list: Outbound events to send immediately.
        """
        if 12 == typ:
            return self._handle_enter(data)
        if not self.in_bootloader:
            return []
        if 15 == typ:
            events = self._handle_start(data)
        elif 16 == typ:
            self._prog_lamp = not self._prog_lamp
            events = self._handle_data(data)
        elif 19 == typ:
            events = self._handle_program(data)
        elif 22 == typ:
            self._prog_lamp = False
            events = self._handle_activate(data)
        else:
            return []
        self._set_lamp(self._prog_lamp)
        return events

    def _handle_enter(self, data: list[int]) -> list[Event]:
        """
        ENTER_BOOT_LOADER: GUID + algorithm check, ACK with geometry.

        Args:
            data: [nick, algo, guid0, guid3, guid5, guid7, ...].

        Returns:
            list: ACK (13) or NACK (14) event.
        """
        if 8 > len(data):
            return []
        if 0x00 != data[1]:
            return [Event(0, 14, [0x01])]
        if self.guid[0] != data[2] or self.guid[3] != data[3] or \
                self.guid[5] != data[4] or self.guid[7] != data[5]:
            return []
        self.in_bootloader = True
        self._prog_lamp = False
        self._set_lamp(True)
        size = self.block_size
        count = self.num_blocks
        return [Event(0, 13, [(size >> 24) & 0xFF, (size >> 16) & 0xFF,
                              (size >> 8) & 0xFF, size & 0xFF,
                              (count >> 24) & 0xFF, (count >> 16) & 0xFF,
                              (count >> 8) & 0xFF, count & 0xFF])]

    def _handle_start(self, data: list[int]) -> list[Event]:
        """
        START_BLOCK: validate blockNo < num_blocks, reset buffer.

        Args:
            data: [blockNo x4 BE, (memtype), (bank)].

        Returns:
            list: START ACK (50) or NACK (51) event.
        """
        if 4 > len(data) or 6 < len(data):
            return [Event(0, 51, [])]
        block_no = int.from_bytes(bytes(data[:4]), "big")
        if self.num_blocks <= block_no:
            return [Event(0, 51, [])]
        self._block_no = block_no
        self._buffer = bytearray()
        return [Event(0, 50, [])]

    def _handle_data(self, data: list[int]) -> list[Event]:
        """
        BLOCK_DATA: append 8B, CHUNK_ACK; full buffer -> DATA_ACK w/ CRC.

        Args:
            data: Exactly 8 payload bytes.

        Returns:
            list: CHUNK_ACK (52) plus DATA_ACK (17) when block completes.
        """
        if 8 != len(data):
            return [Event(0, 53, [])]
        if self.block_size < len(self._buffer) + 8:
            return [Event(0, 53, [])]
        self._buffer.extend(data)
        self._chunk_count += 1
        if 0 != self.drop_chunk_ack_every and \
                0 == self._chunk_count % self.drop_chunk_ack_every:
            return []  # fault: swallow ACK, ToolBox must retry the chunk
        out = [Event(0, 52, [])]
        if self.block_size <= len(self._buffer):
            crc = crc16_ccitt(bytes(self._buffer))
            if True is self.corrupt_block_crc_once and \
                    not self._crc_corrupted:
                self._crc_corrupted = True
                crc ^= 0xFFFF
            write_ptr = self._block_no * self.block_size
            out.append(Event(0, 17, [(crc >> 8) & 0xFF, crc & 0xFF,
                                     (write_ptr >> 24) & 0xFF,
                                     (write_ptr >> 16) & 0xFF,
                                     (write_ptr >> 8) & 0xFF,
                                     write_ptr & 0xFF]))
        return out

    def _handle_program(self, data: list[int]) -> list[Event]:
        """
        PROGRAM_BLOCK_DATA: store buffer to fake flash when blockNo matches.

        Args:
            data: [blockNo x4 BE].

        Returns:
            list: PROGRAM ACK (20) or NACK (21) event.
        """
        if 4 != len(data):
            return [Event(0, 21, [0x01, 0, 0, 0, 0])]
        block_no = int.from_bytes(bytes(data[:4]), "big")
        if block_no != self._block_no:
            return [Event(0, 21, [0x02, data[0], data[1], data[2], data[3]])]
        time.sleep(self.program_delay_s + self.stall_program_s)
        offset = block_no * self.block_size
        self.flash[offset:offset + self.block_size] = bytes(self._buffer)
        self.received_blocks.append(bytes(self._buffer))
        self._program_block_no = block_no
        return [Event(0, 20, [data[0], data[1], data[2], data[3]])]

    def _handle_activate(self, data: list[int]) -> list[Event]:
        """
        ACTIVATE_NEW_IMAGE: CRC over flash[0..size*(progBlock+1)).

        Args:
            data: [crc x2 BE].

        Returns:
            list: ACTIVATE ACK (48) or NACK (49) event.
        """
        if 2 != len(data):
            return [Event(0, 49, [])]
        expect = crc16_ccitt(
            bytes(self.flash[:self.block_size * (self._program_block_no + 1)]))
        got = (data[0] << 8) | data[1]
        if got != expect:
            self.activations.append(False)
            return [Event(0, 49, [])]
        self.activations.append(True)
        self.in_bootloader = False
        return [Event(0, 48, [])]


class VirtualBootloader:
    """VSCP bootloader slave: VirtualNode + BootloaderDevice (TEST ONLY)."""

    def __init__(self, channel: str, nickname: int = 0x01,
                 block_size: int = 2048, num_blocks: int = 50,
                 guid: list[int] | None = None,
                 drop_chunk_ack_every: int = 0,
                 corrupt_block_crc_once: bool = False,
                 stall_program_s: float = 0.0,
                 program_delay_s: float = 0.04,
                 interface: str = "virtual", bitrate: int = 100000) -> None:
        """
        Initializes (not starts) the virtual bootloader node.

        Args:
            channel: Virtual CAN channel (same as ToolBox session).
            nickname: Node nickname to answer as.
            block_size: Flash block size announced in ACK_BOOT_LOADER.
            num_blocks: Block count announced in ACK_BOOT_LOADER.
            guid: 16-byte GUID (checked at ENTER like the C code).
            drop_chunk_ack_every: Fault: swallow every Nth CHUNK_ACK (0=off).
            corrupt_block_crc_once: Fault: first DATA_ACK has bad CRC.
            stall_program_s: Fault: extra delay before PROGRAM ACK.
            program_delay_s: Faithful flash erase+write time (~40 ms).
            interface: python-can interface (default 'virtual').
            bitrate: CAN bus bitrate in bit/s.
        """
        self._device = BootloaderDevice(
            block_size=block_size, num_blocks=num_blocks, guid=guid,
            drop_chunk_ack_every=drop_chunk_ack_every,
            corrupt_block_crc_once=corrupt_block_crc_once,
            stall_program_s=stall_program_s,
            program_delay_s=program_delay_s)
        self._node = VirtualNode(interface=interface, channel=channel,
                                 bitrate=bitrate, nickname=nickname,
                                 guid=self._device.guid)
        self._device.attach(self._node)

    @property
    def flash(self) -> bytearray:
        """Fake flash contents."""
        return self._device.flash

    @property
    def received_blocks(self) -> list[bytes]:
        """Blocks stored via PROGRAM, in order."""
        return self._device.received_blocks

    @property
    def activations(self) -> list[bool]:
        """ACTIVATE outcomes (True = image accepted)."""
        return self._device.activations

    @property
    def guid(self) -> list[int]:
        """Node GUID."""
        return self._device.guid

    def start(self, announce: bool = True,
              heartbeat_s: float = 30.0) -> "VirtualBootloader":
        """
        Opens the bus, announces as a normal node, starts the RX loop.

        The node behaves like a regular app node (probe, registers,
        heartbeat) until a valid ENTER_BOOT_LOADER switches it into
        bootloader mode; a successful ACTIVATE returns it to app mode.

        Args:
            announce: When True (default), emits NEW_NODE_ONLINE so the
                ToolBox scan picks the node up like a regular device.
            heartbeat_s: INFORMATION heartbeat period (30 s default, panel
                rhythm); 0 disables.

        Returns:
            VirtualBootloader: Self, for chaining.
        """
        self._node.start(announce=announce, heartbeat_s=heartbeat_s)
        return self

    def stop(self) -> None:
        """Stops the RX loop and closes the bus. Idempotent."""
        self._node.stop()
