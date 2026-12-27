"""Digital twin gap closure: dual info, LEDs, pulse units, toggle, sync, reload."""
import sys
import time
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
    """Booted register-driven 2BTN panel with captured outbound frames."""
    from hil.profiles.touch_switch import schema as RS
    store = Store(tmp_path / "panel.json", device="test", schema=RS.SCHEMA)
    channel = f"gaps-{abs(hash(str(tmp_path))) % 1000000}"
    node = VirtualNode(interface="virtual", channel=channel,
                       nickname=0x10, store=store)
    leds = PanelLeds(groups=2)
    relays = {0: Relay(zone=1, subzone=2, index=0),
              1: Relay(zone=1, subzone=2, index=1)}
    junction = Junction()
    for idx in (0, 1):
        junction.attach("led", idx, leds)
        junction.attach("relay", idx, relays[idx])
    node.add_device(junction, channel=0xFF)
    panel = PanelNode(node=node, store=store,
                      hardware_map=TouchSwitch2BTNMap(),
                      buttons={0: TouchButton(0), 1: TouchButton(1)},
                      junction=junction, outputs={"relay": relays},
                      leds=leds)
    panel.config_reload_quiet_s = 0.0
    panel.boot(announce=False, heartbeat_s=0)
    sent = []
    node._send = lambda cls, typ, data, **k: sent.append(
        (cls, typ, list(data), k.get("prio", 3))) or True
    return node, store, panel, sent


def test_dual_info_generic_and_specific_click(tmp_path):
    """DUAL register emits the firmware INFORMATION telegram forms."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(0, 0x00, 1)
        node.write_reg(0, 0x01, 2)
        node.write_reg(1, 0x13, 1)             # CLICK_ON DUAL = generic
        sent.clear()
        panel.junction.press(0, "CLICK_SINGLE")
        panel.tick(10.0)
        info = [f for f in sent if 20 == f[0]]
        assert [(20, 1, [10, 255, 255, 0, 1], 3)] == info
        node.write_reg(1, 0x13, 2)             # CLICK_ON DUAL = specific
        sent.clear()
        panel.junction.press(0, "CLICK_SINGLE")
        panel.tick(20.0)
        assert (20, 70, [1, 255, 255], 3) in sent
        node.write_reg(1, 0x00, 0x17)          # enable double click
        node.write_reg(1, 0x1E, 1)             # DOUBLE_ON zone
        node.write_reg(1, 0x1F, 2)             # DOUBLE_ON subzone
        node.write_reg(1, 0x20, 1)             # DOUBLE_ON idx
        node.write_reg(1, 0x23, 2)             # DOUBLE_ON DUAL = specific
        sent.clear()
        panel.junction.press(0, "CLICK_DOUBLE")
        panel.tick(30.0)
        assert (20, 71, [1, 1, 2], 3) in sent
        node.write_reg(1, 0x00, 0x1F)          # enable triple click
        node.write_reg(1, 0x2E, 1)             # TRIPLE_ON zone
        node.write_reg(1, 0x2F, 2)             # TRIPLE_ON subzone
        node.write_reg(1, 0x30, 1)             # TRIPLE_ON idx
        node.write_reg(1, 0x33, 2)             # TRIPLE_ON DUAL = specific
        sent.clear()
        panel.junction.press(0, "CLICK_TRIPLE")
        panel.tick(40.0)
        assert (20, 1, [26, 1, 2, 0, 1], 3) in sent
    finally:
        node.stop()


def test_led_palette_mapping_modes_and_ack_pulse(tmp_path):
    """Palette blocks map by EventType; double/triple/long ack pulses 1 s."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(0, 0x3F, 0x11)          # SYS_ACTION block -> ACTION
        node.write_reg(0, 0x40, 0x22)
        node.write_reg(0, 0x41, 0x33)
        node.write_reg(0, 0x42, 0x44)          # CRIT_ERROR block -> ERROR
        node.write_reg(0, 0x43, 0x55)
        node.write_reg(0, 0x44, 0x66)
        assert (0x11, 0x22, 0x33) == panel.hardware_map.palette_read(
            store, TouchSwitch2BTNMap.EVENT_ACTION)
        assert (0x44, 0x55, 0x66) == panel.hardware_map.palette_read(
            store, TouchSwitch2BTNMap.EVENT_ERROR)
        assert (0x11, 0x22, 0x33) == \
            panel.leds.colors[TouchSwitch2BTNMap.EVENT_ACTION]
        assert (0x44, 0x55, 0x66) == \
            panel.leds.colors[TouchSwitch2BTNMap.EVENT_ERROR]
        assert "PULSE" == panel.leds.modes[2]
        assert [1.0, 1.0, 1.0] == panel.leds.on_time_s[2:5]
        assert "STEADY_OFF" == panel.leds.modes[5]
        assert "STEADY_ON" == panel.leds.modes[6]
        node.write_reg(1, 0x00, 0x17)          # enable double click
        panel.junction.press(0, "CLICK_DOUBLE")
        panel.tick(100.0)
        assert 2 == panel.leds.current[0]
        assert (64, 0, 64) == panel.leds.render(0, 100.5)
        panel.tick(101.1)
        assert 0 == panel.leds.current[0]
        assert (0, 0, 64) == panel.leds.render(0, 101.1)
        main = [r for r in panel.junction.rules
                if "led" == r.target_kind and "CLICK_SINGLE" == r.event
                and 0 == r.source][0]
        assert "TOGGLE" == main.action
        node.write_reg(1, 0x01, TouchSwitch2BTNMap.MODE_ALWAYS_OFF)
        main = [r for r in panel.junction.rules
                if "led" == r.target_kind and "CLICK_SINGLE" == r.event
                and 0 == r.source][0]
        assert "TURN_ON" == main.action
    finally:
        node.stop()


def test_relay_pulse_register_uses_100ms_units(tmp_path):
    """OUT_PULSE=5 closes the relay for 0.5 s, not 50 s."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(1, 0x02, TouchSwitch2BTNMap.OUT_PULSE)
        node.write_reg(1, 0x03, 5)
        panel.junction.press(0, "CLICK_SINGLE")
        panel.tick(100.0)
        relay = panel.outputs["relay"][0]
        assert relay.closed
        assert relay._pulse_until is not None
        remaining = relay._pulse_until - time.monotonic()
        assert 0.2 < remaining <= 0.6
        events = relay.tick(relay._pulse_until + 0.01)
        assert not relay.closed
        assert events and 4 == events[0].vscp_type
    finally:
        node.stop()


def test_smart_toggle_per_rule_state_machine(tmp_path):
    """Safe flip, retransmit until ack, then alternate; ALWAYS_OFF stateless."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(0, 0x00, 1)
        node.write_reg(0, 0x01, 2)
        node.write_reg(1, 0x00, 0x13)          # enable + LED feedback
        node.write_reg(1, 0x0E, 1)             # CLICK_ON zone
        node.write_reg(1, 0x0F, 2)             # CLICK_ON subzone
        node.write_reg(1, 0x10, 0)             # CLICK_ON idx
        node.write_reg(1, 0x06, 1)             # CLICK_OFF zone
        node.write_reg(1, 0x07, 2)             # CLICK_OFF subzone
        node.write_reg(1, 0x08, 0)             # CLICK_OFF idx
        node.write_reg(1, 0x14, 3)             # expected ON feedback
        node.write_reg(1, 0x0C, 4)             # expected OFF feedback

        def click(at):
            sent.clear()
            panel.junction.press(0, "CLICK_SINGLE")
            panel.tick(at)
            return [(f[1], f[2]) for f in sent if 30 == f[0]]

        rule = [r for r in panel.junction.rules
                if "comm" == r.target_kind and 0 == r.source][0]
        assert [(5, [0, 1, 2])] == click(100.0)
        assert (True, False) == (rule.toggle_state, rule.network_state)
        assert [(5, [0, 1, 2])] == click(101.0)   # no ack: re-send
        node._handle_event(20, 3, 0x20, [0, 1, 2])
        assert (True, True) == (rule.toggle_state, rule.network_state)
        assert [(6, [0, 1, 2])] == click(102.0)
        assert (False, True) == (rule.toggle_state, rule.network_state)
        node._handle_event(20, 4, 0x20, [0, 1, 2])
        assert (False, False) == (rule.toggle_state, rule.network_state)

        node.write_reg(1, 0x01, TouchSwitch2BTNMap.MODE_ALWAYS_OFF)
        sent.clear()
        panel.junction.press(0, "CLICK_SINGLE")
        panel.tick(110.0)
        panel.junction.press(0, "CLICK_SINGLE")
        panel.tick(111.0)
        frames = [(f[1], f[2]) for f in sent if 30 == f[0]]
        assert [(5, [0, 1, 2]), (5, [0, 1, 2])] == frames

        node.write_reg(1, 0x01, TouchSwitch2BTNMap.MODE_SMART_TOGGLE)
        node.write_reg(1, 0x14, 0)             # no feedback expected
        node.write_reg(1, 0x0C, 0)
        sent.clear()
        panel.junction.press(0, "CLICK_SINGLE")
        panel.tick(120.0)
        panel.junction.press(0, "CLICK_SINGLE")
        panel.tick(121.0)
        frames = [(f[1], f[2]) for f in sent if 30 == f[0]]
        assert [(5, [0, 1, 2]), (6, [0, 1, 2])] == frames
    finally:
        node.stop()


def test_dimmer_smart_toggle_emits_boot_sync(tmp_path):
    """A dimmer key in SMART_TOGGLE mode requests SYNC on boot."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(0, 0x00, 1)
        node.write_reg(0, 0x01, 2)
        node.write_reg(1, 0x00, 0x01)          # enable
        node.write_reg(1, 0x02, 0)             # OUT_MODE detached
        node.write_reg(1, 0x08, 80)            # saved brightness
        node.write_reg(1, 0x0A, 10)            # sweep start
        node.write_reg(1, 0x0D, 20)            # CLICK_ON = DIM_LAMPS
        node.write_reg(1, 0x0E, 1)             # zone explicit
        node.write_reg(1, 0x0F, 2)             # subzone explicit
        node.write_reg(1, 0x10, 1)             # idx
        node.write_reg(1, 0x01, TouchSwitch2BTNMap.MODE_SMART_TOGGLE)
        assert [(1, 1, 2)] == panel.dimmer.boot_sync_triples()
        sent.clear()
        panel._send_boot_sync()
        assert [(30, 26, [1, 1, 2], 3)] == sent
        node.write_reg(1, 0x01, TouchSwitch2BTNMap.MODE_ALWAYS_OFF)
        assert [] == panel.dimmer.boot_sync_triples()
        sent.clear()
        panel._send_boot_sync()
        assert [] == sent
    finally:
        node.stop()


def test_smart_toggle_missing_off_block_suppresses_alternate_frame(tmp_path):
    """ON-only Smart Toggle sends TURN_ON once, then no frame when ON."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(1, 0x00, 0x01)          # enable, no feedback
        node.write_reg(1, 0x05, 0)             # CLICK_OFF type NONE
        node.write_reg(1, 0x0D, 5)             # CLICK_ON type TURN_ON

        def click(at):
            sent.clear()
            panel.junction.press(0, "CLICK_SINGLE")
            panel.tick(at)
            return [(f[1], f[2]) for f in sent if 30 == f[0]]

        assert [(5, [1, 255, 255])] == click(100.0)
        assert [] == click(101.0)
        assert [] == click(102.0)
        assert [] == [f for f in sent if 30 == f[0] and 0 == f[1]]
    finally:
        node.stop()


def test_bus_off_respects_global_error_enable_bits(tmp_path):
    """Global Control bits 0/1 gate bus-off telegrams and error LED."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(0, 0x00, 1)
        node.write_reg(0, 0x01, 2)
        node.write_reg(0, 0x02, 0x00)          # both error enable bits off
        sent.clear()
        node.inject_bus_off(tec=248)
        panel.tick(100.0)
        assert [] == [f for f in sent if 508 == f[0]]
        assert 0 == panel.leds.get_state()["errors"][0]
        assert 248 == store.read(0, 0x06)
        assert 1 == store.read(0, 0x08)
        node.inject_bus_recovery(tec=0)
        panel.tick(100.2)
        assert [] == [f for f in sent if 508 == f[0]]
        assert 0 == panel.leds.get_state()["errors"][0]
    finally:
        node.stop()


def test_extended_page_write_ack_readback_and_page_end_clamp(tmp_path):
    """Type 38 ack returns stored readback, clamps at page end, ignores short."""
    from hil.profiles.touch_switch import schema as RS

    store = Store(tmp_path / "ext-write.json", device="test",
                  schema=RS.SCHEMA)
    store.write(0, 0x13, 40)
    store.write(1, 0xFF, 0xAA)
    node = VirtualNode(interface="virtual", channel="ext-write",
                       nickname=0x20, store=store)
    sent = []
    node._send = lambda cls, typ, data, **k: sent.append(
        (cls, typ, list(data))) or True
    node._handle_protocol(38, [0x20, 0, 0, 0x13, 0])   # below min 10
    assert [(0, 39, [0, 0, 0, 0x13, 40])] == sent
    sent.clear()
    node._handle_protocol(38, [0x20, 0, 1, 0xFF, 0x11, 0x22])
    assert [(0, 39, [0, 0, 1, 0xFF, 0x11])] == sent
    assert 0x11 == store.read(1, 0xFF)
    sent.clear()
    node._handle_protocol(38, [0x20, 0, 0, 0x10])      # no payload byte
    assert [] == sent


def test_extended_page_read_crosses_pages_and_requires_5byte_count(tmp_path):
    """Type 37 read wraps into the next page; count requires exact size 5."""
    store = Store(tmp_path / "ext-read.json", device="test")
    store.write(0, 0xFE, 1)
    store.write(0, 0xFF, 2)
    store.write(1, 0x00, 3)
    store.write(1, 0x01, 4)
    node = VirtualNode(interface="virtual", channel="ext-read",
                       nickname=0x20, store=store)
    sent = []
    node._send = lambda cls, typ, data, **k: sent.append(
        (cls, typ, list(data))) or True
    node._handle_protocol(37, [0x20, 0, 0, 0xFE, 4])
    assert [
        (0, 39, [0, 0, 0, 0xFE, 1, 2]),
        (0, 39, [1, 0, 1, 0, 3, 4]),
    ] == sent
    sent.clear()
    node._handle_protocol(37, [0x20, 0, 0, 0x10, 4, 0])
    assert 1 == len(sent)
    assert [0, 0, 0, 0x10, store.read(0, 0x10)] == sent[0][2]


def test_protocol_read_write_register(tmp_path):
    """READ/WRITE_REGISTER answer with RW_RESPONSE and enforce the contract."""
    from hil.profiles.touch_switch import schema as RS
    store = Store(tmp_path / "proto.json", device="test", schema=RS.SCHEMA)
    store.write(0, 0x02, 0x37)
    store.write(0, 0x12, 5)
    store.write(0, 0x13, 40)
    node = VirtualNode(interface="virtual", channel="proto-rw",
                       nickname=0x20, store=store)
    sent = []
    node._send = lambda cls, typ, data, **k: sent.append(
        (cls, typ, list(data))) or True
    node._handle_protocol(9, [0x20, 0x02])
    assert [(0, 10, [0x02, 0x37])] == sent
    sent.clear()
    node._handle_protocol(9, [0x21, 0x02])          # other node: ignored
    assert [] == sent
    node._handle_protocol(11, [0x20, 0x12, 9])
    assert [(0, 10, [0x12, 9])] == sent
    assert 9 == store.read(0, 0x12)
    sent.clear()
    node._handle_protocol(11, [0x20, 0x13, 0])      # below MDF min 10
    assert [(0, 10, [0x13, 40])] == sent            # echoes stored value


def test_protocol_page_read_write_and_select(tmp_path):
    """PAGE_READ/PAGE_WRITE use the PAGE_SELECT registers like vscp_core."""
    from hil.profiles.touch_switch import schema as RS
    store = Store(tmp_path / "proto.json", device="test", schema=RS.SCHEMA)
    store.write(1, 0x00, 0x13)
    store.write(1, 0x03, 10)
    node = VirtualNode(interface="virtual", channel="proto-page",
                       nickname=0x20, store=store)
    sent = []
    node._send = lambda cls, typ, data, **k: sent.append(
        (cls, typ, list(data))) or True
    node._handle_protocol(11, [0x20, 0x93, 1])      # PAGE_SELECT LSB = 1
    assert [(0, 10, [0x93, 1])] == sent
    sent.clear()
    node._handle_protocol(24, [0x20, 0x00, 8])
    assert 2 == len(sent)
    assert (0, 26, [0] + [store.read(1, i) for i in range(7)]) == sent[0]
    assert (0, 26, [1, store.read(1, 7)]) == sent[1]
    sent.clear()
    node._handle_protocol(25, [0x20, 0x03, 25])
    assert [(0, 26, [0, 25])] == sent
    assert 25 == store.read(1, 0x03)
    node._handle_protocol(11, [0x20, 0x93, 0])      # back to page 0
    assert 0 == ((node._page_select >> 8) << 8 |
                 (node._page_select & 0xFF))


def test_protocol_drop_nickname_and_guid_reset(tmp_path):
    """DROP_NICKNAME and the 4-frame GUID RESET_DEVICE drop to 0xFF."""
    node = VirtualNode(interface="virtual", channel="proto-drop",
                       nickname=0x20)
    sent = []
    node._send = lambda cls, typ, data, **k: sent.append(
        (cls, typ, list(data))) or True
    node._handle_protocol(8, [0x21])                # wrong nickname
    assert 0x20 == node.nickname
    node._handle_protocol(8, [0x20])
    assert 0xFF == node.nickname
    node._handle_protocol(6, [0xFF, 0x22])
    assert 0x22 == node.nickname
    assert [(0, 7, [0x22])] == sent
    node._handle_protocol(12, [0x22, 1, 0, 0, 0, 0, 0, 0])
    assert (0, 14, [0]) == sent[-1]
    node_b = VirtualNode(interface="virtual", channel="proto-guid",
                         nickname=0x20)
    node_b._send = lambda cls, typ, data, **k: True
    for index in range(4):
        frame = [index] + [node_b.guid[15 - 4 * index - i]
                           for i in range(4)]
        node_b._handle_protocol(23, frame)
    assert 0xFF == node_b.nickname


def test_drop_nickname_bit6_restores_panel_defaults(tmp_path):
    """DROP_NICKNAME bit 6 restores app defaults; bit 5 keeps nickname."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(0, 0x00, 7)              # non-default zone
        node.write_reg(0, 0x12, 9)              # non-default debounce
        node._handle_protocol(8, [0x10, 1 << 6])
        assert 0xFF == node.nickname            # dropped
        assert 0 == store.read(0, 0x00)         # factory default
        assert 5 == store.read(0, 0x12)
        assert 1 == store.read(0, 0x05)
        node.nickname = 0x10
        node.write_reg(0, 0x00, 8)
        node._handle_protocol(8, [0x10, (1 << 6) | (1 << 5)])
        assert 0x10 == node.nickname            # reset keeping nickname
        assert 0 == store.read(0, 0x00)
    finally:
        node.stop()


def test_bus_off_monitor_diagnostics_and_telegrams(tmp_path):
    """Bus-off: ENTER/RECOVER telegrams, LED error, diagnostics, standalone."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(0, 0x00, 1)
        node.write_reg(0, 0x01, 2)
        sent.clear()
        node.inject_bus_off(tec=248)
        panel.tick(100.0)
        events = [f for f in sent if 508 == f[0]]
        assert [(508, 37, [0, 1, 2, 0xBA, 0xD0, 0x00, 0x06], 0)] == events
        assert 248 == store.read(0, 0x06)
        assert 0 == store.read(0, 0x07)
        assert 1 == store.read(0, 0x08)
        assert 0 != panel.leds.get_state()["errors"][0]
        assert (25, 16, 5) == panel.leds.render(0, 100.0)
        sent.clear()
        panel.tick(100.1)                       # still off: no new entry
        assert [] == [f for f in sent if 508 == f[0]]
        node.inject_bus_recovery(tec=0)
        panel.tick(100.2)
        events = [f for f in sent if 508 == f[0]]
        assert [(508, 37, [1, 0xFF, 0xFF, 0, 0, 0, 0], 0)] == events
        assert 0 == panel.leds.get_state()["errors"][0]
        assert 1 == store.read(0, 0x08)         # count stays latched
        sent.clear()
        node.inject_bus_off(tec=248)
        panel.tick(101.0)
        assert 2 == panel.bus_off.count
        assert 2 == store.read(0, 0x08)
        node.write_reg(0, 0x02, 0x77)           # standalone bit 6
        sent.clear()
        panel.tick(102.0)
        assert [] == [f for f in sent if 508 == f[0]]
        assert 0 == panel.bus_off.count
        assert 0 == store.read(0, 0x08)
        assert 0 == panel.leds.get_state()["errors"][0]
        node.inject_bus_off(tec=248)
        panel.tick(103.0)
        assert [] == [f for f in sent if 508 == f[0]]
        assert 0 == panel.bus_off.count
    finally:
        node.stop()


def test_bus_off_monitor_trend_gate():
    """Entry needs rising TEC (or no RX ever), recovery needs BOFF clear."""
    from hil.virtual.bus_off_monitor import BusOffMonitor
    monitor = BusOffMonitor()
    assert BusOffMonitor.IDLE == monitor.poll(False, 200)
    monitor.notify_rx()
    assert BusOffMonitor.IDLE == monitor.poll(True, 200)  # flat = history
    assert BusOffMonitor.ENTER == monitor.poll(True, 208)  # +8 fresh
    assert BusOffMonitor.IDLE == monitor.poll(128, 208)
    for _ in range(5):
        monitor.notify_rx()
    assert BusOffMonitor.RECOVER == monitor.poll(False, 208)
    assert 1 == monitor.count


def test_configuration_reload_resyncs_panel_rules(tmp_path):
    """CONFIGURATION RELOAD re-reads the store, rebuilds rules, ACKs."""
    from hil.profiles.touch_switch import schema as RS
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(1, 0x02, TouchSwitch2BTNMap.OUT_TOGGLE)
        store.save()
        relay_rules = [r for r in panel.junction.rules
                       if "relay" == r.target_kind and 0 == r.source]
        assert "TOGGLE" == relay_rules[0].action
        other = Store(store.path, device="test", schema=RS.SCHEMA)
        assert other.write(1, 0x02, TouchSwitch2BTNMap.OUT_PULSE)
        other.save()
        sent.clear()
        node._handle_event(120, 10, 0x20, [1, 0, 0, 0x12, 0x34])
        assert [(120, 11, [0x12, 0x34], 3)] == sent
        assert TouchSwitch2BTNMap.OUT_PULSE == store.read(1, 0x02)
        relay_rules = [r for r in panel.junction.rules
                       if "relay" == r.target_kind and 0 == r.source]
        assert "PULSE" == relay_rules[0].action
    finally:
        node.stop()


def test_raw_wildcard_bytes_on_wire_and_feedback_match(tmp_path):
    """Block 0xFF stays 0xFF on wire; incoming 0xFF is the filter wildcard."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(1, 0x00, 0x13)          # enable + LED feedback
        node.write_reg(1, 0x14, 3)             # CLICK_ON expected feedback ON
        node.write_reg(1, 0x0C, 4)             # CLICK_OFF expected feedback OFF
        node.write_reg(0, 0x00, 1)             # node zone
        node.write_reg(0, 0x01, 2)             # node subzone
        rule = [r for r in panel.junction.rules
                if "comm" == r.target_kind and 0 == r.source][0]
        sent.clear()
        panel.junction.press(0, "CLICK_SINGLE")
        panel.tick(100.0)
        assert [(30, 5, [1, 255, 255], 3)] == [
            f for f in sent if 30 == f[0]]
        assert 0 in panel.leds.get_state()["waiting"]
        # Frame with concrete zone/subzone does not match raw rule 0xFF.
        node._handle_event(20, 3, 0x20, [1, 1, 2])
        assert False is rule.network_state
        assert 0 in panel.leds.get_state()["waiting"]
        # An incoming 0xFF zone/subzone is the wildcard that matches.
        node._handle_event(20, 3, 0x20, [255, 255, 255])
        assert True is rule.network_state and True is rule.toggle_state
        assert [] == panel.leds.get_state()["waiting"]
    finally:
        node.stop()
