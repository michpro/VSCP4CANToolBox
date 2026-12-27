"""TouchButton gesture chains (stage 2): one gesture per chain.

Button2 2.7.0 (the firmware library) emits exactly one of SINGLE / DOUBLE /
TRIPLE per press chain, and reports it only after the multi-click window
closes (RELEASED first, then the grouped click); a double click must not
leak a SINGLE action on its first press.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.touch_button import TouchButton  # noqa: E402


def _tap(btn, t, hold_ms=50):
    """One press/release; returns PRESSED/RELEASED without waiting for click."""
    btn.press(t)
    btn.release(t + hold_ms / 1000.0)
    when = t + max(hold_ms, btn.debounce_ms) / 1000.0 + 0.001
    return [g for _, g in btn.poll(when)]


def _click(btn, t, hold_ms=50):
    """One standalone click plus the deferred CLICK_SINGLE after the window."""
    gestures = _tap(btn, t, hold_ms)
    settle = t + (btn.double_click_ms + 100) / 1000.0
    return gestures + [g for _, g in btn.poll(settle)]


def test_single_click():
    """One click emits PRESSED, RELEASED, then CLICK_SINGLE after the window."""
    btn = TouchButton(0)
    btn.press(1.0)
    assert [] == btn.poll(1.001)         # before debounce_ms elapses
    assert ["PRESSED"] == [g for _, g in btn.poll(1.051)]
    btn.release(1.06)
    assert ["RELEASED"] == [g for _, g in btn.poll(1.061)]
    assert [] == btn.poll(1.35)          # 350 ms < 400 ms window
    assert ["CLICK_SINGLE"] == [g for _, g in btn.poll(1.5)]


def test_second_click_is_double_not_single_again():
    """A quick second click reports only DOUBLE after its window closes."""
    btn = TouchButton(0)
    gestures = _tap(btn, 1.0)
    gestures += _tap(btn, 1.15)
    gestures += [g for _, g in btn.poll(1.45)]   # 300 ms from 2nd press
    gestures += [g for _, g in btn.poll(1.6)]    # 450 ms from 2nd press
    assert "CLICK_DOUBLE" in gestures
    assert "CLICK_SINGLE" not in gestures


def test_double_flag_does_not_gate_button2_detection():
    """Bit 2 off gates rules only: Button2 still reports CLICK_DOUBLE."""
    btn = TouchButton(0, double_click_en=False)
    gestures = _tap(btn, 1.0)
    gestures += _tap(btn, 1.15)
    gestures += [g for _, g in btn.poll(1.6)]
    assert ["CLICK_DOUBLE"] == [
        g for g in gestures if g.startswith("CLICK_")]


def test_triple_flag_does_not_gate_button2_detection():
    """Bit 3 off gates rules only: Button2 still reports CLICK_TRIPLE."""
    btn = TouchButton(0, double_click_en=True, triple_click_en=False)
    gestures = _tap(btn, 1.0)
    gestures += _tap(btn, 1.15)
    gestures += _tap(btn, 1.3)
    gestures += [g for _, g in btn.poll(1.75)]
    assert ["CLICK_TRIPLE"] == [
        g for g in gestures if g.startswith("CLICK_")]


def test_long_flag_does_not_gate_button2_detection():
    """Bit 4 off gates rules only: hold still emits CLICK_LONG, not SINGLE."""
    btn = TouchButton(0, long_click_ms=800, long_click_en=False)
    btn.press(1.0)
    btn.poll(1.051)
    assert ["CLICK_LONG"] == [
        g for _, g in btn.poll(1.9) if g == "CLICK_LONG"]
    btn.release(1.95)
    gestures = [g for _, g in btn.poll(1.951)]
    assert "RELEASED" in gestures
    assert "CLICK_SINGLE" not in gestures


def test_triple_chain():
    """Three clicks inside the window report TRIPLE."""
    btn = TouchButton(0, double_click_ms=400)
    gestures = _tap(btn, 1.0)
    gestures += _tap(btn, 1.15)
    gestures += _tap(btn, 1.3)
    gestures += [g for _, g in btn.poll(1.75)]
    assert "CLICK_TRIPLE" in gestures
    assert "CLICK_SINGLE" not in gestures
    assert "CLICK_DOUBLE" not in gestures


def test_gap_resets_the_chain():
    """A gap longer than double_click_ms starts a new chain."""
    btn = TouchButton(0, double_click_ms=400)
    first = _click(btn, 1.0)
    assert "CLICK_SINGLE" in first
    second = _click(btn, 2.0)
    assert "CLICK_SINGLE" in second
    assert "CLICK_DOUBLE" not in second


def test_long_hold_emits_long_once():
    """A long hold emits CLICK_LONG once, then RELEASED."""
    btn = TouchButton(0, long_click_ms=800)
    btn.press(1.0)
    btn.poll(1.051)             # drains PRESSED
    assert [g for _, g in btn.poll(1.9)] == ["CLICK_LONG"]
    assert btn.poll(2.0) == []
    btn.release(2.0)
    assert [g for _, g in btn.poll(2.001)] == ["RELEASED"]


def test_long_click_repeat():
    """Repeat retriggers CLICK_LONG every repeat_ms."""
    btn = TouchButton(0, long_click_ms=800, repeat_ms=200, repeat_en=True)
    btn.press(1.0)
    btn.poll(1.051)
    assert ["CLICK_LONG"] == [g for _, g in btn.poll(1.8)]
    assert [] == [g for _, g in btn.poll(1.999)]
    assert ["CLICK_LONG"] == [g for _, g in btn.poll(2.0)]
    assert [] == [g for _, g in btn.poll(2.199)]
    assert ["CLICK_LONG"] == [g for _, g in btn.poll(2.2)]


def test_long_click_repeat_zero_interval_uses_long_click_time():
    """Button2 fallback: interval 0 repeats every long_click_ms."""
    btn = TouchButton(0, long_click_ms=800, repeat_ms=0, repeat_en=True)
    btn.press(1.0)
    btn.poll(1.051)
    assert ["CLICK_LONG"] == [g for _, g in btn.poll(1.8)]
    assert [] == [g for _, g in btn.poll(2.599)]
    assert ["CLICK_LONG"] == [g for _, g in btn.poll(2.6)]
    assert ["CLICK_LONG"] == [g for _, g in btn.poll(3.4)]


def test_click_after_long_is_suppressed():
    btn = TouchButton(0, long_click_ms=800)
    btn.press(1.0)
    btn.poll(1.9)                       # CLICK_LONG fires
    btn.release(1.95)
    assert ["RELEASED"] == [g for _, g in btn.poll(1.951)]


def test_power_on_stable_time_ignores_touch():
    """TTP233H power-on blanking (~0.5 s): early touches produce no events."""
    btn = TouchButton(0)
    assert "power_on" == btn.sensor_mode(0.25)
    btn.press(0.1)
    assert "power_on" == btn.sensor_mode(0.2)
    btn.release(0.2)
    assert [] == btn.poll(0.6)
    assert "low_power" == btn.sensor_mode(0.6)
    btn.press(0.7)
    btn.release(0.8)
    assert ["PRESSED", "RELEASED"] == [g for _, g in btn.poll(0.9)]
    assert ["CLICK_SINGLE"] == [g for _, g in btn.poll(1.15)]


def test_sensor_fast_mode_after_release():
    """Touch switches to fast mode and stays fast ~10 s after release."""
    btn = TouchButton(0)
    assert "low_power" == btn.sensor_mode(1.0)
    btn.press(1.0)
    assert "fast" == btn.sensor_mode(1.01)
    assert ["PRESSED"] == [g for _, g in btn.poll(1.051)]
    btn.release(1.06)
    assert ["RELEASED"] == [g for _, g in btn.poll(1.061)]
    assert "fast" == btn.sensor_mode(11.05)
    assert "low_power" == btn.sensor_mode(11.07)


def test_ttp223_auto_calibration_releases_long_hold():
    """16 s hold: max-on timer phantom release ends the long click."""
    btn = TouchButton(0, long_click_ms=800)
    btn.press(1.0)
    btn.poll(1.051)                     # drains PRESSED
    assert ["CLICK_LONG"] == [g for _, g in btn.poll(1.9)]
    assert [] == [g for _, g in btn.poll(16.999)]
    assert ["RELEASED"] == [g for _, g in btn.poll(17.0)]
    assert [] == btn.poll(17.1)         # sensor blind, no further events
    btn.release(17.2)                   # lifting finger after phantom release
    assert [] == btn.poll(17.2)         # produces no extra event
    btn.press(20.0)                     # re-touch works after recovery
    btn.poll(20.051)
    btn.release(20.06)
    assert ["RELEASED"] == [g for _, g in btn.poll(20.061)]
    assert ["CLICK_SINGLE"] == [g for _, g in btn.poll(20.5)]


def test_ttp223_auto_calibration_stops_repeats():
    """16 s hold with repeat enabled: repeats stop at the phantom release."""
    btn = TouchButton(0, long_click_ms=800, repeat_ms=200, repeat_en=True)
    btn.press(1.0)
    btn.poll(1.051)
    assert ["CLICK_LONG"] == [g for _, g in btn.poll(1.9)]
    assert ["CLICK_LONG"] == [g for _, g in btn.poll(2.1)]
    assert ["CLICK_LONG"] == [g for _, g in btn.poll(16.8)]
    assert ["RELEASED"] == [g for _, g in btn.poll(17.0)]
    assert [] == btn.poll(17.2)         # auto calibration stops the repeats
    btn.release(17.3)
    assert [] == btn.poll(17.3)


def test_release_debounce_rejects_short_press_glitch():
    """A press shorter than debounce_ms is cancelled without events."""
    btn = TouchButton(0, debounce_ms=50)
    btn.press(1.0)
    btn.release(1.02)                   # 20 ms < 50 ms: bounce
    assert [] == btn.poll(1.1)
    assert False is btn.pressed
    btn.press(1.2)                      # next real click works
    btn.poll(1.201)
    btn.release(1.3)
    assert ["PRESSED", "RELEASED"] == [g for _, g in btn.poll(1.301)]
    assert ["CLICK_SINGLE"] == [g for _, g in btn.poll(1.7)]


def test_release_debounce_ignores_short_high_glitch_during_hold():
    """A short HIGH glitch in a hold does not emit RELEASED."""
    btn = TouchButton(0, long_click_ms=800)
    btn.press(1.0)
    btn.poll(1.051)                     # drains PRESSED
    assert ["CLICK_LONG"] == [g for _, g in btn.poll(1.9)]
    btn.release(2.0)                    # HIGH glitch starts
    btn.press(2.02)                     # re-pressed within debounce
    assert [] == btn.poll(2.1)          # no RELEASED, still held
    assert True is btn.pressed
    btn.release(2.6)                    # real release
    assert ["RELEASED"] == [g for _, g in btn.poll(2.601)]
