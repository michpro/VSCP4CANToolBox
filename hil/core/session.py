"""
HIL Session Module.

Manages the CAN bus lifecycle without GUI: driver configuration, an asyncio
event loop in a background thread, a thread-safe RX queue fed by
vscp/callback.py, and synchronous wrappers around vscp/tools.py coroutines.

Usage:
    import hil                 # bootstrap FIRST (libusb PATH + gui stub)
    from hil.core import session
    s = session.open(interface="gs_usb", channel="...")
    print(s.scan())
    s.close()

@file session.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import asyncio
import queue
import threading
from typing import Any, Callable

import hil  # noqa: F401  (bootstrap: PATH + gui.common stub)


class Session:
    """
    One CAN session: driver + event loop + RX queue.

    Not thread-safe for concurrent calls; use one session per thread.
    """

    def __init__(self) -> None:
        """Creates an empty registry view (no bus activity yet)."""
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._driver = None
        self._rx: queue.Queue[dict] = queue.Queue()
        self._progress_observers: list[Callable[[float], None]] = []

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def open(self, interface: str = "", channel: str = "",
             bitrate: int = 100000, bus: str = "",
             address: str = "") -> "Session":
        """
        Configures and initializes the driver, starts the loop and RX feeder.

        Args:
            interface: Driver interface name (e.g. 'gs_usb', 'pcan',
                'slcan'). Empty means auto-detect.
            channel: Interface channel identifier. Empty means default.
            bitrate: CAN bus bitrate in bit/s. Defaults to 100000
                (the panel bus speed).
            bus: Backend-specific bus identifier. Empty means default.
            address: Device address. Empty means default.

        Returns:
            Session: Self, for chaining.

        Raises:
            RuntimeError: If the driver initialization fails (no adapter,
                wrong channel, bus error).
        """
        import phy
        import vscp

        self._driver = phy.driver
        self._driver.configure(bitrate=bitrate, interface=interface,
                               channel=channel, bus=bus, address=address)

        def _on_frame(msg: dict) -> None:
            self._rx.put(msg)

        # Feed BOTH: the ToolBox global feeder (vscp/tools.py coroutines
        # read from it via _message.available()/pop_front()) and our own
        # RX queue (for Node.wait_for_information). GUI does the same with
        # [message_dispatcher, vscp.message.feeder].
        import vscp.message as _vscp_message

        if not self._driver.initialize([_on_frame, _vscp_message.feeder]):
            raise RuntimeError(
                f"HIL: driver init failed (interface={interface!r}, "
                f"channel={channel!r}, bitrate={bitrate})")

        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._pump, daemon=True,
                                        name="hil-asyncio")
        self._thread.start()

        # Route ToolBox progress into our observers (gui.common stub).
        import gui.common as _gc

        _gc.update_progress = self._emit_progress  # type: ignore[attr-defined]
        vscp.set_this_node_nickname(0xFE)  # HIL reserves 0xFE (see HIL-plan §8)
        return self

    def _pump(self) -> None:
        """Runs the event loop forever (background thread target)."""
        assert self._loop is not None
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def close(self) -> None:
        """
        Shuts down the driver and the event loop.

        Idempotent: safe to call on an unopened or already closed session.
        """
        if self._driver is not None:
            try:
                self._driver.shutdown()
            finally:
                self._driver = None
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        self._loop = None

    # ------------------------------------------------------------------
    # Progress + RX
    # ------------------------------------------------------------------
    def on_progress(self, observer: Callable[[float], None]) -> None:
        """
        Attaches a progress observer for long operations (scan, firmware).

        Args:
            observer: Function accepting a float between 0.0 and 1.0.
        """
        self._progress_observers.append(observer)

    def _emit_progress(self, value: float) -> None:
        """
        Notifies all registered progress observers.

        Args:
            value: Progress value between 0.0 and 1.0.
        """
        for observer in self._progress_observers:
            try:
                observer(value)
            except Exception:  # noqa: BLE001 — observer must not break HIL
                pass

    def drain_rx(self) -> list[dict]:
        """
        Pops all queued RX frames without blocking.

        Returns:
            list: Parsed VSCP frame dicts (class/type/data/nickname/timestamp).
        """
        frames: list[dict] = []
        try:
            while True:
                frames.append(self._rx.get_nowait())
        except queue.Empty:
            pass
        return frames

    # ------------------------------------------------------------------
    # Synchronous wrappers around vscp/tools.py coroutines
    # ------------------------------------------------------------------
    def _run(self, coro, timeout: float = 30.0) -> Any:
        """
        Runs a ToolBox coroutine on the background loop and waits for it.

        Args:
            coro: Coroutine object from vscp/tools.py.
            timeout: Maximum wait time in seconds.

        Returns:
            Any: The coroutine result.

        Raises:
            AssertionError: If the session is not open.
            TimeoutError: If the coroutine does not finish in time.
        """
        assert self._loop is not None, "session not open"
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    def scan(self, timeout: float = 60.0) -> list[dict]:
        """
        Performs a full bus scan and returns the discovered node list.

        Slow: probes nicknames 0..254 one by one.

        Args:
            timeout: Maximum scan time in seconds.

        Returns:
            list: Node dicts as maintained by vscp/tools.py.
        """
        import vscp

        self._run(vscp.scan(), timeout=timeout)
        return vscp.get_nodes()

    def probe(self, nickname: int, timeout: float = 10.0) -> bool:
        """
        Checks whether a node answers at the given nickname.

        Args:
            nickname: Nickname to probe (0..254).
            timeout: Maximum wait time in seconds.

        Returns:
            bool: True if a node answers at nickname, False otherwise.
        """
        import vscp

        return self._run(vscp.probe_node(nickname), timeout=timeout) is not None

    def read_register(self, nickname: int, page: int, addr: int,
                      count: int = 1, timeout: float = 30.0) -> list[int] | None:
        """
        Reads registers via the VSCP extended-page protocol.

        Args:
            nickname: Target node nickname.
            page: Register page number.
            addr: First register address.
            count: Number of consecutive registers to read.
            timeout: Maximum wait time in seconds.

        Returns:
            list | None: Byte list on success, None on failure.
        """
        import vscp

        return self._run(
            vscp.extended_page_read_register(nickname, page, addr, count),
            timeout=timeout)

    def write_register(self, nickname: int, page: int, addr: int,
                       values: list[int], timeout: float = 30.0) -> bool:
        """
        Writes registers via the VSCP extended-page protocol.

        Args:
            nickname: Target node nickname.
            page: Register page number.
            addr: First register address.
            values: Byte values to write.
            timeout: Maximum wait time in seconds.

        Returns:
            bool: True on success (read-back confirmed), False otherwise.
        """
        import vscp

        return self._run(
            vscp.extended_page_write_register(nickname, page, addr, values),
            timeout=timeout) is not None

    def send_event(self, priority: str, class_name: str, type_name: str,
                   data: list[int], nickname: int | None = None) -> None:
        """
        Sends an arbitrary VSCP event (fire-and-forget, no wait).

        Args:
            priority: VSCP priority name (e.g. 'Normal').
            class_name: VSCP class name (e.g. 'CLASS1.CONTROL').
            type_name: VSCP type name (e.g. 'TURN_ON').
            data: Raw payload bytes.
            nickname: Custom origin nickname. Defaults to the
                HIL session nickname (0xFE).
        """
        import vscp

        vscp.send_vscp_event(priority, class_name, type_name, data,
                             nickname=nickname)


def open(interface: str = "", channel: str = "",
         bitrate: int = 100000, bus: str = "",
         address: str = "") -> Session:
    """
    Creates and opens a session in one call.

    Args:
        interface: Driver interface name. Empty means auto-detect.
        channel: Interface channel identifier. Empty means default.
        bitrate: CAN bus bitrate in bit/s. Defaults to 100000.
        bus: Backend-specific bus identifier. Empty means default.
        address: Device address. Empty means default.

    Returns:
        Session: An opened session (raises on failure, see Session.open).
    """
    return Session().open(interface=interface, channel=channel,
                          bitrate=bitrate, bus=bus, address=address)
