"""Virtual actuator launcher tests (no HW)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import hil  # noqa: F401  (bootstrap)
from hil import vactuator


def test_build_actuator_wires_three_channels(tmp_path):
    """build_actuator seeds the store and wires relay+dimmer+shutter."""
    store = str(tmp_path / "act.json")
    node, named, _store = vactuator.build_actuator(
        "virtual", "act-build", 100000, 0x20, store, 0.0)
    try:
        assert {"relay_0", "dimmer_1", "shutter_2"} == set(named)
        assert 3 == len(node._devices)
        assert 1 == named["relay_0"].zone
        assert 2 == named["relay_0"].subzone
    finally:
        node.stop()


def test_actuator_store_survives_rebuild(tmp_path):
    """Zone edits persist across rebuilds (toolbox-editable config)."""
    store = str(tmp_path / "act.json")
    node, _named, _store = vactuator.build_actuator(
        "virtual", "act-persist", 100000, 0x20, store, 0.0)
    node.stop()
    from hil.virtual.store import Store

    saved = Store(store)
    saved.write(1, 1, 9)
    saved.save()
    node2, named2, _store2 = vactuator.build_actuator(
        "virtual", "act-persist2", 100000, 0x20, store, 0.0)
    try:
        assert 9 == named2["relay_0"].zone
    finally:
        node2.stop()


def test_dimmer_answers_sync_with_level():
    """Dimmer SYNC reports LEVEL_CHANGED with the live level."""
    from hil.virtual.dimmer import Dimmer

    dimmer = Dimmer(zone=1, subzone=2, index=1)
    dimmer.level = 42
    events = dimmer.handle_event(30, 26, 0xFE, [1, 1, 2])
    assert 1 == len(events)
    assert 20 == events[0].vscp_class and 40 == events[0].vscp_type
    assert [42, 1, 2] == events[0].data
    assert [] == dimmer.handle_event(30, 26, 0xFE, [1, 9, 2])
