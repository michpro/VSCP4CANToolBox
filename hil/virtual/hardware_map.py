"""
HIL hardware register map — generic register-layout adapter (TEST ONLY).

A HardwareMap translates raw VSCP registers (page, addr) into generic
block parameters (button timings, Junction rules, outputs). Product
layouts live in the product layer, e.g.
hil/products/touch_switch/hardware_map.py; the virtual core never knows
product register addresses.

@file hardware_map.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations


class HardwareMap:
    """
    Base register-map adapter (product-specific subclass required).

    The map owns the default register image (factory defaults) and
    knows how to rebuild device parameters + junction rules from the
    live store. The owning node calls sync_to_devices() after boot and
    after every register write.
    """

    def defaults(self) -> dict[tuple[int, int], int]:
        """
        Factory-default register image.

        Returns:
            dict: (page, addr) -> byte (seeded into the node store).
        """
        return {}

    def sync_to_devices(self, panel: object) -> None:
        """
        Rebuilds device parameters + junction rules from the store.

        Args:
            panel: Owning host node (store + blocks access).
        """

    def button_pages(self) -> list[int]:
        """
        Per-button config pages (one entry per physical key).

        Returns:
            list: VSCP pages, index = button id (e.g. [1, 2] = 2BTN).
        """
        return []
