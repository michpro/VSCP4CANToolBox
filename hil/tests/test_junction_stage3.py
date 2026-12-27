"""Junction stage 3: confirmed LED state and TX-dropped re-arm.

Mirrors the firmware (src/tasks/task_junction.cpp):
- confirmedLedState decides the next TOGGLE event while a feedback blink
  is pending;
- a dropped TX frame (full queue) re-arms the LED feedback blink instead
  of latching the new state.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.device import Event  # noqa: E402
from hil.virtual.junction import Junction, Rule  # noqa: E402
from hil.products.touch_switch.panel_leds import PanelLeds  # noqa: E402


def _junction():
    """Small junction with one LED group."""
    junction = Junction(feedback_timeout_s=1.0)
    leds = PanelLeds(groups=1)
    junction.attach("led", 0, leds)
    return junction, leds


def test_confirmed_state_drives_toggle():
    """TOGGLE with feedback uses the confirmed state, not the live base."""
    junction, leds = _junction()
    junction.add_rule(Rule(source=0, event="CLICK_SINGLE", target_kind="led",
                          target_id=0, action="TOGGLE", feedback=3))
    junction._led_confirmed[0] = True          # last confirmed ON
    junction.press(0, "CLICK_SINGLE")
    junction.tick(1.0)
    assert leds.get_state()["current"][0] == junction.LED_OFF
    junction._led_confirmed[0] = False         # last confirmed OFF
    junction.press(0, "CLICK_SINGLE")
    junction.tick(2.0)
    assert leds.get_state()["current"][0] == junction.LED_ON_SINGLE


def test_tx_dropped_rearms_the_feedback_blink():
    """A dropped TX frame re-arms the LED blink instead of latching."""
    junction, leds = _junction()
    junction.add_rule(Rule(source=0, event="CLICK_SINGLE", target_kind="led",
                          target_id=0, action="TOGGLE", feedback=3))
    junction._led_confirmed[0] = False
    junction.press(0, "CLICK_SINGLE")
    junction.tick(1.0)
    assert 0 in leds.get_state()["waiting"], "feedback blink armed"
    # The frame was dropped: the blink is re-armed with a fresh window.
    junction.handle_tx_dropped(0, "CLICK_SINGLE", now=1.5)
    assert 0 in leds.get_state()["waiting"]


def test_tx_dropped_ignores_rules_without_feedback():
    """Rules without feedback are unaffected by a TX drop."""
    junction, leds = _junction()
    junction.add_rule(Rule(source=0, event="CLICK_SINGLE", target_kind="led",
                          target_id=0, action="TURN_ON", feedback=0))
    junction.handle_tx_dropped(0, "CLICK_SINGLE", now=1.0)
    assert [] == leds.get_state()["waiting"]


def test_comm_event_carries_its_trigger():
    """COMM events keep their source button/gesture for the TX-drop hook."""
    junction, _ = _junction()
    junction.add_rule(Rule(source=1, event="CLICK_SINGLE", target_kind="comm",
                           target_id=1, action="5"))
    junction.press(1, "CLICK_SINGLE")
    events = junction.tick(1.0)
    assert events and (1, "CLICK_SINGLE") == (events[0].source, events[0].gesture)


def test_node_tx_drop_fault():
    """The tx_drop fault simulates one backpressure drop on the node."""
    from hil.virtual.node import VirtualNode
    node = VirtualNode(interface="virtual", channel="tx-drop-test",
                       bitrate=100000, nickname=0x20)
    node.start(announce=False, heartbeat_s=0)
    try:
        node.tx_drop = (0, "CLICK_SINGLE")
        sent = node._send(30, 5, [0, 1, 2, 0, 0], on_dropped=(0, "CLICK_SINGLE"))
        assert sent is False
        assert [(0, "CLICK_SINGLE")] == node.tx_dropped
        # The fault fires once, the next frame goes out.
        assert node._send(30, 5, [0, 1, 2, 0, 0], on_dropped=(0, "CLICK_SINGLE")) is True
    finally:
        node.stop()


def test_tx_dropped_rearms_confirmed_toggle_target():
    """Dropped TX of an OFF command blinks OFF, not ON, from confirmed state."""
    junction, leds = _junction()
    junction.add_rule(Rule(source=0, event="CLICK_SINGLE", target_kind="led",
                           target_id=0, action="TOGGLE", feedback=3))
    junction._led_confirmed[0] = True
    leds.set_event(0, leds.ON_SINGLE, 0.0, False, 0.0)
    junction.press(0, "CLICK_SINGLE")
    junction.tick(1.0)
    assert leds.get_state()["current"][0] == junction.LED_OFF
    junction.handle_tx_dropped(0, "CLICK_SINGLE", now=1.5)
    assert leds.get_state()["current"][0] == junction.LED_OFF
    assert 0 in leds.get_state()["waiting"]


def test_pulse_with_feedback_uses_feedback_timeout():
    """PULSE action with feedback waits for the feedback timeout window."""
    junction, leds = _junction()
    junction.add_rule(Rule(source=0, event="CLICK_LONG", target_kind="led",
                           target_id=0, action="PULSE", param=4,
                           feedback=3))
    junction.press(0, "CLICK_LONG")
    junction.tick(1.0)
    assert 0 in leds.get_state()["waiting"]
    assert 1.0 == leds._timeout_s[0]


def test_relay_with_feedback_waits_for_matching_confirm():
    """Relay rule with expected feedback applies only after confirm."""
    from hil.virtual.relay import Relay

    junction, _leds = _junction()
    relay = Relay()
    junction.attach("relay", 0, relay)
    junction.add_rule(Rule(source=0, event="CLICK_SINGLE",
                           target_kind="relay", target_id=0,
                           action="TOGGLE", feedback=3))
    junction.press(0, "CLICK_SINGLE")
    junction.tick(1.0)
    assert False is relay.closed
    junction.confirm(0, False)                # opposite state: ignored
    assert False is relay.closed
    junction.confirm(0, True)
    assert True is relay.closed
