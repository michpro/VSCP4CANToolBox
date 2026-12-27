"""Register-driven behaviour (stage 1/10): the twin follows the store.

A write over the bus must change the twin exactly like a write from the
GUI or the ToolBox: the node and the panel share one store, the store
applies its contract, and the panel re-derives its devices.
"""
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.products.touch_switch.hardware_map import TouchSwitch2BTNMap  # noqa: E402
from hil.virtual.junction import Junction  # noqa: E402
from hil.virtual.node import VirtualNode  # noqa: E402
from hil.products.touch_switch.panel_node import PanelNode  # noqa: E402
from hil.virtual.store import Store  # noqa: E402
from hil.virtual.touch_button import TouchButton  # noqa: E402


def _panel(tmp_path):
    """Panel whose store enforces the MDF contract (like vpanel)."""
    from hil.profiles.touch_switch import schema as RS
    from hil.products.touch_switch.panel_leds import PanelLeds
    store = Store(tmp_path / "panel.json", device="test", schema=RS.SCHEMA)
    node = VirtualNode(interface="virtual", channel="reg-resync",
                       nickname=0x10, store=store)
    leds = PanelLeds(groups=2)
    panel = PanelNode(node=node, store=store, hardware_map=TouchSwitch2BTNMap(),
                      buttons={0: TouchButton(0), 1: TouchButton(1)},
                      junction=Junction(), outputs={}, leds=leds)
    panel.config_reload_quiet_s = 0.0
    panel.boot(announce=False, heartbeat_s=0)
    return node, store, panel


def test_bus_write_reconfigures_the_twin(tmp_path):
    """Disabling a button removes its rules; re-enabling restores them."""
    node, store, panel = _panel(tmp_path)
    try:
        assert 6 == len(panel.junction.rules)
        node.write_reg(1, 0x00, 0x00)          # control flags: all off
        assert 0 == store.read(1, 0x00)
        assert 3 == len(panel.junction.rules)  # only BTN2 left
        node.write_reg(1, 0x00, 0x17)
        assert 23 == store.read(1, 0x00)
        assert True is panel.buttons[0].double_click_en
        assert 7 == len(panel.junction.rules)  # extra double-click LED ack
    finally:
        node.stop()


def test_bus_write_updates_timings(tmp_path):
    """The debounce register feeds the button timing."""
    node, store, panel = _panel(tmp_path)
    try:
        node.write_reg(0, 0x12, 9)             # debounce x10 ms
        assert 90 == panel.buttons[0].debounce_ms
    finally:
        node.stop()


def test_double_click_timing_uses_10ms_units(tmp_path):
    """Double Click Time (0x13) is x10 ms (40 = 400 ms), not x100 ms."""
    node, store, panel = _panel(tmp_path)
    try:
        assert 400 == panel.buttons[0].double_click_ms
        node.write_reg(0, 0x13, 10)
        assert 100 == panel.buttons[0].double_click_ms
    finally:
        node.stop()


def test_palette_register_write_recolors_the_led(tmp_path):
    """A palette register write (bus) recolors the LED immediately."""
    node, store, panel = _panel(tmp_path)
    try:
        panel.leds.set_event(0, panel.leds.ON_SINGLE, 0.0, False)
        node.write_reg(0, 0x33, 0x11)          # Idle ON: red
        node.write_reg(0, 0x34, 0x22)          # Idle ON: green
        node.write_reg(0, 0x35, 0x33)          # Idle ON: blue
        assert (0x11, 0x22, 0x33) == panel.leds.colors[panel.leds.ON_SINGLE]
        assert "#112233" == panel.leds.get_state()["colors"][panel.leds.ON_SINGLE]
    finally:
        node.stop()


def test_standalone_mutes_the_heartbeat(tmp_path):
    """Standalone (0x02 bit 6) starts no heartbeat thread."""
    import hil.virtual.node as node_module
    for control, expected in ((0x00, True), (0x40, False)):
        store = Store(tmp_path / f"hb-{control}.json", device="test")
        store.write(0, 0x02, control)
        node = VirtualNode(interface="virtual", channel="standalone-test",
                           nickname=0x10, store=store)
        node.start(announce=False, heartbeat_s=30.0)
        try:
            assert expected is (node._heartbeat_thread is not None)
        finally:
            node.stop()


def test_day_night_brightness_follows_registers(tmp_path):
    """AUTO_DAY_NIGHT switches the LED brightness on GOOD_NIGHT/MORNING."""
    node, store, panel = _panel(tmp_path)
    try:
        store.write(0, 0x02, 0x10)            # auto day/night
        store.write(0, 0x10, 64)              # day brightness
        store.write(0, 0x11, 10)              # night brightness
        panel.handle_day_night(21)
        assert True is panel.is_night
        assert 10 == panel.leds.brightness
        panel.handle_day_night(17)
        assert False is panel.is_night
        assert 64 == panel.leds.brightness
    finally:
        node.stop()


def test_brightness_write_applies_to_active_mode(tmp_path):
    """Writing active mode brightness updates the LED immediately."""
    node, store, panel = _panel(tmp_path)
    try:
        assert 64 == panel.leds.brightness
        node.write_reg(0, 0x02, 0x37)          # AUTO_DAY_NIGHT on
        node.write_reg(0, 0x10, 0xFF)          # Day Brightness max
        assert 0xFF == panel.leds.brightness
        assert (0, 0, 255) == panel.leds.render(0, 0.0)
        node.write_reg(0, 0x11, 0x70)          # Night Brightness while day
        assert 0xFF == panel.leds.brightness
        panel.handle_day_night(21)
        assert 0x70 == panel.leds.brightness
    finally:
        node.stop()


def test_boot_applies_saved_day_brightness(tmp_path):
    """Device reset applies stored Day Brightness when auto is enabled."""
    from hil.profiles.touch_switch import schema as _schema
    from hil.products.touch_switch.panel_leds import PanelLeds
    from hil.virtual.node import VirtualNode

    store = Store(tmp_path / 'bright-boot.json', device='test',
                  schema=_schema.SCHEMA)
    store.write(0, 0x02, 0x37)
    store.write(0, 0x10, 200)
    store.write(0, 0x11, 20)
    node = VirtualNode(interface='virtual', channel='bright-boot',
                       nickname=0x10, store=store)
    leds = PanelLeds(groups=1)
    panel = PanelNode(node=node, store=store,
                      hardware_map=TouchSwitch2BTNMap(),
                      buttons={}, junction=Junction(), outputs={},
                      leds=leds)
    panel.boot(announce=False, heartbeat_s=0)
    try:
        assert 200 == panel.leds.brightness
    finally:
        panel.stop()


def test_sensor_reports_alarm_with_hysteresis():
    """The alarm transition rides with the measurement event."""
    from hil.virtual.measurement_sensor import MeasurementSensor
    from hil.virtual.temperature_alarm import TemperatureAlarm
    sensor = MeasurementSensor(kind=6, unit=1, index=0, zone=1, subzone=2)
    sensor.alarm = TemperatureAlarm()
    sensor.alarm_threshold = 650        # 65.0 C
    sensor.alarm_hysteresis = 20        # 2.0 C
    sensor.alarm_enabled = True
    t = 10.0
    sensor.set_value(64.0, t)
    first = sensor.tick(t + 0.1)
    assert all(10 == e.vscp_class for e in first)   # no alarm yet
    sensor.set_value(66.0, t + 0.2)
    events = sensor.tick(t + 0.2)
    alarms = [e for e in events if 1 == e.vscp_class]
    assert alarms and 2 == alarms[0].vscp_type and 1 == alarms[0].data[0]
    assert 0 == alarms[0].priority
    sensor.set_value(64.5, t + 0.3)                 # inside hysteresis
    assert not [e for e in sensor.tick(t + 0.3) if 1 == e.vscp_class]
    sensor.set_value(62.0, t + 0.4)                 # below 63.0
    clears = [e for e in sensor.tick(t + 0.4) if 1 == e.vscp_class]
    assert clears and 13 == clears[0].vscp_type and 0 == clears[0].data[0]
    assert 0 == clears[0].priority


def test_invalid_bus_write_is_rejected(tmp_path):
    """A value outside the MDF range never reaches the store."""
    node, store, panel = _panel(tmp_path)
    try:
        store.write(0, 0x13, 40)               # valid start value
        node.write_reg(0, 0x13, 0)             # double click min is 10
        assert 40 == store.read(0, 0x13)
    finally:
        node.stop()


def test_register_write_reload_is_debounced_and_coalesced(tmp_path):
    """A bus write reloads config after 2 s quiet; rapid writes coalesce."""
    node, store, panel = _panel(tmp_path)
    try:
        panel.config_reload_quiet_s = 2.0
        panel.tick(100.0)                      # establishes clock
        node.write_reg(0, 0x12, 9)             # debounce 9 x 10 ms = 90
        assert 50 == panel.buttons[0].debounce_ms
        panel.tick(101.5)                      # 1.5 s < 2 s
        assert 50 == panel.buttons[0].debounce_ms
        node.write_reg(0, 0x12, 8)             # restarts quiet window
        panel.tick(103.0)                      # 1.5 s since last write
        assert 50 == panel.buttons[0].debounce_ms
        panel.tick(103.5)                      # 2.0 s quiet -> reload
        assert 80 == panel.buttons[0].debounce_ms
    finally:
        node.stop()


def test_repeat_flag_persists_and_repeats_with_fallback_interval(tmp_path):
    """Bit 5 is saved, reloaded, and 0x15=0 falls back to Long Click Time."""
    node, store, panel = _panel(tmp_path)
    try:
        panel.config_reload_quiet_s = 2.0
        panel.tick(100.0)                      # establishes clock
        node.write_reg(0, 0x14, 5)             # long click 500 ms
        node.write_reg(1, 0x00, 0x37)          # long click + repeat flag
        # EEPROM writes persist immediately, before the 2 s config reload.
        from hil.profiles.touch_switch import schema as RS
        persisted = Store(tmp_path / "panel.json", device="test",
                          schema=RS.SCHEMA)
        assert 0x37 == persisted.read(1, 0x00)
        assert 5 == persisted.read(0, 0x14)
        assert False is panel.buttons[0].repeat_en
        panel.tick(101.9)                      # 1.9 s < 2 s: not yet applied
        assert False is panel.buttons[0].repeat_en
        panel.tick(102.0)                      # 2.0 s quiet -> reload
        btn = panel.buttons[0]
        assert True is btn.repeat_en
        assert 500 == btn.long_click_ms
        assert 0 == btn.repeat_ms
        btn.press(200.0)
        assert ["PRESSED"] == [g for _, g in btn.poll(200.051)]
        assert ["CLICK_LONG"] == [g for _, g in btn.poll(200.5)]
        assert [] == [g for _, g in btn.poll(200.999)]
        assert ["CLICK_LONG"] == [g for _, g in btn.poll(201.0)]
    finally:
        node.stop()
