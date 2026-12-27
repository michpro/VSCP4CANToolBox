"""
HIL semantic input feedback port (TEST ONLY).

Input controllers (buttons, dimmer keys, shutter keys) need to signal
state confirmation and user activity without knowing anything about LED
colors, palettes, or product-specific components. This module defines
that tiny port:

- confirm(group, on): the confirmed/base state of one feedback group;
- activity(group, duration_s, kind, now): show activity for a while
  (kind is a semantic label such as 'long' or 'action').

Product twins adapt their LED component to this interface (e.g. the
panel maps it to PanelLeds with its RGB palette) while a module with a
different indicator can implement it independently or use NullFeedback.

@file feedback.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from collections.abc import Callable

#: Semantic activity kinds used by the generic input controllers.
ACTIVITY_LONG = "long"
ACTIVITY_ACTION = "action"


class FeedbackPort:
    """
    Semantic feedback sink for input controllers (no colors, no palette).

    Override the hooks that the product LED/indicator component supports;
    the defaults are no-ops so an indicator-less module works unchanged.
    """

    def confirm(self, group: int, on: bool) -> None:
        """
        Applies the confirmed/base state of one feedback group.

        Args:
            group: Feedback group (button/input index).
            on: True for confirmed ON, False for OFF.
        """

    def activity(self, group: int, duration_s: float, kind: str = ACTIVITY_LONG,
                 now: float | None = None) -> None:
        """
        Signals short user activity on one feedback group.

        Args:
            group: Feedback group (button/input index).
            duration_s: How long the activity highlight should last.
            kind: Semantic label ('long' for a sweep, 'action' for a
                shutter preset/pair action, or a product-defined name).
            now: Optional timestamp for deterministic rendering.
        """


class NullFeedback(FeedbackPort):
    """Feedback port for modules without a local indicator."""


class CallbackFeedback(FeedbackPort):
    """
    Adapter that forwards semantic feedback to plain callables.

    Useful for product twins that only need to connect a custom LED
    component without subclassing FeedbackPort.
    """

    def __init__(
        self,
        on_confirm: Callable[[int, bool], None] | None = None,
        on_activity: Callable[[int, float, str, float | None], None] | None = None,
    ) -> None:
        """
        Initializes the adapter with optional callbacks.

        Args:
            on_confirm: Called as on_confirm(group, on); None = no-op.
            on_activity: Called as on_activity(group, duration_s, kind, now);
                None = no-op.
        """
        self._on_confirm = on_confirm
        self._on_activity = on_activity

    def confirm(self, group: int, on: bool) -> None:
        """
        Forwards the confirmed state to the configured callback.

        Args:
            group: Feedback group (button/input index).
            on: True for confirmed ON, False for OFF.
        """
        if self._on_confirm is not None:
            self._on_confirm(group, on)

    def activity(self, group: int, duration_s: float, kind: str = ACTIVITY_LONG,
                 now: float | None = None) -> None:
        """
        Forwards activity feedback to the configured callback.

        Args:
            group: Feedback group (button/input index).
            duration_s: How long the activity highlight should last.
            kind: Semantic activity label.
            now: Optional timestamp for deterministic rendering.
        """
        if self._on_activity is not None:
            self._on_activity(group, duration_s, kind, now)
