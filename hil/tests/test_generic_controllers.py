"""Generic input controllers and ModuleNode composition tests."""
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.actuator_bank import ActuatorBank  # noqa: E402
from hil.virtual.dimmer_controller import DimmerController  # noqa: E402
from hil.virtual.feedback import FeedbackPort  # noqa: E402
from hil.virtual.module_node import ModuleNode  # noqa: E402
from hil.virtual.node import VirtualNode  # noqa: E402
from hil.virtual.shutter_controller import (  # noqa: E402
    SEQUENCE_UP_STOP_DOWN_STOP,
    ShutterController,
)
from hil.virtual.touch_button import TouchButton  # noqa: E402


class RecordingFeedback(FeedbackPort):
    """Semantic feedback recorder (no LED/color knowledge)."""

    def __init__(self) -> None:
        self.confirms: list[tuple[int, bool]] = []
        self.activities: list[tuple[int, float, str, float | None]] = []

    def confirm(self, group: int, on: bool) -> None:
        self.confirms.append((group, on))

    def activity(self, group: int, duration_s: float,
                 kind: str = "long",
                 now: float | None = None) -> None:
        self.activities.append((group, duration_s, kind, now))


def _dimmer_config(btns=(0,), zone=1, subzone=2):
    """Builds a generic dimmer controller configuration."""
    buttons = {}
    for i, btn_id in enumerate(btns):
        buttons[btn_id] = {
            "dimmer": True,
            "page": 1,
            "save_addr": 0x08,
            "eeprom_brightness": 80,
            "start_brightness": 10,
            "expects_feedback": False,
            "expected_fb": 0,
            "expected_fb_off": 0,
            "idx": i + 1,
            "zone": zone,
            "subzone": subzone,
        }
    return {
        "log_dimming": False,
        "repeat_interval_s": 0.05,
        "active_timeout_s": 0.25,
        "buttons": buttons,
    }


def _shutter_button(action=34, mode_b=False, save_page=0, save_addr=0x55,
                    double_action=0, double_lsb=0, idx=0, zone=1,
                    subzone=2, pair=None):
    """Builds one generic shutter button configuration."""
    single = {
        "type": action, "idx": idx, "zone": zone, "subzone": subzone,
        "arg_msb": 0, "arg_lsb": 0,
    }
    double = {
        "type": double_action, "idx": idx, "zone": zone, "subzone": subzone,
        "arg_msb": 0, "arg_lsb": double_lsb,
    }
    cfg = {
        "shutter": True,
        "mode_b": mode_b,
        "page": 1,
        "save_page": save_page,
        "save_addr": save_addr,
        "actions": {"CLICK_SINGLE": single, "CLICK_DOUBLE": double},
        "stop_cfg": single,
    }
    if pair is not None:
        cfg["pair"] = pair
    return cfg


def _shutter_config(buttons, up_ms=400, down_ms=400, dead_ms=0):
    """Builds a generic shutter controller configuration."""
    return {
        "course_up_ms": up_ms,
        "course_down_ms": down_ms,
        "dead_time_ms": dead_ms,
        "presets": {1: 0, 2: 100},
        "buttons": buttons,
    }


def test_dimmer_controller_semantic_feedback_and_store():
    """DimmerController works without PanelNode/PanelLeds/colors."""
    feedback = RecordingFeedback()
    store = {}
    dim = DimmerController(store=store, feedback=feedback,
                           is_night=lambda: False)
    dim.configure(_dimmer_config())
    assert dim.handles(0)
    first = dim.handle_button(0, "CLICK_SINGLE", 100.0)
    assert (30, 20, [80, 1, 2]) == (first[0].vscp_class,
                                    first[0].vscp_type, list(first[0].data))
    second = dim.handle_button(0, "CLICK_SINGLE", 200.0)
    assert [0, 1, 2] == list(second[0].data)
    assert [(0, True), (0, False)] == feedback.confirms
    long_events = dim.handle_button(0, "CLICK_LONG", 300.0)
    assert [80, 1, 2] == list(long_events[0].data)
    stepped = dim.handle_button(0, "CLICK_LONG", 300.1)
    assert [85, 1, 2] == list(stepped[0].data)
    assert ("long" == feedback.activities[-1][2])
    dim.handle_button(0, "RELEASED", 300.2)
    dim.tick(300.6)
    assert 85 == store[(1, 0x08)]


def test_shutter_controller_relay_driver_and_action_feedback():
    """ShutterController Mode B uses relay_driver; pair break uses port."""
    feedback = RecordingFeedback()
    relay_calls = []
    shutter = ShutterController(
        store={}, feedback=feedback,
        relay_driver=lambda relay_id, on: relay_calls.append((relay_id, on)))
    shutter.configure(_shutter_config({
        0: _shutter_button(action=34, mode_b=True, save_addr=0x55),
        1: _shutter_button(action=35, mode_b=True, save_addr=0x56),
    }, dead_ms=100))
    events = shutter.handle_button(0, "CLICK_SINGLE", 0.0)
    assert any(59 == event.vscp_type for event in events)
    assert [(1, False), (0, True)] == relay_calls
    arrived = shutter.tick(0.5)
    assert any(63 == event.vscp_type for event in arrived)
    assert [(0, False), (1, False)] == relay_calls[-2:]
    assert "DEAD_TIME" == shutter.get_state()["phase"]
    # Release after one long repeat (unmatched pair) pulses both groups.
    shutter.handle_button(0, "CLICK_LONG", 1.0)
    shutter.handle_button(0, "RELEASED", 1.1)
    kinds = [(group, kind) for group, _, kind, _ in feedback.activities]
    assert [(0, "action"), (1, "action")] == kinds


def test_shutter_controller_saves_preset_to_configured_address():
    """Generic shutter controller uses configured save_page/save_addr."""
    store = {}
    shutter = ShutterController(store=store)
    shutter.configure(_shutter_config({
        0: _shutter_button(action=34, save_page=5, save_addr=0x20,
                           double_action=38, double_lsb=40),
        1: _shutter_button(action=35, save_page=5, save_addr=0x21),
    }))
    shutter.handle_button(0, "CLICK_DOUBLE", 0.0)
    shutter.tick(0.5)
    assert 40 == shutter.get_state()["buttons"][0]["position"]
    for step in range(10):
        shutter.handle_button(0, "CLICK_LONG", 1.0 + step * 0.05)
        shutter.handle_button(1, "CLICK_LONG", 1.02 + step * 0.05)
    shutter.handle_button(0, "RELEASED", 2.0)
    assert 40 == store[(5, 0x20)]
    assert 0x21 not in [addr for page, addr in store if 5 == page]


def test_module_node_eight_inputs_eight_outputs_local_and_bus():
    """8 buttons + 8 dimmer outputs compose without panel/LED classes."""
    feedback = RecordingFeedback()
    controller = DimmerController(store={}, feedback=feedback,
                                  is_night=lambda: False)
    buttons_cfg = {}
    for i in range(8):
        buttons_cfg[i] = {
            "dimmer": True,
            "page": 0,
            "save_addr": 0x08,
            "eeprom_brightness": 10 * (i + 1),
            "start_brightness": 5,
            "expects_feedback": False,
            "expected_fb": 0,
            "expected_fb_off": 0,
            "idx": 1,
            "zone": 1,
            "subzone": 2 + i,
        }
    controller.configure({
        "log_dimming": False,
        "repeat_interval_s": 0.05,
        "active_timeout_s": 0.25,
        "buttons": buttons_cfg,
    })
    bank = ActuatorBank(channels=[
        {"kind": "dimmer", "index": i, "zone": 1, "subzone": 2 + i,
         "ramp_s": 0.0}
        for i in range(8)
    ], max_outputs=8)
    node = VirtualNode(interface="virtual", channel="module-node-test",
                       bitrate=100000, nickname=0x30)
    sent = []

    def _capture(cls, typ, data, **_kw):
        sent.append((cls, typ, list(data)))
        return True

    node._send = _capture

    class Indicator:
        """Minimal custom module LED component."""

        def __init__(self) -> None:
            self.ticks = []

        def tick(self, now: float) -> None:
            self.ticks.append(now)

        def get_state(self) -> dict:
            return {"ticks": len(self.ticks)}

    indicator = Indicator()
    module = ModuleNode(
        node=node,
        buttons={i: TouchButton(i) for i in range(8)},
        controllers=[controller],
        outputs=bank,
        indicator=indicator,
        local_outputs=bank,
    )
    assert 2 == len(node._devices)
    base = time.monotonic() + 1.0
    module.press(3, base)
    module.release(3, base + 0.05)
    module.poll(base + 0.5)
    module.tick(base + 0.5)
    assert 40 == bank.channels[3].target
    assert 40 == bank.channels[3].level
    assert 0 == bank.channels[0].target
    assert (30, 20, [40, 1, 5]) in sent
    assert (20, 40, [40, 1, 5]) in sent
    assert 1 == len(indicator.ticks)
    assert ("buttons" in module.get_state()
            and "controllers" in module.get_state())
    assert [(3, True)] == feedback.confirms


def test_module_node_four_shutters_eight_inputs_eight_outputs():
    """4 shutter channels use 8 logical inputs and 8 physical outputs."""
    bank = ActuatorBank(channels=[
        {"kind": "shutter", "index": k, "zone": 1, "subzone": 2,
         "course_s": 1.0}
        for k in range(4)
    ], max_outputs=8)
    assert 8 == bank.outputs_used
    controllers = []
    for k in range(4):
        controller = ShutterController()
        up_btn, down_btn = 2 * k, 2 * k + 1
        controller.configure(_shutter_config({
            up_btn: _shutter_button(action=34, idx=k, zone=1, subzone=2,
                                    pair=down_btn),
            down_btn: _shutter_button(action=35, idx=k, zone=1, subzone=2,
                                      pair=up_btn),
        }))
        controllers.append(controller)
    node = VirtualNode(interface="virtual", channel="module-shutter-test",
                       bitrate=100000, nickname=0x31)
    sent = []

    def _capture(cls, typ, data, **_kw):
        sent.append((cls, typ, list(data)))
        return True

    node._send = _capture
    module = ModuleNode(
        node=node,
        buttons={i: TouchButton(i) for i in range(8)},
        controllers=controllers,
        outputs=bank,
        local_outputs=bank,
    )
    base = time.monotonic()
    module.press(7, base)
    module.release(7, base + 0.05)
    module.poll(base + 0.5)
    module.tick(base + 0.5)
    assert 100.0 == bank.channels[3].target
    assert 0.0 < bank.channels[3].position < 100.0
    assert all(None is bank.channels[i].target for i in range(3))
    assert (30, 35, [3, 1, 2, 0, 0]) in sent
    module.tick(base + 1.6)
    assert 100.0 == bank.channels[3].position
    assert any(64 == typ and [100, 1, 2] == data
               for cls, typ, data in sent if 20 == cls)


def test_shutter_controller_single_button_up_stop_down_stop_sequence():
    """One-button gate sequence: UP, STOP, DOWN, STOP, then UP again."""
    shutter = ShutterController()
    button = _shutter_button(action=34, idx=0, zone=1, subzone=2)
    button["sequence"] = SEQUENCE_UP_STOP_DOWN_STOP
    shutter.configure(_shutter_config({0: button}))
    first = shutter.handle_button(0, "CLICK_SINGLE", 0.0)
    assert any(30 == e.vscp_class and 34 == e.vscp_type for e in first)
    assert any(20 == e.vscp_class and 59 == e.vscp_type for e in first)
    assert "DOWN" == shutter.get_state()["buttons"][0]["sequence_dir"]
    second = shutter.handle_button(0, "CLICK_SINGLE", 0.1)
    assert any(30 == e.vscp_class and 8 == e.vscp_type for e in second)
    assert "DOWN" == shutter.get_state()["buttons"][0]["sequence_dir"]
    third = shutter.handle_button(0, "CLICK_SINGLE", 0.2)
    assert any(30 == e.vscp_class and 35 == e.vscp_type for e in third)
    assert any(20 == e.vscp_class and 60 == e.vscp_type for e in third)
    assert "UP" == shutter.get_state()["buttons"][0]["sequence_dir"]
    fourth = shutter.handle_button(0, "CLICK_SINGLE", 0.3)
    assert any(30 == e.vscp_class and 8 == e.vscp_type for e in fourth)
    assert "UP" == shutter.get_state()["buttons"][0]["sequence_dir"]
    fifth = shutter.handle_button(0, "CLICK_SINGLE", 0.4)
    assert any(30 == e.vscp_class and 34 == e.vscp_type for e in fifth)
    assert "DOWN" == shutter.get_state()["buttons"][0]["sequence_dir"]
    # The sequence is opt-in: without it the configured UP action repeats.
    plain = ShutterController()
    plain.configure(_shutter_config({
        0: _shutter_button(action=34, idx=0, zone=1, subzone=2),
    }))
    assert any(34 == e.vscp_type
               for e in plain.handle_button(0, "CLICK_SINGLE", 0.0))
    assert any(8 == e.vscp_type
               for e in plain.handle_button(0, "CLICK_SINGLE", 0.1))
    assert any(34 == e.vscp_type
               for e in plain.handle_button(0, "CLICK_SINGLE", 0.2))


def test_shutter_controller_double_click_is_real_double_action():
    """Single-button opposite direction uses the real CLICK_DOUBLE block."""
    shutter = ShutterController()
    shutter.configure(_shutter_config({
        0: _shutter_button(action=34, idx=0, zone=1, subzone=2,
                           double_action=35, double_lsb=0),
    }))
    first = shutter.handle_button(0, "CLICK_SINGLE", 0.0)
    assert any(30 == e.vscp_class and 34 == e.vscp_type for e in first)
    stopped = shutter.handle_button(0, "CLICK_SINGLE", 0.1)
    assert any(30 == e.vscp_class and 8 == e.vscp_type for e in stopped)
    opposite = shutter.handle_button(0, "CLICK_DOUBLE", 0.2)
    assert any(30 == e.vscp_class and 35 == e.vscp_type for e in opposite)
    assert any(20 == e.vscp_class and 60 == e.vscp_type for e in opposite)
    stopped_double = shutter.handle_button(0, "CLICK_DOUBLE", 0.3)
    assert any(30 == e.vscp_class and 8 == e.vscp_type
               for e in stopped_double)
