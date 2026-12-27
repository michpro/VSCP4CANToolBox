"""
HIL panel dimmer mode adapter (TEST ONLY).

Thin product wrapper around hil.virtual.dimmer_controller.DimmerController.
Wires the panel context (register store, night flag, PanelFeedback) into
the generic controller; all reusable dimmer-key logic lives in virtual.

@file panel_dimmer.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from hil.products.touch_switch.panel_feedback import (
    LED_EVENT_LONG,
    PanelFeedback,
)
from hil.virtual.dimmer_controller import DIMMING_CURVE_LOG, DimmerController

__all__ = ["DIMMING_CURVE_LOG", "LED_EVENT_LONG", "PanelDimmer"]


class PanelDimmer(DimmerController):
    """
    Panel product adapter for the generic button dimmer controller.

    Injects the owning PanelNode's store, night-mode flag and semantic
    feedback adapter (PanelLeds palette mapping).
    """

    def __init__(self, panel) -> None:
        """
        Creates a panel dimmer controller bound to one PanelNode.

        Args:
            panel: Owning PanelNode (store, junction, leds, is_night).
        """
        self.panel = panel
        super().__init__(
            store=getattr(panel, "store", None),
            feedback=PanelFeedback(panel),
            is_night=lambda: bool(getattr(panel, "is_night", False)),
        )
