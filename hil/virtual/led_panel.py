"""
HIL virtual LED panel (TEST ONLY).

A display-only device: mirrors the state of other components (or any
named values) as a row of LEDs. No bus input, no bus output — pure
visualization for the dashboard and headless logs.

Typical wiring: LedPanel(sources={"lamp": relay, "temp": analog})
refreshes each tick from the sources' get_state().

@file led_panel.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from hil.virtual.device import Device, Event


class LedPanel(Device):
    """
    Virtual LED panel mirroring other devices' states.

    Each LED maps to a (source_name, rule) pair. Rules are small callables
    state -> (on: bool, color: str). Built-in rules cover relay/dimmer/
    shutter/analog/digital snapshots; custom rules are plain functions.
    """

    handled_types = frozenset()

    def __init__(self, leds: int = 8) -> None:
        """
        Initializes all LEDs off.

        Args:
            leds: Number of LEDs on the panel.
        """
        super().__init__()
        self.leds: list[dict] = [{"on": False, "color": "off", "label": ""}
                                 for _ in range(leds)]
        self._sources: dict = {}
        self._rules: dict[int, object] = {}

    def bind(self, led: int, source_name: str, rule) -> None:
        """
        Binds an LED to a source state rule.

        Args:
            led: LED index (0-based).
            source_name: Key in the sources dict passed to refresh().
            rule: Callable state -> (on: bool, color: str).
        """
        self._sources[led] = source_name
        self._rules[led] = rule

    def refresh(self, sources: dict) -> None:
        """
        Re-evaluates all bound LEDs against live source objects.

        Args:
            sources: name -> device (must have get_state()).
        """
        for led, name in self._sources.items():
            dev = sources.get(name)
            if dev is None:
                continue
            try:
                on, color = self._rules[led](dev.get_state())
            except Exception:  # noqa: BLE001 — bad rule must not break UI
                continue
            if 0 <= led < len(self.leds):
                self.leds[led] = {"on": bool(on), "color": str(color),
                                  "label": name}

    @staticmethod
    def relay_rule(state: dict) -> tuple[bool, str]:
        """
        Maps a Relay snapshot to (on, color).

        Args:
            state: Relay get_state() snapshot.

        Returns:
            tuple: (closed, 'green' if closed else 'off').
        """
        return bool(state.get("closed")), \
            "green" if state.get("closed") else "off"

    @staticmethod
    def level_rule(threshold: float = 50.0):
        """
        Builds a dimmer/analog level rule (on above threshold, amber).

        Args:
            threshold: Level turning the LED on.

        Returns:
            Callable state -> (on, color).
        """
        def _rule(state: dict) -> tuple[bool, str]:
            level = state.get("level", state.get("value", 0)) or 0
            return level >= threshold, "amber" if level >= threshold else "off"
        return _rule

    @staticmethod
    def digital_rule(state: dict) -> tuple[bool, str]:
        """
        Maps a DigitalInput snapshot to (on, color).

        Args:
            state: DigitalInput get_state() snapshot.

        Returns:
            tuple: (level, 'red' if high else 'off').
        """
        return bool(state.get("level")), \
            "red" if state.get("level") else "off"

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot.

        Returns:
            dict: {leds: [{on, color, label}]}.
        """
        return {"leds": [dict(entry) for entry in self.leds]}
