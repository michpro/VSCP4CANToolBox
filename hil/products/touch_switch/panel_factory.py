"""
HIL factory test mode (digital twin, TEST ONLY).

Mirrors src/tasks/task_factory.cpp: magic entry sequence on register
0x0F (0x55 arm, 0xAA enter within 5 s), operator self-test sequence
LED red/green/blue -> BTN1/BTN2 clicks -> relays -> CAN beacon frames
-> EEPROM probe -> temperature validity -> pass, failure blinking and
60 s global timeout. Register 0x0E exposes the live step (or the
failed step number in DONE_FAIL); factory mode isolates buttons from
the normal TX/LED rules.

@file panel_factory.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from hil.virtual.device import Event


class PanelFactoryTest:
    """Production self-test gate and sequencer for one PanelNode."""

    FACTORY_STEP = 0x0E
    FACTORY_ENTRY = 0x0F
    ENTRY_IDLE = 0x00
    ENTRY_ARM = 0x55
    ENTRY_ENTER = 0xAA
    ENTRY_WINDOW_MS = 5000

    STEP_IDLE = 0
    STEP_LED_RED = 1
    STEP_LED_GREEN = 2
    STEP_LED_BLUE = 3
    STEP_WAIT_BTN1 = 4
    STEP_WAIT_BTN2 = 5
    STEP_RELAY_TEST = 6
    STEP_CAN_BEACON = 7
    STEP_EEPROM_TEST = 8
    STEP_TEMP_TEST = 9
    STEP_DONE_PASS = 10
    STEP_DONE_FAIL = 11

    BUTTON_WAIT_MS = 20000
    SEQUENCE_TIMEOUT_MS = 60000
    STEP_DISPLAY_MS = 2000
    WAIT_MARKER_MS = 1000
    TEMP_VERIFY_MS = 2000
    FAIL_BLINK_HALF_MS = 300
    BEACON_DURATION_MS = 5000
    BEACON_PERIOD_MS = 1000
    CONFIRM_BLINK_MS = 600
    CONFIRM_PHASE_MS = CONFIRM_BLINK_MS // 4

    COLOR_FULL = 0xFF
    COLOR_OFF = 0x00
    ACTION_EVENT = 6
    IDLE_EVENT = 0

    def __init__(self, panel) -> None:
        """
        Creates the factory sequencer bound to one panel (idle).

        Args:
            panel: Owning PanelNode (leds, outputs, shutter, temperature).
        """
        self.panel = panel
        self.entry_state = self.ENTRY_IDLE
        self.armed_at_ms = 0
        self.active = False
        self.step = self.STEP_IDLE
        self.step_started_ms = 0
        self.sequence_started_ms = 0
        self.fail_step = 0
        self.temp_requested = False
        self.beacon_sent = 0
        self.beacon_last_ms = 0
        self.confirm_active = False
        self.confirm_group = 0
        self.confirm_until_ms = 0

    def reset(self) -> None:
        """Resets entry + mode state (power-on / init)."""
        self.entry_state = self.ENTRY_IDLE
        self.armed_at_ms = 0
        self.active = False
        self.step = self.STEP_IDLE
        self.step_started_ms = 0
        self.sequence_started_ms = 0
        self.fail_step = 0
        self.temp_requested = False
        self.beacon_sent = 0
        self.beacon_last_ms = 0
        self.confirm_active = False
        self.confirm_group = 0
        self.confirm_until_ms = 0

    def entry_progress(self) -> int:
        """
        Current entry gate readback value.

        Returns:
            int: ENTRY_IDLE, ENTRY_ARM or ENTRY_ENTER.
        """
        return self.entry_state

    def step_register_value(self) -> int:
        """
        Value of register 0x0E (live step or failed step number).

        Returns:
            int: Sequence step; failed step number in DONE_FAIL.
        """
        if self.STEP_DONE_FAIL == self.step:
            return self.fail_step
        return self.step

    def handle_entry_write(self, value: int, now_ms: int) -> int:
        """
        Processes one write to 0x0F (firmware handleEntryWrite).

        Args:
            value: Written byte.
            now_ms: Current time in milliseconds.

        Returns:
            int: New entry progress readback.
        """
        value &= 0xFF
        if self.ENTRY_ARM == value:
            self.entry_state = self.ENTRY_ARM
            self.armed_at_ms = now_ms
            return self.entry_state
        if self.ENTRY_ENTER == value:
            in_window = (now_ms - self.armed_at_ms) <= self.ENTRY_WINDOW_MS
            was_armed = self.ENTRY_ARM == self.entry_state
            if was_armed and in_window:
                self._stop_shutter()
                self.entry_state = self.ENTRY_ENTER
                self.active = True
                self.step = self.STEP_LED_RED
                self.sequence_started_ms = now_ms
                self.step_started_ms = now_ms
                self.fail_step = 0
                self.temp_requested = False
                self.beacon_sent = 0
                self.beacon_last_ms = 0
                self.confirm_active = False
                self.confirm_group = 0
                self.confirm_until_ms = 0
                return self.entry_state
        self.entry_state = self.ENTRY_IDLE
        return self.entry_state

    def notify_button(self, btn_idx: int, now_ms: int) -> None:
        """
        Feeds an operator click into the WAIT_BTN steps.

        Args:
            btn_idx: Button index (0 = BTN1, 1 = BTN2).
            now_ms: Current time in milliseconds.
        """
        if not self.active:
            return
        if self.STEP_WAIT_BTN1 == self.step and 0 == btn_idx:
            self.confirm_active = True
            self.confirm_group = 0
            self.confirm_until_ms = now_ms + self.CONFIRM_BLINK_MS
            self._enter_step(self.STEP_WAIT_BTN2, now_ms)
        elif self.STEP_WAIT_BTN2 == self.step and 1 == btn_idx:
            self.confirm_active = True
            self.confirm_group = 1
            self.confirm_until_ms = now_ms + self.CONFIRM_BLINK_MS
            self._enter_step(self.STEP_RELAY_TEST, now_ms)

    def tick(self, now_ms: int) -> list[Event]:
        """
        Advances time-dependent steps (firmware FactoryTestManager::tick).

        Args:
            now_ms: Current time in milliseconds.

        Returns:
            list: Beacon events queued for the node to send.
        """
        events: list[Event] = []
        if not self.active:
            return events
        if (now_ms - self.sequence_started_ms) > self.SEQUENCE_TIMEOUT_MS:
            self.exit(now_ms)
            return events
        in_step = now_ms - self.step_started_ms
        if self.confirm_active and now_ms < self.confirm_until_ms:
            group = self.confirm_group
            phase_start = self.confirm_until_ms - self.CONFIRM_BLINK_MS
            on_phase = 0 == (((now_ms - phase_start) //
                              self.CONFIRM_PHASE_MS) % 2)
            if on_phase:
                self._show_action_on(group, self.COLOR_OFF, self.COLOR_FULL,
                                     self.COLOR_OFF)
            else:
                self._show_idle(group)
            return events
        self.confirm_active = False
        if self.STEP_LED_RED == self.step:
            self._show_action(self.COLOR_FULL, self.COLOR_OFF, self.COLOR_OFF)
            if self.STEP_DISPLAY_MS <= in_step:
                self._enter_step(self.STEP_LED_GREEN, now_ms)
        elif self.STEP_LED_GREEN == self.step:
            self._show_action(self.COLOR_OFF, self.COLOR_FULL, self.COLOR_OFF)
            if self.STEP_DISPLAY_MS <= in_step:
                self._enter_step(self.STEP_LED_BLUE, now_ms)
        elif self.STEP_LED_BLUE == self.step:
            self._show_action(self.COLOR_OFF, self.COLOR_OFF, self.COLOR_FULL)
            if self.STEP_DISPLAY_MS <= in_step:
                self._enter_step(self.STEP_WAIT_BTN1, now_ms)
        elif self.STEP_WAIT_BTN1 == self.step:
            if self.WAIT_MARKER_MS > in_step:
                self._show_action_on(0, self.COLOR_FULL, self.COLOR_FULL,
                                     self.COLOR_FULL)
                self._show_idle(1)
            else:
                self._show_action_on(0, self.COLOR_OFF, self.COLOR_OFF,
                                     self.COLOR_FULL)
                self._show_idle(1)
            if self.BUTTON_WAIT_MS <= in_step:
                self._fail_at(self.STEP_WAIT_BTN1)
        elif self.STEP_WAIT_BTN2 == self.step:
            if 0 == self._hardware_variant():
                self._enter_step(self.STEP_RELAY_TEST, now_ms)
            else:
                if self.WAIT_MARKER_MS > in_step:
                    self._show_action_on(1, self.COLOR_FULL, self.COLOR_FULL,
                                         self.COLOR_FULL)
                    self._show_idle(0)
                else:
                    self._show_action_on(1, self.COLOR_OFF, self.COLOR_OFF,
                                         self.COLOR_FULL)
                    self._show_idle(0)
                if self.BUTTON_WAIT_MS <= in_step:
                    self._fail_at(self.STEP_WAIT_BTN2)
        elif self.STEP_RELAY_TEST == self.step:
            self._show_action(self.COLOR_FULL, self.COLOR_FULL, self.COLOR_OFF)
            self._set_relay(0, True)
            self._set_relay(1, True)
            if self.STEP_DISPLAY_MS <= in_step:
                self._set_relay(0, False)
                self._set_relay(1, False)
                self._enter_step(self.STEP_CAN_BEACON, now_ms)
        elif self.STEP_CAN_BEACON == self.step:
            self._show_action(self.COLOR_FULL, self.COLOR_OFF, self.COLOR_FULL)
            if 0 == self.beacon_sent or \
                    self.BEACON_PERIOD_MS <= (now_ms - self.beacon_last_ms):
                events.append(Event(20, 0, [0xFA, self.step,
                                            self.beacon_sent & 0xFF]))
                self.beacon_sent += 1
                self.beacon_last_ms = now_ms
            if self.BEACON_DURATION_MS <= in_step:
                self._enter_step(self.STEP_EEPROM_TEST, now_ms)
        elif self.STEP_EEPROM_TEST == self.step:
            self._show_action(self.COLOR_OFF, self.COLOR_FULL, self.COLOR_FULL)
            if self._run_eeprom_test():
                self._enter_step(self.STEP_TEMP_TEST, now_ms)
            else:
                self._fail_at(self.STEP_EEPROM_TEST)
        elif self.STEP_TEMP_TEST == self.step:
            self._show_action(self.COLOR_FULL, self.COLOR_FULL, self.COLOR_FULL)
            if not self.temp_requested:
                temp = getattr(self.panel, "temperature", None)
                if temp is not None and hasattr(temp, "request_measurement"):
                    temp.request_measurement()
                self.temp_requested = True
            elif self.TEMP_VERIFY_MS <= in_step:
                temp = getattr(self.panel, "temperature", None)
                valid = bool(temp is not None and
                             hasattr(temp, "has_valid_measurement") and
                             temp.has_valid_measurement())
                if valid:
                    self._enter_step(self.STEP_DONE_PASS, now_ms)
                else:
                    self._fail_at(self.STEP_TEMP_TEST)
        elif self.STEP_DONE_PASS == self.step:
            self._show_action(self.COLOR_OFF, self.COLOR_FULL, self.COLOR_OFF)
        elif self.STEP_DONE_FAIL == self.step:
            blink_total = self.fail_step * 2 * self.FAIL_BLINK_HALF_MS
            if blink_total > in_step:
                on_phase = 0 == ((in_step // self.FAIL_BLINK_HALF_MS) % 2)
                if on_phase:
                    self._show_action(self.COLOR_FULL, self.COLOR_OFF,
                                      self.COLOR_OFF)
                else:
                    self._show_action(self.COLOR_OFF, self.COLOR_OFF,
                                      self.COLOR_OFF)
            else:
                self._show_action(self.COLOR_FULL, self.COLOR_OFF,
                                  self.COLOR_OFF)
        return events

    def exit(self, now_ms: int | None = None) -> None:
        """
        Leaves factory mode: relays OFF, palette restored, LEDs idle.

        Args:
            now_ms: Current time in milliseconds (None = keep clock).
        """
        self._set_relay(0, False)
        self._set_relay(1, False)
        self.active = False
        self.entry_state = self.ENTRY_IDLE
        self.step = self.STEP_IDLE
        self.confirm_active = False
        reloader = getattr(self.panel, "reload_configuration", None)
        if callable(reloader):
            reloader()
        leds = getattr(self.panel, "leds", None)
        if leds is not None and hasattr(leds, "set_event"):
            groups = len(getattr(leds, "base", []))
            for group in range(groups):
                leds.set_event(group, self.IDLE_EVENT)
        if now_ms is not None:
            self.armed_at_ms = now_ms

    def _enter_step(self, next_step: int, now_ms: int) -> None:
        """
        Switches the current sequence step.

        Args:
            next_step: Target step id.
            now_ms: Current time in milliseconds.
        """
        self.step = next_step
        self.step_started_ms = now_ms

    def _fail_at(self, at_step: int) -> None:
        """
        Ends the sequence at DONE_FAIL with the failed step number.

        Args:
            at_step: Failed step id.
        """
        self.fail_step = at_step
        self.step = self.STEP_DONE_FAIL

    def _hardware_variant(self) -> int:
        """
        Stored hardware variant (1 = 2BTN, 0 = 1BTN).

        Returns:
            int: Variant byte.
        """
        store = getattr(self.panel, "store", None)
        if store is None:
            return 1
        return int(store.get((0, 0x09), 1) or 0)

    def _show_action_on(self, group: int, red: int, green: int,
                        blue: int) -> None:
        """
        Repaints the ACTION palette and shows it on one LED group.

        Args:
            group: LED group index.
            red: Red channel.
            green: Green channel.
            blue: Blue channel.
        """
        leds = getattr(self.panel, "leds", None)
        if leds is None or not hasattr(leds, "set_color"):
            return
        leds.set_color(self.ACTION_EVENT, red, green, blue)
        leds.set_event(group, self.ACTION_EVENT)

    def _show_action(self, red: int, green: int, blue: int) -> None:
        """
        Shows the ACTION color on both button LED groups.

        Args:
            red: Red channel.
            green: Green channel.
            blue: Blue channel.
        """
        self._show_action_on(0, red, green, blue)
        self._show_action_on(1, red, green, blue)

    def _show_idle(self, group: int) -> None:
        """
        Returns one LED group to the OFF event.

        Args:
            group: LED group index.
        """
        leds = getattr(self.panel, "leds", None)
        if leds is not None and hasattr(leds, "set_event"):
            leds.set_event(group, self.IDLE_EVENT)

    def _set_relay(self, relay_id: int, closed: bool) -> None:
        """
        Drives a panel relay directly (RelayManager::setRelay).

        Args:
            relay_id: Relay index (0 = REL_1, 1 = REL_2).
            closed: True = ON, False = OFF.
        """
        outputs = getattr(self.panel, "outputs", {}) or {}
        relay = (outputs.get("relay") or {}).get(relay_id)
        if relay is None or not hasattr(relay, "handle_control"):
            return
        relay.handle_control("TURNON" if closed else "TURNOFF",
                             relay_id, [])

    def _run_eeprom_test(self) -> bool:
        """
        Boot-flag read-save-test-restore probe.

        The twin has no boot-flag cell outside the register map, so the
        persistent round-trip is simulated as successful.

        Returns:
            bool: Always True (twin approximation).
        """
        return True

    def _stop_shutter(self) -> None:
        """Stops any running shutter motion before the relay test."""
        shutter = getattr(self.panel, "shutter", None)
        if shutter is not None and hasattr(shutter, "stop_motion"):
            shutter.stop_motion()

    def get_state(self) -> dict:
        """
        Returns the renderable snapshot (GUI + tests).

        Returns:
            dict: Entry progress, active flag and step.
        """
        return {
            "entry": self.entry_state,
            "active": self.active,
            "step": self.step,
            "step_register": self.step_register_value(),
            "fail_step": self.fail_step,
            "beacons": self.beacon_sent,
        }
