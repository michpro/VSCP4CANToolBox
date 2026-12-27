"""
HIL generic button dimmer controller (TEST ONLY).

Local input controller for dimmer keys: turns TouchButton gestures into
CONTROL DIM_LAMPS frames, tracks saved/confirmed/network brightness,
supports sweep steps and the CIE 1931 log curve, feedback gating and
optional EEPROM-style persistence. Product-agnostic: no panel register
map, no LED palette, no colors. Feedback is signalled through a
FeedbackPort (confirm/activity); persistence uses an injected store
object; night mode is a callable. Product twins wrap it with their own
hardware map and feedback adapter (e.g. PanelDimmer).

Mirrors the firmware dimmer state-machine behaviour in task_vscp.cpp
(handleDimmerEvent, processDimmerStep, syncDimmerFromControl,
applyIncomingDimmerLevel).

@file dimmer_controller.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from hil.virtual.device import Device, Event
from hil.virtual.feedback import ACTIVITY_LONG, FeedbackPort, NullFeedback
from hil.virtual.dimmer import (
    CONTROL_CLASS,
    DIM_LAMPS_TYPE,
    INFORMATION_CLASS,
    LEVEL_CHANGED_TYPE,
    LEVEL_MAX,
    clamp_level,
)

#: Firmware task_vscp.cpp dimmer constants.
DIM_STEPS = 20
DIM_MAX = LEVEL_MAX
DIM_MIN = 5
DIM_TIME_MAX_TOTAL_MS = 14000
DIM_TIMEOUT_MARGIN_MS = 200
DIM_NETWORK_TIMEOUT_MS = 3000
DIM_BOUNDARY_PULSE_MS = 200


def _log_curve() -> tuple[int, ...]:
    """
    Builds the firmware CIE 1931 cubic dimming curve (20 steps).

    Returns:
        tuple: 21 values (index 0..20), monotonic, ending at DIM_MAX.
    """
    values = [0] * (DIM_STEPS + 1)
    last = 0
    max_step_cubed = DIM_STEPS ** 3
    for idx in range(1, DIM_STEPS + 1):
        brightness = (idx ** 3 * DIM_MAX) // max_step_cubed
        value = clamp_level(brightness)
        if idx < DIM_STEPS and value <= last:
            value = last + 1
        if DIM_MAX < value:
            value = DIM_MAX
        values[idx] = value
        last = value
    values[DIM_STEPS] = DIM_MAX
    return tuple(values)


DIMMING_CURVE_LOG = _log_curve()


@dataclass
class _DimmerState:
    """Per-button dimmer runtime state (DimmerState_t equivalent)."""

    page: int = 0
    save_addr: int = 0x08
    eeprom: int = 0
    start: int = DIM_MIN
    current: int = 0
    confirmed: int = 0
    direction: int = 1
    local_active: bool = False
    waiting_feedback: bool = False
    save_pending: bool = False
    last_event_at: float = 0.0
    active_timeout_s: float = 0.2
    repeat_interval_s: float = 0.0
    log_dimming: bool = False
    expects_feedback: bool = False
    expected_fb: int = 0
    expected_fb_off: int = 0
    idx: int = 0
    zone: int = 0
    subzone: int = 0
    toggle_state: bool = False
    network_state: bool = False


class DimmerController(Device):
    """
    Generic button dimmer controller (one state per configured key).

    Composed by any product node (PanelNode, ModuleNode) and configured
    with a plain dict from a product hardware map or module profile.
    Subscribes to CONTROL DIM_LAMPS and INFORMATION feedback frames from
    other nodes so it tracks network state like the firmware RX chain.
    """

    handled_types = frozenset()

    def __init__(self, store: object | None = None,
                 feedback: FeedbackPort | None = None,
                 is_night: Callable[[], bool] | None = None) -> None:
        """
        Creates an unconfigured dimmer controller.

        Args:
            store: Optional persistence store with write(page, addr, value)
                (or a dict keyed by (page, addr)).
            feedback: Optional semantic feedback port; defaults to a null
                port when the product has no indicator.
            is_night: Optional night-mode provider callable; defaults to
                False (day mode).
        """
        super().__init__()
        self.store = store
        self.feedback = feedback if feedback is not None else NullFeedback()
        self._is_night = is_night if is_night is not None else (lambda: False)
        self._buttons: dict[int, _DimmerState] = {}
        self._boot_triples: list[tuple[int, int, int]] = []
        # CONTROL DIM_LAMPS from other nodes (syncDimmerFromControl).
        self.follow(CONTROL_CLASS, DIM_LAMPS_TYPE)
        # INFORMATION feedback (syncToggleStates).
        self.follow(INFORMATION_CLASS)

    def configure(self, config: dict | None) -> None:
        """
        Applies the register-derived dimmer configuration.

        A reload resets the runtime level (firmware reloadDimmerConfig);
        timed EEPROM persistence is not replayed here.

        Args:
            config: Plain configuration dict from a product hardware map
                (e.g. TouchSwitch2BTNMap.dimmer_config()) or module profile;
                None disables all dimmer keys.
        """
        self._buttons = {}
        self._boot_triples = []
        if config is None:
            return
        repeat_s = float(config.get("repeat_interval_s", 0.0))
        active_timeout_s = float(config.get("active_timeout_s",
                                           repeat_s + 0.2))
        log_dimming = bool(config.get("log_dimming", False))
        for btn_id, cfg in (config.get("buttons") or {}).items():
            if not cfg.get("dimmer", False):
                continue
            if cfg.get("enable_toggle", False):
                triple = (int(cfg.get("idx_raw", cfg.get("idx", 0))) & 0xFF,
                          int(cfg.get("zone_raw", 0xFF)) & 0xFF,
                          int(cfg.get("subzone_raw", 0xFF)) & 0xFF)
                if 0xFF not in triple and triple not in self._boot_triples:
                    self._boot_triples.append(triple)
            self._buttons[int(btn_id)] = _DimmerState(
                page=int(cfg.get("page", 0)),
                save_addr=int(cfg.get("save_addr", 0x08)),
                eeprom=clamp_level(cfg.get("eeprom_brightness", 0)),
                start=max(DIM_MIN, int(cfg.get("start_brightness", DIM_MIN))),
                active_timeout_s=active_timeout_s,
                repeat_interval_s=repeat_s,
                log_dimming=log_dimming,
                expects_feedback=bool(cfg.get("expects_feedback", False)),
                expected_fb=int(cfg.get("expected_fb", 0)),
                expected_fb_off=int(cfg.get("expected_fb_off", 0)),
                idx=int(cfg.get("idx", int(btn_id))),
                zone=int(cfg.get("zone", 0)),
                subzone=int(cfg.get("subzone", 0)),
            )

    def boot_sync_triples(self) -> list[tuple[int, int, int]]:
        """
        Precise SYNC targets for boot state query (sendInitialSyncRequests).

        A dimmer key with BTN_MODE == SMART_TOGGLE has a CONTROL TX rule
        with enableToggle, so the firmware queries its state on boot when
        idx/zone/subzone carry no wildcard.

        Returns:
            list: Unique (idx, zone, subzone) triples.
        """
        return list(self._boot_triples)

    def handles(self, btn_id: int) -> bool:
        """
        Whether a button is configured as a dimmer key.

        Args:
            btn_id: Button index.

        Returns:
            bool: True when gestures belong to the dimmer state machine.
        """
        return btn_id in self._buttons

    def _emit(self, btn_id: int, state: _DimmerState, gesture: str) -> Event:
        """
        Builds the CONTROL DIM_LAMPS frame for the current level.

        Args:
            btn_id: Button index.
            state: Button state (payload level = current).
            gesture: Triggering gesture (for TX-drop re-arm).

        Returns:
            Event: CONTROL DIM_LAMPS [level, zone, subzone].
        """
        return Event(CONTROL_CLASS, DIM_LAMPS_TYPE,
                     [state.current, state.zone, state.subzone],
                     source=btn_id, gesture=gesture)

    def _confirm_feedback(self, btn_id: int, on: bool) -> None:
        """
        Applies the confirmed feedback base state.

        Args:
            btn_id: Feedback group / button index.
            on: Confirmed ON state.
        """
        self.feedback.confirm(btn_id, on)

    def _long_activity(self, btn_id: int, timeout_s: float,
                       now: float) -> None:
        """
        Signals the long-sweep activity on the feedback port.

        Args:
            btn_id: Feedback group / button index.
            timeout_s: Overlay duration in seconds.
            now: Timestamp.
        """
        self.feedback.activity(btn_id, timeout_s, ACTIVITY_LONG, now)

    def _apply_incoming_level(self, btn_id: int, state: _DimmerState,
                              brightness: int, now: float) -> None:
        """
        Applies an incoming CONTROL DIM_LAMPS (applyIncomingDimmerLevel).

        Args:
            btn_id: Button index.
            state: Button state.
            brightness: Incoming level byte (clamped 0..100).
            now: Timestamp of the frame.
        """
        level = clamp_level(brightness)
        state.current = level
        state.confirmed = level
        if 0 < level:
            state.toggle_state = True
            state.network_state = True
            if not state.local_active:
                self._confirm_feedback(btn_id, True)
            state.save_pending = True
            state.active_timeout_s = DIM_NETWORK_TIMEOUT_MS / 1000.0
            state.last_event_at = now
        else:
            state.toggle_state = False
            state.network_state = False
            if not state.local_active:
                self._confirm_feedback(btn_id, False)
            state.save_pending = False

    def _sync_feedback(self, state: _DimmerState, vscp_type: int,
                       data: list[int]) -> tuple[bool, int] | None:
        """
        Decodes one INFORMATION frame against the dimmer feedback rules.

        Mirrors decodeInformationFeedback / syncToggleStates: LEVEL_CHANGED
        confirms when the rule expects it and carries the level; discrete
        ON/OFF types require the rule index match (0xFF wildcard).

        Args:
            state: Button state.
            vscp_type: INFORMATION type id.
            data: Frame payload.

        Returns:
            tuple | None: (is_on, confirmed_level) or None when the frame
            does not confirm the dimmer state.
        """
        if not data:
            return None
        if LEVEL_CHANGED_TYPE == vscp_type:
            if LEVEL_CHANGED_TYPE in (state.expected_fb,
                                      state.expected_fb_off):
                level = clamp_level(data[0])
                return (0 != level, level)
            return None
        idx_match = 0xFF == data[0] or data[0] == state.idx
        if not idx_match:
            return None
        if 0 != state.expected_fb and state.expected_fb == vscp_type:
            return (True, state.current)
        if 0 != state.expected_fb_off and state.expected_fb_off == vscp_type:
            return (False, 0)
        return None

    def handle_event(self, vscp_class: int, vscp_type: int, oaddr: int,
                     data: list[int]) -> list[Event]:
        """
        Synchronises dimmer state from bus frames (other nodes only).

        CONTROL DIM_LAMPS updates the level like syncDimmerFromControl;
        INFORMATION feedback confirms the local toggle/level and stops the
        feedback blink like syncToggleStates. Frames from this node are
        already filtered by the VirtualNode loopback guard.

        Args:
            vscp_class: Frame class id.
            vscp_type: Frame type id.
            oaddr: Sender nickname (unused).
            data: Payload bytes.

        Returns:
            list: Always [] — updates are local feedback/state only.
        """
        del oaddr
        now = time.monotonic()
        if CONTROL_CLASS == vscp_class and DIM_LAMPS_TYPE == vscp_type \
                and 3 <= len(data):
            incoming_zone, incoming_sub = data[1], data[2]
            for btn_id, state in self._buttons.items():
                zone_ok = 0xFF == incoming_zone or state.zone == incoming_zone
                sub_ok = 0xFF == incoming_sub or state.subzone == incoming_sub
                if zone_ok and sub_ok:
                    self._apply_incoming_level(btn_id, state, data[0], now)
            return []
        if INFORMATION_CLASS == vscp_class and 3 <= len(data):
            incoming_zone, incoming_sub = data[1], data[2]
            for btn_id, state in self._buttons.items():
                zone_ok = 0xFF == incoming_zone or state.zone == incoming_zone
                sub_ok = 0xFF == incoming_sub or state.subzone == incoming_sub
                if not (zone_ok and sub_ok):
                    continue
                result = self._sync_feedback(state, vscp_type, data)
                if result is None:
                    continue
                is_on, confirmed = result
                state.network_state = is_on
                state.toggle_state = is_on
                state.waiting_feedback = False
                state.confirmed = confirmed
                if state.local_active and state.expects_feedback:
                    boundary = (DIM_MAX == state.current) or \
                        (state.start == state.current)
                    timeout = (DIM_BOUNDARY_PULSE_MS / 1000.0
                               if boundary else state.active_timeout_s)
                    self._long_activity(btn_id, timeout, now)
                else:
                    self._confirm_feedback(btn_id, is_on)
        return []

    def _step(self, state: _DimmerState) -> tuple[bool, bool]:
        """
        Advances one sweep step (processDimmerStep).

        Args:
            state: Button state (current is updated in place).

        Returns:
            tuple: (send, boundary) — whether to transmit the new level and
            whether a sweep limit was reached.
        """
        send = False
        boundary = False
        if state.log_dimming:
            current_step = 0
            if 0 < state.direction:
                while DIM_STEPS > current_step and \
                        state.current >= DIMMING_CURVE_LOG[current_step]:
                    current_step += 1
                if DIM_MAX > state.current:
                    state.current = DIMMING_CURVE_LOG[current_step]
                    if DIM_MAX == state.current:
                        boundary = True
                    send = True
                else:
                    boundary = True
            else:
                while DIM_STEPS > current_step and \
                        state.current > DIMMING_CURVE_LOG[current_step]:
                    current_step += 1
                if 0 < current_step:
                    current_step -= 1
                if state.start < state.current:
                    if state.start <= DIMMING_CURVE_LOG[current_step]:
                        state.current = DIMMING_CURVE_LOG[current_step]
                    else:
                        state.current = state.start
                    if state.start == state.current:
                        boundary = True
                    send = True
                else:
                    boundary = True
            return send, boundary
        step_value = DIM_MAX // DIM_STEPS
        if 0 < state.direction:
            if DIM_MAX > state.current:
                if (DIM_MAX - step_value) >= state.current:
                    state.current += step_value
                else:
                    state.current = DIM_MAX
                if DIM_MAX == state.current:
                    boundary = True
                send = True
            else:
                boundary = True
        else:
            if state.start < state.current:
                if (state.start + step_value) <= state.current:
                    state.current -= step_value
                else:
                    state.current = state.start
                if state.start == state.current:
                    boundary = True
                send = True
            else:
                boundary = True
        return send, boundary

    def handle_button(self, btn_id: int, gesture: str,
                      now: float) -> list[Event]:
        """
        Handles one button gesture for a dimmer key (handleDimmerEvent).

        Args:
            btn_id: Button index.
            gesture: TouchButton gesture name.
            now: Timestamp.

        Returns:
            list: [CONTROL DIM_LAMPS] when the level must be transmitted.
        """
        state = self._buttons.get(btn_id)
        if state is None:
            return []
        if "RELEASED" == gesture:
            if state.local_active:
                state.local_active = False
                state.waiting_feedback = False
                state.current = state.confirmed
                self._confirm_feedback(btn_id, state.network_state)
            return []
        if "CLICK_SINGLE" == gesture:
            should_toggle = True
            if state.expects_feedback and \
                    state.network_state != state.toggle_state:
                should_toggle = False
            if should_toggle:
                state.toggle_state = not state.toggle_state
            if state.toggle_state:
                state.current = state.eeprom
                state.save_pending = False
                if not state.expects_feedback:
                    state.confirmed = state.current
                    state.network_state = True
                    self._confirm_feedback(btn_id, True)
            else:
                state.current = 0
                state.save_pending = False
                if not state.expects_feedback:
                    state.confirmed = 0
                    state.network_state = False
                    self._confirm_feedback(btn_id, False)
            return [self._emit(btn_id, state, gesture)]
        if "CLICK_LONG" == gesture:
            step_required = True
            send = False
            boundary = False
            if not state.local_active:
                state.local_active = True
                if not state.toggle_state:
                    state.toggle_state = True
                    if self._is_night():
                        state.current = state.start
                        state.direction = 1
                    else:
                        state.current = state.eeprom
                        state.direction = -1 if DIM_MAX <= state.current else 1
                    step_required = False
                    if not state.expects_feedback:
                        state.confirmed = state.current
                        state.network_state = True
                        self._confirm_feedback(btn_id, True)
                else:
                    state.direction = -state.direction
            if step_required:
                if state.expects_feedback and state.waiting_feedback:
                    send = True
                else:
                    send, boundary = self._step(state)
                    if state.expects_feedback:
                        state.waiting_feedback = True
                    else:
                        state.confirmed = state.current
                        timeout = (DIM_BOUNDARY_PULSE_MS / 1000.0
                                   if boundary else state.active_timeout_s)
                        self._long_activity(btn_id, timeout, now)
            else:
                send = True
                if state.expects_feedback:
                    state.waiting_feedback = True
                else:
                    state.confirmed = state.current
                    self._long_activity(btn_id, state.active_timeout_s, now)
            state.save_pending = True
            state.active_timeout_s = state.repeat_interval_s + \
                DIM_TIMEOUT_MARGIN_MS / 1000.0
            state.last_event_at = now
            return [self._emit(btn_id, state, gesture)] if send else []
        return []

    def tick(self, now: float) -> list[Event]:
        """
        Persists the settled brightness into the store (EEPROM autosave).

        Mirrors the firmware periodic block: once the active timeout passes
        after the last dimmer event, the current level replaces the saved
        brightness (CLICK_OFF block IDX) unless night mode is active. The
        write bypasses a configuration reload, like the firmware Ex call.

        Args:
            now: Timestamp.

        Returns:
            list: Always [] — persistence only.
        """
        store = self.store
        night = bool(self._is_night())
        for state in self._buttons.values():
            if not state.save_pending:
                continue
            if state.active_timeout_s >= now - state.last_event_at:
                continue
            state.save_pending = False
            if night or state.current == state.eeprom:
                continue
            state.eeprom = state.current
            if store is None:
                continue
            if hasattr(store, "write"):
                store.write(state.page, state.save_addr, state.current)
            else:
                store[(state.page, state.save_addr)] = state.current & 0xFF
        return []

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot (GUI + tests).

        Returns:
            dict: {buttons: {btn_id: {current, confirmed, saved, ...}}}.
        """
        return {"buttons": {
            btn_id: {
                "current": state.current,
                "confirmed": state.confirmed,
                "saved": state.eeprom,
                "toggle": state.toggle_state,
                "network": state.network_state,
                "local": state.local_active,
                "waiting": state.waiting_feedback,
                "zone": state.zone,
                "subzone": state.subzone,
            } for btn_id, state in self._buttons.items()
        }}
