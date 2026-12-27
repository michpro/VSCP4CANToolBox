"""Stage 5 inbound: measurement request and configuration reload.

Mirrors the firmware processRxMessage chain (task_vscp.cpp):
- CONTROL 24 MEASUREMENT_REQUEST -> immediate INFORMATION report,
- CLASS1.CONFIGURATION RELOAD (10) -> RELOAD_ACK (11) with the same id.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.node import VirtualNode  # noqa: E402


def _node(channel):
    node = VirtualNode(interface="virtual", channel=channel,
                       bitrate=100000, nickname=0x20)
    node.start(announce=False, heartbeat_s=0)
    return node


def test_reload_acknowledged():
    """CLASS1.CONFIGURATION RELOAD gets a RELOAD_ACK with the same id."""
    node = _node("reload-test")
    sent = []
    node._send = lambda cls, typ, data, **k: sent.append((cls, typ, list(data)))
    try:
        node._handle_event(120, 10, 0x10, [1, 0, 0, 0x12, 0x34])
        assert [(120, 11, [0x12, 0x34])] == sent
        sent.clear()
        node._handle_event(120, 10, 0x10, [1, 0, 0, 0x12])  # too short
        assert [] == sent
    finally:
        node.stop()


def test_measurement_request_answered():
    """CONTROL 24 asks a measurement sensor for an immediate report."""
    from hil.virtual.measurement_sensor import MeasurementSensor
    node = _node("meas-req-test")
    sensor = MeasurementSensor(kind=6, unit=1, index=0, zone=2, subzone=3,
                               event_class=10)
    sensor.set_value(21.5, 100.0)
    node.add_device(sensor, channel=0)
    out = []
    node._send = lambda cls, typ, data, **k: out.append((cls, typ, list(data)))
    try:
        node._handle_event(30, 24, 0x10, [1, 2, 3])       # index 1, matching zone
        assert 1 == len(out) and 10 == out[0][0] and 6 == out[0][1]
        out.clear()
        node._handle_event(30, 24, 0x10, [1, 9, 9])       # wrong zone
        assert [] == out
        node._handle_event(30, 24, 0x10, [0, 0xFF, 0xFF])  # all sensors, any zone
        assert 1 == len(out)
    finally:
        node.stop()
