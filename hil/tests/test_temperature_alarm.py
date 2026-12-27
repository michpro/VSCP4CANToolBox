"""Temperature alarm and hysteresis (stage 7).

Values quoted from task_temperature.cpp: the alarm sets at the threshold
and clears only below threshold - hysteresis; the enable bit gates the
telegram, not the latch.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.temperature_alarm import TemperatureAlarm  # noqa: E402


def test_alarm_sets_at_threshold():
    alarm = TemperatureAlarm()
    assert None is alarm.update(649, 650, 20, True)   # below
    assert 'alarm' == alarm.update(650, 650, 20, True)
    assert True is alarm.active
    assert 0b0001 == alarm.mask()


def test_hysteresis_keeps_the_alarm():
    alarm = TemperatureAlarm()
    alarm.update(660, 650, 20, True)
    # threshold - hysteresis = 630: 640 keeps the alarm, 629 clears it
    assert None is alarm.update(640, 650, 20, True)
    assert True is alarm.active
    assert 'clear' == alarm.update(629, 650, 20, True)
    assert False is alarm.active
    assert 0 == alarm.mask()


def test_disabled_telegram_keeps_the_latch():
    alarm = TemperatureAlarm()
    assert None is alarm.update(700, 650, 20, False)
    assert True is alarm.active
    assert None is alarm.update(600, 650, 20, False)
    assert False is alarm.active


def test_negative_threshold():
    alarm = TemperatureAlarm()
    assert 'alarm' == alarm.update(-40, -50, 10, True)
    assert 'clear' == alarm.update(-61, -50, 10, True)
