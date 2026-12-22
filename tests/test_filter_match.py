"""Tests for gui.filter_match: AND-in-rule / OR-across-rules semantics.

Pins the row-matching contract behind MessageFilters.apply_filter so a
refactor of the Tk dialog cannot silently change what survives: node/prio/
class/type AND, None class skips the type check, empty rules allow all,
short rows never match.

@file test_filter_match.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

from gui_leaf_loader import load_gui_leaf

_match = load_gui_leaf('filter_match')
match_any = _match.match_any
match_rule = _match.match_rule


def _row(node='0x20', prio='Normal high', cls='CLASS1.MEASUREMENT',
         typ='TEMPERATURE'):
    return ['t', 'RX', node, prio, cls, typ, '0x00']


def _rule(nodes=None, prios=('Normal high',), cls='CLASS1.MEASUREMENT',
          types=()):
    return {'nodes': nodes, 'priorities': set(prios), 'class': cls,
            'types': set(types)}


def test_full_match():
    assert match_rule(_row(), _rule()) is True


def test_node_mismatch():
    assert match_rule(_row(node='0x21'), _rule(nodes={'0x20'})) is False


def test_none_nodes_matches_any():
    assert match_rule(_row(node='0x99'), _rule(nodes=None)) is True


def test_priority_mismatch():
    assert match_rule(_row(prio='Lowest'), _rule()) is False


def test_class_none_skips_type_check():
    rule = _rule(cls=None, types={'TEMPERATURE'})
    assert match_rule(_row(), rule) is True


def test_empty_types_matches_all_types():
    assert match_rule(_row(typ='PRESSURE'), _rule(types=[])) is True


def test_type_restricted():
    rule = _rule(types={'TEMPERATURE'})
    assert match_rule(_row(typ='TEMPERATURE'), rule) is True
    assert match_rule(_row(typ='PRESSURE'), rule) is False


def test_short_row_never_matches():
    assert match_rule(['a', 'b'], _rule()) is False


def test_no_rules_allows_all():
    assert match_any(_row(), []) is True


def test_or_across_rules():
    rules = [_rule(nodes={'0x01'}), _rule(nodes={'0x20'})]
    assert match_any(_row(node='0x20'), rules) is True
    assert match_any(_row(node='0x21'), rules) is False
