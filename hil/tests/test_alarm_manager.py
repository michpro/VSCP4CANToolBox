"""Alarm state and the boot alarm broadcast (stage 5/7).

Mirrors firmware AlarmManager (vscpCallbacks.cpp) and sendPendingBootAlarms
(task_vscp.cpp): latched alarms are broadcast once the network is up, with
the WATCHDOG type when that bit is active.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.alarm_manager import AlarmManager  # noqa: E402
from hil.virtual.junction import Junction  # noqa: E402
from hil.virtual.node import VirtualNode  # noqa: E402
from hil.products.touch_switch.panel_node import PanelNode  # noqa: E402
from hil.virtual.store import Store  # noqa: E402


def test_update_and_reset():
    alarms = AlarmManager()
    assert 0 == alarms.get_active()
    assert AlarmManager.TEMP_HIGH == alarms.update(AlarmManager.TEMP_HIGH, True)
    assert (AlarmManager.TEMP_HIGH | AlarmManager.WATCHDOG) == \
        alarms.update(AlarmManager.WATCHDOG, True)
    assert AlarmManager.WATCHDOG == alarms.update(AlarmManager.TEMP_HIGH, False)
    alarms.reset()
    assert 0 == alarms.get_active()


def _panel(tmp_path, alarms):
    node = VirtualNode(interface="virtual", channel="alarm-test",
                       bitrate=100000, nickname=0x10)
    store = Store(tmp_path / "panel.json", device="test")
    junction = Junction()
    junction.zone = 1
    junction.subzone = 2
    return PanelNode(node=node, store=store, hardware_map=None,
                     buttons={}, junction=junction, outputs={},
                     alarms=alarms)


def test_boot_broadcasts_active_alarm(tmp_path):
    alarms = AlarmManager()
    alarms.update(AlarmManager.WATCHDOG, True)
    panel = _panel(tmp_path, alarms)
    sent = []
    panel.node._send = lambda cls, typ, data, **k: sent.append((cls, typ, list(data), k.get("prio")))
    try:
        panel._send_pending_boot_alarms()
        assert [(1, 12, [alarms.WATCHDOG, 1, 2], 0)] == sent
    finally:
        panel.node.stop()


def test_boot_broadcasts_temp_alarm_as_alarm_type(tmp_path):
    alarms = AlarmManager()
    alarms.update(AlarmManager.TEMP_HIGH, True)
    panel = _panel(tmp_path, alarms)
    sent = []
    panel.node._send = lambda cls, typ, data, **k: sent.append((cls, typ, list(data), k.get("prio")))
    try:
        panel._send_pending_boot_alarms()
        assert [(1, 2, [alarms.TEMP_HIGH, 1, 2], 0)] == sent
    finally:
        panel.node.stop()


def test_boot_sends_nothing_without_alarm(tmp_path):
    panel = _panel(tmp_path, AlarmManager())
    sent = []
    panel.node._send = lambda cls, typ, data, **k: sent.append((cls, typ, list(data)))
    try:
        panel._send_pending_boot_alarms()
        assert [] == sent
    finally:
        panel.node.stop()
