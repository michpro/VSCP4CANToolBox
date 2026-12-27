"""Pure message-filter matcher and rule-list codec (no Tk).

AND within a rule; include rules are OR-ed; exclude rules ('exclude': True)
subtract from the result. _gui.message_filters.MessageFilters builds the
row predicate over self.active_rules, and save/load go through
rule_to_json/rule_from_json, so matching and file-format semantics stay
pin-able without Tk: no rules = allow all, class None skips the type
check, empty type set = all types, an exclude-only list allows everything
except matches, a missing 'exclude' key means include.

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
            'types': set} — None/empty means "any"; 'exclude' is ignored
            here and handled by match_any.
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
    """True when the row passes the include/exclude rule set.

    Rows matching any exclude rule are rejected; otherwise include rules
    are OR-ed. With no include rules everything is allowed before the
    exclude step, so a lone exclude rule means "all except matches". An
    empty rule list allows everything.

    Args:
        values: Row values as in match_rule.
        rules: List of rule dicts; missing 'exclude' key means include.
    """
    if not rules:
        return True
    include_rules = []
    for rule in rules:
        if rule.get('exclude'):
            if match_rule(values, rule):
                return False
        else:
            include_rules.append(rule)
    if not include_rules:
        return True
    return any(match_rule(values, rule) for rule in include_rules)


def rule_to_json(rule: dict) -> dict:
    """Converts one active rule to a JSON-ready dict.

    Sets become lists; the optional 'exclude': True key is written only
    for exclude rules so include-only files keep the historical shape.

    Args:
        rule: Active rule dict as used by match_any.
    """
    item = {
        'nodes': list(rule['nodes']) if rule['nodes'] else None,
        'priorities': list(rule['priorities']),
        'class': rule['class'],
        'types': list(rule['types']),
    }
    if rule.get('exclude'):
        item['exclude'] = True
    return item


def rule_from_json(item: dict) -> dict:
    """Converts one parsed JSON rule entry back to an active rule dict.

    Lists become sets; a missing 'exclude' key means include so legacy
    rule files load unchanged.

    Args:
        item: One entry parsed from the filter rule JSON list.
    """
    return {
        'nodes': set(item['nodes']) if item.get('nodes') else None,
        'priorities': set(item.get('priorities', [])),
        'class': item.get('class'),
        'types': set(item.get('types', [])),
        'exclude': bool(item.get('exclude', False)),
    }
