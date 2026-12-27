"""
HIL panel shutter mode adapter (TEST ONLY).

Thin product wrapper around
hil.virtual.shutter_controller.ShutterController. Wires the panel context
(register store, local relay outputs, PanelFeedback) into the generic
controller; all reusable shutter-key logic lives in virtual.

@file panel_shutter.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from hil.products.touch_switch.panel_feedback import (
    LED_EVENT_ACTION,
    PanelFeedback,
)
from hil.virtual.shutter_controller import (
    SHUTTER_PAIR_BREAK_MS,
    ShutterController,
)

__all__ = ["LED_EVENT_ACTION", "SHUTTER_PAIR_BREAK_MS", "PanelShutter"]


def _panel_relay_driver(panel):
    """
    Builds the Mode B relay driver for one PanelNode.

    Args:
        panel: Owning PanelNode (outputs -> {'relay': {id: Relay}}).

    Returns:
        callable: relay_driver(relay_id, on) driving the panel relays.
    """
    def _drive(relay_id: int, on: bool) -> None:
        outputs = getattr(panel, "outputs", None) or {}
        relay = (outputs.get("relay") or {}).get(relay_id)
        if relay is None or not hasattr(relay, "handle_control"):
            return
        relay.handle_control("TURNON" if on else "TURNOFF", relay_id, [])

    return _drive


class PanelShutter(ShutterController):
    """
    Panel product adapter for the generic button shutter controller.

    Injects the owning PanelNode's store, local relay driver and semantic
    feedback adapter (PanelLeds palette mapping).
    """

    def __init__(self, panel) -> None:
        """
        Creates a panel shutter controller bound to one PanelNode.

        Args:
            panel: Owning PanelNode (store, outputs, leds).
        """
        self.panel = panel
        super().__init__(
            store=getattr(panel, "store", None),
            feedback=PanelFeedback(panel),
            relay_driver=_panel_relay_driver(panel),
        )
