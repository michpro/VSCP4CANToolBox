"""
HIL CAN bus-off monitor (digital twin, TEST ONLY).

Pure decision port of src/GD32CAN/bus_off_monitor.h: entry on a rising
TEC trend (or no RX ever seen), recovery on BOFF clear or five valid RX
frames since entry, saturating outage counter.

@file bus_off_monitor.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations


class BusOffMonitor:
    """Portable bus-off entry/recovery decision state (firmware header)."""

    RX_RECOVERY_THRESHOLD = 5
    TEC_RISE_MIN = 8
    COUNT_SATURATE = 255
    IDLE = "IDLE"
    ENTER = "ENTER"
    RECOVER = "RECOVER"

    def __init__(self) -> None:
        """Initializes the monitor to power-on state."""
        self.was_bus_off = False
        self.count = 0
        self.prev_tec = 0
        self.has_tec_history = False
        self.any_rx_seen = False
        self.rx_since_entry = 0

    def reset(self) -> None:
        """Resets the monitor to power-on state."""
        self.was_bus_off = False
        self.count = 0
        self.prev_tec = 0
        self.has_tec_history = False
        self.any_rx_seen = False
        self.rx_since_entry = 0

    def notify_rx(self) -> None:
        """Records a correctly received frame (counts toward recovery)."""
        self.any_rx_seen = True
        if self.was_bus_off and \
                self.RX_RECOVERY_THRESHOLD > self.rx_since_entry:
            self.rx_since_entry += 1

    def poll(self, is_bus_off: bool, tec: int) -> str:
        """
        Polls the bus-off decision (firmware BusOffMonitor::poll).

        Args:
            is_bus_off: Current controller BOFF bit.
            tec: Current transmit error counter (0-255).

        Returns:
            str: IDLE, ENTER or RECOVER.
        """
        tec = int(tec) & 0xFF
        result = self.IDLE
        if is_bus_off and not self.was_bus_off:
            if self.has_tec_history:
                is_news = ((tec > self.prev_tec and
                            self.TEC_RISE_MIN <= (tec - self.prev_tec)) or
                           not self.any_rx_seen)
            else:
                is_news = True
            self.prev_tec = tec
            self.has_tec_history = True
            if is_news:
                self.was_bus_off = True
                self.rx_since_entry = 0
                if self.COUNT_SATURATE > self.count:
                    self.count += 1
                result = self.ENTER
        elif self.was_bus_off:
            self.prev_tec = tec
            if (not is_bus_off) or \
                    (self.RX_RECOVERY_THRESHOLD <= self.rx_since_entry):
                self.was_bus_off = False
                result = self.RECOVER
        else:
            self.prev_tec = tec
            self.has_tec_history = True
        return result
