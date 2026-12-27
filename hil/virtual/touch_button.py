"""
HIL virtual touch button — gesture detection without hardware (TEST ONLY).

Models one touch key: press()/release() (GUI mouse or automation script)
feed a debounce + click/double/triple/long state machine with
configurable timings. Emits gesture names the Junction consumes
('CLICK_SINGLE', 'CLICK_DOUBLE', 'CLICK_TRIPLE', 'CLICK_LONG',
'PRESSED', 'RELEASED'). No Button2 dependency — deterministic, unit
testable, and independent of the button count: a 1/2/4-key panel is N
instances, not a code variant.

Click grouping mirrors Button2 2.7.0: PRESSED is reported only after
the contact has stayed pressed for debounce_ms, release emits RELEASED
once valid, and CLICK_SINGLE/DOUBLE/TRIPLE is reported only after the
multi-click window (double_click_ms from the last press) closes, so a
short bounce never fires PRESSED and a double click never leaks a
single-click action first.

Timing model (mirrors panel EEPROM 0x12-0x15 semantics):
    debounce_ms: contact settle time (panel PAGE0_DEBOUNCE_TIME x10ms).
    double_click_ms: max gap chaining clicks (panel DOUBLE_CLICK x10 ms).
    long_click_ms: hold threshold for long-click (panel LONG_CLICK x100ms).
    repeat_ms: long-hold retrigger period (0 = off, panel LONG_CLICK_INT).
    Sensor: the fitted TTP233H-HA6 (LCSC C2835626; TTP223-BA6 compatible
    timing fallback) has about 0.5 s power-on stable time with all
    functions disabled, low-power/fast scan modes (response typ 160/46 ms;
    TTP223-BA6 max 220/60 ms; fast mode held ~10 s / ~12 s after release)
    and a maximum output-duration timer of about 16 s ±35% at VDD=3 V.
    When the timer expires the output returns to its inactive power-on
    state even while touched (phantom RELEASED): long-click repeats stop
    and a later physical release produces no edge. The twin injects touch
    edges at logical detection time (host automation abstraction), so the
    datasheet scan latency is exported as constants rather than added to
    gesture timestamps.

@file touch_button.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import time

#: Power-on stable time: all sensor functions disabled for ~0.5 s.
POWER_ON_STABLE_MS = 500
#: TTP233H-HA6 typical output response at low-power / fast mode.
LOW_POWER_RESPONSE_MS = 160
FAST_RESPONSE_MS = 46
#: TTP233H-HA6 stays in fast mode about 10 s after key release.
FAST_MODE_HOLD_MS = 10000
#: TTP223-BA6 (fallback/legacy part) max response and ~12 s fast hold.
TTP223_BA6_LOW_POWER_RESPONSE_MS = 220
TTP223_BA6_FAST_RESPONSE_MS = 60
TTP223_BA6_FAST_MODE_HOLD_MS = 12000
#: TTP233H-HA6 maximum output duration timer ~16 s (±35% @ VDD=3.0 V).
MAX_ON_TIME_MS = 16000
MAX_ON_TIME_TOLERANCE = 0.35
MAX_ON_TIME_MIN_MS = int(MAX_ON_TIME_MS * (1.0 - MAX_ON_TIME_TOLERANCE))
MAX_ON_TIME_MAX_MS = int(MAX_ON_TIME_MS * (1.0 + MAX_ON_TIME_TOLERANCE))
#: Legacy name used by earlier panel documentation (the cut is the sensor
#: maximum output-duration timer, not auto-calibration).
AUTO_CALIBRATION_MS = MAX_ON_TIME_MS


class TouchButton:
    """
    One virtual touch key with gesture detection.

    Press/release drive the state machine; poll() (or tick-driven
    hosts) emits due gestures. Multi-click chains while press starts
    stay within double_click_ms (Button2 click_ms window); a hold past
    long_click_ms emits CLICK_LONG (plus repeats every repeat_ms when
    enabled; Button2 falls back to long_click_ms when repeat_ms is 0);
    release after a chain emits RELEASED immediately and the
    grouped click gesture after the double-click window closes. Button2
    always detects SINGLE/DOUBLE/TRIPLE/LONG regardless of the BTN_CTRL
    enable bits; those bits only gate rule mapping in HardwareMap
    (config_manager.cpp loadButtonRules), so a disabled gesture is still
    emitted internally and simply has no matching TX/LED/relay action.
    The ``*_click_en`` flags are retained as configuration metadata and
    do not suppress detection. Sensor power-on blanking and scan-mode
    state are exposed through sensor_mode(); touch edges are injected at
    logical detection instants.
    """

    AUTO_CALIBRATION_MS = AUTO_CALIBRATION_MS
    MAX_ON_TIME_MS = MAX_ON_TIME_MS
    MAX_ON_TIME_TOLERANCE = MAX_ON_TIME_TOLERANCE
    MAX_ON_TIME_MIN_MS = MAX_ON_TIME_MIN_MS
    MAX_ON_TIME_MAX_MS = MAX_ON_TIME_MAX_MS
    POWER_ON_STABLE_MS = POWER_ON_STABLE_MS
    LOW_POWER_RESPONSE_MS = LOW_POWER_RESPONSE_MS
    FAST_RESPONSE_MS = FAST_RESPONSE_MS
    FAST_MODE_HOLD_MS = FAST_MODE_HOLD_MS

    def __init__(self, button_id: int = 0, debounce_ms: int = 50,
                 double_click_ms: int = 400, long_click_ms: int = 800,
                 repeat_ms: int = 0, double_click_en: bool = True,
                 triple_click_en: bool = True, long_click_en: bool = True,
                 repeat_en: bool = False,
                 power_on_at: float = 0.0) -> None:
        """
        Initializes a released button.

        Args:
            button_id: Button index (Junction source id).
            debounce_ms: Settle time ignoring bounces.
            double_click_ms: Max gap chaining clicks.
            long_click_ms: Hold threshold for long-click.
            repeat_ms: Long-hold retrigger period (0 = Button2 fallback:
                long_click_ms when repeat_en is True).
            double_click_en: Configuration metadata mirroring BTN_CTRL bit 2;
                Button2 still emits CLICK_DOUBLE when False and the rule
                mapping layer omits the gesture.
            triple_click_en: Configuration metadata mirroring BTN_CTRL bit 3;
                Button2 still emits CLICK_TRIPLE when False.
            long_click_en: Configuration metadata mirroring BTN_CTRL bit 4;
                Button2 still emits CLICK_LONG when False.
            repeat_en: Retrigger CLICK_LONG every repeat_ms.
            power_on_at: Timestamp of sensor power-on (default 0.0
                simulation start; pass time.monotonic() for live GUI).
        """
        self.button_id = button_id
        self.debounce_ms = debounce_ms
        self.double_click_ms = double_click_ms
        self.long_click_ms = long_click_ms
        self.repeat_ms = repeat_ms
        self.double_click_en = double_click_en
        self.triple_click_en = triple_click_en
        self.long_click_en = long_click_en
        self.repeat_en = repeat_en
        self.power_on_at = power_on_at
        self.pressed = False
        self._press_at: float | None = None
        self._release_at: float | None = None
        self._release_pending_at: float | None = None
        self._press_reported = False
        self._chain = 0
        self._chain_before_press = 0
        self._click_ms: float | None = None
        self._long_fired = False
        self._long_count = 0
        self._last_repeat: float | None = None
        self._pending: list[tuple[int, str]] = []
        self._ignored_touch = False
        self._sensor_fast_active = False
        self._sensor_fast_until: float | None = None

    def press(self, now: float | None = None) -> None:
        """
        Presses the key (GUI mouse-down or automation script).

        PRESSED fires from poll() only after debounce_ms of continuous
        hold (Button2 _validKeypress); a shorter bounce never reports.

        Args:
            now: Timestamp (default: monotonic now).
        """
        at = time.monotonic() if now is None else now
        if at < self.power_on_at + self.POWER_ON_STABLE_MS / 1000.0:
            self._ignored_touch = True
            return
        if self._ignored_touch:
            return
        if self.pressed:
            pending = self._release_pending_at
            if pending is not None:
                if (at - pending) * 1000.0 < self.debounce_ms - 1e-6:
                    # Short HIGH glitch during a hold: ignore the release
                    # edge and keep the key held (Button2 debounce).
                    self._release_pending_at = None
                    return
                self._finish_release(pending)
            else:
                return
        if self._release_at is not None and \
                (at - self._release_at) * 1000.0 < \
                self.debounce_ms - 1e-6:
            return
        # A click chain whose window already closed must report before the
        # next press opens a fresh chain (Button2 reports while released).
        if self._chain > 0 and self._click_ms is not None and \
                (at - self._click_ms) * 1000.0 > self.double_click_ms:
            self._flush_click()
        self._chain_before_press = self._chain
        if self._chain > 0 and self._click_ms is not None and \
                (at - self._click_ms) * 1000.0 <= self.double_click_ms:
            # Still inside the chain window: the next press continues it.
            # (The grouped gesture is reported when the window closes.)
            self._chain += 1
        else:
            self._chain = 1
        self._click_ms = at
        self.pressed = True
        self._press_at = at
        self._press_reported = False
        self._long_fired = False
        self._long_count = 0
        self._last_repeat = None
        self._sensor_fast_active = True
        self._sensor_fast_until = None

    def release(self, now: float | None = None) -> None:
        """
        Releases the key (GUI mouse-up or automation script).

        Release is debounced like Button2: a press shorter than
        debounce_ms is a bounce and is cancelled silently; a valid
        release is committed on the next poll (so a short HIGH glitch
        followed by a quick re-press is ignored). The grouped click
        gesture is not emitted here: Button2 reports SINGLE/DOUBLE/
        TRIPLE only after double_click_ms from the last press start
        (poll/next press flushes it). A hold that already fired
        CLICK_LONG emits only RELEASED.

        Args:
            now: Timestamp (default: monotonic now).
        """
        at = time.monotonic() if now is None else now
        if self._ignored_touch:
            self._ignored_touch = False
            return
        if not self.pressed or self._release_pending_at is not None:
            return
        if self._press_at is not None and \
                (at - self._press_at) * 1000.0 < \
                self.debounce_ms - 1e-6:
            # Release edge bounce: Button2 rejects presses shorter than
            # debounce_time_ms; cancel the pending press completely.
            self.pressed = False
            self._release_at = at
            self._press_reported = False
            self._chain = self._chain_before_press
            self._sensor_fast_active = False
            self._sensor_fast_until = at + self.FAST_MODE_HOLD_MS / 1000.0
            self._pending = [
                item for item in self._pending
                if item != (self.button_id, "PRESSED")]
            return
        self._release_pending_at = at

    def _finish_release(self, at: float,
                        timed_out: bool = False) -> None:
        """
        Applies a released output edge (physical release or max-on timeout).

        RELEASED is emitted at once; the grouped click gesture is left
        pending until the multi-click window closes in poll() or the next
        press flushes it. A hold that fired CLICK_LONG cancels the click.
        A physical release leaves the sensor in fast mode for
        FAST_MODE_HOLD_MS; a max-on timeout returns it to power-on state.

        Args:
            at: Timestamp of the release edge.
            timed_out: True for the sensor maximum output-duration timer.
        """
        if not self._press_reported and self._press_at is not None \
                and (at - self._press_at) * 1000.0 >= \
                self.debounce_ms - 1e-6:
            self._press_reported = True
            self._pending.append((self.button_id, "PRESSED"))
        self.pressed = False
        self._release_at = at
        self._release_pending_at = None
        if self._long_fired:
            self._chain = 0
            self._click_ms = None
        self._pending.append((self.button_id, "RELEASED"))
        self._sensor_fast_active = False
        if timed_out:
            self._sensor_fast_until = None
        else:
            self._sensor_fast_until = \
                at + self.FAST_MODE_HOLD_MS / 1000.0

    def _flush_click(self) -> None:
        """Emits the grouped click gesture for the pending chain, if any."""
        chain = self._chain
        self._chain = 0
        self._click_ms = None
        if 1 == chain:
            self._pending.append((self.button_id, "CLICK_SINGLE"))
        elif 2 == chain:
            self._pending.append((self.button_id, "CLICK_DOUBLE"))
        else:
            self._pending.append((self.button_id, "CLICK_TRIPLE"))

    def poll(self, now: float | None = None) -> list[tuple[int, str]]:
        """
        Emits time-driven gestures (call at ~10 ms like the firmware).

        Reports PRESSED once the hold passes debounce_ms (before any
        RELEASED/CLICK_LONG from the same tick). Fires CLICK_LONG at
        long_click_ms and retriggers on the Button2 schedule
        (long_click_ms + count * interval, interval = repeat_ms when
        non-zero else long_click_ms) while repeat_en is set. Pending
        releases are committed here (unless cancelled by a re-press glitch).
        Grouped SINGLE/DOUBLE/TRIPLE click gestures are emitted once
        double_click_ms has passed since the last press start (Button2
        _handleRelease -> _reportClicks). A continuous hold reaching the
        TTP233H-HA6 maximum output-duration timer (~16 s) gets a phantom
        release: the output drops (RELEASED), long-click repeats stop
        and a later physical release produces no event.

        Args:
            now: Timestamp (default: monotonic now).

        Returns:
            list: Due (button_id, gesture) pairs (empties the queue).
        """
        at = time.monotonic() if now is None else now
        if self.pressed and not self._press_reported and \
                self._press_at is not None and \
                (at - self._press_at) * 1000.0 >= \
                self.debounce_ms - 1e-6:
            self._press_reported = True
            self._pending.append((self.button_id, "PRESSED"))
        if self._release_pending_at is not None:
            pending = self._release_pending_at
            self._finish_release(pending)
        if self.pressed and self._press_at is not None and \
                (at - self._press_at) * 1000.0 >= self.AUTO_CALIBRATION_MS:
            # Max output-duration timer expiry is a long hold, never a click.
            self._long_fired = True
            self._finish_release(at, timed_out=True)
        if self.pressed and self._press_at is not None and \
                self._press_reported and self._chain == 1 and \
                not self._long_fired:
            if (at - self._press_at) * 1000.0 >= self.long_click_ms:
                # Button2 always reports CLICK_LONG; BTN_CTRL bit 4 only
                # controls whether rules map this gesture.
                self._long_fired = True
                self._long_count = 1
                self._last_repeat = at
                self._pending.append((self.button_id, "CLICK_LONG"))
        if self.pressed and self._long_fired and \
                self.repeat_en and 0 < self._long_count and \
                self._press_at is not None:
            interval_ms = self.repeat_ms if 0 < self.repeat_ms \
                else self.long_click_ms
            due_ms = self.long_click_ms + self._long_count * interval_ms
            if (at - self._press_at) * 1000.0 >= due_ms - 1e-6:
                self._long_count += 1
                self._last_repeat = at
                self._pending.append((self.button_id, "CLICK_LONG"))
        if not self.pressed and self._release_pending_at is None and \
                self._chain > 0 and self._click_ms is not None and \
                not self._long_fired and \
                (at - self._click_ms) * 1000.0 > self.double_click_ms:
            self._flush_click()
        out, self._pending = self._pending, []
        return out

    def sensor_mode(self, now: float) -> str:
        """
        Returns the sensor operating state at a timestamp.

        Models the TTP233H-HA6 power-on stable time and low-power/fast
        scan modes (fast mode persists after a physical release).

        Args:
            now: Timestamp to evaluate.

        Returns:
            str: 'power_on' during the ~0.5 s stable time, 'fast' while
                touched or within ~10 s after release, else 'low_power'.
        """
        if (now - self.power_on_at) * 1000.0 < self.POWER_ON_STABLE_MS:
            return "power_on"
        if self._sensor_fast_active:
            return "fast"
        if self._sensor_fast_until is not None and \
                now < self._sensor_fast_until:
            return "fast"
        return "low_power"

    def get_state(self) -> dict:
        """
        Returns the renderable state snapshot (GUI highlight).

        Returns:
            dict: {id, pressed, chain}.
        """
        return {"id": self.button_id, "pressed": self.pressed,
                "chain": self._chain}
