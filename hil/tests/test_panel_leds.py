"""PanelLeds against the firmware LED definitions (stage 4).

Values quoted from src/tasks/task_leds.cpp:
- FEEDBACK_BLINK_HALF_MS = 175 (175 ms ON / 175 ms OFF),
- palette init: OFF blue, ON_SINGLE green, DOUBLE magenta, TRIPLE white,
  LONG red, ERROR brown, ACTION yellow,
- modes: OFF/ERROR STEADY_OFF; ON_SINGLE/ACTION STEADY_ON;
  DOUBLE/TRIPLE/LONG PULSE 1000 ms (DEFAULT_PULSE_LONG_MS).
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.products.touch_switch.panel_leds import (  # noqa: E402
    BLINK_HALF_S,
    DEFAULT_BRIGHTNESS,
    PanelLeds,
)


def test_blink_half_period_matches_firmware():
    assert 0.175 == BLINK_HALF_S


def test_default_brightness_matches_firmware_init():
    """LedManager init brightness is 64, not full scale."""
    leds = PanelLeds(groups=1)
    assert 64 == DEFAULT_BRIGHTNESS
    assert 64 == leds.brightness
    assert (0, 0, 64) == leds.render(0, 0.0)
    leds.set_brightness(0xFF)
    assert (0, 0, 255) == leds.render(0, 0.0)


def test_palette_matches_firmware_init():
    leds = PanelLeds(groups=1)
    assert [(0, 0, 255), (0, 255, 0), (255, 0, 255), (255, 255, 255),
            (255, 0, 0), (0x64, 0x41, 0x17), (0xE0, 0xFF, 0x00)] == leds.colors


def test_modes_match_firmware_init():
    leds = PanelLeds(groups=1)
    assert 'STEADY_OFF' == leds.modes[leds.OFF]   # render() never lights it
    assert 'STEADY_ON' == leds.modes[leds.ON_SINGLE]
    assert ['PULSE', 'PULSE', 'PULSE'] == leds.modes[2:5]
    assert [1.0, 1.0, 1.0] == leds.on_time_s[2:5]
    assert 'STEADY_OFF' == leds.modes[5]          # ERROR
    assert 'STEADY_ON' == leds.modes[6]           # ACTION


def test_feedback_blink_alternates_every_half_period():
    leds = PanelLeds(groups=1)
    t = 10.0
    leds.set_event(0, leds.ON_SINGLE, 5.0, True, t)
    # task_leds.cpp: the first half-period shows currentEvent, the second
    # half-period shows baseEvent, then it alternates every 175 ms.
    assert (0, 64, 0) == leds.render(0, t + 0.05)
    assert (0, 0, 64) == leds.render(0, t + 0.20)
    assert (0, 64, 0) == leds.render(0, t + 0.36)


def test_timeout_tick_resets_phase_start():
    """Expiry goes through the base event with a fresh stateStartTime."""
    leds = PanelLeds(groups=1)
    t = 10.0
    leds.set_event(0, leds.ON_SINGLE, 5.0, True, t)
    leds.tick(t + 5.1)
    assert 0 == leds.current[0]
    assert not leds.get_state()["waiting"]
    assert t + 5.1 == leds._start[0]


def test_error_sequence_cycles_and_action_gap():
    """Error pulses cycle through active bits; ACTION inserts its gap."""
    leds = PanelLeds(groups=1)
    leds.set_brightness(0xFF)
    leds.set_error(0, 0, True, 0.0)
    assert (0x64, 0x41, 0x17) == leds.render(0, 0.10)
    assert (0, 0, 0) == leds.render(0, 0.20)      # second half of 300 ms
    leds.set_action(0, True, 0.5)
    assert (0xE0, 0xFF, 0x00) == leds.render(0, 1.31)  # action gap
    assert (0xE0, 0xFF, 0x00) == leds.render(0, 1.50)
    assert (0x64, 0x41, 0x17) == leds.render(0, 1.85)  # cycle restarted
    leds.set_error(0, 0, False)
    assert (0xE0, 0xFF, 0x00) == leds.render(0, 2.0)   # ACTION alone


def test_multiple_errors_advance_to_next_active_bit():
    """After one error sequence expires the next active bit takes over."""
    leds = PanelLeds(groups=1)
    leds.set_brightness(0xFF)
    leds.set_error(0, 0, True, 0.0)
    leds.set_error(0, 2, True, 0.0)
    # Error 0: 1 pulse (300 ms) + 1000 ms gap = 1.3 s.
    assert (0x64, 0x41, 0x17) == leds.render(0, 1.35)
    assert 2 == leds._error_idx[0]


def test_timeout_returns_to_base():
    leds = PanelLeds(groups=1)
    t = 10.0
    leds.set_event(0, 2, 0.5, True, t)   # DOUBLE, 0.5 s window
    leds.tick(t + 0.6)
    assert leds.get_state()["waiting"] == []
