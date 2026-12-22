"""Tests for gui.discovery: pure row classifier behind auto-discovery.

Pins which log rows trigger touch/discover/ignore so the Tk shell in
Messages.insert cannot silently change semantics (e.g. dropping a
trigger class, touching the controller, double-scheduling a pending
node). No Tk needed.

@file test_discovery.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

from gui_leaf_loader import load_gui_leaf

_discovery = load_gui_leaf('discovery')
DiscoveryAction = _discovery.DiscoveryAction
classify_row = _discovery.classify_row
classify_rows = _discovery.classify_rows


def _row(node='0x20', cls='CLASS1.INFORMATION', typ='NODE_HEARTBEAT'):
    return {'values': ['t', 'RX', node, 'Normal high', cls, typ, '0x00']}


def test_heartbeat_known_touches():
    a = classify_row(_row()['values'], 0x00, {0x20}, set())
    assert a == DiscoveryAction('touch', 0x20)


def test_heartbeat_unknown_discovers():
    pending: set = set()
    a = classify_row(_row()['values'], 0x00, set(), pending)
    assert a == DiscoveryAction('discover', 0x20)


def test_controller_frame_ignored():
    a = classify_row(_row(node='0x00')['values'], 0x00, set(), set())
    assert a.kind == 'ignore'


def test_non_trigger_class_ignored():
    a = classify_row(_row(cls='CLASS1.MEASUREMENT', typ='TEMPERATURE')['values'],
                     0x00, set(), set())
    assert a.kind == 'ignore'


def test_short_row_and_bad_hex_ignored():
    assert classify_row(['only', 'three'], 0x00, set(), set()).kind == 'ignore'
    assert classify_row(_row(node='ZZZ')['values'], 0x00, set(), set()).kind == 'ignore'


def test_pending_dedupes_in_batch():
    pending: set = set()
    actions = classify_rows([_row(), _row(), _row()], 0x00, set(), pending)
    assert [a.kind for a in actions] == ['discover', 'ignore', 'ignore']
    assert pending == {0x20}


def test_probe_response_triggers():
    a = classify_row(_row(cls='CLASS1.PROTOCOL',
                          typ='WHO_IS_THERE_RESPONSE')['values'],
                     0x00, set(), set())
    assert a == DiscoveryAction('discover', 0x20)


def test_new_node_online_triggers():
    a = classify_row(_row(cls='CLASS1.PROTOCOL',
                          typ='NEW_NODE_ONLINE')['values'],
                     0x00, set(), set())
    assert a == DiscoveryAction('discover', 0x20)
