"""
HIL panel feedback adapter (TEST ONLY).

Connects the generic semantic FeedbackPort used by input controllers to
the panel product's LED component (PanelLeds) and Junction confirmation.
Color palettes and palette event ids stay here in the product layer.

@file panel_feedback.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time

from hil.virtual.feedback import ACTIVITY_ACTION, ACTIVITY_LONG, FeedbackPort

#: PanelLeds event ids (palette order) used by input controller feedback.
LED_EVENT_LONG = 4
LED_EVENT_ACTION = 6


class PanelFeedback(FeedbackPort):
    """
    Panel product feedback adapter (PanelLeds + Junction confirmation).

    Maps semantic controller feedback to the panel's existing RGB event
    palette without leaking palette ids or colors into hil/virtual.
    """

    def __init__(self, panel) -> None:
        """
        Binds the adapter to one PanelNode-like context.

        Args:
            panel: Object exposing optional junction (confirm()) and leds
                (set_event(group, event, timeout, wait, now)).
        """
        self.panel = panel

    def confirm(self, group: int, on: bool) -> None:
        """
        Applies the confirmed LED base state through the junction.

        Args:
            group: LED group / button index.
            on: Confirmed ON state.
        """
        junction = getattr(self.panel, "junction", None)
        if junction is not None and hasattr(junction, "confirm"):
            junction.confirm(group, on)

    def activity(self, group: int, duration_s: float,
                 kind: str = ACTIVITY_LONG,
                 now: float | None = None) -> None:
        """
        Renders a panel LED activity event for the requested duration.

        Args:
            group: LED group / button index.
            duration_s: Overlay duration in seconds.
            kind: Semantic activity label ('long' or 'action').
            now: Optional timestamp for deterministic rendering.
        """
        leds = getattr(self.panel, "leds", None)
        if leds is None or not hasattr(leds, "set_event"):
            return
        event = LED_EVENT_ACTION if ACTIVITY_ACTION == kind else LED_EVENT_LONG
        at = time.monotonic() if now is None else now
        leds.set_event(group, event, duration_s, False, at)
