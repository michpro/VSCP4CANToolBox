"""Shutter position FSM (stage 8).

Mirrors the firmware shutter model (task_vscp.cpp processShutterTick):
position 0-100 %, travel time proportional to the course time, end
reports (SHUTTER_END_TOP/BOTTOM/MIDDLE) on arrival and on SYNC.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.shutter import Shutter  # noqa: E402


def test_up_moves_towards_zero():
    sh = Shutter(course_s=4.0)
    sh.position = 100
    sh.tick(0.0)                                  # initialise the clock
    sh.handle_control("SHUTTER_UP", 0, [])
    events = []
    for step in range(1, 90):
        events += sh.tick(step * 0.05)
    assert 0 == sh.position
    assert events and 63 == events[-1].vscp_type   # SHUTTER_END_TOP


def test_down_moves_towards_hundred():
    sh = Shutter(course_s=4.0)
    sh.position = 0
    sh.tick(0.0)
    sh.handle_control("SHUTTER_DOWN", 0, [])
    events = []
    for step in range(1, 90):
        events += sh.tick(step * 0.05)
    assert 100 == sh.position
    assert events and 64 == events[-1].vscp_type   # SHUTTER_END_BOTTOM


def test_stop_keeps_position():
    sh = Shutter(course_s=4.0)
    sh.position = 50
    sh.handle_control("SHUTTER_UP", 0, [])
    sh.tick(1.0)
    sh.handle_control("STOP", 0, [])
    pos = sh.position
    sh.tick(2.0)
    assert pos == sh.position


def test_middle_moves_to_payload_percent():
    sh = Shutter(course_s=4.0)
    sh.position = 0.0
    sh.tick(0.0)
    sh.handle_control("SHUTTER_MIDDLE", 0, [0, 1, 2, 0, 50])
    assert 50.0 == sh.target
    events = []
    for step in range(1, 50):
        events += sh.tick(step * 0.05)
    assert 50.0 == sh.position
    assert events and 65 == events[-1].vscp_type  # SHUTTER_END_MIDDLE


def test_preset_reads_slot_from_five_byte_payload():
    sh = Shutter(course_s=4.0)
    sh.position = 0.0
    sh.tick(0.0)
    sh.handle_control("SHUTTER_PRESET", 0, [0, 1, 2, 0, 2])
    assert 100.0 == sh.target


def test_sync_reports_the_end_state():
    sh = Shutter(course_s=4.0)
    sh.position = 0
    evts = sh.handle_event(30, 26, 0x10, [0, sh.zone, sh.subzone])
    assert evts and 63 == evts[0].vscp_type
