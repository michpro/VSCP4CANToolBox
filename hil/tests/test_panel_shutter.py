"""Panel-local shutter mode (digital twin stage 8).

Mirrors firmware task_vscp.cpp processShutterEvent / startShutterMove /
processShutterTick. Mode A emits CONTROL SHUTTER_UP/DOWN/STOP plus
INFORMATION feedback; Mode B drives the two interlocked relays with the
dead-time phase. Course times, presets and actions are read from the
registers the ToolBox writes.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.products.touch_switch.hardware_map import TouchSwitch2BTNMap  # noqa: E402
from hil.virtual.junction import Junction  # noqa: E402
from hil.virtual.node import VirtualNode  # noqa: E402
from hil.products.touch_switch.panel_leds import PanelLeds  # noqa: E402
from hil.products.touch_switch.panel_node import PanelNode  # noqa: E402
from hil.virtual.relay import Relay  # noqa: E402
from hil.virtual.store import Store  # noqa: E402
from hil.virtual.touch_button import TouchButton  # noqa: E402


def _panel(tmp_path):
    """Builds a 2BTN panel with two relays and a patched TX capture."""
    from hil.profiles.touch_switch import schema as RS

    store = Store(tmp_path / "panel.json", device="test-panel",
                  schema=RS.SCHEMA)
    hardware_map = TouchSwitch2BTNMap()
    for (page, addr), value in hardware_map.defaults().items():
        if store.get((page, addr), None) is None:
            store.write(page, addr, value)
    node = VirtualNode(interface="virtual", channel="shutter-test",
                       bitrate=100000, nickname=0x10, store=store)
    sent = []

    def _capture(cls, typ, data, **_kw):
        sent.append((cls, typ, list(data)))
        return True

    node._send = _capture
    buttons = {0: TouchButton(0), 1: TouchButton(1)}
    junction = Junction()
    leds = PanelLeds(groups=2)
    for idx in (0, 1):
        junction.attach("led", idx, leds)
    relays = {0: Relay(zone=1, subzone=2, index=0),
              1: Relay(zone=1, subzone=2, index=1)}
    panel = PanelNode(node=node, store=store, hardware_map=hardware_map,
                      buttons=buttons, junction=junction,
                      outputs={"relay": relays}, leds=leds)
    panel.config_reload_quiet_s = 0.0
    hardware_map.sync_to_devices(panel)
    return panel, node, store, sent, relays


def _configure_shutter(node, page=1, action=34, out_mode=0,
                       arg_lsb=0, double_action=0, double_arg_lsb=0,
                       ctrl=0x01):
    """Writes a shutter key configuration through the bus path."""
    node.write_reg(0, 0x00, 1)                  # zone
    node.write_reg(0, 0x01, 2)                  # subzone
    node.write_reg(page, 0x00, ctrl)            # control flags
    node.write_reg(page, 0x01, 2)               # BTN_MODE SHUTTER
    node.write_reg(page, 0x02, out_mode)        # OUT_MODE
    on_base = 0x0D
    node.write_reg(page, on_base + 0x0, action)
    node.write_reg(page, on_base + 0x1, 1)      # explicit zone
    node.write_reg(page, on_base + 0x2, 2)      # explicit subzone
    node.write_reg(page, on_base + 0x3, page)   # index byte = button no
    node.write_reg(page, on_base + 0x4, 0)
    node.write_reg(page, on_base + 0x5, arg_lsb)
    node.write_reg(page, on_base + 0x7, 0)      # expected feedback
    node.write_reg(page, 0x1D, double_action)
    node.write_reg(page, 0x1E, 1)
    node.write_reg(page, 0x1F, 2)
    node.write_reg(page, 0x20, page)
    node.write_reg(page, 0x21, 0)
    node.write_reg(page, 0x22, double_arg_lsb)


def _set_course(node, up_ms=400, down_ms=400):
    """Writes the 16-bit course times (page 0 0x51-0x54)."""
    node.write_reg(0, 0x51, (up_ms >> 8) & 0xFF)
    node.write_reg(0, 0x52, up_ms & 0xFF)
    node.write_reg(0, 0x53, (down_ms >> 8) & 0xFF)
    node.write_reg(0, 0x54, down_ms & 0xFF)


def _click(panel, btn_id, t):
    """Physical click through the TouchButton path (waits out click window)."""
    panel.press(btn_id, t)
    panel.release(btn_id, t + 0.05)
    settle = t + panel.buttons[btn_id].double_click_ms / 1000.0 + 0.05
    panel.poll(settle)
    panel.tick(settle)


def _direct(panel, sent, btn_id, gesture, t):
    """Calls the shutter handler directly and records its frames."""
    events = panel.shutter.handle_button(btn_id, gesture, t)
    for evt in events:
        sent.append((evt.vscp_class, evt.vscp_type, list(evt.data)))
    return events


def test_shutter_mode_a_click_starts_stops_and_arrives(tmp_path):
    """Click starts UP, next click stops, third completes to 0 %."""
    panel, node, store, sent, _relays = _panel(tmp_path)
    _configure_shutter(node, action=34, out_mode=0)
    _set_course(node, 2000, 2000)
    node.write_reg(0, 0x13, 10)                 # double-click gap 100 ms
    assert panel.shutter.handles(0)
    assert 2000 == panel.shutter.get_state()["course_up_ms"]
    assert not any(rule.source == 0 and rule.target_kind == "comm"
                   for rule in panel.junction.rules)
    sent.clear()
    _click(panel, 0, 10.0)
    assert (30, 34, [1, 1, 2, 0, 0]) in sent   # CONTROL SHUTTER_UP
    assert (20, 59, [1, 1, 2, 0, 0]) in sent   # INFO SHUTTER_UP
    sent.clear()
    _click(panel, 0, 11.2)                     # new chain, still moving
    assert (30, 8, [1, 1, 2, 0, 0]) in sent    # CONTROL STOP
    assert None is panel.shutter.get_state()["buttons"][0]["position"]
    _click(panel, 0, 12.5)
    sent.clear()
    panel.tick(14.7)
    assert (20, 63, [1, 1, 2, 0, 0]) in sent   # INFO SHUTTER_END_TOP
    assert 0 == panel.shutter.get_state()["buttons"][0]["position"]


def test_shutter_preset_homes_unknown_position_first(tmp_path):
    """Unknown position homes UP to 0 %, then moves to the preset."""
    panel, node, store, sent, _relays = _panel(tmp_path)
    _configure_shutter(node, action=39, arg_lsb=2, out_mode=0)
    _set_course(node, 400, 400)
    events = _direct(panel, sent, 0, "CLICK_SINGLE", 0.0)
    assert [30, 20] == [e.vscp_class for e in events]
    assert (30, 34, [1, 1, 2, 0, 0]) in sent   # homing CONTROL UP
    assert (20, 34, [1, 1, 2, 0, 0]) in sent   # INFO BUSY
    state = panel.shutter.get_state()["buttons"][0]
    assert None is state["position"] and True is state["calibrating"]
    sent.clear()
    panel.tick(0.5)                            # homing arrival -> preset move
    assert (30, 35, [1, 1, 2, 0, 100]) in sent  # CONTROL DOWN to preset 2
    assert 0 == panel.shutter.get_state()["buttons"][0]["position"]
    sent.clear()
    panel.tick(1.0)                            # preset move arrival
    assert (30, 8, [1, 1, 2, 0, 0]) in sent
    assert (20, 64, [1, 1, 2, 0, 100]) in sent  # INFO SHUTTER_END_BOTTOM
    assert 100 == panel.shutter.get_state()["buttons"][0]["position"]


def test_shutter_preset_register_change_keeps_position(tmp_path):
    """A register reload updates presets without losing the position."""
    panel, node, store, sent, _relays = _panel(tmp_path)
    _configure_shutter(node, action=39, arg_lsb=2, out_mode=0)
    _set_course(node, 400, 400)
    _direct(panel, sent, 0, "CLICK_SINGLE", 0.0)
    panel.tick(0.5)
    panel.tick(1.0)
    assert 100 == panel.shutter.get_state()["buttons"][0]["position"]
    sent.clear()
    node.write_reg(0, 0x55, 50)                # preset 1 = 50 %
    node.write_reg(1, 0x12, 1)                 # CLICK_SINGLE arg LSB = slot 1
    assert 100 == panel.shutter.get_state()["buttons"][0]["position"]
    events = _direct(panel, sent, 0, "CLICK_SINGLE", 2.0)
    types = [e.vscp_type for e in events]
    assert 34 in types and 59 in types         # CONTROL + INFO SHUTTER_UP
    assert (30, 34, [1, 1, 2, 0, 1]) in sent
    assert (20, 59, [1, 1, 2, 0, 50]) in sent
    sent.clear()
    panel.tick(2.3)                            # 50 % of a 400 ms course = 200 ms
    assert (30, 8, [1, 1, 2, 0, 0]) in sent
    assert (20, 40, [1, 1, 2, 0, 50]) in sent  # INFO LEVEL_CHANGED
    assert 50 == panel.shutter.get_state()["buttons"][0]["position"]


def test_shutter_mode_b_interlocks_relays_and_dead_time(tmp_path):
    """Mode B drives REL_1/REL_2, releases both, then holds dead time."""
    panel, node, store, sent, relays = _panel(tmp_path)
    _configure_shutter(node, action=34, out_mode=4, double_action=35)
    _set_course(node, 400, 400)
    node.write_reg(0, 0x50, 10)                # dead time 10 x 10 ms
    sent.clear()
    _direct(panel, sent, 0, "CLICK_SINGLE", 0.0)
    assert all(30 != cls for cls, _, _ in sent)  # no CONTROL in Mode B
    assert (20, 59, [1, 1, 2, 0, 0]) in sent
    assert True is relays[0].closed and False is relays[1].closed
    sent.clear()
    panel.tick(0.45)                           # arrival at 0 %
    assert False is relays[0].closed and False is relays[1].closed
    assert (20, 63, [1, 1, 2, 0, 0]) in sent
    assert "DEAD_TIME" == panel.shutter.get_state()["phase"]
    events = _direct(panel, sent, 0, "CLICK_DOUBLE", 0.50)
    assert [] == events                        # dead time blocks new move
    assert False is relays[1].closed
    panel.tick(0.60)                           # dead time expired
    assert "IDLE" == panel.shutter.get_state()["phase"]
    sent.clear()
    _direct(panel, sent, 0, "CLICK_DOUBLE", 0.61)
    assert False is relays[0].closed and True is relays[1].closed
    assert (20, 60, [1, 1, 2, 0, 100]) in sent
    sent.clear()
    panel.tick(1.05)
    assert False is relays[0].closed and False is relays[1].closed
    assert (20, 64, [1, 1, 2, 0, 100]) in sent
    assert 100 == panel.shutter.get_state()["buttons"][0]["position"]


def test_shutter_dual_hold_saves_preset(tmp_path):
    """Dual long hold stores the current position in 0x55/0x56."""
    panel, node, store, sent, _relays = _panel(tmp_path)
    _configure_shutter(node, action=34, out_mode=0,
                       double_action=38, double_arg_lsb=40)
    _configure_shutter(node, page=2, action=35, out_mode=0)
    _set_course(node, 400, 400)
    _direct(panel, sent, 0, "CLICK_DOUBLE", 0.0)
    panel.tick(0.5)                            # arrives at MIDDLE 40 %
    assert 40 == panel.shutter.get_state()["buttons"][0]["position"]
    for step in range(10):
        assert [] == panel.shutter.handle_button(
            0, "CLICK_LONG", 1.0 + step * 0.05)
        assert [] == panel.shutter.handle_button(
            1, "CLICK_LONG", 1.02 + step * 0.05)
    events = panel.shutter.handle_button(0, "RELEASED", 2.0)
    assert [] == events
    assert 40 == store.read(0, 0x55)
    assert 40 == panel.shutter.get_state()["presets"][1]


def test_shutter_pair_break_pulses_action_led(tmp_path):
    """Releasing an unanswered pair partner pulses both ACTION LEDs."""
    panel, node, store, sent, _relays = _panel(tmp_path)
    _configure_shutter(node, action=34, out_mode=0)
    _configure_shutter(node, page=2, action=35, out_mode=0)
    _set_course(node, 400, 400)
    panel.shutter.handle_button(0, "CLICK_LONG", 1.0)
    panel.shutter.handle_button(0, "RELEASED", 1.1)
    current = panel.leds.get_state()["current"]
    assert 6 == current[0] and 6 == current[1]
    panel.tick(2.0)
    assert 6 != panel.leds.get_state()["current"][0]


def test_two_button_panel_one_shutter_mode_a_other_normal_button(tmp_path):
    """Mode A can own one button while the other stays a normal relay/TX key."""
    panel, node, store, sent, relays = _panel(tmp_path)
    for idx, relay in relays.items():
        panel.junction.attach("relay", idx, relay)
    _configure_shutter(node, page=1, action=34, out_mode=0)
    _set_course(node, 0, 0)                     # pure Mode A: no course timer
    # Page 2 stays a normal SMART_TOGGLE key driving its own relay + TX rule.
    node.write_reg(2, 0x00, 0x01)               # enable
    node.write_reg(2, 0x01, 0x00)               # BTN_MODE SMART_TOGGLE
    node.write_reg(2, 0x02, 2)                  # OUT_MODE TOGGLE -> REL_2
    assert panel.shutter.handles(0)
    assert not panel.shutter.handles(1)
    assert not panel.dimmer.handles(0)
    assert not panel.dimmer.handles(1)
    sent.clear()
    _click(panel, 1, 10.0)                      # normal button 2
    assert True is relays[1].closed and False is relays[0].closed
    assert any(30 == cls and 5 == typ for cls, typ, _ in sent)  # TURN_ON TX
    assert not any(30 == cls and 34 == typ for cls, typ, _ in sent)
    sent.clear()
    _click(panel, 0, 20.0)                      # shutter button 1 (Mode A)
    assert (30, 34, [1, 1, 2, 0, 0]) in sent    # CONTROL SHUTTER_UP
    assert (20, 59, [1, 1, 2, 0, 255]) in sent  # INFO SHUTTER_UP, unknown %
    assert True is relays[1].closed and False is relays[0].closed
    # Shutter button's DOUBLE_ON remains a shutter action, not the relay rule.
    sent.clear()
    _configure_shutter(node, page=1, action=34, out_mode=0, double_action=35)
    _set_course(node, 0, 0)
    _direct(panel, sent, 0, "CLICK_DOUBLE", 30.0)
    assert (30, 35, [1, 1, 2, 0, 0]) in sent    # CONTROL SHUTTER_DOWN
    assert (20, 60, [1, 1, 2, 0, 255]) in sent  # INFO SHUTTER_DOWN, unknown %
    assert True is relays[1].closed and False is relays[0].closed


def test_two_button_panel_one_shutter_mode_a_other_dimmer(tmp_path):
    """Mode A on one button and a normal dimmer key on the other coexist."""
    panel, node, store, sent, _relays = _panel(tmp_path)
    _configure_shutter(node, page=1, action=34, out_mode=0)
    _set_course(node, 0, 0)
    hmap = TouchSwitch2BTNMap
    node.write_reg(2, 0x00, 0x01)               # enable
    node.write_reg(2, 0x01, 0x00)               # normal mode
    node.write_reg(2, 0x02, 0x00)               # OUT_MODE DETACHED
    node.write_reg(2, 0x08, 40)                 # saved brightness
    node.write_reg(2, 0x0A, 10)                 # start brightness
    node.write_reg(2, 0x0D, hmap.ACTION_DIM_LAMPS)
    node.write_reg(2, 0x0E, 1)
    node.write_reg(2, 0x0F, 2)
    node.write_reg(2, 0x10, 2)                  # idx
    assert panel.shutter.handles(0) and not panel.shutter.handles(1)
    assert panel.dimmer.handles(1) and not panel.dimmer.handles(0)
    sent.clear()
    _click(panel, 0, 10.0)
    assert (30, 34, [1, 1, 2, 0, 0]) in sent
    assert not any(30 == cls and hmap.ACTION_DIM_LAMPS == typ
                   for cls, typ, _ in sent)
    sent.clear()
    _click(panel, 1, 20.0)
    assert [(30, 20, [40, 1, 2])] == sent
    assert not any(30 == cls and 34 == typ for cls, typ, _ in sent)


def test_mixed_pair_break_pulses_both_led_groups(tmp_path):
    """A solo shutter key's pair-break still pulses the other LED group."""
    panel, node, store, sent, _relays = _panel(tmp_path)
    _configure_shutter(node, page=1, action=34, out_mode=0)
    _set_course(node, 0, 0)
    assert panel.shutter.handles(0) and not panel.shutter.handles(1)
    panel.shutter.handle_button(0, "CLICK_LONG", 1.0)
    panel.shutter.handle_button(0, "RELEASED", 1.1)
    current = panel.leds.get_state()["current"]
    assert 6 == current[0] and 6 == current[1]
    panel.tick(2.0)
    assert 6 != panel.leds.get_state()["current"][0]


def test_shutter_reload_keeps_position_when_key_mode_changes(tmp_path):
    """Toggling a key out of shutter mode reloads config but keeps position."""
    panel, node, store, sent, _relays = _panel(tmp_path)
    _configure_shutter(node, action=39, arg_lsb=2, out_mode=0)
    _set_course(node, 400, 400)
    _direct(panel, sent, 0, "CLICK_SINGLE", 0.0)
    panel.tick(0.5)
    panel.tick(1.0)
    assert 100 == panel.shutter.get_state()["buttons"][0]["position"]
    node.write_reg(1, TouchSwitch2BTNMap.BTN_MODE,
                   TouchSwitch2BTNMap.MODE_SMART_TOGGLE)
    assert not panel.shutter.handles(0)
    assert 100 == panel.shutter.get_state()["buttons"][0]["position"]
    node.write_reg(1, TouchSwitch2BTNMap.BTN_MODE,
                   TouchSwitch2BTNMap.MODE_SHUTTER)
    assert panel.shutter.handles(0)
    assert 100 == panel.shutter.get_state()["buttons"][0]["position"]


def test_shutter_key_still_runs_junction_rules(tmp_path):
    """Firmware processEvent runs relay/LED rules for shutter keys too."""
    panel, node, store, sent, relays = _panel(tmp_path)
    panel.junction.attach("relay", 0, relays[0])
    _configure_shutter(node, action=34, out_mode=2)   # OUT_MODE TOGGLE
    _set_course(node, 0, 0)
    sent.clear()
    _click(panel, 0, 10.0)
    assert True is relays[0].closed
    assert (30, 34, [1, 1, 2, 0, 0]) in sent
    assert panel.leds.ON_SINGLE == panel.leds.get_state()["current"][0]


def test_register_reload_waits_for_shutter_motion(tmp_path):
    """Debounced reload waits until shutter motion stops, then applies."""
    panel, node, store, sent, _relays = _panel(tmp_path)
    _configure_shutter(node, action=34, out_mode=0)
    _set_course(node, 4000, 4000)
    panel.config_reload_quiet_s = 2.0
    _direct(panel, sent, 0, "CLICK_SINGLE", 0.0)
    panel.tick(0.1)
    node.write_reg(0, 0x12, 9)                 # 90 ms debounce pending
    panel.tick(2.5)                            # quiet reached, still moving
    assert 50 == panel.buttons[0].debounce_ms
    panel.tick(4.1)                            # arrival processed this tick
    panel.tick(4.2)                            # motion stopped -> reload
    assert 90 == panel.buttons[0].debounce_ms
