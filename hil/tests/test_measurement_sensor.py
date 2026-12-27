"""Tests for hil.virtual.measurement_sensor (no CAN hardware needed)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hil.virtual.measurement_sensor import MeasurementSensor


def test_first_tick_reports_with_coding_byte():
    """First tick emits one INFORMATION with the coding byte."""
    s = MeasurementSensor(kind=6, unit=1, index=2)
    s.set_value(21.5, 100.0)
    evts = s.tick(100.0)
    assert len(evts) == 1
    evt = evts[0]
    assert (evt.vscp_class, evt.vscp_type) == (10, 6)
    coding = evt.data[0]
    assert coding & 0x07 == 2          # sensor index
    assert (coding >> 3) & 0x03 == 1   # unit
    assert coding & 0xE0 == 0x80       # normalized int


def test_hysteresis_gates_reports():
    """Changes below the hysteresis do not emit a frame."""
    s = MeasurementSensor(kind=6, unit=1, hysteresis=0.5,
                          poll_interval_s=3600.0)
    s.set_value(20.0, 100.0)
    assert len(s.tick(100.0)) == 1
    s.set_value(20.2, 101.0)
    assert s.tick(101.0) == []         # below hysteresis
    s.set_value(20.6, 102.0)
    assert len(s.tick(102.0)) == 1    # breach -> report


def test_poll_interval_forces_report():
    """A poll interval forces a periodic report."""
    s = MeasurementSensor(kind=12, unit=2, hysteresis=999.0,
                          poll_interval_s=10.0)
    s.set_value(14.7, 100.0)
    assert len(s.tick(100.0)) == 1
    assert s.tick(105.0) == []
    assert len(s.tick(111.0)) == 1    # poll expiry


def test_zoned_emits_header_plus_plain_payload():
    """Class-65 output is [index, zone, subzone] + the plain payload."""
    plain = MeasurementSensor(kind=32, unit=1, event_class=10)
    zoned = MeasurementSensor(kind=32, unit=1, event_class=65,
                              device_index=0, zone=1, subzone=0)
    plain.set_value(50.0, 100.0)
    zoned.set_value(50.0, 100.0)
    evt_plain = plain.tick(100.0)[0]
    evt_zoned = zoned.tick(100.0)[0]
    assert (evt_plain.vscp_class, evt_plain.vscp_type) == (10, 32)
    assert (evt_zoned.vscp_class, evt_zoned.vscp_type) == (65, 32)
    assert evt_zoned.data[:3] == [0, 1, 0]
    assert evt_zoned.data[3:] == evt_plain.data
    assert len(evt_zoned.data) <= 8
