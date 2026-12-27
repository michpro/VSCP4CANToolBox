"""
HIL generic junction — configurable input-to-output routing (TEST ONLY).

Decouples the firmware's JunctionManager from its hardware limits:
no 40-rule SRAM cap (max_rules is a parameter, None = unbounded),
no fixed button count, no EEPROM layout knowledge. Rules are plain
data; the hardware-specific register mapping lives in a HardwareMap
adapter, not here. The same class routes living-room shutters and lab
test sequences.

Rule model (mirrors task_junction.h Rule_t, storage-agnostic):
    on: (source_id, event) — e.g. (0, 'CLICK_SINGLE')
    do: (target_kind, target_id, action, param) — e.g. ('relay', 0, 'TOGGLE')
    feedback: expected VSCP INFORMATION type (0 = none, else wait + confirm)

Event model: press(source_id, event) queues an input event;
tick() executes matching rules and returns outbound VSCP Events.
LED targets blink until feedback or timeout (mirrors confirmedLedState).
Relay targets with expected feedback wait for confirm() before driving the
local output.

@file junction.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from hil.virtual.device import Device, Event


#: CONTROL action types the firmware sends with the 3-byte standard
#: payload [idx, zone, subzone] (task_vscp.cpp sendVscpEvent); every
#: other CONTROL type uses the 5-byte extended payload with arg bytes.
STANDARD_CONTROL_TYPES = frozenset({
    1, 3, 4, 5, 6, 7, 8, 15, 16, 17, 18, 20, 29, 34, 35, 36, 37,
    42, 43, 26,
})


@dataclass
class Rule:
    """
    One routing rule: input event -> output action.

    Attributes:
        source (int): Input device id (button/sensor index).
        event (str): Gesture name ('CLICK_SINGLE', 'CLICK_DOUBLE',
            'CLICK_TRIPLE', 'CLICK_LONG', 'PRESSED', 'RELEASED').
        target_kind (str): 'relay', 'dimmer', 'shutter', 'led', 'comm'.
        target_id (int): Output device index within its kind.
        action (str): 'TURN_ON', 'TURN_OFF', 'TOGGLE', 'PULSE', 'START_SWEEP',
            'STOP_SWEEP', custom per target kind.
        param (int): Action parameter (e.g. pulse ms, sweep step).
        feedback (int): Expected INFORMATION type (0 = none). Relay
            rules with feedback wait for confirm() before acting.
        enable_toggle (bool | None): TX Smart-Toggle state machine flag
            (None = legacy rule derived from alternate type presence).
        sync_on_boot (bool | None): Emit boot CONTROL/SYNC for the triple.
        toggle_state (bool): Internal next-command state (firmware
            TxRule_t::toggleState).
        network_state (bool): Confirmed network state (networkState).
        expected_fb_on (int): Expected INFORMATION type for ON feedback.
        expected_fb_off (int): Expected INFORMATION type for OFF feedback.
        origin (str): 'composition' rules come from the YAML composition and
            survive hardware-map config reloads; empty = map-generated.
    """

    source: int = 0
    event: str = "CLICK_SINGLE"
    target_kind: str = "relay"
    target_id: int = 0
    action: str = "TOGGLE"
    param: int = 0
    feedback: int = 0
    enable_toggle: bool | None = None
    sync_on_boot: bool | None = None
    toggle_state: bool = False
    network_state: bool = False
    expected_fb_on: int = 0
    expected_fb_off: int = 0
    origin: str = ""


class Junction(Device):
    """
    Generic input-to-output router (no hardware limits).

    Rules are added programmatically (add_rule) or bulk-loaded
    (load_rules); max_rules caps the table only when set (None =
    unbounded — the firmware's 40-rule SRAM cap is emulated with
    max_rules=40). LED targets drive a PanelLeds group: param selects
    the event (color) like the panel, TOGGLE reads the confirmed state,
    feedback>0 blinks base<->target until confirm() or timeout. Relay
    targets with expected feedback defer the local action until confirm().
    """

    #: LED event ids (panel LedManager::EventType_t order).
    LED_OFF = 0
    LED_ON_SINGLE = 1
    LED_MAX = 7

    handled_types: set[str] = frozenset()

    def __init__(self, feedback_timeout_s: float = 1.0,
                 max_rules: int | None = None) -> None:
        """
        Initializes an empty rule table.

        Args:
            feedback_timeout_s: LED blink window waiting for
                network confirmation (panel FEEDBACK_TIMEOUT).
            max_rules: Rule cap (None = unbounded;
                40 emulates the GD32 panel SRAM limit).
        """
        super().__init__()
        self.feedback_timeout_s = feedback_timeout_s
        self.max_rules = max_rules
        self.rules: list[Rule] = []
        self._pending: list[tuple[int, str]] = []
        self._outputs: dict[str, dict[int, Device]] = {}
        self._led_confirmed: dict[int, bool] = {}
        self._long_toggled: dict[int, bool] = {}
        # Relay rules waiting for network feedback: [(rule, desired_state)].
        self._pending_relays: list[tuple[Rule, bool]] = []
        self.zone: int = 0
        self.subzone: int = 0
        # INFORMATION feedback subscription (panel syncToggleStates):
        # any ON/OFF/LEVEL from the bus may confirm a blinking LED.
        self.follow(20, 3)
        self.follow(20, 4)
        self.follow(20, 40)

    def attach(self, kind: str, target_id: int, device: Device) -> "Junction":
        """
        Registers an output device under (kind, id).

        Args:
            kind: Target kind ('relay', 'dimmer', 'shutter', 'led').
            target_id: Device index within its kind.
            device: Output device instance.

        Returns:
            Junction: Self, for chaining.
        """
        self._outputs.setdefault(kind, {})[target_id] = device
        return self

    def add_rule(self, rule: Rule) -> bool:
        """
        Appends a rule unless the table cap is reached.

        Args:
            rule: Rule to append.

        Returns:
            bool: True when stored, False when the cap rejected it.
        """
        if self.max_rules is not None and len(self.rules) >= self.max_rules:
            return False
        self.rules.append(rule)
        return True

    def load_rules(self, rules: list[Rule]) -> int:
        """
        Bulk-loads rules (stops at the cap when set).

        Args:
            rules: Rules to append in order.

        Returns:
            int: Number of rules actually stored.
        """
        stored = 0
        for rule in rules:
            if not self.add_rule(rule):
                break
            stored += 1
        return stored

    def clear(self, keep_composition: bool = False) -> None:
        """
        Drops rules and resets LED tracking (fresh config).

        Args:
            keep_composition: Preserve YAML composition rules (origin ==
                'composition') across a hardware-map reload.
        """
        if keep_composition:
            self.rules = [rule for rule in self.rules
                          if "composition" == rule.origin]
        else:
            self.rules = []
        self._pending = []
        self._led_confirmed = {}
        self._long_toggled = {}
        self._pending_relays = []

    def press(self, source_id: int, event: str) -> None:
        """
        Queues an input event (button gesture or external inject).

        A physical press/release resets the long-click toggle guard
        (firmware isLongClickToggled), so auto-repeats do not flip the
        Smart-Toggle state again within one hold.

        Args:
            source_id: Input device id.
            event: Gesture name.
        """
        if event in ("PRESSED", "RELEASED"):
            self._long_toggled[source_id] = False
        self._pending.append((source_id, event))

    def confirm(self, target_id: int, state: bool) -> None:
        """
        Applies network-confirmed LED and pending relay state.

        Args:
            target_id: LED index (panel: trigger button id).
            state: Confirmed solid state (True = ON_SINGLE).
        """
        self._led_confirmed[target_id] = state
        leds = self._outputs.get("led", {}).get(target_id)
        if leds is not None and hasattr(leds, "confirm"):
            leds.confirm(target_id, state)
        self._resolve_pending_relays(target_id, state)

    def tick(self, now: float) -> list[Event]:
        """
        Executes queued input events against the rule table.

        LED rules drive a PanelLeds group (param = event/color, like
        the panel executeLedAction); feedback>0 enters the blink-wait
        window on the LEDs instead of latching. Output actions translate
        to direct device calls (TOGGLE/PULSE/TURN_ON/TURN_OFF on relays;
        targets without a registered device emit a COMM-style VSCP
        INFORMATION stub for bus visibility).

        Args:
            now: time.monotonic() timestamp.

        Returns:
            list: Outbound bus events (COMM stubs).
        """
        out: list[Event] = []
        queued, self._pending = self._pending, []
        for source_id, event in queued:
            for rule in self.rules:
                if rule.source != source_id or rule.event != event:
                    continue
                out.extend(self._execute(rule, now))
        for devs in self._outputs.values():
            for dev in devs.values():
                if hasattr(dev, "tick"):
                    try:
                        dev.tick(now)
                    except TypeError:
                        continue
        return out

    def _led_device(self, target_id: int):
        """
        Returns the PanelLeds group device (or None for legacy dicts).

        Args:
            target_id: LED group index.

        Returns:
            PanelLeds or None.
        """
        device = self._outputs.get("led", {}).get(target_id)
        if device is not None and hasattr(device, "set_event"):
            return device
        return None

    def _execute(self, rule: Rule, now: float) -> list[Event]:
        """
        Executes one matched rule (panel executeLedAction semantics).

        LED: param selects the event (color); small param = explicit
        event, 0/large = ON_SINGLE default per action; TOGGLE reads the
        confirmed state (or the live group state); feedback>0 blinks
        with FEEDBACK_TIMEOUT; PULSE without feedback is RUN_ONCE.
        Relay: feedback>0 (or a gesture-wide feedback expectation) defers
        the action until confirm() delivers the matching state.

        Args:
            rule: Matched rule.
            now: time.monotonic() timestamp.

        Returns:
            list: Outbound events (COMM stub when no device attached).
        """
        if "led" == rule.target_kind:
            return self._execute_led(rule, now)
        if "comm" == rule.target_kind:
            return self._execute_comm(rule)
        if "info" == rule.target_kind:
            return self._execute_info(rule)
        device = self._outputs.get(rule.target_kind, {}).get(rule.target_id)
        if device is None:
            return [Event(20, 3 if "ON" in rule.action else 4,
                          [rule.target_id, 0, 0])]
        action = rule.action
        # Local panel outputs are hardware, not bus devices: firmware
        # executeRelayAction drives the relay and emits no VSCP frame.
        if "relay" == rule.target_kind and self._relay_waits_feedback(rule):
            self._queue_pending_relay(rule, device)
            return []
        self._drive_relay(rule, device)
        return []

    def _relay_waits_feedback(self, rule: Rule) -> bool:
        """
        Whether a relay rule must wait for network feedback.

        Uses the gesture-wide expectation (firmware isFeedbackExpected):
        any rule for the same trigger with feedback > 0 gates the relay.

        Args:
            rule: Relay rule being executed.

        Returns:
            bool: True when the relay action must wait for confirm().
        """
        if rule.action not in ("TOGGLE", "TURN_ON", "TURN_OFF", "PULSE"):
            return False
        return 0 != rule.feedback or self._expects_feedback(
            rule.source, rule.event)

    def _relay_desired_state(self, rule: Rule, device) -> bool:
        """
        State expected from feedback for a pending relay rule.

        Args:
            rule: Relay rule being executed.
            device: Attached output device.

        Returns:
            bool: Desired confirmed state for TURN_ON/TURN_OFF/TOGGLE/PULSE.
        """
        if "TURN_OFF" == rule.action:
            return False
        if "TOGGLE" == rule.action and hasattr(device, "closed"):
            return not bool(device.closed)
        return True

    def _queue_pending_relay(self, rule: Rule, device) -> None:
        """
        Stores/replaces one relay action waiting for confirmation.

        Args:
            rule: Relay rule to defer.
            device: Attached output device (for TOGGLE target state).
        """
        desired = self._relay_desired_state(rule, device)
        for idx, (pending_rule, _pending_desired) in enumerate(
                self._pending_relays):
            if pending_rule is rule:
                self._pending_relays[idx] = (rule, desired)
                return
        self._pending_relays.append((rule, desired))

    def _drive_relay(self, rule: Rule, device,
                     confirmed: bool | None = None) -> None:
        """
        Drives one attached relay output (local hardware action).

        Args:
            rule: Relay rule.
            device: Attached output device.
            confirmed: Confirmed feedback state for gated TOGGLE, or None
                for immediate toggle based on the live relay state.
        """
        action = rule.action
        if "TOGGLE" == action and hasattr(device, "closed"):
            closed = (not bool(device.closed)) if confirmed is None \
                else bool(confirmed)
            device.handle_control("TURNON" if closed else "TURNOFF",
                                  rule.target_id, [])
        elif "TURN_ON" == action:
            device.handle_control("TURNON", rule.target_id, [])
        elif "TURN_OFF" == action:
            device.handle_control("TURNOFF", rule.target_id, [])
        elif "PULSE" == action:
            # rule.param is milliseconds; TIMED_PULSE carries 100 ms units.
            deci = max(1, int(rule.param) // 100)
            device.handle_control(
                "TIMED_PULSE_ON", rule.target_id,
                [0, 0, 0, (deci >> 8) & 0xFF, deci & 0xFF])

    def _resolve_pending_relays(self, source_id: int, confirmed: bool) -> None:
        """
        Applies pending relay actions confirmed by matching feedback.

        Args:
            source_id: Trigger button id carried by the confirmation.
            confirmed: Confirmed ON/OFF state from INFORMATION feedback.
        """
        remaining: list[tuple[Rule, bool]] = []
        for rule, desired in self._pending_relays:
            if rule.source == source_id and desired == confirmed:
                device = self._outputs.get(rule.target_kind, {}).get(
                    rule.target_id)
                if device is not None:
                    self._drive_relay(rule, device, confirmed=confirmed)
                continue
            remaining.append((rule, desired))
        self._pending_relays = remaining

    def _execute_comm(self, rule: Rule) -> list[Event]:
        """
        Emits one CONTROL telegram from a register event block.

        param packs (zone, subzone, idx, argMsb, argLsb, feedback[,
        type_off, argMsb_alt, argLsb_alt]). Raw zone/subzone bytes are
        sent as-is: 0xFF is a wire wildcard/filter byte, never resolved
        to the node zone (firmware sendVscpEvent copies the register
        bytes directly). Standard CONTROL types use the 3-byte payload
        [idx, zone, subzone]; extended types add [argMsb, argLsb].

        Args:
            rule: Matched comm rule (action = CONTROL type id).

        Returns:
            list: [CONTROL event] for the bus.
        """
        packed = rule.param if isinstance(rule.param, tuple) else ()
        blk_zone = packed[0] if 1 <= len(packed) else 0xFF
        blk_sub = packed[1] if 2 <= len(packed) else 0xFF
        idx = packed[2] if 3 <= len(packed) else 0
        arg_msb = packed[3] if 4 <= len(packed) else 0
        arg_lsb = packed[4] if 5 <= len(packed) else 0
        has_alt = 7 < len(packed)
        try:
            vscp_type = int(rule.action)
            alt_type = int(packed[6]) if has_alt else 0
        except (ValueError, TypeError):
            return []
        if rule.enable_toggle is None:
            if has_alt and 0 != alt_type:
                known = self._led_confirmed.get(rule.target_id, False)
                if known:
                    vscp_type = alt_type
                    arg_msb = packed[7] if 8 <= len(packed) else 0
                    arg_lsb = packed[8] if 9 <= len(packed) else 0
        elif rule.enable_toggle:
            should_toggle = True
            if "CLICK_LONG" == rule.event:
                if self._long_toggled.get(rule.source, False):
                    should_toggle = False
                else:
                    self._long_toggled[rule.source] = True
            expects_feedback = self._expects_feedback(rule.source, rule.event)
            next_state = rule.toggle_state
            advance = False
            if should_toggle:
                if expects_feedback and rule.network_state != rule.toggle_state:
                    next_state = rule.toggle_state
                else:
                    next_state = not rule.toggle_state
                    advance = True
            selected_type = int(rule.action) if next_state else alt_type
            if 0 == selected_type:
                # Missing alternate action (NONE): stay in the current state
                # and emit no invalid type-0 frame.
                return []
            if advance:
                rule.toggle_state = next_state
                if not expects_feedback:
                    rule.network_state = next_state
            if not next_state:
                vscp_type = alt_type
                arg_msb = packed[7] if 8 <= len(packed) else 0
                arg_lsb = packed[8] if 9 <= len(packed) else 0
        data = [idx & 0xFF, blk_zone & 0xFF, blk_sub & 0xFF]
        if vscp_type not in STANDARD_CONTROL_TYPES:
            data.extend([arg_msb & 0xFF, arg_lsb & 0xFF])
        return [Event(30, vscp_type, data, source=rule.source,
                      gesture=rule.event)]

    def _expects_feedback(self, source: int, event: str) -> bool:
        """
        Firmware JunctionManager::isFeedbackExpected(btn, evt).

        Args:
            source: Input device id.
            event: Gesture name.

        Returns:
            bool: True when any active rule for the trigger waits for
            feedback (expectedFeedback > 0).
        """
        for rule in self.rules:
            if rule.source == source and rule.event == event \
                    and 0 != rule.feedback:
                return True
        return False

    def _execute_info(self, rule: Rule) -> list[Event]:
        """
        Emits one dual-emission INFORMATION telegram (firmware sendVscpEvent).

        Payload for type 1 BUTTON is the 5-byte form
        [argMsb, zone, subzone, 0x00, idx]; every other class-20 type uses
        the 3-byte [idx, zone, subzone] form. param packs
        (zone|0xFF->node, sub|0xFF->node, idx, argMsb).

        Args:
            rule: Matched info rule (action = INFORMATION type id).

        Returns:
            list: [INFORMATION event] for the bus.
        """
        packed = rule.param if isinstance(rule.param, tuple) else ()
        blk_zone = packed[0] if 1 <= len(packed) else 0xFF
        blk_sub = packed[1] if 2 <= len(packed) else 0xFF
        idx = packed[2] if 3 <= len(packed) else 0
        arg_msb = packed[3] if 4 <= len(packed) else 0
        try:
            vscp_type = int(rule.action)
        except (ValueError, TypeError):
            return []
        if 1 == vscp_type:
            data = [arg_msb & 0xFF, blk_zone & 0xFF, blk_sub & 0xFF,
                    0x00, idx & 0xFF]
        else:
            data = [idx & 0xFF, blk_zone & 0xFF, blk_sub & 0xFF]
        return [Event(20, vscp_type, data, source=rule.source,
                      gesture=rule.event)]

    def _execute_led(self, rule: Rule, now: float,
                     force_wait: bool = False) -> list[Event]:
        """
        Executes one LED rule on the PanelLeds group.

        Args:
            rule: Matched LED rule.
            now: time.monotonic() timestamp.
            force_wait: True for CMD_TX_DROPPED (firmware executeLedAction
                with expectedFeedback=true).

        Returns:
            list: Always [] (LEDs render locally, no bus traffic).
        """
        leds = self._led_device(rule.target_id)
        if leds is None:
            return []
        wait = True if force_wait else 0 != rule.feedback
        timeout = self.feedback_timeout_s if wait else 0.0
        action = rule.action
        if "TURN_ON" == action:
            event = rule.param if 0 != rule.param else self.LED_ON_SINGLE
            if self.LED_MAX <= event:
                event = self.LED_ON_SINGLE
            leds.set_event(rule.target_id, event, timeout, wait, now)
            if not wait:
                self._led_confirmed[rule.target_id] = True
        elif "TURN_OFF" == action:
            leds.set_event(rule.target_id, self.LED_OFF, timeout, wait,
                           now)
            if not wait:
                self._led_confirmed[rule.target_id] = False
        elif "TOGGLE" == action:
            if wait:
                # Firmware confirmedLedState defaults false (clear/reset).
                known = bool(self._led_confirmed.get(rule.target_id,
                                                     False))
                event = self.LED_OFF if known else self.LED_ON_SINGLE
                leds.set_event(rule.target_id, event, timeout, True,
                               now)
            else:
                state = leds.get_state()
                current = state.get("current", [])
                is_off = True
                if rule.target_id < len(current):
                    is_off = self.LED_OFF == current[rule.target_id]
                event = self.LED_ON_SINGLE if is_off else self.LED_OFF
                leds.set_event(rule.target_id, event, 0.0, False, now)
                self._led_confirmed[rule.target_id] = self.LED_OFF != event
        elif "PULSE" == action:
            if rule.param < self.LED_MAX:
                leds.set_event(rule.target_id, int(rule.param),
                               timeout if wait else None, wait, now)
            else:
                leds.set_event(rule.target_id, self.LED_ON_SINGLE,
                               float(rule.param) / 1000.0
                               if not wait else timeout, wait, now)
        return []

    def handle_tx_dropped(self, source_id: int, event: str,
                         now: float | None = None) -> None:
        """
        Re-arms LED feedback rules after the TX frame was dropped.

        Backpressure (queue full): the frame never left, so the LED must
        not latch - matching LED rules blink again waiting for feedback
        (firmware CMD_TX_DROPPED -> handleTxDropped).

        Args:
            source_id: Button/input id whose TX was dropped.
            event: Gesture name whose TX was dropped.
            now: Timestamp (default: monotonic now).
        """
        import time

        at = time.monotonic() if now is None else now
        for rule in self.rules:
            if rule.source == source_id and rule.event == event \
                    and "led" == rule.target_kind and 0 != rule.feedback:
                self._execute_led(rule, at, force_wait=True)

    def handle_event(self, vscp_class: int, vscp_type: int, oaddr: int,
                     data: list[int]) -> list[Event]:
        """
        Synchronizes TX toggle state and confirms LEDs from INFORMATION.

        Mirrors firmware syncToggleStates: no node-zone gate and no
        blanket latch; each enableToggle comm rule whose raw zone/sub
        matches (and whose feedback decodes) confirms its own trigger
        button LED via applyConfirmedNetworkState.

        Args:
            vscp_class: Frame class id.
            vscp_type: Frame type id.
            oaddr: Sender nickname (unused ? any node may report).
            data: Payload ([idx, zone, sub, ...]).

        Returns:
            list: Always [] (confirmation renders locally).
        """
        if 20 != vscp_class or 3 > len(data):
            return []
        for source, is_on in self._sync_toggle_states(vscp_type, data):
            self.confirm(source, is_on)
        return []

    def _sync_toggle_states(self, vscp_type: int,
                            data: list[int]) -> list[tuple[int, bool]]:
        """
        Synchronizes TX Smart-Toggle states from INFORMATION feedback.

        Mirrors firmware syncToggleStates/decodeInformationFeedback:
        only enableToggle rules participate; LEVEL_CHANGED (40) carries
        the state in byte 0, discrete feedback requires index match in
        byte 0 plus expectedFbOn/expectedFbOff type match. Raw rule
        zone/subzone bytes are matched as stored (no node fallback).

        Args:
            vscp_type: INFORMATION type id.
            data: Frame payload ([idx, zone, sub, ...]).

        Returns:
            list: (trigger button id, confirmed is_on) for each matching
            rule that decoded a feedback state.
        """
        confirmed: list[tuple[int, bool]] = []
        for rule in self.rules:
            if "comm" != rule.target_kind or True is not rule.enable_toggle:
                continue
            packed = rule.param if isinstance(rule.param, tuple) else ()
            raw_zone = packed[0] if 1 <= len(packed) else 0xFF
            raw_sub = packed[1] if 2 <= len(packed) else 0xFF
            raw_idx = packed[2] if 3 <= len(packed) else 0
            zone_match = 0xFF == data[1] or \
                (raw_zone & 0xFF) == data[1]
            sub_match = 0xFF == data[2] or \
                (raw_sub & 0xFF) == data[2]
            if not (zone_match and sub_match):
                continue
            fb_on = rule.expected_fb_on or (
                int(packed[5]) if 6 <= len(packed) else 0)
            fb_off = rule.expected_fb_off
            is_on: bool | None = None
            if 40 == vscp_type:
                if 40 == fb_on or 40 == fb_off:
                    is_on = 0 != data[0]
            else:
                idx_match = 0xFF == data[0] or \
                    (raw_idx & 0xFF) == data[0]
                if idx_match:
                    if 0 != fb_on and fb_on == vscp_type:
                        is_on = True
                    elif 0 != fb_off and fb_off == vscp_type:
                        is_on = False
            if is_on is not None:
                rule.network_state = is_on
                rule.toggle_state = is_on
                confirmed.append((rule.source, is_on))
        return confirmed

    def _led_waiting_ids(self) -> list[int]:
        """
        LED groups currently blinking (waiting for feedback).

        Returns:
            list: Group indices with an open blink window.
        """
        waiting: list[int] = []
        for target_id, devs in self._outputs.get("led", {}).items():
            if hasattr(devs, "get_state"):
                state = devs.get_state()
                if target_id in state.get("waiting", []):
                    waiting.append(target_id)
        return waiting

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot.

        Returns:
            dict: {rules, led_confirmed, waiting}.
        """
        waiting: list[int] = []
        for target_id, devs in self._outputs.get("led", {}).items():
            if hasattr(devs, "get_state"):
                state = devs.get_state()
                if target_id in state.get("waiting", []):
                    waiting.append(target_id)
        return {"rules": len(self.rules),
                "led_confirmed": dict(self._led_confirmed),
                "waiting": sorted(waiting)}
