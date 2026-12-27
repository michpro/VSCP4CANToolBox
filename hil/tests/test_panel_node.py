"""Virtual panel node tests: click -> junction -> relay -> bus (no GUI)."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import hil  # noqa: F401  (bootstrap)
from hil.products.touch_switch.hardware_map import TouchSwitch2BTNMap
from hil.virtual.junction import Junction
from hil.virtual.node import VirtualNode
from hil.products.touch_switch.panel_leds import PanelLeds
from hil.products.touch_switch.panel_node import PanelNode
from hil.virtual.relay import Relay
from hil.virtual.store import Store
from hil.virtual.touch_button import TouchButton


def _make_panel(tmp_path) -> PanelNode:
    """Builds a 2BTN panel on a virtual channel (no bus start).

    Starts from the factory image (the MDF defaults) and seeds a small test
    wiring, the same idea as the `registers:` section of hil/panels YAML:
    TOGGLE relay on click, TX ON/OFF, LED feedback.
    """
    store = Store(str(tmp_path / "panel.json"), device="test-panel")
    hardware_map = TouchSwitch2BTNMap()
    # Test wiring on top of the factory image (mirrors hil/panels YAML).
    # Only for registers not set yet: a persisted value must survive a
    # restart instead of being overwritten by the wiring.
    wiring = {}
    for page in (1, 2):
        wiring[(page, TouchSwitch2BTNMap.BTN_CTRL)] = 0x17
        wiring[(page, TouchSwitch2BTNMap.OUT_MODE)] = TouchSwitch2BTNMap.OUT_TOGGLE
        wiring[(page, TouchSwitch2BTNMap.OUT_PULSE)] = 10
        off_base, on_base = TouchSwitch2BTNMap.EVT_BLOCKS["CLICK_SINGLE"]
        wiring[(page, on_base + TouchSwitch2BTNMap.EVT_TYPE)] = 5    # TURN_ON
        wiring[(page, on_base + TouchSwitch2BTNMap.EVT_FEEDBACK)] = 3
        wiring[(page, off_base + TouchSwitch2BTNMap.EVT_TYPE)] = 6  # TURN_OFF
    for (page, addr), value in wiring.items():
        if store.get((page, addr), None) is None:
            store.write(page, addr, value)
    node = VirtualNode(interface="virtual", channel="panel-test",
                       bitrate=100000, nickname=0x10)
    buttons = {idx: TouchButton(button_id=idx) for idx in (0, 1)}
    junction = Junction()
    relays = {idx: Relay(zone=1, subzone=2, index=idx) for idx in (0, 1)}
    for idx, relay in relays.items():
        junction.attach("relay", idx, relay)
    leds = PanelLeds(groups=2)
    for idx in (0, 1):
        junction.attach("led", idx, leds)
    panel = PanelNode(node=node, store=store, hardware_map=hardware_map,
                      buttons=buttons, junction=junction,
                      outputs={"relay": relays}, leds=leds)
    panel.boot(announce=False, heartbeat_s=0)
    return panel


def test_panel_boot_seeds_defaults_and_rules(tmp_path):
    """Boot seeds the store and builds relay+comm+LED rules per button."""
    panel = _make_panel(tmp_path)
    try:
        kinds = {(rule.source, rule.event, rule.target_kind)
                 for rule in panel.junction.rules}
        assert (0, "CLICK_SINGLE", "relay") in kinds
        assert (1, "CLICK_SINGLE", "relay") in kinds
        assert (0, "CLICK_SINGLE", "comm") in kinds
        assert (1, "CLICK_SINGLE", "comm") in kinds
        assert (0, "CLICK_SINGLE", "led") in kinds
        assert panel.store.read(0, 0x16) == 100
        assert panel.store.read(0, 0x30) == 0x00
        assert panel.store.read(0, 0x31) == 0x00
        assert panel.store.read(0, 0x32) == 0xFF
    finally:
        panel.stop()


def test_panel_click_toggles_relay_and_emits_bus_event(tmp_path):
    """CLICK_SINGLE closes relay 0 and emits only the configured TX frame."""
    import can

    panel = _make_panel(tmp_path)
    panel.node.start(announce=False, heartbeat_s=0)
    try:
        panel.store.write(1, 0x14, 0)           # no feedback -> immediate relay
        panel.hardware_map.sync_to_devices(panel)
        bus = can.interface.Bus(interface="virtual", channel="panel-test",
                                bitrate=100000, receive_own_messages=False)
        try:
            panel.press(0, 100.0)
            panel.release(0, 100.2)
            panel.poll(100.5)
            panel.tick(100.5)
            assert panel.outputs["relay"][0].closed
            deadline = time.monotonic() + 2.0
            seen = None
            while time.monotonic() < deadline:
                msg = bus.recv(timeout=0.2)
                if msg is None or not msg.is_extended_id:
                    continue
                cls = (msg.arbitration_id >> 16) & 0x1FF
                typ = (msg.arbitration_id >> 8) & 0xFF
                nick = msg.arbitration_id & 0xFF
                if 30 == cls and 5 == typ and 0x10 == nick:
                    seen = list(msg.data)
                    break
            # Raw event-block zone/subzone bytes (0xFF wildcards), 3-byte
            # standard CONTROL payload; the local relay emits no bus frame.
            assert [1, 0xFF, 0xFF] == seen
        finally:
            bus.shutdown()
    finally:
        panel.stop()


def test_panel_register_write_resyncs_out_mode(tmp_path):
    """OUT_REG_MODE=PULSE rebuilds the rule table (bus-editable config)."""
    panel = _make_panel(tmp_path)
    try:
        kinds = {(rule.source, rule.action) for rule in panel.junction.rules
                 if "relay" == rule.target_kind}
        assert (0, "TOGGLE") in kinds
        panel.store.write(1, TouchSwitch2BTNMap.OUT_MODE,
                          TouchSwitch2BTNMap.OUT_PULSE)
        panel.hardware_map.sync_to_devices(panel)
        kinds = {(rule.source, rule.action) for rule in panel.junction.rules
                 if "relay" == rule.target_kind}
        assert (0, "PULSE") in kinds
        assert (0, "TOGGLE") not in kinds
    finally:
        panel.stop()


def test_panel_click_lights_palette_green(tmp_path):
    """CLICK_SINGLE blinks OFF<->ON_SINGLE (feedback=3); phases show green."""
    panel = _make_panel(tmp_path)
    try:
        panel.press(0, 100.0)
        panel.release(0, 100.2)
        panel.poll(100.5)
        panel.tick(100.5)
        phases = {panel.leds.render(0, 100.5 + dt)
                  for dt in (0.0, 0.3, 0.6, 0.9)}
        assert 1 < len(phases)
        assert (0, 64, 0) in phases
    finally:
        panel.stop()


def test_panel_palette_register_recolors_led(tmp_path):
    """Writing 0x33-0x35 recolors ON_SINGLE (toolbox-editable palette)."""
    panel = _make_panel(tmp_path)
    try:
        panel.store.write(0, 0x33, 0x12)
        panel.store.write(0, 0x34, 0x34)
        panel.store.write(0, 0x35, 0x56)
        panel.hardware_map.sync_to_devices(panel)
        assert "#123456" == panel.leds.get_state()["colors"][1]
        panel.press(0, 100.0)
        panel.release(0, 100.2)
        panel.poll(100.5)
        panel.tick(100.5)
        phases = {panel.leds.render(0, 100.5 + dt)
                  for dt in (0.0, 0.3, 0.6, 0.9)}
        assert (4, 13, 21) in phases
    finally:
        panel.stop()


def test_double_click_keeps_relay_on_and_returns_to_green_led(tmp_path):
    """Double click on an ON key pulses its ack, then returns to green ON."""
    panel = _make_panel(tmp_path)
    try:
        # Local LED latch: no network feedback wait on CLICK_ON block.
        panel.store.write(1, 0x14, 0)
        panel.hardware_map.sync_to_devices(panel)
        panel.press(0, 100.0)
        panel.release(0, 100.2)
        panel.poll(100.5)
        panel.tick(100.5)
        assert True is panel.outputs["relay"][0].closed
        assert PanelLeds.ON_SINGLE == panel.leds.base[0]
        assert (0, 64, 0) == panel.leds.render(0, 100.5)
        # Double click: no CLICK_SINGLE may leak from the first press.
        panel.press(0, 110.0)
        panel.release(0, 110.1)
        panel.poll(110.15)
        panel.tick(110.15)
        panel.press(0, 110.25)
        panel.release(0, 110.35)
        panel.poll(110.40)
        panel.tick(110.40)
        assert True is panel.outputs["relay"][0].closed
        assert PanelLeds.ON_SINGLE == panel.leds.base[0]
        # Window closes -> double-click ack pulse on top of the green base.
        panel.poll(110.70)
        panel.tick(110.70)
        assert True is panel.outputs["relay"][0].closed
        assert 2 == panel.leds.current[0]
        assert PanelLeds.ON_SINGLE == panel.leds.base[0]
        assert (0x40, 0, 0x40) == panel.leds.render(0, 110.8)
        # 1 s pulse ends -> relay still closed and LED back to green.
        panel.tick(111.71)
        assert True is panel.outputs["relay"][0].closed
        assert PanelLeds.ON_SINGLE == panel.leds.current[0]
        assert (0, 64, 0) == panel.leds.render(0, 111.71)
    finally:
        panel.stop()


def test_panel_second_boot_keeps_store(tmp_path):
    """Reboot loads the persisted config (registers survive restarts)."""
    first = _make_panel(tmp_path)
    try:
        first.store.write(1, TouchSwitch2BTNMap.OUT_MODE,
                          TouchSwitch2BTNMap.OUT_FOLLOW)
        first.store.save()
    finally:
        first.stop()
    second = _make_panel(tmp_path)
    try:
        # The persisted OUT_MODE survives the restart and drives the rule
        # (the TX block values were seeded by the test wiring, not the default).
        assert TouchSwitch2BTNMap.OUT_FOLLOW == second.store.read(1, TouchSwitch2BTNMap.OUT_MODE)
        kinds = {(rule.source, rule.action) for rule in second.junction.rules}
        assert (0, "TURN_ON") in kinds
    finally:
        second.stop()


def test_panel_feedback_confirms_led_without_manual_junction_attach(tmp_path):
    """PanelNode subscribes its Junction: INFORMATION confirms the LED."""
    panel = _make_panel(tmp_path)
    try:
        panel.press(0, 100.0)
        panel.release(0, 100.2)
        panel.poll(100.5)
        panel.tick(100.5)
        assert 0 in panel.junction.get_state()["waiting"]
        panel.node._handle_event(20, 3, 0x20, [1, 0xFF, 0xFF])
        assert [] == panel.junction.get_state()["waiting"]
        assert PanelLeds.ON_SINGLE == panel.leds.base[0]
        assert True is panel.outputs["relay"][0].closed
    finally:
        panel.stop()


def test_local_relay_waits_for_feedback_before_toggling(tmp_path):
    """Local relay toggle waits for expected feedback, not just the LED."""
    panel = _make_panel(tmp_path)
    try:
        panel.press(0, 100.0)
        panel.release(0, 100.2)
        panel.poll(100.5)
        panel.tick(100.5)
        assert False is panel.outputs["relay"][0].closed
        assert 0 in panel.junction.get_state()["waiting"]
        panel.node._handle_event(20, 3, 0x20, [1, 0xFF, 0xFF])
        assert True is panel.outputs["relay"][0].closed
        assert [] == panel.junction.get_state()["waiting"]
    finally:
        panel.stop()


def test_local_relay_stays_unchanged_when_feedback_times_out(tmp_path):
    """No feedback within timeout: LED falls back to base, relay unchanged."""
    panel = _make_panel(tmp_path)
    try:
        panel.press(0, 100.0)
        panel.release(0, 100.2)
        panel.poll(100.5)
        panel.tick(100.5)
        panel.tick(102.0)                     # > 1 s feedback timeout
        assert False is panel.outputs["relay"][0].closed
        assert [] == panel.junction.get_state()["waiting"]
        assert PanelLeds.OFF == panel.leds.base[0]
        assert PanelLeds.OFF == panel.leds.current[0]
    finally:
        panel.stop()


def test_local_relay_follows_confirmed_toggle_on_and_off(tmp_path):
    """Each click waits for its own confirmation; ON/OFF map to relay state."""
    panel = _make_panel(tmp_path)
    try:
        panel.store.write(1, 0x0C, 4)         # ClickOff expects OFF feedback
        panel.hardware_map.sync_to_devices(panel)
        panel.press(0, 100.0)
        panel.release(0, 100.2)
        panel.poll(100.5)
        panel.tick(100.5)
        panel.node._handle_event(20, 3, 0x20, [1, 0xFF, 0xFF])
        assert True is panel.outputs["relay"][0].closed
        panel.press(0, 110.0)
        panel.release(0, 110.2)
        panel.poll(110.5)
        panel.tick(110.5)
        assert True is panel.outputs["relay"][0].closed
        panel.node._handle_event(20, 4, 0x20, [1, 0xFF, 0xFF])
        assert False is panel.outputs["relay"][0].closed
    finally:
        panel.stop()


def test_triple_click_disabled_on_btn2_produces_no_action(tmp_path):
    """BTN2 ctrl 0x17 (TPL off): triple tap is ignored without SINGLE leak."""
    panel = _make_panel(tmp_path)
    sent: list[tuple[int, int, list[int]]] = []
    panel.node._send = lambda cls, typ, data, **_kw: sent.append(
        (cls, typ, list(data))) or True
    try:
        for press_at in (100.0, 100.15, 100.30):
            panel.press(1, press_at)
            panel.release(1, press_at + 0.05)
            panel.poll(press_at + 0.051)
        panel.poll(100.80)
        panel.tick(100.80)
        assert [] == sent
        assert False is panel.outputs["relay"][1].closed
        assert PanelLeds.OFF == panel.leds.base[1]
        assert [] == panel.junction.get_state()["waiting"]
    finally:
        panel.stop()
