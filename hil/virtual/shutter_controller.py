"""
HIL generic button shutter controller (TEST ONLY).

Local input controller for shutter keys: turns TouchButton gestures into
shutter actions (UP/DOWN/MIDDLE/PRESET/STOP), maintains per-key position
with homing, presets, dual-hold preset save, and optionally drives local
relay outputs (Mode B) through an injected relay driver. Product-agnostic:
no panel register map, no LED palette, no colors. Feedback is signalled
through a FeedbackPort (confirm/activity); persistence uses an injected
store object; local relay outputs use a relay driver callback. Product
twins wrap it with their hardware map and feedback adapter (e.g.
PanelShutter).

Mirrors the firmware shutter state-machine behaviour in task_vscp.cpp
(processShutterEvent, resolveShutterTarget, startShutterMove,
processShutterTick, handleShutterDualHold, calcShutterMoveDuration).

@file shutter_controller.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from hil.virtual.device import Device, Event
from hil.virtual.feedback import ACTIVITY_ACTION, FeedbackPort, NullFeedback
from hil.virtual.shutter import (
    ACTION_CLOSE,
    ACTION_OPEN,
    ACTION_SHUTTER_DOWN,
    ACTION_SHUTTER_MIDDLE,
    ACTION_SHUTTER_PRESET,
    ACTION_SHUTTER_UP,
    ACTION_STOP,
    CONTROL_CLASS,
    INFORMATION_CLASS,
    INFO_BUSY,
    INFO_LEVEL_CHANGED,
    INFO_SHUTTER_DOWN,
    INFO_SHUTTER_END_BOTTOM,
    INFO_SHUTTER_END_TOP,
    INFO_SHUTTER_UP,
)

#: Firmware task_vscp.cpp shutter constants.
SHUTTER_SAFETY_TIMEOUT_MS = 40000
SHUTTER_DUAL_LC_THRESHOLD = 10
SHUTTER_DUAL_LC_GRACE = 5
SHUTTER_PAIR_BREAK_MS = 500

#: One-button gate/shutter click sequence: start UP, click stops, start DOWN,
#: click stops, then repeat (idle click alternates direction).
SEQUENCE_UP_STOP_DOWN_STOP = "up-stop-down-stop"


def calc_shutter_move_duration(from_pct: int, to_pct: int,
                               course_up_ms: int,
                               course_down_ms: int) -> int:
    """
    Calculates the motor run duration (firmware calcShutterMoveDuration).

    Full strokes use the configured full course time; partial moves are
    proportional to the distance, with the 40 s motor safety cap.

    Args:
        from_pct: Current position 0..100.
        to_pct: Target position 0..100.
        course_up_ms: Full UP travel time in ms.
        course_down_ms: Full DOWN travel time in ms.

    Returns:
        int: Run duration in ms (0 when already at target).
    """
    if from_pct == to_pct:
        return 0
    result = 0
    if to_pct > from_pct:
        if 100 == to_pct:
            result = course_down_ms
        else:
            result = (to_pct - from_pct) * (course_down_ms // 100)
    else:
        if 0 == to_pct:
            result = course_up_ms
        else:
            result = (from_pct - to_pct) * (course_up_ms // 100)
    return min(result, SHUTTER_SAFETY_TIMEOUT_MS)


@dataclass
class _ShutterState:
    """Per-button shutter runtime state (ShutterState_t equivalent)."""

    position: int | None = None
    target: int | None = None
    calibrating: bool = False
    pending: int | None = None
    dual_lc_count: int = 0
    save_mode: bool = False
    move_end: float | None = None
    sequence_dir: str | None = None


class ShutterController(Device):
    """
    Generic button shutter controller (position FSM, presets, homing).

    Composed by any product node (PanelNode, ModuleNode) and configured
    with a plain dict from a product hardware map or module profile.
    No bus subscriptions: the controller reacts to local keys and its own
    timers only (firmware processShutterEvent). Mode B drives local relay
    outputs through the injected relay_driver callback; Mode A emits
    CONTROL/INFORMATION shutter events via its return values. An opt-in
    one-button gate sequence ('sequence': 'up-stop-down-stop' on a button
    or config root) alternates idle CLICK_SINGLE direction UP/DOWN while a
    click during movement always stops; default off mirrors the panel.
    Pair-break feedback pulses both the releasing key's group and its pair
    partner group, matching the firmware LED groups even if the partner is
    not configured as a shutter key.
    """

    handled_types = frozenset()

    def __init__(self, store: object | None = None,
                 feedback: FeedbackPort | None = None,
                 relay_driver: Callable[[int, bool], None] | None = None) -> None:
        """
        Creates an unconfigured shutter controller.

        Args:
            store: Optional persistence store with write(page, addr, value)
                (or a dict keyed by (page, addr)).
            feedback: Optional semantic feedback port; defaults to a null
                port when the product has no indicator.
            relay_driver: Optional callback relay_driver(relay_id, on) for
                Mode B local relay outputs; None = no physical outputs.
        """
        super().__init__()
        self.store = store
        self.feedback = feedback if feedback is not None else NullFeedback()
        self._relay_driver = relay_driver
        self._states: dict[int, _ShutterState] = {}
        self._config: dict = {"buttons": {}}
        self._course_up_ms = 0
        self._course_down_ms = 0
        self._dead_time_ms = 0
        self._presets: dict[int, int] = {1: 0, 2: 100}
        self._hw_phase = "IDLE"
        self._active_dir: str | None = None
        self._active_btn: int | None = None
        self._dead_until: float | None = None

    def configure(self, config: dict | None) -> None:
        """
        Applies the register-derived shutter configuration.

        Keeps the physical position across reloads (firmware
        refreshShutterConfig); only a stopped shutter mode clears motion.
        Initializes the opt-in one-button sequence direction for buttons
        configured with 'sequence' (default fixed action direction).

        Args:
            config: Plain configuration dict from a product hardware map
                (e.g. TouchSwitch2BTNMap.shutter_config()) or module profile;
                None switches shutter mode off.
        """
        was_active = self._mode_active()
        old_buttons = self._config.get("buttons") or {}
        if config is None:
            config = {"buttons": {}}
        self._config = config
        self._course_up_ms = int(config.get("course_up_ms", 0))
        self._course_down_ms = int(config.get("course_down_ms", 0))
        self._dead_time_ms = int(config.get("dead_time_ms", 0))
        self._presets = dict(config.get("presets") or {1: 0, 2: 100})
        buttons = config.get("buttons") or {}
        active_ids = {int(btn_id) for btn_id, cfg in buttons.items()
                      if cfg.get("shutter", False)}
        for btn_id in active_ids:
            state = self._states.setdefault(btn_id, _ShutterState())
            if self._sequence_enabled(btn_id, buttons[btn_id]):
                if state.sequence_dir not in ("UP", "DOWN"):
                    state.sequence_dir = self._sequence_start(
                        btn_id, buttons[btn_id])
            else:
                state.sequence_dir = None
        for btn_id in list(self._states):
            if btn_id in active_ids:
                continue
            # Firmware refreshShutterConfig keeps shutterStates positions
            # across a reload; toggling a key out of shutter mode must not
            # forget where the blind is. Only motion armed for a disabled
            # key is dropped (and Mode B outputs released if it was active).
            state = self._states[btn_id]
            state.sequence_dir = None
            if self._active_btn == btn_id:
                old_cfg = old_buttons.get(btn_id) or {}
                if old_cfg.get("mode_b", False):
                    self._stop_hardware()
                else:
                    self._active_btn = None
                    self._active_dir = None
                    self._hw_phase = "IDLE"
            state.move_end = None
            state.target = None
            state.calibrating = False
            state.pending = None
        if was_active and not self._mode_active():
            self._stop_hardware()

    def is_moving(self) -> bool:
        """
        Whether any shutter key or the HW FSM is travelling.

        Mirrors the task_vscp.cpp local-reload motion guard: hardware
        phase MOVING or any button with a non-zero move timer.

        Returns:
            bool: True when a reload must wait for motion to stop.
        """
        result = False
        if "MOVING" == self._hw_phase:
            result = True
        else:
            for state in self._states.values():
                if state.move_end is not None:
                    result = True
                    break
        return result

    def handles(self, btn_id: int) -> bool:
        """
        Whether a button is configured as a shutter key.

        Args:
            btn_id: Button index.

        Returns:
            bool: True when gestures belong to the shutter state machine.
        """
        cfg = self._button_cfg(btn_id)
        return bool(cfg and cfg.get("shutter", False))

    def _mode_active(self) -> bool:
        """
        Whether any button is configured in shutter mode.

        Returns:
            bool: True when at least one shutter key exists.
        """
        return any(cfg.get("shutter", False)
                   for cfg in (self._config.get("buttons") or {}).values())

    def _button_cfg(self, btn_id: int) -> dict | None:
        """
        Returns one button's shutter configuration.

        Args:
            btn_id: Button index.

        Returns:
            dict | None: Button config or None.
        """
        return (self._config.get("buttons") or {}).get(btn_id)

    def _action_cfg(self, btn_id: int, gesture: str) -> dict | None:
        """
        Returns the event-block action for one gesture.

        Args:
            btn_id: Button index.
            gesture: Gesture name (CLICK_SINGLE / CLICK_DOUBLE).

        Returns:
            dict | None: Action config or None.
        """
        cfg = self._button_cfg(btn_id)
        if cfg is None:
            return None
        return (cfg.get("actions") or {}).get(gesture)

    def stop_motion(self) -> None:
        """Stops active shutter motion, outputs OFF, position frozen.

        Mirrors firmware VscpManager::stopShutterMotion (factory entry
        safety interlock): relays off, phase idle, position kept.
        """
        self._stop_hardware()
        self._active_btn = None
        self._active_dir = None
        self._hw_phase = "IDLE"
        self._dead_until = None
        for state in self._states.values():
            state.move_end = None
            state.calibrating = False
            state.pending = None
            state.target = None

    def _stop_hardware(self) -> None:
        """Stops the HW shutter FSM and releases both relays."""
        self._hw_phase = "IDLE"
        self._active_dir = None
        self._active_btn = None
        self._dead_until = None
        self._relays("NONE")

    def _relays(self, direction: str) -> None:
        """
        Drives the interlocked shutter relays (Mode B).

        Always turns the opposing relay OFF before turning ON (firmware
        setShutterRelay safety interlock): REL_1 = UP, REL_2 = DOWN.

        Args:
            direction: 'UP', 'DOWN' or 'NONE'.
        """
        if "UP" == direction:
            self._set_relay(1, False)
            self._set_relay(0, True)
        elif "DOWN" == direction:
            self._set_relay(0, False)
            self._set_relay(1, True)
        else:
            self._set_relay(0, False)
            self._set_relay(1, False)

    def _set_relay(self, relay_id: int, on: bool) -> None:
        """
        Switches one local relay output through the injected relay driver.

        Args:
            relay_id: Relay output id (0 = REL_1, 1 = REL_2).
            on: Desired state.
        """
        if self._relay_driver is not None:
            self._relay_driver(relay_id, on)

    def _control_event(self, btn_id: int, gesture: str | None,
                       type_id: int, cfg: dict, arg_msb: int,
                       arg_lsb: int) -> Event:
        """
        Builds a CONTROL frame for the shutter target.

        Args:
            btn_id: Source button (TX-drop re-arm).
            gesture: Source gesture (may be None for tick events).
            type_id: CONTROL type id.
            cfg: Action config with idx/zone/subzone.
            arg_msb: Argument MSB.
            arg_lsb: Argument LSB.

        Returns:
            Event: Class 30 CONTROL frame (5-byte payload).
        """
        return Event(CONTROL_CLASS, type_id,
                     [cfg["idx"], cfg["zone"], cfg["subzone"],
                      arg_msb & 0xFF, arg_lsb & 0xFF],
                     source=btn_id, gesture=gesture)

    @staticmethod
    def _info_event(type_id: int, cfg: dict, arg_msb: int,
                    arg_lsb: int, btn_id: int | None = None,
                    gesture: str | None = None) -> Event:
        """
        Builds an INFORMATION feedback frame (sendShutterVscpEvent layout).

        Args:
            type_id: INFORMATION type id.
            cfg: Action config with idx/zone/subzone.
            arg_msb: Argument MSB.
            arg_lsb: Argument LSB (position/target percent).
            btn_id: Optional source button.
            gesture: Optional source gesture.

        Returns:
            Event: Class 20 INFORMATION frame (5-byte payload).
        """
        return Event(INFORMATION_CLASS, type_id,
                     [cfg["idx"], cfg["zone"], cfg["subzone"],
                      arg_msb & 0xFF, arg_lsb & 0xFF],
                     source=btn_id, gesture=gesture)

    def _action_activity(self, group: int, now: float) -> None:
        """
        Signals the pair-break action activity on the feedback port.

        Args:
            group: Feedback group index.
            now: Timestamp.
        """
        self.feedback.activity(group, SHUTTER_PAIR_BREAK_MS / 1000.0,
                               ACTIVITY_ACTION, now)

    def _save_preset(self, btn_id: int, position_pct: int) -> None:
        """
        Saves the current position as the button's preset.

        Args:
            btn_id: Releasing button (0 -> preset 1, 1 -> preset 2).
            position_pct: Current position 0..100.
        """
        slot = 1 if 0 == btn_id else 2
        pct = max(0, min(100, int(position_pct)))
        self._presets[slot] = pct
        store = self.store
        if store is None:
            return
        cfg = self._button_cfg(btn_id) or {}
        page = int(cfg.get("save_page", 0))
        addr = int(cfg.get("save_addr", 0x55 if 1 == slot else 0x56))
        if hasattr(store, "write"):
            store.write(page, addr, pct)
        else:
            store[(page, addr)] = pct

    def _stop_button(self, btn_id: int, gesture: str | None,
                     state: _ShutterState, cfg: dict, mode_b: bool,
                     now: float) -> Event:
        """
        Stops one button's move (handleShutterStop).

        Args:
            btn_id: Button index.
            gesture: Triggering gesture (None for arrival stop).
            state: Button state.
            cfg: Action config (or stop_cfg from CLICK_ON).
            mode_b: True for HW shutter outputs.
            now: Timestamp (unused for Mode A; kept for symmetry).

        Returns:
            Event: CONTROL STOP frame.
        """
        del now
        state.move_end = None
        state.target = None
        state.calibrating = False
        state.pending = None
        if mode_b:
            self._relays("NONE")
            self._hw_phase = "IDLE"
            self._active_dir = None
            self._active_btn = None
            self._dead_until = None
        return self._control_event(btn_id, gesture, ACTION_STOP, cfg, 0, 0)

    def _pair_button(self, btn_id: int) -> int:
        """
        Returns the paired-button id for dual-hold preset saving.

        Args:
            btn_id: Button index.

        Returns:
            int: Configured pair id or the legacy 1 - btn_id pairing.
        """
        cfg = self._button_cfg(btn_id) or {}
        return int(cfg.get("pair", 1 - btn_id))

    def _sequence_enabled(self, btn_id: int, cfg: dict | None = None) -> bool:
        """
        Whether a button uses the one-button up/stop/down/stop sequence.

        The ``sequence`` option can be set per button or at the controller
        config root; accepted spellings are up-stop-down-stop,
        up_stop_down_stop, up-stop-down or true. Default off preserves the
        firmware behavior (each button keeps its configured direction).

        Args:
            btn_id: Button index.
            cfg: Optional button config (defaults to the stored config).

        Returns:
            bool: True when idle CLICK_SINGLE alternates UP/DOWN.
        """
        button_cfg = cfg if cfg is not None else (self._button_cfg(btn_id)
                                                  or {})
        raw = button_cfg.get("sequence")
        if raw is None:
            raw = self._config.get("sequence")
        if isinstance(raw, bool):
            return raw
        if not isinstance(raw, str):
            return False
        key = raw.strip().lower().replace("_", "-").replace(" ", "-")
        return key in ("up-stop-down-stop", "up-stop-down", "gate")

    def _sequence_start(self, btn_id: int, cfg: dict | None = None) -> str:
        """
        Returns the initial direction of a sequence button.

        Args:
            btn_id: Button index.
            cfg: Optional button config.

        Returns:
            str: 'UP' (default) or 'DOWN'.
        """
        button_cfg = cfg if cfg is not None else (self._button_cfg(btn_id)
                                                  or {})
        raw = button_cfg.get("sequence_start",
                             self._config.get("sequence_start", "UP"))
        return "DOWN" if "DOWN" == str(raw).strip().upper() else "UP"

    def _handle_dual_hold(self, btn_id: int, state: _ShutterState,
                          gesture: str, now: float) -> bool:
        """
        Dual long-hold preset save (handleShutterDualHold).

        Args:
            btn_id: Button index.
            state: Button state.
            gesture: Gesture name.
            now: Timestamp.

        Returns:
            bool: True when the gesture was consumed.
        """
        if "CLICK_LONG" == gesture:
            other = self._states.get(self._pair_button(btn_id))
            if other is not None and 0 < other.dual_lc_count:
                state.dual_lc_count += 1
                if SHUTTER_DUAL_LC_THRESHOLD <= state.dual_lc_count:
                    state.save_mode = True
            else:
                state.dual_lc_count += 1
                if (SHUTTER_DUAL_LC_THRESHOLD + SHUTTER_DUAL_LC_GRACE) \
                        <= state.dual_lc_count:
                    state.dual_lc_count = 0
            return True
        if "RELEASED" == gesture:
            was_save = state.save_mode
            was_pair_armed = (0 < state.dual_lc_count) and not was_save
            state.dual_lc_count = 0
            state.save_mode = False
            if was_save:
                if state.position is not None:
                    self._save_preset(btn_id, state.position)
            elif was_pair_armed:
                self._action_activity(btn_id, now)
                # Firmware handleShutterDualHold pulses both physical LED
                # groups (pair-break signal), even when the partner key is
                # not configured as a shutter key; out-of-range groups are
                # ignored by the product feedback component.
                self._action_activity(self._pair_button(btn_id), now)
            return True
        state.dual_lc_count = 0
        return False

    def handle_button(self, btn_id: int, gesture: str,
                      now: float) -> list[Event]:
        """
        Handles one button gesture for a shutter key (processShutterEvent).

        Args:
            btn_id: Button index.
            gesture: TouchButton gesture name.
            now: Timestamp.

        Returns:
            list: Outbound CONTROL/INFORMATION events.
        """
        state = self._states.get(btn_id)
        cfg = self._button_cfg(btn_id)
        if state is None or cfg is None or not cfg.get("shutter", False):
            return []
        if self._handle_dual_hold(btn_id, state, gesture, now):
            return []
        if gesture not in ("CLICK_SINGLE", "CLICK_DOUBLE"):
            return []
        action_cfg = self._action_cfg(btn_id, gesture)
        if action_cfg is None:
            return []
        mode_b = bool(cfg.get("mode_b", False))
        if ACTION_STOP == action_cfg["type"]:
            return [self._stop_button(btn_id, gesture, state, action_cfg,
                                      mode_b, now)]
        if "MOVING" == self._hw_phase or state.move_end is not None:
            return [self._stop_button(btn_id, gesture, state, action_cfg,
                                      mode_b, now)]
        if self._sequence_enabled(btn_id, cfg) and \
                "CLICK_SINGLE" == gesture:
            direction = state.sequence_dir
            if direction not in ("UP", "DOWN"):
                direction = self._sequence_start(btn_id, cfg)
            seq_cfg = dict(action_cfg)
            seq_cfg["type"] = ACTION_SHUTTER_UP if "UP" == direction \
                else ACTION_SHUTTER_DOWN
            target, move_dir, is_preset = self._resolve_target(
                state, seq_cfg)
            if None is move_dir:
                return []
            events = self._start_move(
                btn_id, gesture, state, seq_cfg, mode_b, target, move_dir,
                is_preset, now)
            if events:
                state.sequence_dir = "DOWN" if "UP" == direction else "UP"
            return events
        target, move_dir, is_preset = self._resolve_target(
            state, action_cfg)
        if None is move_dir:
            return []
        return self._start_move(btn_id, gesture, state, action_cfg,
                                mode_b, target, move_dir, is_preset, now)

    def _resolve_target(self, state: _ShutterState,
                        cfg: dict) -> tuple[int | None, str | None, bool]:
        """
        Resolves a shutter action into (target %, direction, is_preset).

        Mirrors resolveShutterTarget: UP/DOWN targets exist only when the
        course time is configured (otherwise Mode A is timed/reported as
        unknown); MIDDLE uses arg LSB as absolute percent; PRESET reads
        slot 1/2 from the configured presets.

        Args:
            state: Button state.
            cfg: Action config.

        Returns:
            tuple: (target percent or None, 'UP'/'DOWN'/None, is_preset).
        """
        target: int | None = None
        move_dir: str | None = None
        is_preset = False
        action = cfg["type"]
        current = state.position if state.position is not None else 255
        if action in (ACTION_SHUTTER_UP, ACTION_OPEN):
            if 0 < self._course_up_ms:
                target = 0
            move_dir = "UP"
        elif action in (ACTION_SHUTTER_DOWN, ACTION_CLOSE):
            if 0 < self._course_down_ms:
                target = 100
            move_dir = "DOWN"
        elif ACTION_SHUTTER_MIDDLE == action:
            target = min(100, int(cfg["arg_lsb"]))
            move_dir = "DOWN" if target > current else "UP"
        elif ACTION_SHUTTER_PRESET == action:
            slot = 1 if 1 == int(cfg["arg_lsb"]) else 2
            target = self._presets.get(slot, 0)
            move_dir = "DOWN" if target > current else "UP"
            is_preset = True
        return target, move_dir, is_preset

    def _start_move(self, btn_id: int, gesture: str, state: _ShutterState,
                    action_cfg: dict, mode_b: bool,
                    target: int | None, move_dir: str, is_preset: bool,
                    now: float) -> list[Event]:
        """
        Starts a move, or homes first when the position is unknown.

        Args:
            btn_id: Button index.
            gesture: Triggering gesture.
            state: Button state.
            action_cfg: Action config for the triggering gesture.
            mode_b: True for HW shutter outputs.
            target: Target percent (None = Mode A timed/unknown).
            move_dir: 'UP' or 'DOWN'.
            is_preset: True when triggered by a preset action.
            now: Timestamp.

        Returns:
            list: Outbound CONTROL/INFORMATION events.
        """
        events: list[Event] = []
        if "DEAD_TIME" == self._hw_phase:
            # Dead time blocks a new move until the motors have released;
            # the firmware startShutterMove path misses this state (see the
            # plan's firmware findings) — the twin keeps the documented
            # interlock before reversing direction.
            return events
        if mode_b and "MOVING" == self._hw_phase:
            wanted = "UP" if state.position is None and is_preset \
                else move_dir
            if "UP" != self._active_dir and wanted != self._active_dir:
                return events
        if state.position is None and is_preset:
            state.calibrating = True
            state.pending = target
            state.target = 0
            duration_ms = self._course_up_ms
            state.move_end = now + duration_ms / 1000.0 \
                if 0 < duration_ms else now
            if mode_b:
                self._hw_phase = "MOVING"
                self._active_dir = "UP"
                self._active_btn = btn_id
                self._relays("UP")
            else:
                events.append(self._control_event(
                    btn_id, gesture, ACTION_SHUTTER_UP, action_cfg, 0, 0))
            events.append(self._info_event(INFO_BUSY, action_cfg, 0, 0,
                                           btn_id, gesture))
            return events
        if None is move_dir:
            return []
        if state.position is not None and target is not None and \
                state.position == target:
            return []
        duration_ms = 0
        if target is not None:
            if 0 < self._course_up_ms:
                start = state.position if state.position is not None \
                    else (100 if "UP" == move_dir else 0)
                duration_ms = calc_shutter_move_duration(
                    start, target, self._course_up_ms, self._course_down_ms)
            else:
                duration_ms = (int(action_cfg["arg_msb"]) << 8) | \
                    int(action_cfg["arg_lsb"])
        if target is not None and duration_ms <= 0:
            return []
        if mode_b and "MOVING" == self._hw_phase and \
                move_dir != self._active_dir:
            return []
        state.target = target
        state.move_end = now + duration_ms / 1000.0 \
            if 0 < duration_ms else None
        if mode_b:
            self._hw_phase = "MOVING"
            self._active_dir = move_dir
            self._active_btn = btn_id
            self._relays(move_dir)
        else:
            ctrl_type = ACTION_SHUTTER_UP if "UP" == move_dir \
                else ACTION_SHUTTER_DOWN
            events.append(self._control_event(
                btn_id, gesture, ctrl_type, action_cfg,
                int(action_cfg["arg_msb"]), int(action_cfg["arg_lsb"])))
        fb_type = INFO_SHUTTER_UP if "UP" == move_dir else INFO_SHUTTER_DOWN
        target_lsb = target if target is not None else 0xFF
        events.append(self._info_event(fb_type, action_cfg, 0, target_lsb,
                                       btn_id, gesture))
        return events

    def tick(self, now: float) -> list[Event]:
        """
        Advances movement timers and the Mode B dead-time FSM.

        Args:
            now: Timestamp (firmware SHUTTER_TICK_MS cadence).

        Returns:
            list: Outbound CONTROL/INFORMATION events on arrival.
        """
        if not self._mode_active():
            return []
        if "DEAD_TIME" == self._hw_phase:
            if self._dead_until is not None and now >= self._dead_until:
                self._hw_phase = "IDLE"
                self._active_btn = None
                self._dead_until = None
            # Firmware processShutterTick returns while/after leaving the
            # dead-time phase; move timers resume on the next tick.
            return []
        events: list[Event] = []
        for btn_id in sorted(self._states):
            state = self._states[btn_id]
            cfg = self._button_cfg(btn_id)
            if cfg is None or not cfg.get("shutter", False):
                continue
            if state.move_end is None or now < state.move_end:
                continue
            state.move_end = None
            mode_b = bool(cfg.get("mode_b", False))
            stop_cfg = cfg.get("stop_cfg") or {}
            if state.calibrating:
                state.position = 0
                state.calibrating = False
                if state.pending is not None:
                    pending = state.pending
                    state.pending = None
                    pending_ms = calc_shutter_move_duration(
                        0, pending, self._course_up_ms, self._course_down_ms)
                    if 0 < pending_ms:
                        state.target = pending
                        state.move_end = now + pending_ms / 1000.0
                        if mode_b:
                            self._hw_phase = "MOVING"
                            self._active_dir = "DOWN"
                            self._active_btn = btn_id
                            self._relays("DOWN")
                        else:
                            events.append(self._control_event(
                                btn_id, None, ACTION_SHUTTER_DOWN,
                                stop_cfg, 0, pending))
                        continue
            elif state.target is not None:
                if 0 == state.target:
                    state.position = 0
                elif 100 == state.target:
                    state.position = 100
                else:
                    state.position = state.target
            if mode_b:
                if self._active_btn == btn_id:
                    self._relays("NONE")
                    if 0 < self._dead_time_ms:
                        self._hw_phase = "DEAD_TIME"
                        self._dead_until = now + self._dead_time_ms / 1000.0
                    else:
                        self._hw_phase = "IDLE"
                    self._active_dir = None
                    self._active_btn = None
            else:
                events.append(self._control_event(
                    btn_id, None, ACTION_STOP, stop_cfg, 0, 0))
            position = state.position if state.position is not None else 0xFF
            if 0 == position:
                fb_type = INFO_SHUTTER_END_TOP
            elif 100 == position:
                fb_type = INFO_SHUTTER_END_BOTTOM
            else:
                fb_type = INFO_LEVEL_CHANGED
            events.append(self._info_event(fb_type, stop_cfg, 0, position))
        return events

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot (GUI + tests).

        Returns:
            dict: {phase, active_dir, presets, buttons}.
        """
        return {
            "phase": self._hw_phase,
            "active_dir": self._active_dir,
            "active_btn": self._active_btn,
            "presets": dict(self._presets),
            "course_up_ms": self._course_up_ms,
            "course_down_ms": self._course_down_ms,
            "dead_time_ms": self._dead_time_ms,
            "buttons": {
                btn_id: {
                    "position": state.position,
                    "target": state.target,
                    "calibrating": state.calibrating,
                    "pending": state.pending,
                    "sequence_dir": state.sequence_dir,
                } for btn_id, state in self._states.items()
            },
        }
