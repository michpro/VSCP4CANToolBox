"""
HIL virtual node — simulates any VSCP Level I device (TEST ONLY).

Owns its own CAN bus (direct python-can, NOT phy.driver — the ToolBox
driver is a singleton already held by the master session). Responds as
a slave: nickname discovery (probe/claim), extended-page read/write
from an internal store, INFORMATION on schedule or on CONTROL trigger.

Usage:
    import hil
    from hil.virtual.node import VirtualNode
    node = VirtualNode(interface="pcan", channel="PCAN_USBBUS2",
                       nickname=0x20)
    node.start()
    ...
    node.stop()

@file node.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import threading

from hil.virtual.deps import require as require_dep

require_dep("can")

import can


class VirtualNode:
    """A simulated VSCP Level I node on its own CAN channel."""

    def __init__(self, interface: str = "pcan", channel: str = "",
                 bitrate: int = 100000, nickname: int = 0x20,
                 guid: list[int] | None = None,
                 store_path: str | None = None,
                 mdf_url: str = "",
                 store=None) -> None:
        """
        Initializes (not starts) a virtual node.

        Args:
            interface: python-can interface name.
            channel: Interface channel (e.g. 'PCAN_USBBUS2').
            bitrate: CAN bus bitrate in bit/s.
            nickname: Nickname to claim on the bus.
            guid: 16-byte GUID; default stub if None.
            store_path: JSON register file; in-memory if None.
            mdf_url: MDF URL advertised in WHO_IS_THERE responses
                (NUL-terminated on the bus, max 32 ASCII chars).
            store: Optional shared Store (takes precedence over store_path):
                the node and the panel must see the same register objects,
                otherwise a bus write updates the file but the panel keeps
                its stale in-memory copy.
        """
        self.interface = interface
        self.channel = channel
        self.bitrate = bitrate
        self.nickname = nickname
        self.guid = list(guid) if guid else \
            [0xFF, 0xFD, 0x08, 0x00] + [0x00] * 12
        self.mdf_url = mdf_url
        self._store: dict[tuple[int, int], int] = {}
        #: Optional hook(page, addr, value): re-derive behaviour after a
        #: register write (the PanelNode wires it to its resync).
        self.on_register_change = None
        self.on_reload = None
        self.on_factory_defaults = None
        self.on_rx = None
        self._page_select: int = 0
        self._guid_drop_status: int = 0
        #: Simulated CAN controller diagnostics for the bus-off monitor:
        #: BOFF state and TEC/REC error counters (fault injection).
        self.can_bus_off: bool = False
        self.can_tec: int = 0
        self.can_rec: int = 0
        self._dm_flat: bytearray | None = None
        self._dm_index: int = 0
        self._persistent = store
        if self._persistent is None and store_path is not None:
            from hil.virtual.store import Store
            self._persistent = Store(store_path)
        self._bus = None
        self._thread: threading.Thread | None = None
        self._running = False
        self._devices: list = []
        self._type_names: dict[int, str] = {}
        #: Fault injection: (source id, gesture) whose TX is dropped once,
        #: simulating a full transmit queue (firmware backpressure).
        self.tx_drop: tuple[int, str] | None = None
        #: Frames dropped by the fault so far.
        self.tx_dropped: list[tuple[int, str]] = []

    # ------------------------------------------------------------------
    # Device registry (plugin routing)
    # ------------------------------------------------------------------
    def add_device(self, device, channel: int = 0) -> "VirtualNode":
        """
        Attaches a Device plugin bound to a channel index.

        Incoming CONTROL frames dispatch by (type name, data[0]): the first
        device bound to the frame's channel whose handled_types contains
        the type name handles it. Ticks of all devices run each cycle and
        their events are sent in registration order.

        Args:
            device: Device instance (implements the Device contract).
            channel: Channel index this device owns (payload byte 0).

        Returns:
            VirtualNode: Self, for chaining.
        """
        device._hil_channel = channel
        self._devices.append(device)
        return self

    def inject_bus_off(self, tec: int = 248, rec: int = 0) -> "VirtualNode":
        """
        Fault injection: drives the simulated controller bus-off state.

        Args:
            tec: Transmit error counter byte.
            rec: Receive error counter byte.

        Returns:
            VirtualNode: Self, for chaining.
        """
        self.can_bus_off = True
        self.can_tec = int(tec) & 0xFF
        self.can_rec = int(rec) & 0xFF
        return self

    def inject_bus_recovery(self, tec: int = 0, rec: int = 0) -> "VirtualNode":
        """
        Fault injection: clears the simulated bus-off state.

        Args:
            tec: Transmit error counter byte.
            rec: Receive error counter byte.

        Returns:
            VirtualNode: Self, for chaining.
        """
        self.can_bus_off = False
        self.can_tec = int(tec) & 0xFF
        self.can_rec = int(rec) & 0xFF
        return self

    def set_type_names(self, mapping: dict[int, str]) -> "VirtualNode":
        """
        Sets the CONTROL type-ID -> name table for dispatch.

        Args:
            mapping: {type_id: type_name} (e.g. {5: 'TURNON'}).

        Returns:
            VirtualNode: Self, for chaining.
        """
        self._type_names = dict(mapping)
        return self

    def set_matrix_info(self, rows: int, offset: int, page: int) -> "VirtualNode":
        """
        Configures the GET_MATRIX_INFO (Type 33 -> 34) answer.

        Mirrors vscp_core.c: the firmware always sends Type 34 (zeros
        when ENABLE_DM is off), so a configured node answers even with
        rows == 0. Set rows > 0 to model a standard DM.

        Args:
            rows: Standard row count (0-255).
            offset: DM start offset (Type 34 byte 1).
            page: DM start page (Type 34 bytes 2-3, MSB first).

        Returns:
            VirtualNode: Self, for chaining.
        """
        self._matrix_info = (int(rows) & 0xFF, int(offset) & 0xFF, int(page) & 0xFFFF)
        return self

    def set_paged_dm(self, flat: bytes | list) -> "VirtualNode":
        """
        Seeds the paged DM window (vscp_dm.c paged feature).

        The 0x7E/0x7F register pair on page 0 exposes one flat byte
        stream; reads/writes through it land in this buffer. Mirrors
        vscp_dm_index + vscp_ps_readDM/writeDM (rows*8 bytes, no EXT).

        Args:
            flat: Row bytes in row order (row 0 + row 1 + ...).

        Returns:
            VirtualNode: Self, for chaining.
        """
        self._dm_flat = bytearray(bytes(flat))
        self._dm_index = 0
        return self

    def _paged_index_max(self) -> int:
        """Last valid paged DM byte index (rows*8 - 1, firmware clamp)."""
        flat = self._dm_flat if self._dm_flat is not None else bytearray()
        return len(flat) - 1

    def tick_devices(self, now: float) -> None:
        """
        Runs one tick cycle over all devices and sends their events.

        Args:
            now: time.monotonic() timestamp.
        """
        for dev in self._devices:
            if getattr(dev, "_owner_ticks_device", False):
                continue
            for evt in dev.tick(now):
                self._send(evt.vscp_class, evt.vscp_type, evt.data,
                           prio=getattr(evt, "priority", 3))

    # ------------------------------------------------------------------
    # Register store
    # ------------------------------------------------------------------
    def write_reg(self, page: int, addr: int, value: int) -> None:
        """
        Sets a store byte (answered on extended-page read).

        A write through the bus is the same as one from the GUI: the
        persistent store applies its contract (min/max, read-only) and the
        resync hook of the panel re-derives the behaviour from registers.

        Args:
            page: Register page.
            addr: Register address.
            value: Byte value (0-255).
        """
        if self._persistent is not None:
            # The store validates and records rejections; the RAM copy
            # mirrors what was actually accepted.
            if False is self._persistent.write(page, addr, value):
                self._store[(page, addr)] = self._persistent.read(page, addr)
                return
            self._store[(page, addr)] = value & 0xFF
        else:
            self._store[(page, addr)] = value & 0xFF
        hook = getattr(self, "on_register_change", None)
        if hook is not None:
            hook(page, addr, value & 0xFF)

    def read_reg(self, page: int, addr: int) -> int:
        """
        Reads a store byte (persistent first, 0x00 default for unset).

        Args:
            page: Register page.
            addr: Register address.

        Returns:
            int: Stored byte value.
        """
        if self._persistent is not None:
            return self._persistent.read(page, addr)
        return self._store.get((page, addr), 0x00)

    def _paged_active(self, page: int) -> bool:
        """Whether page-0 addr hits the paged DM window (seeded only).

        Args:
            page: Register page.

        Returns:
            bool: True when page 0 maps onto a seeded DM buffer.
        """
        return 0 == page and self._dm_flat is not None

    def _paged_read(self, page: int, addr: int) -> int:
        """
        Reads through the paged DM window when seeded, else the store.

        Args:
            page: Register page.
            addr: Register address.

        Returns:
            int: Index byte (0x7E), DM byte (0x7F), or store byte.
        """
        result = self.read_reg(page, addr)
        if True is self._paged_active(page):
            if 0x7E == addr:
                result = int(self._dm_index) & 0xFF
            elif 0x7F == addr:
                flat = self._dm_flat if self._dm_flat is not None else bytearray()
                result = int(flat[self._dm_index]) & 0xFF \
                    if 0 <= self._dm_index < len(flat) else 0x00
        return result

    def _paged_write(self, page: int, addr: int, value: int) -> None:
        """
        Writes through the paged DM window when seeded, else the store.

        An out-of-range index write leaves the index unchanged; an
        out-of-range value write is a NOP (vscp_dm.c semantics).

        Args:
            page: Register page.
            addr: Register address.
            value: Byte value.
        """
        if True is self._paged_active(page):
            flat = self._dm_flat if self._dm_flat is not None else bytearray()
            if 0x7E == addr:
                if int(value) <= self._paged_index_max():
                    self._dm_index = int(value) & 0xFF
                return
            if 0x7F == addr:
                if 0 <= self._dm_index < len(flat):
                    flat[self._dm_index] = int(value) & 0xFF
                    if self._persistent is not None:
                        self._persistent.write(page, addr, value)
                return
        self.write_reg(page, addr, value)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self, announce: bool = True, heartbeat_s: float = 30.0) -> "VirtualNode":
        """
        Opens the bus, starts the RX loop, and announces presence.

        Args:
            announce: When True (default), emits NEW_NODE_ONLINE
                (Class 0, Type 2 — ToolBox dictionary id) so ToolBox
                auto-discovery and Scan pick the node up.
            heartbeat_s: When > 0, emits INFORMATION/NODE_HEARTBEAT
                every heartbeat_s seconds from a daemon ticker thread.
                30.0 (default) matches the panel heartbeat period; 0 disables.

        Returns:
            VirtualNode: Self, for chaining.
        """
        self._bus = can.interface.Bus(interface=self.interface,
                                      channel=self.channel,
                                      bitrate=self.bitrate)
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="hil-virtual")
        self._thread.start()
        self._heartbeat_s = heartbeat_s
        self._heartbeat_thread = None
        # Standalone (0x02 bit 6): the panel keeps working without a network
        # and mutes its bus activity (firmware busOffStandalone mutes the
        # bus-off entry/recovery reports; the twin extends it to the
        # heartbeat so a standalone panel is not "alive" on the bus).
        standalone = 0 != self.read_reg(0, 0x02) & (1 << 6)
        if 0.0 < heartbeat_s and not standalone:
            self._heartbeat_thread = threading.Thread(target=self._heartbeat_loop,
                                                      daemon=True,
                                                      name="hil-heartbeat")
            self._heartbeat_thread.start()
        if True is announce:
            # NEW_NODE_ONLINE (Class 0, Type 2 per ToolBox dictionary)
            # carries the claiming nickname; ToolBox answers with its own
            # probe and expects PROBE_ACK (Type 3) back.
            self._send(0, 2, [self.nickname])
        return self

    def _heartbeat_loop(self) -> None:
        """
        Daemon ticker emitting NODE_HEARTBEAT until stop().

        First beat goes out only after a full heartbeat_s period, so a
        fresh node announces itself with NEW_NODE_ONLINE first and the
        heartbeat follows the panel rhythm (no double trigger at start).

        Payload mirrors the panel: [nickname, 0x0C, uptime_lo] — data
        content is informational; discovery keys on class/type/nickname.
        """
        import time as _time
        uptime = 0
        interval = getattr(self, '_heartbeat_s', 0.0) or 0.0
        if 0.0 >= interval:
            return
        _time.sleep(interval)
        while self._running and 0.0 < interval:
            self._send(20, 9, [self.nickname & 0xFF, 0x0C, uptime & 0xFF])
            uptime = (uptime + 1) & 0xFF
            _time.sleep(interval)

    def stop(self) -> None:
        """Stops the RX loop (and heartbeat ticker) and closes the bus. Idempotent."""
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        heartbeat_thread = getattr(self, '_heartbeat_thread', None)
        if heartbeat_thread is not None:
            heartbeat_thread.join(timeout=5.0)
            self._heartbeat_thread = None
        if self._bus is not None:
            try:
                self._bus.shutdown()
            finally:
                self._bus = None

    # ------------------------------------------------------------------
    # Frame helpers (29-bit VSCP Level I layout)
    # ------------------------------------------------------------------
    @staticmethod
    def _decode(can_id: int) -> tuple[int, int, int]:
        """
        Splits a 29-bit ID into (class, type, nickname).

        Args:
            can_id: Extended CAN identifier.

        Returns:
            tuple: (vscp_class, vscp_type, nickname).
        """
        return ((can_id >> 16) & 0x1FF, (can_id >> 8) & 0xFF, can_id & 0xFF)

    def _send(self, vscp_class: int, vscp_type: int, data: list[int],
              prio: int = 3,
              on_dropped: tuple[int, str] | None = None) -> bool:
        """
        Sends a frame from this node's nickname.

        The python-can bus never refuses a frame, so a full TX queue
        (firmware backpressure) is simulated with the `tx_drop` fault:
        when it matches `on_dropped` (source id, gesture), nothing is sent
        and the drop is recorded, so the caller can re-arm LED feedback.

        Args:
            vscp_class: VSCP class id.
            vscp_type: VSCP type id.
            data: Payload bytes (max 8).
            prio: CAN priority (default 3 = Normal high).
            on_dropped: (source id, gesture) of this frame, for the fault.

        Returns:
            bool: True when sent, False when dropped by the fault.
        """
        if self.tx_drop is not None and on_dropped is not None \
                and tuple(self.tx_drop) == tuple(on_dropped):
            self.tx_dropped.append(tuple(on_dropped))
            self.tx_drop = None
            return False
        can_id = ((prio & 0x7) << 26) | ((vscp_class & 0x1FF) << 16) | \
            ((vscp_type & 0xFF) << 8) | (self.nickname & 0xFF)
        self._bus.send(can.Message(arbitration_id=can_id,
                                   data=bytes(data[:8]),
                                   is_extended_id=True))
        return True

    # ------------------------------------------------------------------
    # RX loop: slave protocol
    # ------------------------------------------------------------------
    def _loop(self) -> None:
        """Background RX loop: dispatches incoming frames to handlers."""
        while self._running:
            msg = self._bus.recv(timeout=0.1)
            if msg is None or not msg.is_extended_id:
                continue
            cls, typ, oaddr = self._decode(msg.arbitration_id)
            data = list(msg.data)
            try:
                on_rx = getattr(self, 'on_rx', None)
                if callable(on_rx):
                    on_rx()
                if 0 == cls:
                    self._handle_protocol(typ, data)
                else:
                    self._handle_event(cls, typ, oaddr, data)
            except Exception:  # noqa: BLE001 — slave must never crash
                pass

    def _handle_protocol(self, typ: int, data: list[int]) -> None:
        """
        Answers Class 0 (PROTOCOL) slave requests.

        A BootloaderDevice attached as `self._bootloader` (see
        hil/virtual/bootloader.py) gets first refusal on the firmware
        sequence types 12/15/16/19/22; unhandled frames fall through to
        the standard slave behavior below.

        Args:
            typ: Protocol type id.
            data: Frame payload.
        """
        bootloader = getattr(self, "_bootloader", None)
        if bootloader is not None and typ in (12, 15, 16, 19, 22):
            for evt in bootloader.handle_protocol(typ, data):
                self._send(evt.vscp_class, evt.vscp_type, evt.data)
            return
        if 2 == typ and data and data[0] == self.nickname:
            # NEW_NODE_ONLINE probe -> PROBE_ACK
            self._send(0, 3, [])
        elif 31 == typ and data and data[0] == self.nickname:
            # WHO_IS_THERE -> WHO_IS_THERE_RESPONSE (type 32).
            # ToolBox expects exactly 7 packets (indices 0..6): 16 GUID
            # bytes + MDF URL + NUL, 7 data bytes per packet. Short final
            # packets are zero-padded to 7 so the collector sees full
            # 8-byte frames (index + 7 data) like real hardware sends.
            mdf_url = getattr(self, 'mdf_url', '')
            blob = list(self.guid[:16]) + list(mdf_url.encode('ascii')[:32]) + [0]
            while len(blob) % 7:
                blob.append(0)
            while len(blob) < 49:
                blob.extend([0] * 7)
            blob = blob[:49]
            for index in range(7):
                chunk = blob[index * 7:(index + 1) * 7]
                self._send(0, 32, [index & 0xFF] + chunk)
        elif 37 == typ and len(data) >= 4 and data[0] == self.nickname:
            # EXTENDED_PAGE_READ [nick, pageHi, pageLo, addr, (count)]
            # Multi-packet: one type-39 response per 4-byte chunk with an
            # incrementing index byte (mirrors vscp/tools.py collector).
            # Firmware only treats dataSize == 5 as an explicit count (0 =
            # 256); longer frames read 1 byte. Reads continue across pages:
            # after 0xFF the page increments and addr restarts at 0.
            # Paged DM window: page 0, addr 0x7E reads back the current
            # index, addr 0x7F the indexed DM byte (vscp_dm.c
            # readRegisterPagedFeature — out-of-range reads 0).
            page = (data[1] << 8) | data[2]
            addr = data[3]
            if 5 == len(data):
                count = data[4] if 0 != data[4] else 256
            else:
                count = 1
            index = 0
            cur_page = page
            cursor = addr
            remaining = count
            while 0 < remaining:
                chunk = min(remaining, 4, 256 - cursor)
                payload = [index, (cur_page >> 8) & 0xFF,
                           cur_page & 0xFF, cursor] + \
                    [self._paged_read(cur_page, cursor + i)
                     for i in range(chunk)]
                self._send(0, 39, payload[:8])
                cursor += chunk
                remaining -= chunk
                if 256 <= cursor:
                    cursor = 0
                    cur_page = (cur_page + 1) & 0xFFFF
                index = (index + 1) & 0xFF
        elif 38 == typ and len(data) >= 5 and data[0] == self.nickname:
            # EXTENDED_PAGE_WRITE [nick, pageHi, pageLo, addr, bytes...]
            # Paged DM window: writing the 0x7E index byte clamps to the
            # last valid index (out-of-range ignored, index unchanged);
            # writing 0x7F stores the value at the current index
            # (vscp_dm.c writeRegisterPagedFeature).
            page = (data[1] << 8) | data[2]
            addr = data[3]
            values = data[4:8]
            num = min(len(values), 256 - addr)
            written = [self._protocol_write_byte(page, addr + i,
                                                 values[i])
                       for i in range(num)]
            # Same ack shape as vscp_core_handleProtocolExtendedPage
            # WriteRegister: the stored readback values come back in
            # data[4..], which write_span verifies before sending the next
            # chunk.
            self._send(0, 39, [0, (page >> 8) & 0xFF, page & 0xFF,
                               addr] + written)
        elif 6 == typ and 2 <= len(data) and data[0] == self.nickname:
            # SET_NICKNAME [old, new] -> NICKNAME_ACCEPTED
            self.nickname = data[1]
            self._send(0, 7, [self.nickname])
        elif 33 == typ and data and data[0] == self.nickname:
            # GET_MATRIX_INFO -> GET_MATRIX_INFO_RESPONSE (type 34).
            # Mirrors vscp_core.c handleProtocolGetDecisionMatrixInfo:
            # [rows, offset, pageMSB, pageLSB]; zeros when no standard DM.
            info = getattr(self, '_matrix_info', None) or (0, 0, 1)
            rows, offset, page = info
            self._send(0, 34, [rows & 0xFF, offset & 0xFF,
                               (page >> 8) & 0xFF, page & 0xFF])
        elif 8 == typ:
            self._handle_protocol_drop_nickname(data)
        elif 9 == typ and 2 == len(data) and data[0] == self.nickname:
            # READ_REGISTER [nick, addr] -> RW_RESPONSE [addr, value]
            addr = data[1] & 0xFF
            self._send(0, 10, [addr, self._protocol_read_byte(addr)])
        elif 11 == typ and 3 == len(data) and data[0] == self.nickname:
            # WRITE_REGISTER [nick, addr, value] -> RW_RESPONSE readback
            addr = data[1] & 0xFF
            value = self._protocol_write_byte(0, addr, data[2])
            self._send(0, 10, [addr, value])
        elif 12 == typ and 8 == len(data) and data[0] == self.nickname:
            # ENTER_BOOT_LOADER without an attached bootloader device:
            # the firmware NACKs when bootloader support is disabled.
            self._send(0, 14, [0])
        elif 23 == typ and 5 == len(data):
            self._handle_protocol_guid_drop(data)
        elif 24 == typ and 3 == len(data) and data[0] == self.nickname:
            # PAGE_READ [nick, addr, num] -> RW_PAGE_RESPONSE chunks of
            # 7 register bytes plus sequence number (vscp_core.c).
            addr = data[1] & 0xFF
            num = data[2] & 0xFF
            if (0xFF - num) < addr:
                num = 0xFF - addr
            seq = 0
            cursor = addr
            remaining = num
            while 0 < remaining:
                chunk = min(remaining, 7)
                payload = [seq & 0xFF] + [
                    self._protocol_read_byte(cursor + i, self._page_select)
                    for i in range(chunk)]
                self._send(0, 26, payload)
                cursor += chunk
                remaining -= chunk
                seq = (seq + 1) & 0xFF
        elif 25 == typ and 3 <= len(data) and data[0] == self.nickname:
            # PAGE_WRITE [nick, addr, bytes...] -> RW_PAGE_RESPONSE echo
            addr = data[1] & 0xFF
            num = len(data) - 2
            if (0xFF - num) < addr:
                num = 0xFF - addr
            written = [
                self._protocol_write_byte(self._page_select,
                                          (addr + i) & 0xFF,
                                          data[2 + i])
                for i in range(num)]
            self._send(0, 26, [0] + written)
        elif 29 == typ and 2 == len(data) and data[0] == self.nickname:
            addr = data[1] & 0xFF
            value = (self._protocol_read_byte(addr) + 1) & 0xFF
            value = self._protocol_write_byte(0, addr, value)
            self._send(0, 10, [addr, value])
        elif 30 == typ and 2 == len(data) and data[0] == self.nickname:
            addr = data[1] & 0xFF
            value = (self._protocol_read_byte(addr) - 1) & 0xFF
            value = self._protocol_write_byte(0, addr, value)
            self._send(0, 10, [addr, value])

    def _protocol_read_byte(self, addr: int,
                            page: int | None = None) -> int:
        """
        Reads a byte through the protocol register model.

        Standard PAGE_SELECT MSB/LSB (0x92/0x93) live in the core; page 0
        reads go through the paged DM window when seeded.

        Args:
            addr: Register address.
            page: Optional explicit page (PAGE_READ); None = protocol
                read on page 0 with PAGE_SELECT registers.

        Returns:
            int: Register byte.
        """
        if page is not None:
            return self._paged_read(page, addr) & 0xFF
        if 0x92 == addr:
            return (self._page_select >> 8) & 0xFF
        if 0x93 == addr:
            return self._page_select & 0xFF
        return self._paged_read(0, addr) & 0xFF

    def _protocol_write_byte(self, page: int, addr: int, value: int) -> int:
        """
        Writes a byte through the protocol register model.

        Args:
            page: Target page.
            addr: Register address.
            value: Byte value.

        Returns:
            int: Actual stored value after the write (readback on reject).
        """
        byte = value & 0xFF
        if 0 == page and 0x92 == addr:
            self._page_select = (self._page_select & 0x00FF) | (byte << 8)
            return (self._page_select >> 8) & 0xFF
        if 0 == page and 0x93 == addr:
            self._page_select = (self._page_select & 0xFF00) | byte
            return self._page_select & 0xFF
        self._paged_write(page, addr, byte)
        return self._paged_read(page, addr) & 0xFF

    def _handle_protocol_drop_nickname(self, data: list[int]) -> None:
        """
        Handles DROP_NICKNAME (vscp_core_handleProtocolDropNicknameId).

        Args:
            data: Frame payload [nickname, (flags), (wait time)].
        """
        if not data or data[0] != self.nickname:
            return
        if 1 == len(data):
            self.nickname = 0xFF
            return
        if 2 == len(data) or 3 == len(data):
            flags = data[1]
            if 0 != (flags & (1 << 6)):
                backup = self.nickname
                hook = getattr(self, "on_factory_defaults", None)
                if callable(hook):
                    hook()
                if 0 != (flags & (1 << 5)):
                    self.nickname = backup
            if 0 != (flags & (1 << 5)):
                return
            self.nickname = 0xFF

    def _handle_protocol_guid_drop(self, data: list[int]) -> None:
        """
        Handles RESET_DEVICE GUID drop sequence (4 frames, index 0..3).

        Args:
            data: Frame payload [index, guid byte 0..3].
        """
        index = data[0]
        if 4 <= index:
            return
        if 0 == index:
            self._guid_drop_status = 0
        expected = [self.guid[15 - 4 * index - i] & 0xFF for i in range(4)]
        if [b & 0xFF for b in data[1:5]] == expected:
            self._guid_drop_status |= 1 << index
        if 3 == index and 0x0F == self._guid_drop_status:
            self._guid_drop_status = 0
            self.nickname = 0xFF

    def _handle_event(self, cls: int, typ: int, oaddr: int,
                      data: list[int]) -> None:
        """
        Dispatches any non-PROTOCOL frame to devices.

        CONTROL frames keep the legacy path first (bound channel device
        whose handled_types claims the type name), then ALSO reach the
        generic hook below — so an actuator answering SYNC (CONTROL type
        26) or reacting to another class implements one hook. Every other
        class (INFORMATION, MEASUREMENT, ALARM, ...) goes straight to the
        hook. A device sees the frame once per matching subscription;
        frames from this node's own nickname are skipped (no loopback —
        the panel never reacts to its own TX either).

        Args:
            cls: VSCP class id.
            typ: VSCP type id.
            oaddr: Sender nickname (CAN-ID low byte).
            data: Frame payload.
        """
        if oaddr == self.nickname:
            return
        if 30 == cls:
            self._handle_control(typ, data)
            self._handle_measurement_request(typ, data)
        else:
            self._handle_configuration_reload(cls, typ, data)
        if not self._devices:
            return
        for dev in self._devices:
            subs = getattr(dev, "_subscriptions", [])
            seen = False
            for sub in subs:
                if sub.matches(cls, typ, oaddr, data):
                    seen = True
                    break
            if not seen:
                continue
            for evt in dev.handle_event(cls, typ, oaddr, data):
                self._send(evt.vscp_class, evt.vscp_type, evt.data,
                           prio=getattr(evt, "priority", 3))

    def _handle_configuration_reload(self, cls: int, typ: int,
                                     data: list[int]) -> None:
        """
        Answers CLASS1.CONFIGURATION RELOAD (type 10) with RELOAD_ACK (11).

        Firmware handleConfigurationReload: payload [index, zone, subzone,
        config id MSB, LSB, (control)]; any id reloads the whole config.
        The twin re-reads its register store and re-syncs the devices, then
        acknowledges with the same 16-bit id (spec class1.configuration
        type 11). Frames shorter than 5 bytes are ignored.

        Args:
            cls: VSCP class id.
            typ: VSCP type id.
            data: Frame payload.
        """
        if 120 != cls or 10 != typ or 5 > len(data):
            return
        config_id = (data[3] << 8) | data[4]
        store = getattr(self, '_persistent', None)
        if store is not None:
            store.load()
        for dev in list(self._devices):
            resync = getattr(dev, 'sync', None)
            if callable(resync):
                resync()
        on_reload = getattr(self, 'on_reload', None)
        if callable(on_reload):
            on_reload()
        # Type 11 = VSCP_TYPE_CONFIGURATION_RELOAD_ACK (the dictionary of the
        # toolbox has no entry for it yet; see the firmware findings).
        self._send(120, 11, [(config_id >> 8) & 0xFF, config_id & 0xFF])

    def _handle_measurement_request(self, typ: int, data: list[int]) -> None:
        """
        Answers CONTROL 24 MEASUREMENT_REQUEST (firmware handleMeasurementRequest).

        Payload: [sensor index, zone, subzone] (3 bytes). Every device gets
        the request; a matching measurement sensor answers immediately with
        its INFORMATION frame, so the request/report pair travels the bus.

        Args:
            typ: CONTROL type id.
            data: Frame payload.
        """
        if 24 != typ or 3 > len(data):
            return
        sensor, zone, subzone = data[0], data[1], data[2]
        for dev in list(self._devices):
            report = getattr(dev, "measurement_report", None)
            if report is None:
                continue
            for evt in report(sensor, zone, subzone):
                self._send(evt.vscp_class, evt.vscp_type, evt.data,
                           prio=getattr(evt, "priority", 3))

    def _handle_control(self, typ: int, data: list[int]) -> None:
        """
        Dispatches Class 30 frames to devices by (type, index).

        In VSCP CONTROL payloads byte 0 is the channel/button INDEX of the
        sender, not a routing channel: a panel button 1 sends index 1 and
        the receiving actuator has no channel 1. The frame therefore goes
        to the first device whose handled_types contains the type name
        (devices are told the index in data[0]; a multi-channel device reads
        it itself). Its immediate events are sent at once.

        Args:
            typ: CONTROL type id.
            data: Frame payload.
        """
        if not self._devices or not self._type_names:
            return
        name = self._type_names.get(typ)
        if name is None:
            return
        for dev in self._devices:
            if name not in getattr(dev, "handled_types", frozenset()):
                continue
            index = data[0] if data else 0
            for evt in dev.handle_control(name, index, data):
                self._send(evt.vscp_class, evt.vscp_type, evt.data,
                           prio=getattr(evt, "priority", 3))
            break

    # ------------------------------------------------------------------
    # INFORMATION helpers (actuator behavior)
    # ------------------------------------------------------------------
    def send_information(self, type_id: int, data: list[int]) -> None:
        """
        Sends a Class 20 INFORMATION frame (actuator report).

        Args:
            type_id: INFORMATION type id.
            data: Payload bytes.
        """
        self._send(20, type_id, data)
