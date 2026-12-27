"""Unit tests for virtual devices (no CAN hardware needed)."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import hil  # noqa: F401  (bootstrap)
from hil.virtual.device import Subscription, WILDCARD
from hil.virtual.dimmer import Dimmer
from hil.virtual.shutter import Shutter
from hil.virtual.relay import Relay
from hil.virtual.digital_input import DigitalInput
from hil.virtual.analog_input import AnalogInput
from hil.virtual.onewire import OneWire
from hil.virtual.led_panel import LedPanel
from hil.virtual.builder import build


def test_relay_pulse_expires():
    """TIMED_PULSE_ON closes, tick after expiry re-opens with OFF."""
    relay = Relay(pulse_100ms=1)
    events = relay.handle_control("TIMED_PULSE_ON", 0, [])
    assert 1 == len(events) and 3 == events[0].vscp_type
    assert relay.get_state()["closed"]
    time.sleep(0.25)
    events = relay.tick(time.monotonic())
    assert 1 == len(events) and 4 == events[0].vscp_type
    assert not relay.get_state()["closed"]


def test_digital_input_edges():
    """Rising edge emits ON, falling emits OFF, repeats are silent."""
    sensor = DigitalInput()
    sensor.drive_high()
    sensor.drive_high()
    events = sensor.tick(time.monotonic())
    assert 1 == len(events) and 3 == events[0].vscp_type
    sensor.drive_low()
    events = sensor.tick(time.monotonic())
    assert 1 == len(events) and 4 == events[0].vscp_type


def test_analog_hysteresis_and_poll():
    """First set reports, small drift silent, breach reports."""
    sensor = AnalogInput(kind=6, hysteresis=1.0, poll_interval_s=3600.0)
    now = time.monotonic()
    sensor.set_value(21.5, now)
    assert 1 == len(sensor.tick(now))
    assert [] == sensor.tick(now + 1.0)
    sensor.set_value(21.9, now + 2.0)
    assert [] == sensor.tick(now + 2.0)
    sensor.set_value(22.6, now + 3.0)
    events = sensor.tick(now + 3.0)
    assert 1 == len(events) and 10 == events[0].vscp_class


def test_onewire_convert_reports_all():
    """Convert cycle emits one TEMPERATURE per sensor."""
    bus = OneWire(convert_s=0.0)
    bus.add_sensor((0x28, 0, 0, 0, 0, 0, 0, 1), 21.5)
    bus.add_sensor((0x28, 0, 0, 0, 0, 0, 0, 2), 22.5)
    bus.handle_control("ONEWIRE_CONVERT", 0, [])
    events = bus.tick(time.monotonic() + 0.01)
    assert 2 == len(events)
    assert all(10 == e.vscp_class and 6 == e.vscp_type for e in events)


def test_led_panel_mirrors_relay():
    """Bound LED follows relay state with green color."""
    relay = Relay()
    panel = LedPanel(leds=2)
    panel.bind(0, "lamp", LedPanel.relay_rule)
    relay.handle_control("TURNON", 0, [])
    panel.refresh({"lamp": relay})
    leds = panel.get_state()["leds"]
    assert leds[0]["on"] and "green" == leds[0]["color"]
    assert not leds[1]["on"]


def test_builder_loads_demo():
    """Demo YAML builds 5 named devices without CAN."""
    root = Path(__file__).resolve().parents[1]
    node, named = build(root / "scenarios" / "vnode-demo.yaml")
    assert 5 == len(named)


def test_subscription_triple_and_wildcards():
    """Subscription matches (index, zone, subzone) with 0xFF wildcards."""
    sub = Subscription(vscp_class=20, vscp_type=3, index=0, zone=1,
                       subzone=2)
    assert True is sub.matches(20, 3, 0x20, [0, 1, 2])
    assert False is sub.matches(20, 4, 0x20, [0, 1, 2])
    assert False is sub.matches(20, 3, 0x20, [0, 1, 3])
    assert False is sub.matches(20, 3, 0x20, [1, 1, 2])
    assert False is sub.matches(30, 3, 0x20, [0, 1, 2])
    # 0xFF on either side matches (panel matchPayloadField semantics).
    any_zone = Subscription(vscp_class=20, index=0, zone=WILDCARD,
                            subzone=2)
    assert True is any_zone.matches(20, 3, 0x20, [0, 9, 2])
    assert True is any_zone.matches(20, 3, 0x20, [0, 0xFF, 2])
    assert False is any_zone.matches(20, 3, 0x20, [0, 9])
    # Custom offsets for MEASUREMENT-style layouts.
    meas = Subscription(vscp_class=10, vscp_type=6, index=3,
                        index_offset=5)
    assert True is meas.matches(10, 6, 0x20, [0, 0, 0, 0, 0, 3])
    assert False is meas.matches(10, 6, 0x20, [0, 0, 0, 0, 0, 4])


def test_subscription_oaddr_pins_sender():
    """oaddr=None serves any sender; set pins one node (CHECK_OADDR)."""
    open_sub = Subscription(vscp_class=20, index=0, zone=1, subzone=2)
    assert True is open_sub.matches(20, 3, 0x20, [0, 1, 2])
    assert True is open_sub.matches(20, 3, 0x21, [0, 1, 2])
    pinned = Subscription(vscp_class=20, index=0, zone=1, subzone=2,
                          oaddr=0x20)
    assert True is pinned.matches(20, 3, 0x20, [0, 1, 2])
    assert False is pinned.matches(20, 3, 0x21, [0, 1, 2])


def test_relay_carries_zone_triple_and_answers_sync():
    """Relay emits [index, zone, subzone] and answers CONTROL/SYNC."""
    relay = Relay(zone=1, subzone=2, index=0)
    events = relay.handle_control("TURNON", 0, [])
    assert 1 == len(events)
    assert 20 == events[0].vscp_class and 3 == events[0].vscp_type
    assert [0, 1, 2] == events[0].data
    # SYNC for own triple -> state report; foreign zone -> silence.
    answer = relay.handle_event(30, 26, 0xFE, [0, 1, 2])
    assert 1 == len(answer) and [0, 1, 2] == answer[0].data
    assert [] == relay.handle_event(30, 26, 0xFE, [0, 9, 2])
    assert [] == relay.handle_event(30, 26, 0xFE, [7, 1, 2])
    # Wildcard SYNC serves the triple too (panel boot asks precise, but
    # the path must not crash on broadcast).
    answer = relay.handle_event(30, 26, 0xFE, [0xFF, 1, 2])
    assert 1 == len(answer)


def test_digital_input_follows_bus_on_off():
    """DigitalInput.follow() mirrors remote ON/OFF into edges."""
    from hil.virtual.device import WILDCARD  # noqa: F401 (re-export check)
    sensor = DigitalInput(zone=1, subzone=2, index=5)
    sensor.follow(20, None, index=0, zone=1, subzone=2, oaddr=0x20)
    subs = sensor._subscriptions
    assert 2 == len(subs)
    assert all(20 == sub.vscp_class and 0x20 == sub.oaddr for sub in subs)
    assert {3, 4} == {sub.vscp_type for sub in subs}
    # handle_event() reacts (the node filters by subscription first —
    # here the match is asserted directly on the Subscription).
    assert True is subs[0].matches(20, 3, 0x20, [0, 1, 2])
    assert False is subs[1].matches(20, 4, 0x21, [0, 1, 2])
    sensor.handle_event(20, 3, 0x20, [0, 1, 2])
    events = sensor.tick(0.0)
    assert 1 == len(events) and 3 == events[0].vscp_type
    assert [5, 1, 2] == events[0].data
    sensor.handle_event(20, 4, 0x20, [0, 1, 2])
    events = sensor.tick(0.0)
    assert 1 == len(events) and 4 == events[0].vscp_type


def test_two_nodes_link_through_bus():
    """Relay 0x20 drives input 0x21 over a shared virtual channel."""
    import can

    from hil.virtual.node import VirtualNode

    channel = "link-test"
    out_node = VirtualNode(interface="virtual", channel=channel,
                           bitrate=100000, nickname=0x20)
    out_node.set_type_names({5: "TURNON", 6: "TURNOFF", 26: "SYNC"})
    out_node.add_device(Relay(zone=1, subzone=2, index=0), channel=0)
    in_node = VirtualNode(interface="virtual", channel=channel,
                          bitrate=100000, nickname=0x21)
    sensor = DigitalInput(zone=1, subzone=2, index=5)
    sensor.follow(20, None, index=0, zone=1, subzone=2, oaddr=0x20)
    in_node.add_device(sensor, channel=0)
    out_node.start(announce=False, heartbeat_s=0)
    in_node.start(announce=False, heartbeat_s=0)
    try:
        bus = can.interface.Bus(interface="virtual", channel=channel,
                                bitrate=100000, receive_own_messages=False)
        try:
            sender = 0xFE
            can_id = ((3 << 26) | ((30 & 0x1FF) << 16)
                      | ((5 & 0xFF) << 8) | sender)
            bus.send(can.Message(arbitration_id=can_id, data=bytes([0]),
                                 is_extended_id=True))
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and \
                    not out_node._devices[0].closed:
                time.sleep(0.05)
            assert out_node._devices[0].closed
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and not sensor.level:
                in_node.tick_devices(time.monotonic())
                time.sleep(0.05)
            assert sensor.level
            assert [5, 1, 2] == sensor.tick(time.monotonic())[0].data
        finally:
            bus.shutdown()
    finally:
        out_node.stop()
        in_node.stop()
