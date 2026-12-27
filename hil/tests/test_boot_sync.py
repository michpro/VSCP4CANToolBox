"""Boot SYNC requests (stage 5 outbound).

Mirrors firmware sendInitialSyncRequests: after boot, one precise
CONTROL/SYNC per unique actuator triple, only for Smart-Toggle targets
(feedback enabled) and never with a wildcard in idx/zone/subzone.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from hil.virtual.junction import Junction, Rule  # noqa: E402
from hil.virtual.node import VirtualNode  # noqa: E402
from hil.products.touch_switch.panel_node import PanelNode  # noqa: E402
from hil.virtual.store import Store  # noqa: E402


def _panel(tmp_path):
    node = VirtualNode(interface="virtual", channel="boot-sync-test",
                       bitrate=100000, nickname=0x10)
    store = Store(tmp_path / "panel.json", device="test")
    junction = Junction()
    panel = PanelNode(node=node, store=store, hardware_map=None,
                      buttons={}, junction=junction, outputs={})
    return panel


def test_boot_sync_one_precise_frame_per_unique_triple(tmp_path):
    panel = _panel(tmp_path)
    panel.junction.add_rule(Rule(source=0, event="CLICK_SINGLE",
                                target_kind="comm", target_id=0, action="5",
                                param=(1, 2, 0, 0, 0, 3)))
    panel.junction.add_rule(Rule(source=1, event="CLICK_SINGLE",
                                target_kind="comm", target_id=1, action="5",
                                param=(1, 2, 0, 0, 0, 3)))   # same triple
    sent = []
    panel.node._send = lambda cls, typ, data, **k: sent.append((cls, typ, list(data)))
    panel._send_boot_sync()
    assert [(30, 26, [0, 1, 2])] == sent
    panel.node.stop()


def test_boot_sync_skips_wildcards_and_stateless_rules(tmp_path):
    panel = _panel(tmp_path)
    # wildcard zone: skipped (would trigger parallel answers)
    panel.junction.add_rule(Rule(source=0, event="CLICK_SINGLE",
                                target_kind="comm", target_id=0, action="5",
                                param=(0xFF, 2, 0, 0, 0, 3)))
    # no feedback (not a smart-toggle target): skipped
    panel.junction.add_rule(Rule(source=1, event="CLICK_SINGLE",
                                target_kind="comm", target_id=1, action="5",
                                param=(1, 2, 1, 0, 0, 0)))
    sent = []
    panel.node._send = lambda cls, typ, data, **k: sent.append((cls, typ, list(data)))
    panel._send_boot_sync()
    assert [] == sent
    panel.node.stop()
