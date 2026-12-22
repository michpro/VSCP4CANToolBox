"""Pure message-filter matcher (no Tk): AND within a rule, OR across rules.

_gui.message_filters.MessageFilters.apply_filter builds this closure over
self.active_rules; extracting it makes the matching semantics pin-able:
which rows survive which rule sets, including edge cases (no rules =
allow all, class None skips the type check, empty type set = all types).

@file filter_match.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations


def match_rule(values: list, rule: dict) -> bool:
    """True when the row matches ALL conditions of one rule.

    Args:
        values: Row values; indices 2=node, 3=priority, 4=class, 5=type.
        rule: {'nodes': set | None, 'priorities': set, 'class': str | None,
            'types': set} — None/empty means "any".
    """
    if 6 > len(values):
        return False
    msg_node, msg_prio, msg_class, msg_type = (values[2], values[3],
                                               values[4], values[5])
    if rule.get('nodes') is not None and msg_node not in rule['nodes']:
        return False
    if msg_prio not in rule.get('priorities', set()):
        return False
    if rule.get('class') is not None:
        if msg_class != rule['class']:
            return False
        if rule.get('types') and msg_type not in rule['types']:
            return False
    return True


def match_any(values: list, rules: list) -> bool:
    """True when the row matches at least one rule (or no rules exist).

    Args:
        values: Row values as in match_rule.
        rules: List of rule dicts; empty list allows everything.
    """
    if not rules:
        return True
    return any(match_rule(values, rule) for rule in rules)
