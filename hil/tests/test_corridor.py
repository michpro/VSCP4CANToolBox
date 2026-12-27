"""Corridor test: 2 virtual panels x 1 actuator over one bus (no HW)."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import hil  # noqa: F401  (bootstrap)

import can

from hil.products.touch_switch.hardware_map import TouchSwitch2BTNMap
from hil.virtual.junction import Junction
from hil.virtual.node import VirtualNode
from hil.products.touch_switch.panel_leds import PanelLeds
from hil.products.touch_switch.panel_node import PanelNode
from hil.virtual.relay import Relay
from hil.virtual.store import Store
from hil.virtual.touch_button import TouchButton

CHANNEL = "corridor-test"


def _make_panel(nickname: int, path, zone: int = 1,
                subzone: int = 2, with_outputs: bool = True) -> PanelNode:
    """Builds a 2BTN panel bound to the corridor channel."""
    store = Store(str(path), device=f"panel-0x{nickname:02X}")
    store.write(0, 0x00, zone)
    store.write(0, 0x01, subzone)
    # Realistic feedback wiring: the button drives actuator channel 0 and
    # expects INFORMATION ON (3) / OFF (4), so Smart-Toggle state can sync
    # from the actuator's broadcast like the firmware syncToggleStates.
    store.write(1, 0x0D + 3, 0)                # CLICK_ON idx = relay 0
    store.write(1, 0x0D + 1, zone)             # CLICK_ON target zone
    store.write(1, 0x0D + 2, subzone)          # CLICK_ON target subzone
    store.write(1, 0x05 + 3, 0)                # CLICK_OFF idx = relay 0
    store.write(1, 0x05 + 1, zone)             # CLICK_OFF target zone
    store.write(1, 0x05 + 2, subzone)          # CLICK_OFF target subzone
    store.write(1, 0x0D + 7, 3)                # expected feedback ON
    store.write(1, 0x05 + 7, 4)                # expected feedback OFF
    store.save()
    hardware_map = TouchSwitch2BTNMap()
    node = VirtualNode(interface="virtual", channel=CHANNEL,
                       bitrate=100000, nickname=nickname)
    buttons = {idx: TouchButton(button_id=idx) for idx in (0, 1)}
    junction = Junction()
    relays = {idx: Relay(zone=zone, subzone=subzone, index=idx)
              for idx in (0, 1)} if with_outputs else {}
    for idx, relay in relays.items():
        junction.attach("relay", idx, relay)
    leds = PanelLeds(groups=2)
    for idx in (0, 1):
        junction.attach("led", idx, leds)
    junction.handled_types = frozenset()
    node.add_device(junction, channel=0xFF)
    panel = PanelNode(node=node, store=store, hardware_map=hardware_map,
                      buttons=buttons, junction=junction,
                      outputs={"relay": relays} if relays else {}, leds=leds)
    panel.boot(announce=False, heartbeat_s=0)
    return panel


def _make_actuator(nickname: int = 0x20) -> VirtualNode:
    """Builds a relay actuator answering SYNC for (0, 1, 2)."""
    node = VirtualNode(interface="virtual", channel=CHANNEL,
                       bitrate=100000, nickname=nickname)
    node.set_type_names({5: "TURNON", 6: "TURNOFF", 26: "SYNC"})
    node.add_device(Relay(zone=1, subzone=2, index=0), channel=0)
    node.start(announce=False, heartbeat_s=0)
    return node


def _pump(panels, seconds: float = 0.5) -> None:
    """Runs poll+tick on panels for a wall-clock span (bus delivers)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        for panel in panels:
            panel.poll()
            panel.tick()
        time.sleep(0.01)


def test_corridor_boot_sync_sets_leds(tmp_path):
    """Panel boot SYNC gets actuator OFF -> LED renders OFF palette."""
    actuator = _make_actuator()
    panel = _make_panel(0x10, tmp_path / "a.json")
    try:
        _pump([panel], 0.6)
        assert "#0000FF" == panel.leds.get_state()["colors"][0]
        assert (0, 0, 64) == panel.leds.render(0)
    finally:
        panel.stop()
        actuator.stop()


def test_corridor_two_panels_one_actuator(tmp_path):
    """Click on A closes the actuator relay; both LEDs follow via bus."""
    actuator = _make_actuator()
    panel_a = _make_panel(0x10, tmp_path / "a.json", with_outputs=False)
    panel_b = _make_panel(0x11, tmp_path / "b.json", with_outputs=False)
    try:
        _pump([panel_a, panel_b], 0.6)
        assert (0, 0, 64) == panel_a.leds.render(0)
        assert (0, 0, 64) == panel_b.leds.render(0)
        relay = actuator._devices[0]
        assert not relay.closed
        # Click BTN0 on panel A: TURNON on the bus, actuator closes,
        # both panels blink green until the ON feedback confirms.
        panel_a.press(0, 100.0)
        panel_a.release(0, 100.2)
        panel_a.poll(100.3)
        panel_a.tick(100.3)
        _pump([panel_a, panel_b], 0.6)
        assert relay.closed
        base = panel_a._last_now or 100.3
        phases_a = {panel_a.leds.render(0, base + dt)
                    for dt in (0.0, 0.1, 0.2, 0.3, 0.4)}
        assert (0, 64, 0) in phases_a or \
            panel_a.junction.get_state()["waiting"] == []
        phases_b = {panel_b.leds.render(0, base + dt)
                    for dt in (0.0, 0.1, 0.2, 0.3, 0.4)}
        assert panel_b.junction.get_state()["waiting"] == [0] or \
            (0, 64, 0) in phases_b
        # Click BTN0 on panel B: TURNOFF, actuator opens, LEDs to OFF.
        panel_b.press(0, 200.0)
        panel_b.release(0, 200.2)
        panel_b.poll(200.3)
        panel_b.tick(200.3)
        _pump([panel_a, panel_b], 0.6)
        assert not relay.closed
        assert (0, 0, 64) == panel_a.leds.render(0)
        assert (0, 0, 64) == panel_b.leds.render(0)
    finally:
        panel_a.stop()
        panel_b.stop()
        actuator.stop()
