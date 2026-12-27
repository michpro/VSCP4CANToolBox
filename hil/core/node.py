"""
HIL Node Module.

Provides universal VSCP Level I operations on a single node behind a Session:
extended-page register read/write, CONTROL event sending, INFORMATION
waiting, and state snapshots. Panel specifics (register names, expected
behaviors) live in hil/profiles/*, not here.

Usage:
    from hil.core.node import Node
    node = Node(session, nickname=0x01)
    print(node.read("FEEDBACK_TIMEOUT"))   # via profile (names)
    print(node.read_raw(0, 0x09))          # via addresses (generic)

@file node.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time
from typing import Any


class Node:
    """
    One VSCP node behind a Session.

    Profile is optional: without it only raw (page/addr) access works.
    """

    def __init__(self, session, nickname: int, profile=None) -> None:
        """
        Initializes a node handle.

        Args:
            session: An opened hil.core.session.Session.
            nickname: Target node nickname (0..254).
            profile: Optional hil profile (name -> (page, addr) mapping).
        """
        self._s = session
        self.nickname = nickname
        self.profile = profile

    # ------------------------------------------------------------------
    # Raw register access (generic — any VSCP Level I node)
    # ------------------------------------------------------------------
    def read_raw(self, page: int, addr: int, count: int = 1,
                 timeout: float = 30.0) -> list[int] | None:
        """
        Reads registers via the VSCP extended-page protocol.

        Args:
            page: Register page number.
            addr: First register address.
            count: Number of consecutive registers to read.
            timeout: Maximum wait time in seconds.

        Returns:
            list | None: Byte list on success, None on failure.
        """
        return self._s.read_register(self.nickname, page, addr, count,
                                     timeout=timeout)

    def write_raw(self, page: int, addr: int, values: list[int],
                  timeout: float = 30.0) -> bool:
        """
        Writes registers via the VSCP extended-page protocol.

        Args:
            page: Register page number.
            addr: First register address.
            values: Byte values to write.
            timeout: Maximum wait time in seconds.

        Returns:
            bool: True on success (read-back confirmed), False otherwise.
        """
        return self._s.write_register(self.nickname, page, addr, values,
                                      timeout=timeout)

    # ------------------------------------------------------------------
    # Named access (via profile: name -> (page, addr))
    # ------------------------------------------------------------------
    def _resolve(self, name: str) -> tuple[int, int]:
        """
        Resolves a profile register name to a (page, addr) pair.

        Args:
            name: Register name from the attached profile.

        Returns:
            tuple: (page, addr) pair.

        Raises:
            KeyError: If no profile is attached.
        """
        if self.profile is None:
            raise KeyError(f"HIL: no profile attached, cannot resolve {name!r}")
        return self.profile.resolve(name)

    def read(self, name: str, timeout: float = 30.0) -> list[int] | None:
        """
        Reads a register by profile name (e.g. 'FEEDBACK_TIMEOUT').

        Args:
            name: Register name from the attached profile.
            timeout: Maximum wait time in seconds.

        Returns:
            list | None: Byte list on success, None on failure.
        """
        page, addr = self._resolve(name)
        return self.read_raw(page, addr, timeout=timeout)

    def write(self, name: str, values: list[int],
              timeout: float = 30.0) -> bool:
        """
        Writes a register by profile name.

        Args:
            name: Register name from the attached profile.
            values: Byte values to write.
            timeout: Maximum wait time in seconds.

        Returns:
            bool: True on success (read-back confirmed), False otherwise.
        """
        page, addr = self._resolve(name)
        return self.write_raw(page, addr, values, timeout=timeout)

    # ------------------------------------------------------------------
    # Events (generic VSCP Level I)
    # ------------------------------------------------------------------
    def send_control(self, type_name: str, data: list[int],
                     priority: str = "Normal") -> None:
        """
        Sends a Class 30 CONTROL event (fire-and-forget, no wait).

        Args:
            type_name: VSCP CONTROL type name (e.g. 'TURN_ON').
            data: Raw payload bytes.
            priority: VSCP priority name. Defaults to 'Normal'.
        """
        self._s.send_event(priority, "CLASS1.CONTROL", type_name, data)

    def wait_for_information(self, type_name: str | None = None,
                             timeout: float = 5.0) -> dict | None:
        """
        Waits for the first matching Class 20 INFORMATION frame.

        Matches on sender nickname plus the optional type name. Drains the
        session RX queue; unmatched frames are discarded (HIL owns the bus).

        Args:
            type_name: VSCP INFORMATION type name to match.
                None means any INFORMATION type from this node.
            timeout: Maximum wait time in seconds.

        Returns:
            dict | None: The first matching frame dict, or None on timeout.
        """
        import vscp

        deadline = time.monotonic() + timeout
        want_type: int | None = None
        if type_name is not None:
            want_type = vscp.dictionary.type_id(20, type_name)
        while time.monotonic() < deadline:
            for frame in self._s.drain_rx():
                cls = frame.get("class", {}).get("id")
                if cls != 20 or frame.get("nickName") != self.nickname:
                    continue
                if want_type is not None and \
                        frame.get("type", {}).get("id") != want_type:
                    continue
                return frame
            time.sleep(0.05)
        return None

    def snapshot(self, names: list[str]) -> dict[str, Any]:
        """
        Reads a set of profile registers in one call.

        Args:
            names: Profile register names to read.

        Returns:
            dict: Mapping of name -> byte list (or None on failure).
        """
        return {name: self.read(name) for name in names}
