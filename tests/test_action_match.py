"""Tests for gui.action_match: reactive trigger semantics.

Pins which rows fire which actions so the Tk shell in
MessageActions.process_incoming_message cannot silently change matching:
class/type/node None-means-any, paused/manual skipped, short TX rows
ignored, payload offsets/lengths compared big-endian, order preserved.

@file test_action_match.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

from gui_leaf_loader import load_gui_leaf

_match = load_gui_leaf('action_match')
match_action = _match.match_action
matching_actions = _match.matching_actions
parse_data_bytes = _match.parse_data_bytes


def _action(cls=None, typ=None, node=None, payload=None, paused=False,
            trigger='Reactive'):
    return {'id': 'a1', 'trigger_type': trigger, 'paused': paused,
            'trigger_cfg': {'class': cls, 'type': typ, 'node': node,
                            'payload_match': payload or [], 'delay': 0}}


def _row(node='0x20', cls='CLASS1.MEASUREMENT', typ='TEMPERATURE',
         data='0x88 0x82', direction='RX'):
    return ['t', direction, node, 'Normal high', cls, typ, data]


def test_parse_data_bytes():
    assert parse_data_bytes('0x88 0x82 0x13') == [0x88, 0x82, 0x13]
    assert parse_data_bytes('') == []
    assert parse_data_bytes('junk 0xZZ') == []


def test_full_match_fires():
    a = _action('CLASS1.MEASUREMENT', 'TEMPERATURE', 0x20)
    assert match_action(a, 0x20, 'CLASS1.MEASUREMENT', 'TEMPERATURE',
                        [0x88]) is True


def test_none_means_any():
    a = _action()
    assert match_action(a, 0x99, 'X', 'Y', []) is True


def test_paused_and_manual_skip():
    assert match_action(_action(paused=True), 0x20, 'C', 'T', []) is False
    assert match_action(_action(trigger='Manual'), 0x20, 'C', 'T', []) is False


def test_payload_offset_length():
    a = _action(payload=[{'offset': 1, 'length': 2, 'value': 0x1388}])
    assert match_action(a, 0, 'C', 'T', [0x88, 0x13, 0x88]) is True
    assert match_action(a, 0, 'C', 'T', [0x88]) is False
    assert match_action(a, 0, 'C', 'T', [0x88, 0x13, 0x89]) is False


def test_matching_skips_tx_and_short():
    actions = [_action()]
    assert matching_actions(actions, _row(direction='TX')) == []
    assert matching_actions(actions, ['short']) == []


def test_matching_order_and_filtering():
    a1 = dict(_action(typ='TEMPERATURE'), id='a1')
    a2 = dict(_action(typ='PRESSURE'), id='a2')
    a3 = dict(_action(typ='TEMPERATURE'), id='a3')
    hit = matching_actions([a1, a2, a3], _row())
    assert [a['id'] for a in hit] == ['a1', 'a3']


def test_bad_node_hex_ignored():
    assert matching_actions([_action()], _row(node='ZZZ')) == []
