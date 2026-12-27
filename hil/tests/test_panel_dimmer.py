"""Panel-local dimmer mode (digital twin stage 8).

Mirrors firmware task_vscp.cpp handleDimmerEvent / processDimmerStep /
syncDimmerFromControl. A button whose CLICK_ON block type is DIM_LAMPS
becomes a dimmer key configured through the same registers the ToolBox
writes: saved brightness in the CLICK_OFF IDX byte, sweep start in its
ARG_LSB, feedback expectations from the LED feedback control bit and the
CLICK_ON feedback type, sweep cadence from the click-timing registers.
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
from hil.virtual.store import Store  # noqa: E402
from hil.virtual.touch_button import TouchButton  # noqa: E402
from hil.products.touch_switch.panel_dimmer import DIMMING_CURVE_LOG  # noqa: E402


def _panel(tmp_path):
    """Builds a 2BTN panel from the factory image (no bus started)."""
    from hil.profiles.touch_switch import schema as RS

    store = Store(tmp_path / "panel.json", device="test-panel",
                  schema=RS.SCHEMA)
    hardware_map = TouchSwitch2BTNMap()
    for (page, addr), value in hardware_map.defaults().items():
        if store.get((page, addr), None) is None:
            store.write(page, addr, value)
    node = VirtualNode(interface="virtual", channel="dimmer-test",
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
    panel = PanelNode(node=node, store=store, hardware_map=hardware_map,
                      buttons=buttons, junction=junction, outputs={},
                      leds=leds)
    panel.config_reload_quiet_s = 0.0
    hardware_map.sync_to_devices(panel)
    return panel, node, store, sent


def _configure_dimmer(node, ctrl=0x01, saved=80, start=10,
                      feedback=0, idx=1):
    """Writes the dimmer register setup through the bus path."""
    node.write_reg(0, 0x00, 1)                  # zone
    node.write_reg(0, 0x01, 2)                  # subzone
    node.write_reg(1, 0x00, ctrl)               # control flags
    node.write_reg(1, 0x02, 0)                  # OUT_MODE DETACHED
    node.write_reg(1, 0x08, saved)              # CLICK_OFF IDX = saved %
    node.write_reg(1, 0x0A, start)              # CLICK_OFF ARG_LSB = start
    node.write_reg(1, 0x0D, 20)                 # CLICK_ON type DIM_LAMPS
    node.write_reg(1, 0x0E, 1)                  # explicit zone
    node.write_reg(1, 0x0F, 2)                  # explicit subzone
    node.write_reg(1, 0x10, idx)                # ON block index
    node.write_reg(1, 0x14, feedback)           # ON block expected feedback


def _click(panel, btn_id, t):
    """Single click, then poll/tick past Button2's multi-click window."""
    panel.press(btn_id, t)
    panel.release(btn_id, t + 0.05)
    settle = t + panel.buttons[btn_id].double_click_ms / 1000.0 + 0.05
    panel.poll(settle)
    panel.tick(settle)


def test_dimmer_click_toggles_saved_brightness(tmp_path):
    """CLICK_SINGLE emits DIM_LAMPS saved level, then zero, from registers."""
    panel, node, store, sent = _panel(tmp_path)
    _configure_dimmer(node)
    assert panel.dimmer.handles(0)
    assert not panel.dimmer.handles(1)
    assert not any(rule.source == 0 and rule.target_kind == "comm"
                   for rule in panel.junction.rules)
    sent.clear()
    _click(panel, 0, 100.0)
    assert [(30, 20, [80, 1, 2])] == sent
    assert panel.leds.ON_SINGLE == panel.leds.get_state()["current"][0]
    sent.clear()
    _click(panel, 0, 200.0)
    assert [(30, 20, [0, 1, 2])] == sent
    assert panel.leds.OFF == panel.leds.get_state()["current"][0]


def test_dimmer_feedback_gates_toggle_until_confirmed(tmp_path):
    """With feedback expected, a second click re-sends until sync."""
    panel, node, store, sent = _panel(tmp_path)
    _configure_dimmer(node, ctrl=0x03, feedback=3)
    node.write_reg(1, 0x0C, 4)                  # CLICK_OFF feedback = OFF
    sent.clear()
    _click(panel, 0, 100.0)
    _click(panel, 0, 200.0)
    assert [(30, 20, [80, 1, 2]), (30, 20, [80, 1, 2])] == sent
    state = panel.dimmer.get_state()["buttons"][0]
    assert True is state["toggle"] and False is state["network"]
    node._handle_event(20, 3, 0x20, [1, 1, 2])  # INFORMATION ON confirms
    state = panel.dimmer.get_state()["buttons"][0]
    assert True is state["network"]
    sent.clear()
    _click(panel, 0, 300.0)
    assert [(30, 20, [0, 1, 2])] == sent
    node._handle_event(20, 4, 0x20, [1, 1, 2])  # INFORMATION OFF confirms
    state = panel.dimmer.get_state()["buttons"][0]
    assert False is state["toggle"] and False is state["network"]


def test_dimmer_long_sweep_boundaries_and_night_wake(tmp_path):
    """Sweep steps 5 units, stops at 100, flips on the next hold."""
    panel, node, store, sent = _panel(tmp_path)
    _configure_dimmer(node)
    node.write_reg(0, 0x14, 5)                  # long click 500 ms
    node.write_reg(0, 0x15, 5)                  # repeat 50 ms
    dim = panel.dimmer

    events = dim.handle_button(0, "CLICK_LONG", 100.0)
    assert [80, 1, 2] == events[0].data        # day wake at saved level
    for expected in (85, 90, 95, 100):
        events = dim.handle_button(0, "CLICK_LONG", 100.1)
        assert [expected, 1, 2] == events[0].data
    assert [] == dim.handle_button(0, "CLICK_LONG", 100.2)  # boundary
    assert [] == dim.handle_button(0, "RELEASED", 100.3)
    events = dim.handle_button(0, "CLICK_LONG", 101.0)
    assert [95, 1, 2] == events[0].data        # new hold flips direction

    dim.handle_button(0, "RELEASED", 101.1)
    events = dim.handle_button(0, "CLICK_SINGLE", 102.0)
    assert [0, 1, 2] == events[0].data
    panel.is_night = True
    events = dim.handle_button(0, "CLICK_LONG", 103.0)
    assert [10, 1, 2] == events[0].data        # night wake at start level
    events = dim.handle_button(0, "CLICK_LONG", 103.1)
    assert [15, 1, 2] == events[0].data


def test_dimmer_log_curve_from_control_bit(tmp_path):
    """GLOBAL_CONTROL bit 7 selects the CIE 1931 curve."""
    panel, node, store, sent = _panel(tmp_path)
    _configure_dimmer(node, saved=10, start=10)
    node.write_reg(0, 0x02, 0x80)               # LOG_DIMMING
    assert DIMMING_CURVE_LOG[-1] == 100
    assert list(DIMMING_CURVE_LOG) == sorted(DIMMING_CURVE_LOG)
    dim = panel.dimmer
    events = dim.handle_button(0, "CLICK_LONG", 100.0)
    assert [10, 1, 2] == events[0].data
    events = dim.handle_button(0, "CLICK_LONG", 100.1)
    assert [12, 1, 2] == events[0].data       # curve beats linear 15


def test_dimmer_log_curve_bit_changes_sent_dim_lamps_frames(tmp_path):
    """Bit 7 changes DIM_LAMPS levels sent through the full panel path."""
    def run(subdir, control):
        panel, node, store, sent = _panel(tmp_path / subdir)
        _configure_dimmer(node, ctrl=0x31, saved=10, start=10)
        node.write_reg(0, 0x14, 5)              # long click 500 ms
        node.write_reg(0, 0x15, 5)              # repeat 50 ms
        node.write_reg(0, 0x02, control)        # bit 7 off/on
        sent.clear()
        panel.press(0, 100.0)
        panel.poll(100.051)                     # PRESSED (debounce 50 ms)
        panel.poll(100.5)                       # first LONG at 500 ms
        panel.tick(100.5)
        panel.poll(101.0)                       # next repeat step
        panel.tick(101.0)
        return [data for cls, typ, data in sent
                if (30, 20) == (cls, typ)]

    assert [[10, 1, 2], [15, 1, 2]] == run("linear", 0x37)
    assert [[10, 1, 2], [12, 1, 2]] == run("log", 0x80)


def test_dimmer_repeat_flag_uses_long_click_fallback_when_interval_zero(tmp_path):
    """Bit 5 works with 0x15 = 0: Button2 repeats every Long Click Time."""
    panel, node, store, sent = _panel(tmp_path)
    _configure_dimmer(node, ctrl=0x31)          # enabled + long + repeat
    node.write_reg(0, 0x14, 5)                  # long click 500 ms
    sent.clear()
    panel.press(0, 100.0)
    panel.poll(100.051)                         # PRESSED (debounce 50 ms)
    panel.poll(100.5)                           # first LONG at 500 ms
    panel.tick(100.5)
    panel.poll(100.99)                          # not yet one interval later
    panel.tick(100.99)
    panel.poll(101.0)                           # repeat at 1000 ms (500 ms fallback)
    panel.tick(101.0)
    dim_frames = [data for cls, typ, data in sent
                  if (30, 20) == (cls, typ)]
    assert [[80, 1, 2], [85, 1, 2]] == dim_frames


def test_dimmer_autosave_respects_timeout_and_night(tmp_path):
    """The swept level is persisted after the idle timeout (day only)."""
    panel, node, store, sent = _panel(tmp_path)
    _configure_dimmer(node)
    node.write_reg(0, 0x15, 5)                  # 50 ms repeat -> 250 ms idle
    dim = panel.dimmer
    dim.handle_button(0, "CLICK_LONG", 100.0)
    dim.handle_button(0, "CLICK_LONG", 100.1)   # 85 %
    dim.handle_button(0, "RELEASED", 100.2)
    dim.tick(100.3)
    assert 80 == store.read(1, 0x08)
    dim.tick(100.5)
    assert 85 == store.read(1, 0x08)
    assert 85 == dim.get_state()["buttons"][0]["saved"]
    dim.handle_button(0, "CLICK_LONG", 200.0)   # back to 80 %
    dim.handle_button(0, "RELEASED", 200.1)
    panel.is_night = True
    dim.tick(200.5)
    assert 85 == store.read(1, 0x08)


def test_dimmer_incoming_dim_lamps_syncs_state(tmp_path):
    """CONTROL DIM_LAMPS from another node updates level and LED base."""
    panel, node, store, sent = _panel(tmp_path)
    _configure_dimmer(node, ctrl=0x03, feedback=3)
    node._handle_event(30, 20, 0x20, [60, 1, 2])
    state = panel.dimmer.get_state()["buttons"][0]
    assert 60 == state["current"] and 60 == state["confirmed"]
    assert True is state["toggle"] and True is state["network"]
    assert panel.leds.get_state()["base"][0] == panel.leds.ON_SINGLE
    node._handle_event(30, 20, 0x20, [30, 0xFF, 0xFF])
    assert 30 == panel.dimmer.get_state()["buttons"][0]["current"]


def test_dimmer_wildcard_block_bytes_sent_raw(tmp_path):
    """0xFF block zone/subzone goes on the wire as 0xFF, not node zone."""
    panel, node, store, sent = _panel(tmp_path)
    _configure_dimmer(node)
    node.write_reg(1, 0x0E, 0xFF)
    node.write_reg(1, 0x0F, 0xFF)
    sent.clear()
    _click(panel, 0, 100.0)
    assert [(30, 20, [80, 255, 255])] == sent
    # Firmware syncDimmerFromControl: wildcard on the wire matches; a
    # raw rule zone 0xFF is not "any zone" for incoming 1/2.
    node._handle_event(30, 20, 0x20, [60, 1, 2])
    assert 80 == panel.dimmer.get_state()["buttons"][0]["current"]
    node._handle_event(30, 20, 0x20, [60, 255, 255])
    assert 60 == panel.dimmer.get_state()["buttons"][0]["current"]
