"""Modes (stage 6): day/night and standalone from the global control byte.

Mirrors firmware task_vscp.cpp:
- handleDayNightMode: INFORMATION GOOD_MORNING / GOOD_NIGHT sets the night
  flag; with AUTO_DAY_NIGHT (0x02 bit 4) the LED brightness follows the
  day/night brightness registers,
- refreshStandaloneMode: STANDALONE (0x02 bit 6) is cached from the control
  byte on boot and on every config reload.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.node import VirtualNode  # noqa: E402
from hil.products.touch_switch.panel_leds import PanelLeds  # noqa: E402
from hil.products.touch_switch.panel_node import PanelNode  # noqa: E402
from hil.virtual.store import Store  # noqa: E402

# INFORMATION report types (VSCP class 20)
GOOD_MORNING = 17
GOOD_NIGHT = 21


def _panel(tmp_path):
    node = VirtualNode(interface="virtual", channel="mode-test",
                       bitrate=100000, nickname=0x10)
    store = Store(tmp_path / "mode.json", device="mode")
    leds = PanelLeds(groups=1)
    panel = PanelNode(node=node, store=store, hardware_map=None,
                      buttons={}, junction=_junction(leds), outputs={},
                      leds=leds)
    return panel


def _junction(leds):
    from hil.virtual.junction import Junction
    junction = Junction()
    junction.attach("led", 0, leds)
    return junction


def test_good_morning_and_night_set_the_flag(tmp_path):
    panel = _panel(tmp_path)
    try:
        panel.handle_day_night(GOOD_NIGHT)
        assert True is panel.is_night
        panel.handle_day_night(GOOD_MORNING)
        assert False is panel.is_night
    finally:
        panel.node.stop()


def test_auto_day_night_sets_brightness(tmp_path):
    panel = _panel(tmp_path)
    try:
        panel.store.write(0, 0x02, 0x10)          # AUTO_DAY_NIGHT only
        panel.store.write(0, 0x10, 64)            # day brightness
        panel.store.write(0, 0x11, 10)            # night brightness
        panel.handle_day_night(GOOD_NIGHT)
        assert 10 == panel.leds.brightness
        panel.handle_day_night(GOOD_MORNING)
        assert 64 == panel.leds.brightness
    finally:
        panel.node.stop()


def test_no_auto_keeps_brightness(tmp_path):
    panel = _panel(tmp_path)
    try:
        panel.store.write(0, 0x02, 0x00)
        panel.store.write(0, 0x10, 64)
        panel.store.write(0, 0x11, 10)
        before = panel.leds.brightness
        panel.handle_day_night(GOOD_NIGHT)
        assert before == panel.leds.brightness
        assert True is panel.is_night
    finally:
        panel.node.stop()


def test_standalone_cached_from_control_byte(tmp_path):
    panel = _panel(tmp_path)
    try:
        panel.store.write(0, 0x02, 0x40)          # STANDALONE bit 6
        assert True is panel.refresh_standalone_mode()
        panel.store.write(0, 0x02, 0x00)
        assert False is panel.refresh_standalone_mode()
    finally:
        panel.node.stop()


def test_bus_good_night_frame_changes_mode_and_brightness(tmp_path):
    """INFORMATION GOOD_MORNING/NIGHT over the bus drives handleDayNightMode."""
    panel = _panel(tmp_path)
    try:
        panel.store.write(0, 0x02, 0x10)
        panel.store.write(0, 0x10, 64)
        panel.store.write(0, 0x11, 10)
        panel.node._handle_event(20, GOOD_NIGHT, 0x20, [0, 0, 0])
        assert True is panel.is_night
        assert 10 == panel.leds.brightness
        panel.node._handle_event(20, GOOD_MORNING, 0x20, [0, 0, 0])
        assert False is panel.is_night
        assert 64 == panel.leds.brightness
    finally:
        panel.node.stop()


def test_shutter_info_types_do_not_change_day_night(tmp_path):
    """Shutter LEFT/RIGHT (61/62) are not GOOD_MORNING/NIGHT (17/21)."""
    panel = _panel(tmp_path)
    try:
        panel.node._handle_event(20, 62, 0x20, [0, 0, 0])
        panel.node._handle_event(20, 61, 0x20, [0, 0, 0])
        assert False is panel.is_night
        panel.node._handle_event(20, GOOD_NIGHT, 0x20, [0, 0, 0])
        assert True is panel.is_night
    finally:
        panel.node.stop()


def test_brightness_write_does_not_reload_devices(tmp_path):
    """Writing day/night brightness stores the value without a config reload."""
    panel = _panel(tmp_path)
    try:
        panel.node._persistent = panel.store
        panel.node._send = lambda *args, **kwargs: True
        panel.temperature.configure({
            "zone": 0, "subzone": 0, "report_interval": 0,
            "alarm_threshold": 650, "hysteresis": 20,
            "alarm_enabled": True, "is_fahrenheit": False,
        })
        panel.store.write(0, 0x02, 0x10)       # AUTO_DAY_NIGHT
        panel.store.write(0, 0x10, 64)
        panel.store.write(0, 0x11, 10)
        panel.set_temperature(70.0)
        panel.tick(10.0)                       # boot task loop: alarm latches
        assert True is panel.temperature.get_state()["alarm"]
        panel.node.write_reg(0, 0x10, 120)     # brightness register write
        assert 120 == panel.store.read(0, 0x10)
        assert True is panel.temperature.get_state()["alarm"]
        panel.handle_day_night(GOOD_NIGHT)
        assert 10 == panel.leds.brightness     # old night value applies now
        panel.handle_day_night(GOOD_MORNING)
        assert 120 == panel.leds.brightness    # new day value on next event
    finally:
        panel.node.stop()
