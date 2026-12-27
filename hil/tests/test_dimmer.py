"""Dimmer ramp and SYNC (stage 8).

Mirrors the firmware dimmer model (task_vscp.cpp processDimmerStep):
a bounded 0-100 ramp toward the target, a LEVEL_CHANGED report per step,
and a precise SYNC answer with the current level.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.dimmer import Dimmer  # noqa: E402


def test_ramp_reaches_target_and_reports():
    dim = Dimmer(ramp_s=1.0, zone=1, subzone=2, index=0)
    t = 10.0
    dim.tick(t)                                  # initialise the clock
    dim.handle_control("TURNON", 0, [])
    events = []
    for step in range(1, 60):
        events += dim.tick(t + step * 0.05)
    assert 100 == dim.level
    assert all(20 == e.vscp_class and 40 == e.vscp_type for e in events)
    assert [100, 1, 2] == list(events[-1].data)


def test_ramp_is_bounded_0_100():
    dim = Dimmer(ramp_s=0.01)                    # very fast ramp
    t = 10.0
    dim.tick(t)
    dim.handle_control("DIM_LAMPS", 0, [150])    # clamped to 100
    assert 100 == dim.target
    dim.handle_control("DIM_LAMPS", 0, [7])
    assert 7 == dim.target


def test_sync_answers_with_the_triple():
    dim = Dimmer(zone=3, subzone=4, index=5)
    dim.level = 42
    evts = dim.handle_event(30, 26, 0x10, [5, 3, 4])
    assert [42, 3, 4] == list(evts[0].data)
    assert [] == dim.handle_event(30, 26, 0x10, [5, 9, 9])   # wrong zone


def test_wildcard_sync_is_answered():
    dim = Dimmer(zone=3, subzone=4, index=5)
    dim.level = 10
    assert 1 == len(dim.handle_event(30, 26, 0x10, [0xFF, 0xFF, 0xFF]))
