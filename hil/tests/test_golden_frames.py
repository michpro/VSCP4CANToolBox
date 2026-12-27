"""Golden frame log: the exact frames the twin emits for one scenario.

The log is a list of (class, type, data) tuples captured from the node's
TX path. It pins the wire output (button events, measurement reports,
alarms, SYNC) so a change in the twin's behavior shows up as a diff.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.alarm_manager import AlarmManager  # noqa: E402
from hil.virtual.junction import Junction, Rule  # noqa: E402
from hil.virtual.node import VirtualNode  # noqa: E402
from hil.products.touch_switch.panel_node import PanelNode  # noqa: E402
from hil.virtual.store import Store  # noqa: E402
from hil.virtual.touch_button import TouchButton  # noqa: E402


def _panel(tmp_path):
    node = VirtualNode(interface="virtual", channel="golden-test",
                       bitrate=100000, nickname=0x10)
    store = Store(tmp_path / "golden.json", device="golden")
    junction = Junction()
    junction.zone = 1
    junction.subzone = 2
    panel = PanelNode(node=node, store=store, hardware_map=None,
                      buttons={0: TouchButton(0)}, junction=junction,
                      outputs={}, alarms=AlarmManager())
    frames = []
    panel.node._send = lambda cls, typ, data, **k: frames.append((cls, typ, tuple(data)))
    return panel, frames


def test_golden_click_and_alarm(tmp_path):
    """One click on a comm rule then an alarm broadcast - exact frames."""
    panel, frames = _panel(tmp_path)
    try:
        panel.junction.add_rule(Rule(
            source=0, event="CLICK_SINGLE", target_kind="comm",
            target_id=0, action="5", param=(1, 2, 0, 0, 0, 3)))
        panel.press(0, 100.0)
        panel.release(0, 100.2)
        panel.poll(100.5)
        panel.tick(100.5)
        panel.alarms.update(AlarmManager.TEMP_HIGH, True)
        panel._send_pending_boot_alarms()
        assert [
            (30, 5, (0, 1, 2)),
            (1, 2, (AlarmManager.TEMP_HIGH, 1, 2)),
        ] == frames
    finally:
        panel.node.stop()


def test_golden_sync_request(tmp_path):
    """Boot-sync emits one precise SYNC for a smart-toggle comm rule."""
    panel, frames = _panel(tmp_path)
    try:
        panel.junction.add_rule(Rule(
            source=0, event="CLICK_SINGLE", target_kind="comm",
            target_id=0, action="5", param=(3, 4, 7, 0, 0, 3)))
        panel._send_boot_sync()
        assert [(30, 26, (7, 3, 4))] == frames
    finally:
        panel.node.stop()
