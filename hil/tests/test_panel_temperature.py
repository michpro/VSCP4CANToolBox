"""Panel temperature manager (firmware task_temperature.cpp mirror)."""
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


def _panel(tmp_path):
    """Booted register-driven 2BTN panel with captured outbound frames."""
    from hil.profiles.touch_switch import schema as RS
    store = Store(tmp_path / "panel.json", device="test", schema=RS.SCHEMA)
    node = VirtualNode(interface="virtual", channel="temp-test",
                       nickname=0x10, store=store)
    panel = PanelNode(node=node, store=store,
                      hardware_map=TouchSwitch2BTNMap(),
                      buttons={0: TouchButton(0), 1: TouchButton(1)},
                      junction=Junction(), outputs={},
                      leds=PanelLeds(groups=2))
    panel.config_reload_quiet_s = 0.0
    panel.boot(announce=False, heartbeat_s=0)
    sent = []
    node._send = lambda cls, typ, data, **k: sent.append(
        (cls, typ, list(data), k.get("prio", 3))) or True
    return node, store, panel, sent


def _measurements(sent):
    return [f for f in sent if 65 == f[0]]


def test_periodic_measurement_payload_and_current_temp_regs(tmp_path):
    """Interval 0x17 counts seconds; payload is the firmware 6-byte form."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(0, 0x17, 1)             # report every second
        panel.set_temperature(25.0)
        zone = store.read(0, 0x00)
        subzone = store.read(0, 0x01)
        panel.tick(100.0)                      # first loop = first second
        reports = _measurements(sent)
        assert 1 == len(reports)
        assert (65, 6, [0x01, zone, subzone, 0x81, 0x0B, 0xA5], 3) == \
            reports[0]
        assert 250 == ((store.read(0, 0x1E) << 8) | store.read(0, 0x1F))
        panel.tick(100.5)                      # not yet a full second
        assert 1 == len(_measurements(sent))
        panel.tick(101.0)                      # second report due
        assert 2 == len(_measurements(sent))
    finally:
        node.stop()


def test_alarm_transition_types_priority_and_hysteresis(tmp_path):
    """Threshold crossing: ALARM (2) / RESET (13) priority 0 + measurement."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        zone = store.read(0, 0x00)
        subzone = store.read(0, 0x01)
        panel.set_temperature(25.0)
        panel.tick(10.0)
        assert [] == [f for f in sent if 1 == f[0]]
        panel.set_temperature(66.0)            # over 65.0 C default
        panel.tick(11.0)                       # next 1 Hz task loop
        alarms = [f for f in sent if 1 == f[0]]
        assert 1 == len(alarms)
        assert (1, 2, [1, zone, subzone], 0) == alarms[0]
        assert 1 == len(_measurements(sent))
        assert panel.alarms.TEMP_HIGH == \
            panel.alarms.get_active() & panel.alarms.TEMP_HIGH
        sent.clear()
        panel.set_temperature(64.0)            # inside 2.0 C hysteresis
        panel.tick(12.0)
        assert [] == [f for f in sent if 1 == f[0]]
        panel.set_temperature(62.0)            # below 63.0 C
        panel.tick(13.0)
        resets = [f for f in sent if 1 == f[0]]
        assert 1 == len(resets)
        assert (1, 13, [0, zone, subzone], 0) == resets[0]
        assert 0 == panel.alarms.get_active() & panel.alarms.TEMP_HIGH
        assert 1 == len(_measurements(sent))
    finally:
        node.stop()


def test_alarm_latch_survives_when_telegram_disabled(tmp_path):
    """Disabling 0x02 bit 2 suppresses the alarm frame, not the latch."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(0, 0x02, 0x33)          # clear bit 2, keep defaults
        panel.set_temperature(70.0)
        panel.tick(20.0)
        assert [] == [f for f in sent if 1 == f[0]]
        assert panel.alarms.TEMP_HIGH == \
            panel.alarms.get_active() & panel.alarms.TEMP_HIGH
        assert panel.temperature.get_state()["alarm"] is True
        node.write_reg(0, 0x02, 0x37)          # re-enable (reload relatches)
        panel.tick(21.0)
        assert 1 == len([f for f in sent if 1 == f[0]])
    finally:
        node.stop()


def test_fahrenheit_formatting_and_threshold(tmp_path):
    """Bit 3 switches 0x1E/0x1F formatting and the alarm compare to F."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        node.write_reg(0, 0x02, 0x3F)          # Fahrenheit + alarm enabled
        panel.set_temperature(25.0)
        value = ((store.read(0, 0x1E) << 8) | store.read(0, 0x1F))
        assert 768 == value                    # 76.8 F
        node.write_reg(0, 0x18, 0x05)          # threshold 1400 = 140.0 F
        node.write_reg(0, 0x19, 0x78)
        panel.set_temperature(59.9)            # 139.82 F, below threshold
        panel.tick(30.0)
        assert [] == [f for f in sent if 1 == f[0]]
        panel.set_temperature(60.0)            # exactly 140.0 F
        panel.tick(31.0)
        alarms = [f for f in sent if 1 == f[0]]
        assert 1 == len(alarms) and 2 == alarms[0][1]
        report = _measurements(sent)[-1]
        assert [0x81, 0x0D, 0x03] == report[2][3:6]  # 3331 = 60.0 C in 0.1 K
    finally:
        node.stop()


def test_measurement_request_latches_until_next_task_loop(tmp_path):
    """CONTROL/24 latches; the 1 Hz loop answers once (coalesced)."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        zone = store.read(0, 0x00)
        subzone = store.read(0, 0x01)
        panel.set_temperature(25.0)
        panel.tick(40.0)                       # boot task loop
        sent.clear()
        node._handle_measurement_request(24, [0, 0xFF, 0xFF])
        node._handle_measurement_request(24, [1, zone, subzone])
        assert [] == _measurements(sent)       # not immediate
        panel.tick(40.5)
        assert [] == _measurements(sent)       # 10 ms loop, not 1 Hz
        panel.tick(41.0)
        assert 1 == len(_measurements(sent))   # coalesced into one report
        sent.clear()
        node._handle_measurement_request(24, [2, 0xFF, 0xFF])
        node._handle_measurement_request(24, [0, (zone + 1) & 0xFF, subzone])
        panel.tick(42.0)
        assert [] == _measurements(sent)
    finally:
        node.stop()


def test_hardware_variant_register_is_2btn(tmp_path):
    """0x09 is firmware-maintained read-only: sync sets variant 1."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        assert TouchSwitch2BTNMap.HW_VARIANT_2BTN == store.read(0, 0x09)
    finally:
        node.stop()
