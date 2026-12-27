"""
HIL panel LEDs — event palette with RGB colors (TEST ONLY).

Models one LED group per panel key (N groups, not hardcoded 2) with
per-event RGB colors loaded from registers. Mirrors task_leds.cpp
handleBaseEvent semantics:

- OFF always renders its color (ignores the mode).
- STEADY_ON renders, STEADY_OFF falls back to OFF, PULSE renders for
  onTimeMs then returns to the base event.
- waitForFeedback blinks currentEvent then baseEvent each
  FEEDBACK_BLINK_HALF_MS (175 ms half-period); timeout returns to base.
- Error bits cycle through error definitions with an ACTION gap when
  set_action() is active; ACTION alone shows the action color.
- RUN_ONCE (timeout None + PULSE): single pulse without touching base.

Colors come from the HardwareMap palette (page 0 triplets); event ids
are small ints (0=OFF, 1=ON_SINGLE, 2=DOUBLE, 3=TRIPLE, 4=LONG, ...).
The panel's 7-event layout is the default map, not a code constant.

@file panel_leds.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time


#: Timeout sentinel: single pulse without touching the base event.
RUN_ONCE: float | None = None

#: Feedback blink half-period in seconds (firmware FEEDBACK_BLINK_HALF_MS).
BLINK_HALF_S = 0.175

#: Firmware LedManager init brightness (task_leds.cpp DEFAULT_BRIGHTNESS).
DEFAULT_BRIGHTNESS = 0x40


class PanelLeds:
    """
    N LED groups with palette-driven event rendering.

    Group count and event count are constructor parameters (a 1-key
    panel has 1 group; a product with 9 gestures has 9 events). Colors
    and modes are data (set_color/configure_event), not code.
    """

    OFF = 0
    ON_SINGLE = 1

    def __init__(self, groups: int = 2, events: int = 7,
                 blink_half_s: float = BLINK_HALF_S,
                 palette: dict[int, tuple[int, int, int]] | None = None,
                 modes: dict[int, tuple[str, float]] | None = None) -> None:
        """
        Initializes groups to OFF with firmware default palette.

        Args:
            groups: LED group count (one per key).
            events: Event type count (palette size).
            blink_half_s: Feedback blink half-period.
            palette: {event: (r, g, b)} overrides
                (default = panel firmware init colors).
            modes: {event: (mode, on_time_s)} overrides
                (default = panel firmware init definitions).
        """
        self.blink_half_s = blink_half_s
        default_palette = {
            0: (0x00, 0x00, 0xFF),
            1: (0x00, 0xFF, 0x00),
            2: (0xFF, 0x00, 0xFF),
            3: (0xFF, 0xFF, 0xFF),
            4: (0xFF, 0x00, 0x00),
            5: (0x64, 0x41, 0x17),
            6: (0xE0, 0xFF, 0x00),
        }
        if palette:
            default_palette.update(palette)
        self.colors: list[tuple[int, int, int]] = [
            default_palette.get(idx, (0, 0, 0)) for idx in range(events)]
        default_modes: dict[int, tuple[str, float]] = {
            0: ("STEADY_OFF", 0.0), 1: ("STEADY_ON", 0.0),
            2: ("PULSE", 1.0), 3: ("PULSE", 1.0), 4: ("PULSE", 1.0),
            5: ("STEADY_OFF", 0.0), 6: ("STEADY_ON", 0.0),
        }
        if modes:
            default_modes.update(modes)
        self.modes: list[str] = []
        self.on_time_s: list[float] = []
        for idx in range(events):
            mode, on_time = default_modes.get(idx, ("STEADY_OFF", 0.0))
            self.modes.append(mode)
            self.on_time_s.append(on_time)
        self._error_active: list[int] = [0] * groups
        self._error_start: list[float] = [0.0] * groups
        # Firmware error sequence state: currentErrorIdx, errorSeqStartTime,
        # inActionGap, actionActive/actionGapTicks (task_leds.cpp).
        self._error_idx: list[int] = [0] * groups
        self._error_seq_start: list[float] = [0.0] * groups
        self._in_action_gap: list[bool] = [False] * groups
        self._action_active: list[bool] = [False] * groups
        self._action_gap_s: list[float] = [0.0] * groups
        #: Firmware errorDefs defaults: ERR_n = n+1 pulses, 300 ms period,
        #: 1000 ms gap (task_leds.cpp init).
        self.error_pulse_s: float = 0.3
        self.error_gap_s: float = 1.0
        self.base: list[int] = [self.OFF] * groups
        self.current: list[int] = [self.OFF] * groups
        self._start: list[float] = [0.0] * groups
        self._timeout_s: list[float | None] = [0.0] * groups
        self._wait_feedback: list[bool] = [False] * groups
        self.confirmed: list[bool] = [False] * groups
        #: Global brightness 0-255 (firmware LedManager::setBrightness;
        #: boot default is DEFAULT_BRIGHTNESS = 64, not full scale).
        self.brightness: int = DEFAULT_BRIGHTNESS
        #: Hex swatches of the palette, kept in step with set_color().
        self._palette_hex: list[str] = [
            f"#{r:02X}{g:02X}{b:02X}" for r, g, b in self.colors]

    def set_brightness(self, value: int) -> None:
        """
        Sets the global LED brightness (panel day/night registers).

        Args:
            value: Brightness 0-255 (clamped).
        """
        self.brightness = max(0, min(0xFF, int(value)))

    def _scaled(self, color: tuple[int, int, int]) -> tuple[int, int, int]:
        """Applies the global brightness to one RGB triplet.

        Args:
            color: (r, g, b) 0-255.

        Returns:
            tuple: Scaled (r, g, b).
        """
        level = self.brightness / 0xFF
        return tuple(int(channel * level) for channel in color)  # type: ignore[return-value]

    def set_color(self, event: int, red: int, green: int, blue: int) -> None:
        """
        Sets a palette entry (panel SET_COLOR / register triplet).

        Args:
            event: Event id.
            red: Red channel 0-255.
            green: Green channel 0-255.
            blue: Blue channel 0-255.
        """
        if 0 <= event < len(self.colors):
            self.colors[event] = (red & 0xFF, green & 0xFF, blue & 0xFF)
            # The GUI palette swatches read get_state(), so they must not
            # cache the colors captured at construction time.
            self._palette_hex[event] = f"#{red & 0xFF:02X}{green & 0xFF:02X}{blue & 0xFF:02X}"

    def configure_event(self, event: int, mode: str,
                        on_time_s: float = 0.0) -> None:
        """
        Sets an event definition (panel CONFIG_EVENT).

        Args:
            event: Event id.
            mode: 'STEADY_ON', 'STEADY_OFF' or 'PULSE'.
            on_time_s: PULSE on-time in seconds.
        """
        if 0 <= event < len(self.modes):
            self.modes[event] = mode
            self.on_time_s[event] = on_time_s

    def set_event(self, group: int, event: int,
                  timeout_s: float | None = 0.0,
                  wait_for_feedback: bool = False,
                  now: float | None = None) -> None:
        """
        Shows an event on a group (panel setEvent).

        timeout 0 = continuous (updates base); None = RUN_ONCE pulse
        (base untouched); positive = timed overlay (base untouched).

        Args:
            group: LED group index.
            event: Event id to display.
            timeout_s: Overlay duration (None = RUN_ONCE).
            wait_for_feedback: Blink until confirm()/timeout.
            now: Timestamp (default: monotonic now).
        """
        at = time.monotonic() if now is None else now
        if not 0 <= group < len(self.base) or \
                not 0 <= event < len(self.colors):
            return
        if 0.0 == timeout_s and not wait_for_feedback:
            self.base[group] = event
        self.current[group] = event
        self._start[group] = at
        self._timeout_s[group] = timeout_s
        self._wait_feedback[group] = wait_for_feedback

    def set_error(self, group: int, error_id: int, active: bool,
                  now: float | None = None) -> None:
        """
        Latches/clears one error bit on a group (panel setError).

        Args:
            group: LED group index.
            error_id: ErrorId index 0-4 (firmware ERR_1..ERR_5).
            active: True to latch, False to clear.
            now: Timestamp (default: monotonic now).
        """
        if not 0 <= group < len(self._error_active):
            return
        at = time.monotonic() if now is None else now
        bit = 1 << (int(error_id) & 0x07)
        before = self._error_active[group]
        if active:
            self._error_active[group] |= bit
            if 0 == before:
                self._error_start[group] = at
            if bit == self._error_active[group]:
                self._error_idx[group] = int(error_id) & 0x07
                self._error_seq_start[group] = at
                self._in_action_gap[group] = False
        else:
            self._error_active[group] &= ~bit

    def set_action(self, group: int, active: bool,
                   gap_s: float = 0.0) -> None:
        """
        Enables/disables the priority ACTION state on a group.

        Args:
            group: LED group index.
            active: True to show ACTION (and insert an ACTION gap after
                an error cycle when errors are active).
            gap_s: ACTION gap after the error cycle in seconds
                (firmware setAction durationAfterErrorMs).
        """
        if not 0 <= group < len(self._action_active):
            return
        self._action_active[group] = bool(active)
        if active:
            self._action_gap_s[group] = max(0.0, float(gap_s))

    def confirm(self, group: int, state: bool) -> None:
        """
        Applies network-confirmed state (stops the blink, latches base).

        Args:
            group: LED group index.
            state: True = ON_SINGLE base, False = OFF base.
        """
        if 0 <= group < len(self.base):
            self.base[group] = self.ON_SINGLE if state else self.OFF
            self.current[group] = self.base[group]
            self._timeout_s[group] = 0.0
            self._wait_feedback[group] = False
            self.confirmed[group] = state

    def tick(self, now: float | None = None) -> None:
        """
        Expires timed overlays and PULSE events (call at ~10 ms).

        Args:
            now: Timestamp (default: monotonic now).
        """
        at = time.monotonic() if now is None else now
        for group in range(len(self.base)):
            timeout = self._timeout_s[group]
            elapsed = at - self._start[group]
            expired = (None is not timeout and 0.0 < timeout
                       and timeout <= elapsed)
            if not expired:
                mode = self.modes[self.current[group]]
                expired = "PULSE" == mode and \
                    self.on_time_s[self.current[group]] <= elapsed
            if expired:
                self.current[group] = self.base[group]
                self._timeout_s[group] = 0.0
                self._start[group] = at
                self._wait_feedback[group] = False

    def _render_error_group(self, group: int,
                            at: float) -> tuple[int, int, int]:
        """
        Models task_leds.cpp handleErrorSequence for one group.

        Args:
            group: LED group index.
            at: Current timestamp.

        Returns:
            tuple: Scaled RGB (black when LEDs off).
        """
        masked = self._error_active[group]
        render_gap = False
        if self._in_action_gap[group]:
            gap_s = self._action_gap_s[group]
            if gap_s <= at - self._error_seq_start[group]:
                self._in_action_gap[group] = False
                idx = 0
                while 0 == (masked & (1 << idx)):
                    idx += 1
                self._error_idx[group] = idx
                self._error_seq_start[group] = at
            else:
                render_gap = True
        if render_gap:
            action_color = 6 if 6 < len(self.colors) else self.OFF
            return self._scaled(self.colors[action_color])
        idx = self._error_idx[group] % 5
        self._error_idx[group] = idx
        period = self.error_pulse_s
        pulse_count = idx + 1
        seq_duration = period * pulse_count + self.error_gap_s
        if seq_duration <= at - self._error_seq_start[group]:
            start_idx = idx
            next_idx = idx
            for _ in range(8):
                next_idx = (next_idx + 1) % 5
                if 0 != (masked & (1 << next_idx)) or next_idx == start_idx:
                    break
            wrapped = start_idx >= next_idx
            if wrapped and self._action_active[group]:
                self._in_action_gap[group] = True
                self._error_seq_start[group] = at
                action_color = 6 if 6 < len(self.colors) else self.OFF
                return self._scaled(self.colors[action_color])
            self._error_idx[group] = next_idx
            self._error_seq_start[group] = at
            idx = next_idx
            pulse_count = idx + 1
        time_in_seq = at - self._error_seq_start[group]
        pulsing = period * pulse_count
        on = False
        if pulsing > time_in_seq and period > 0.0:
            on = (period / 2.0) > (time_in_seq % period)
        if on:
            error_color = 5 if 5 < len(self.colors) else self.OFF
            return self._scaled(self.colors[error_color])
        return (0, 0, 0)

    def render(self, group: int,
               now: float | None = None) -> tuple[int, int, int]:
        """
        Computes the visible RGB of a group (panel handleBaseEvent).

        Feedback blink shows current then base each half-period;
        OFF renders its palette color; STEADY_OFF falls back to OFF;
        PULSE renders only within onTimeMs.

        Args:
            group: LED group index.
            now: Timestamp (default: monotonic now).

        Returns:
            tuple: (r, g, b) bytes for the GUI dot.
        """
        at = time.monotonic() if now is None else now
        if not 0 <= group < len(self.base):
            return (0, 0, 0)
        if 0 != self._error_active[group] or \
                self._action_active[group]:
            if 0 == self._error_active[group]:
                action_color = 6 if 6 < len(self.colors) else self.OFF
                return self._scaled(self.colors[action_color])
            return self._render_error_group(group, at)
        current = self.current[group]
        if self._wait_feedback[group]:
            elapsed = max(0.0, at - self._start[group])
            phase = int(elapsed / self.blink_half_s) % 2 \
                if 0.0 < self.blink_half_s else 0
            # Firmware task_leds.cpp: first half-period shows current,
            # second half-period shows base.
            active = current if 0 == phase else self.base[group]
            return self._scaled(self.colors[active])
        if self.OFF == current:
            return self._scaled(self.colors[self.OFF])
        mode = self.modes[current]
        if "STEADY_OFF" == mode:
            return self._scaled(self.colors[self.OFF])
        if "PULSE" == mode:
            elapsed = at - self._start[group]
            if self.on_time_s[current] <= elapsed:
                return self._scaled(self.colors[self.base[group]])
        return self._scaled(self.colors[current])

    def get_state(self) -> dict:
        """
        Returns the renderable snapshot (GUI + tests).

        Returns:
            dict: {groups, base, current, waiting, colors}.
        """
        return {"groups": len(self.base), "base": list(self.base),
                "current": list(self.current),
                "waiting": [idx for idx, wait
                            in enumerate(self._wait_feedback) if wait],
                "errors": list(self._error_active),
                "actions": list(self._action_active),
                "brightness": self.brightness,
                "colors": list(self._palette_hex)}
