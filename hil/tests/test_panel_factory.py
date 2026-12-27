"""Factory test mode: entry gate, self-test sequence, timeout, isolation."""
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
    """Booted 2BTN panel with captured outbound frames."""
    from hil.profiles.touch_switch import schema as RS
    store = Store(tmp_path / "panel.json", device="test", schema=RS.SCHEMA)
    channel = f"factory-{abs(hash(str(tmp_path))) % 1000000}"
    node = VirtualNode(interface="virtual", channel=channel,
                       nickname=0x10, store=store)
    leds = PanelLeds(groups=2)
    relays = {0: Relay(index=0), 1: Relay(index=1)}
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
    # Short multi-click window (100 ms): the factory sequence uses short
    # 200 ms presses so the deferred Button2 click reports on release poll.
    node.write_reg(0, 0x13, 10)
    sent = []
    node._send = lambda cls, typ, data, **k: sent.append(
        (cls, typ, list(data), k.get("prio", 3))) or True
    return node, store, panel, sent


def _click(panel, btn_id, at):
    """One short physical click on a panel key."""
    panel.press(btn_id, at)
    panel.release(btn_id, at + 0.2)
    panel.poll(at + 0.3)


def test_factory_entry_gate_arm_window_and_magic(tmp_path):
    """0x55 arms, 0xAA enters within 5 s; wrong/expired sequences stay idle."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        panel.tick(100.0)
        node.write_reg(0, 0x0F, 0x55)
        assert 0x55 == store.read(0, 0x0F)
        assert not panel.factory.active
        node.write_reg(0, 0x0F, 0xAA)
        assert 0xAA == store.read(0, 0x0F)
        assert panel.factory.active
        assert panel.factory.STEP_LED_RED == panel.factory.step
        assert 1 == store.read(0, 0x0E)
        panel.factory.exit(100000)
        panel._sync_factory_regs()
        assert 0 == store.read(0, 0x0F)
        assert 0 == store.read(0, 0x0E)
        panel.tick(101.0)
        node.write_reg(0, 0x0F, 0x55)
        panel.tick(106.001)                    # window 5.001 s: expired
        node.write_reg(0, 0x0F, 0xAA)
        assert 0 == store.read(0, 0x0F)
        assert not panel.factory.active
        node.write_reg(0, 0x0F, 0x12)          # wrong magic
        assert 0 == store.read(0, 0x0F)
    finally:
        node.stop()


def test_factory_sequence_passes_with_clicks_and_beacons(tmp_path):
    """Full self-test: LEDs, clicks, relays, beacons, EEPROM, temp, exit."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        panel.tick(100.0)
        node.write_reg(0, 0x0F, 0x55)
        node.write_reg(0, 0x0F, 0xAA)
        panel.tick(100.1)
        assert (0xFF, 0x00, 0x00) == panel.leds.colors[6]
        panel.tick(102.1)                      # red done -> green
        assert panel.factory.STEP_LED_GREEN == panel.factory.step
        panel.tick(102.2)
        assert (0x00, 0xFF, 0x00) == panel.leds.colors[6]
        panel.tick(104.3)                      # green -> blue
        assert panel.factory.STEP_LED_BLUE == panel.factory.step
        panel.tick(106.4)                      # blue -> WAIT_BTN1
        assert panel.factory.STEP_WAIT_BTN1 == panel.factory.step
        panel.tick(106.5)
        assert (0xFF, 0xFF, 0xFF) == panel.leds.colors[6]
        assert [6, 0] == panel.leds.get_state()["current"]
        sent.clear()
        _click(panel, 0, 106.6)                # operator confirms BTN1
        assert panel.factory.STEP_WAIT_BTN2 == panel.factory.step
        assert 5 == store.read(0, 0x0E)
        assert [] == sent                      # factory isolates normal TX
        _click(panel, 1, 107.0)                # operator confirms BTN2
        assert panel.factory.STEP_RELAY_TEST == panel.factory.step
        assert 6 == store.read(0, 0x0E)
        panel.tick(107.4)                      # click confirm blink active
        assert not panel.outputs["relay"][0].closed
        panel.tick(108.0)
        assert panel.outputs["relay"][0].closed
        assert panel.outputs["relay"][1].closed
        assert (0xFF, 0xFF, 0x00) == panel.leds.colors[6]
        panel.tick(109.4)                      # 2 s relay click over
        assert not panel.outputs["relay"][0].closed
        assert not panel.outputs["relay"][1].closed
        assert panel.factory.STEP_CAN_BEACON == panel.factory.step
        assert 7 == store.read(0, 0x0E)
        sent.clear()
        for step in range(6):
            panel.tick(109.5 + step)
        beacons = [f for f in sent if 20 == f[0] and 0 == f[1]]
        assert [[0xFA, 7, n] for n in range(6)] == [f[2] for f in beacons]
        assert panel.factory.STEP_EEPROM_TEST == panel.factory.step
        panel.tick(114.6)
        assert panel.factory.STEP_TEMP_TEST == panel.factory.step
        panel.tick(114.7)
        assert True is panel.factory.temp_requested
        panel.tick(116.7)
        assert panel.factory.STEP_DONE_PASS == panel.factory.step
        assert 10 == store.read(0, 0x0E)
        panel.tick(116.8)
        assert (0x00, 0xFF, 0x00) == panel.leds.colors[6]
        panel.tick(160.001)                    # > 60 s timeout exits
        assert not panel.factory.active
        assert panel.factory.STEP_IDLE == panel.factory.step
        assert 0 == store.read(0, 0x0E)
        assert 0 == store.read(0, 0x0F)
        assert (0xE0, 0xFF, 0x00) == panel.leds.colors[6]
        assert [0, 0] == panel.leds.get_state()["base"]
    finally:
        node.stop()


def test_factory_wait_button_timeout_reports_failed_step(tmp_path):
    """Missing BTN1 click fails at step 4; register 0x0E shows 4."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        panel.tick(100.0)
        node.write_reg(0, 0x0F, 0x55)
        node.write_reg(0, 0x0F, 0xAA)
        panel.tick(102.1)
        panel.tick(104.2)
        panel.tick(106.3)
        assert panel.factory.STEP_WAIT_BTN1 == panel.factory.step
        panel.tick(126.3)                      # 20 s operator wait expired
        assert panel.factory.STEP_DONE_FAIL == panel.factory.step
        assert 4 == panel.factory.fail_step
        assert 4 == store.read(0, 0x0E)
        panel.tick(126.4)
        assert (0xFF, 0x00, 0x00) == panel.leds.colors[6]
        panel.tick(160.001)
        assert not panel.factory.active
        assert 0 == store.read(0, 0x0E)
    finally:
        node.stop()


def test_factory_temperature_failure_reports_step_9(tmp_path):
    """Unconfigured temperature sensor fails TEMP_TEST at step 9."""
    node, store, panel, sent = _panel(tmp_path)
    try:
        panel.temperature.configure(None)
        panel.tick(100.0)
        node.write_reg(0, 0x0F, 0x55)
        node.write_reg(0, 0x0F, 0xAA)
        panel.tick(102.1)
        panel.tick(102.2)
        panel.tick(104.3)
        panel.tick(106.4)
        assert panel.factory.STEP_WAIT_BTN1 == panel.factory.step
        _click(panel, 0, 106.6)
        _click(panel, 1, 107.0)
        panel.tick(107.4)
        panel.tick(108.0)
        panel.tick(109.4)
        for step in range(6):
            panel.tick(109.5 + step)
        panel.tick(114.6)
        panel.tick(114.7)
        panel.tick(116.7)
        assert panel.factory.STEP_DONE_FAIL == panel.factory.step
        assert 9 == panel.factory.fail_step
        assert 9 == store.read(0, 0x0E)
    finally:
        node.stop()
