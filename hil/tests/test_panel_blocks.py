"""Unit tests for generic panel blocks (no CAN needed)."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import hil  # noqa: F401  (bootstrap)
from hil.virtual.junction import Junction, Rule
from hil.virtual.touch_button import TouchButton
from hil.virtual.relay import Relay


def test_button_single_click_gesture():
    """Short press emits PRESSED, RELEASED, then CLICK_SINGLE after the window."""
    btn = TouchButton(button_id=0)
    btn.press(100.0)
    btn.release(100.2)
    assert [(0, "PRESSED"), (0, "RELEASED")] == btn.poll(100.3)
    assert [(0, "CLICK_SINGLE")] == btn.poll(100.5)


def test_button_double_click_chain():
    """Two quick presses emit only CLICK_DOUBLE once the window closes."""
    btn = TouchButton(button_id=1, double_click_ms=400)
    btn.press(100.0)
    btn.release(100.1)
    assert [(1, "PRESSED"), (1, "RELEASED")] == btn.poll(100.15)
    btn.press(100.3)
    btn.release(100.4)
    assert [(1, "PRESSED"), (1, "RELEASED")] == btn.poll(100.45)
    assert [] == btn.poll(100.65)        # 350 ms from 2nd press < 400 ms
    assert [(1, "CLICK_DOUBLE")] == btn.poll(100.8)


def test_button_long_click_fires_on_poll():
    """Hold past long_click_ms emits CLICK_LONG; release adds RELEASED."""
    btn = TouchButton(button_id=0, long_click_ms=800)
    btn.press(100.0)
    assert (0, "CLICK_LONG") in btn.poll(100.9)
    btn.release(101.0)
    assert (0, "RELEASED") in btn.poll(101.1)


def test_button_flags_do_not_suppress_button2_detection():
    """BTN_CTRL bits gate rules; Button2 still emits disabled gestures."""
    btn = TouchButton(button_id=0, double_click_en=False,
                      triple_click_en=False, long_click_en=False)
    btn.press(100.0)
    btn.release(100.1)
    btn.press(100.2)
    btn.release(100.3)
    gestures = [g for _, g in btn.poll(100.8)]
    assert ["CLICK_DOUBLE"] == [
        g for g in gestures if g.startswith("CLICK_")]
    btn.press(200.0)
    assert ["CLICK_LONG"] == [
        g for _, g in btn.poll(201.0) if g == "CLICK_LONG"]
    btn.release(201.0)
    release = btn.poll(201.1)
    assert [] == [g for _, g in release if g.startswith("CLICK_")]


def test_junction_unbounded_by_default():
    """No hardware cap: 100 rules store without loss."""
    junction = Junction()
    assert junction.max_rules is None
    for idx in range(100):
        assert junction.add_rule(Rule(source=idx, event="CLICK_SINGLE"))
    assert 100 == len(junction.rules)


def test_junction_cap_emulates_hardware():
    """max_rules=40 emulates the GD32 SRAM table (41st rejected)."""
    junction = Junction(max_rules=40)
    for idx in range(40):
        assert junction.add_rule(Rule(source=0, event="CLICK_SINGLE"))
    assert junction.add_rule(Rule(source=0, event="CLICK_DOUBLE")) is False
    assert 40 == len(junction.rules)


def test_junction_routes_click_to_relay_toggle():
    """CLICK_SINGLE toggles the attached relay through press+tick."""
    relay = Relay()
    junction = Junction()
    junction.attach("relay", 0, relay)
    junction.add_rule(Rule(source=0, event="CLICK_SINGLE",
                           target_kind="relay", target_id=0,
                           action="TOGGLE"))
    junction.press(0, "CLICK_SINGLE")
    junction.tick(time.monotonic())
    assert relay.closed
    junction.press(0, "CLICK_SINGLE")
    junction.tick(time.monotonic())
    assert not relay.closed


def test_junction_led_feedback_blink_window():
    """LED rule with feedback blinks base<->target; confirm() latches."""
    from hil.products.touch_switch.panel_leds import PanelLeds

    junction = Junction(feedback_timeout_s=60.0)
    leds = PanelLeds(groups=1)
    leds.set_color(1, 0, 255, 0)
    junction.attach("led", 0, leds)
    junction.add_rule(Rule(source=0, event="CLICK_SINGLE",
                           target_kind="led", target_id=0,
                           action="TURN_ON", feedback=3))
    now = time.monotonic()
    junction.press(0, "CLICK_SINGLE")
    junction.tick(now)
    assert 0 in junction.get_state()["waiting"]
    phases = {leds.render(0, now + dt) for dt in (0.0, 0.3, 0.6, 0.9)}
    assert 1 < len(phases)
    assert (0, 64, 0) in phases
    junction.confirm(0, True)
    assert junction.get_state()["led_confirmed"][0]
    assert 0 not in junction.get_state()["waiting"]
    assert (0, 64, 0) == leds.render(0, now + 61.0)


def test_junction_led_param_selects_palette_event():
    """PULSE param < LED_MAX triggers that palette event (RUN_ONCE)."""
    from hil.products.touch_switch.panel_leds import PanelLeds

    junction = Junction()
    leds = PanelLeds(groups=1)
    leds.set_color(4, 255, 0, 0)
    leds.configure_event(4, "PULSE", 0.5)
    junction.attach("led", 0, leds)
    junction.add_rule(Rule(source=0, event="CLICK_LONG",
                           target_kind="led", target_id=0,
                           action="PULSE", param=4))
    junction.press(0, "CLICK_LONG")
    junction.tick(100.0)
    assert (64, 0, 0) == leds.render(0, 100.1)
    junction.tick(100.6)
    assert leds.render(0, 100.7) != (64, 0, 0)


def test_panel_leds_palette_from_registers():
    """Palette triplets load from page-0 registers (toolbox-editable)."""
    from hil.products.touch_switch.panel_leds import PanelLeds

    from hil.products.touch_switch.hardware_map import TouchSwitch2BTNMap

    leds = PanelLeds(groups=2)
    assert "#0000FF" == leds.get_state()["colors"][0]
    store = {(0, 0x30): 10, (0, 0x31): 20, (0, 0x32): 30}
    panel = type("P", (), {"store": store, "leds": leds})()
    TouchSwitch2BTNMap().palette_sync(panel)
    assert "#0A141E" == leds.get_state()["colors"][0]
    assert (2, 5, 7) == leds.render(0)
