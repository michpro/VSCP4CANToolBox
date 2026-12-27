"""Multi-channel generic actuator bank tests (open architecture)."""
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.actuator_bank import ActuatorBank  # noqa: E402
from hil.virtual.builder import build  # noqa: E402
from hil.virtual.dimmer import Dimmer  # noqa: E402
from hil.virtual.shutter import Shutter  # noqa: E402


def test_eight_dimmer_bank_routes_by_zone_and_ticks():
    """8 logical dimmer outputs share one node and address by zone/sub."""
    channels = [
        {"kind": "dimmer", "index": i, "zone": 10 + i, "subzone": 1,
         "ramp_s": 1.0}
        for i in range(8)
    ]
    bank = ActuatorBank(channels=channels, max_outputs=8)
    assert 8 == bank.outputs_used
    assert 8 == len(bank.channels)
    assert "DIM_LAMPS" in bank.handled_types
    base = time.monotonic() + 1.0
    bank.tick(base)
    assert [] == bank.handle_control("DIM_LAMPS", 0, [75, 13, 1])
    dims = bank.channels
    assert 75 == dims[3].target and 0 == dims[2].target
    events = bank.tick(base + 1.0)
    assert 1 == len(events)
    assert (20, 40, [75, 13, 1]) == (
        events[0].vscp_class, events[0].vscp_type,
        list(events[0].data))
    state = bank.get_state()
    assert 8 == state["outputs_used"]
    assert "dimmer" == state["channels"][3]["kind"]


def test_four_shutters_use_eight_physical_outputs():
    """4 shutter channels consume 8 outputs and route by payload index."""
    channels = [
        {"kind": "shutter", "index": i, "zone": 1, "subzone": 2,
         "course_s": 1.0}
        for i in range(4)
    ]
    bank = ActuatorBank(channels=channels, max_outputs=8)
    assert 8 == bank.outputs_used
    assert all(isinstance(dev, Shutter) for dev in bank.channels.values())
    base = time.monotonic() + 1.0
    bank.tick(base)
    assert [] == bank.handle_control("SHUTTER_UP", 2, [2, 1, 2, 0, 0])
    assert 0.0 == bank.channels[2].target
    assert 100.0 == bank.channels[2].position
    assert all(None is bank.channels[i].target for i in (0, 1, 3))
    events = bank.tick(base + 1.0)
    assert 1 == len(events)
    assert 63 == events[0].vscp_type
    assert [0, 1, 2] == list(events[0].data)


def test_mixed_bank_routes_outputs_and_sync():
    """2 shutters + 4 dimmers fit 8 outputs and coexist on one node."""
    channels = [
        {"kind": "shutter", "id": 0, "index": 0, "zone": 1, "subzone": 2,
         "course_s": 4.0},
        {"kind": "shutter", "id": 1, "index": 1, "zone": 1, "subzone": 2,
         "course_s": 4.0},
        {"kind": "dimmer", "id": 2, "index": 2, "zone": 20, "subzone": 1,
         "ramp_s": 1.0},
        {"kind": "dimmer", "id": 3, "index": 3, "zone": 21, "subzone": 1,
         "ramp_s": 1.0},
        {"kind": "dimmer", "id": 4, "index": 4, "zone": 22, "subzone": 1,
         "ramp_s": 1.0},
        {"kind": "dimmer", "id": 5, "index": 5, "zone": 23, "subzone": 1,
         "ramp_s": 1.0},
    ]
    bank = ActuatorBank(channels=channels, max_outputs=8)
    assert 8 == bank.outputs_used
    assert 2 == sum(1 for dev in bank.channels.values()
                    if isinstance(dev, Shutter))
    assert 4 == sum(1 for dev in bank.channels.values()
                    if isinstance(dev, Dimmer))
    bank.handle_control("SHUTTER_DOWN", 1, [1, 1, 2, 0, 0])
    bank.handle_control("SHUTTER_UP", 0, [0, 1, 2, 0, 0])
    bank.handle_control("DIM_LAMPS", 0, [55, 22, 1])
    assert 100 == bank.channels[1].target
    assert 0 == bank.channels[2].target
    assert 55 == bank.channels[4].target
    # SYNC for shutter channel 0 is forwarded to its subscriptions only.
    shutters = bank.handle_event(30, 26, 0x10, [0, 1, 2])
    assert any(63 == event.vscp_type or 64 == event.vscp_type
               for event in shutters)
    assert [] == bank.handle_event(20, 40, 0x20, [10, 99, 99])


def test_max_outputs_and_custom_selector():
    """Output budget is enforced and selector can override routing."""
    specs = [
        {"kind": "shutter", "index": i, "zone": 1, "subzone": 2}
        for i in range(5)
    ]
    try:
        ActuatorBank(channels=specs, max_outputs=8)
        assert False, "5 shutters = 10 outputs must fail max_outputs=8"
    except ValueError as exc:
        assert "output budget" in str(exc)
    seen = []

    def selector(bank, type_name, index, data):
        seen.append((type_name, index, list(data)))
        return 1

    bank = ActuatorBank(
        channels=[
            {"kind": "dimmer", "id": 0, "zone": 1, "subzone": 1},
            {"kind": "dimmer", "id": 1, "zone": 1, "subzone": 1},
        ],
        selector=selector)
    bank.handle_control("DIM_LAMPS", 0, [40, 1, 1])
    assert 0 == bank.channels[0].target
    assert 40 == bank.channels[1].target
    assert [("DIM_LAMPS", 0, [40, 1, 1])] == seen


def test_builder_constructs_bank_from_yaml(tmp_path):
    """YAML composition can declare a multi-channel actuator bank."""
    spec = tmp_path / "module.yaml"
    spec.write_text(
        "nickname: 0x30\n"
        "channel: builder-bank-test\n"
        "devices:\n"
        "  - type: actuator_bank\n"
        "    name: outputs\n"
        "    channels:\n"
        "      - {kind: dimmer, index: 0, zone: 1, subzone: 2}\n"
        "      - {kind: shutter, index: 1, zone: 1, subzone: 2}\n"
        "      - {kind: relay, index: 2, zone: 1, subzone: 2}\n",
        encoding="utf-8")
    node, named = build(spec, interface="virtual", bitrate=100000)
    bank = named["outputs"]
    assert isinstance(bank, ActuatorBank)
    assert 4 == bank.outputs_used
    assert "DIM_LAMPS" in bank.handled_types
    assert "SHUTTER_UP" in bank.handled_types
    assert "TURNON" in bank.handled_types
    assert 1 == len(node._devices)
