"""Tests for gui.filter_match: rule matching and rule-list serialization.

Pins the row-matching contract behind MessageFilters.apply_filter so a
refactor of the Tk dialog cannot silently change what survives: node/prio/
class/type AND, None class skips the type check, empty rules allow all,
short rows never match, and exclude rules subtract from the include result.

@file test_filter_match.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

from gui_leaf_loader import load_gui_leaf

_match = load_gui_leaf('filter_match')
match_any = _match.match_any
match_rule = _match.match_rule
rule_to_json = _match.rule_to_json
rule_from_json = _match.rule_from_json

_ALL_PRIORITIES = ('Highest', 'Even higher', 'Higher', 'Normal high',
                   'Normal low', 'Lower', 'Even lower', 'Lowest')


def _row(node='0x20', prio='Normal high', cls='CLASS1.MEASUREMENT',
         typ='TEMPERATURE'):
    return ['t', 'RX', node, prio, cls, typ, '0x00']


def _rule(nodes=None, prios=('Normal high',), cls='CLASS1.MEASUREMENT',
          types=()):
    return {'nodes': nodes, 'priorities': set(prios), 'class': cls,
            'types': set(types)}


def _exclude_rule(nodes=None, prios=_ALL_PRIORITIES, cls=None, types=()):
    rule = _rule(nodes=nodes, prios=prios, cls=cls, types=types)
    rule['exclude'] = True
    return rule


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


def test_exclude_only_allows_everything_except_matches():
    exclude = _exclude_rule(cls='CLASS1.INFORMATION', types={'NODE_HEARTBEAT'})
    heartbeat = _row(cls='CLASS1.INFORMATION', typ='NODE_HEARTBEAT')
    other_type = _row(cls='CLASS1.INFORMATION', typ='TEMPERATURE')
    other_class = _row(cls='CLASS1.PROTOCOL', typ='NODE_HEARTBEAT')
    assert match_any(heartbeat, [exclude]) is False
    assert match_any(other_type, [exclude]) is True
    assert match_any(other_class, [exclude]) is True


def test_exclude_subtracts_from_include_rules():
    include = _rule(cls='CLASS1.PROTOCOL', types=set())
    exclude = _exclude_rule(cls='CLASS1.PROTOCOL', types={'NODE_HEARTBEAT'})
    heartbeat = _row(cls='CLASS1.PROTOCOL', typ='NODE_HEARTBEAT')
    other = _row(cls='CLASS1.PROTOCOL', typ='NEW_NODE_ONLINE')
    outside = _row(cls='CLASS1.INFORMATION', typ='NODE_HEARTBEAT')
    assert match_any(heartbeat, [include, exclude]) is False
    assert match_any(other, [include, exclude]) is True
    assert match_any(outside, [include, exclude]) is False


def test_exclude_rules_combine_with_or():
    rules = [
        _exclude_rule(cls='CLASS1.INFORMATION', types={'NODE_HEARTBEAT'}),
        _exclude_rule(cls='CLASS1.PROTOCOL', types={'SEGCTRL_HEARTBEAT'}),
    ]
    assert match_any(
        _row(cls='CLASS1.INFORMATION', typ='NODE_HEARTBEAT'), rules) is False
    assert match_any(
        _row(cls='CLASS1.PROTOCOL', typ='SEGCTRL_HEARTBEAT'), rules) is False
    assert match_any(
        _row(cls='CLASS1.PROTOCOL', typ='NEW_NODE_ONLINE'), rules) is True


def test_exclude_rule_with_open_fields_hides_everything():
    assert match_any(_row(), [_exclude_rule()]) is False


def test_exclude_rule_respects_priority_and_node():
    exclude = _exclude_rule(nodes={'0x20'}, prios=('Lowest',))
    assert match_any(_row(node='0x20', prio='Lowest'), [exclude]) is False
    assert match_any(_row(node='0x20', prio='Normal high'), [exclude]) is True
    assert match_any(_row(node='0x21', prio='Lowest'), [exclude]) is True


def test_rule_to_json_omits_exclude_when_false():
    item = rule_to_json(_rule())
    assert set(item) == {'nodes', 'priorities', 'class', 'types'}
    assert item['class'] == 'CLASS1.MEASUREMENT'
    assert item['nodes'] is None


def test_rule_to_json_writes_exclude_true():
    item = rule_to_json(_exclude_rule(cls='CLASS1.INFORMATION'))
    assert item['exclude'] is True


def test_rule_from_json_defaults_exclude_false():
    legacy = {'nodes': None, 'priorities': ['Normal high'],
              'class': 'CLASS1.MEASUREMENT', 'types': []}
    rule = rule_from_json(legacy)
    assert rule['exclude'] is False
    assert match_any(_row(), [rule]) is True


def test_rule_json_round_trip_keeps_exclude_semantics():
    rules = [
        _rule(nodes={'0x20', '0x01'}, types={'TEMPERATURE'}),
        _exclude_rule(cls='CLASS1.INFORMATION', types={'NODE_HEARTBEAT'}),
    ]
    loaded = json.loads(json.dumps([rule_to_json(rule) for rule in rules]))
    rules_back = [rule_from_json(item) for item in loaded]
    heartbeat = _row(cls='CLASS1.INFORMATION', typ='NODE_HEARTBEAT')
    measure = _row(node='0x20', cls='CLASS1.MEASUREMENT', typ='TEMPERATURE')
    assert match_any(heartbeat, rules_back) is False
    assert match_any(measure, rules_back) is True
