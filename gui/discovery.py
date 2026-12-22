"""Pure discovery classifier (no Tk): which rows trigger node discovery.

_gui.panel_right.Messages.insert keeps the Tk shell (treeview insert,
observer fan-out, after() scheduling); the decision of WHAT each row
means lives here, testable without a GUI: classify_row() maps a row's
values list to a DiscoveryAction the shell executes.

@file discovery.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DiscoveryAction:
    """One row's discovery verdict."""

    kind: str  # 'ignore' | 'touch' | 'discover'
    node_id: int = -1


def classify_row(values: list, controller_id: int, known: set[int],
                 pending: set[int]) -> DiscoveryAction:
    """Classifies a single log row for auto-discovery.

    Args:
        values: Row values [timestamp, dir, node_id, priority, class,
            type, data] (columns 2/4/5 are read).
        controller_id: Own nickname (never discovered/touched).
        known: Nicknames already on the neighbours list.
        pending: Nicknames with discovery already scheduled.

    Returns:
        DiscoveryAction: 'touch' for a frame from a known node,
            'discover' for a trigger frame from an unknown one,
            'ignore' otherwise (controller, short row, bad hex,
            non-trigger class/type, already pending).
    """
    if 7 > len(values):
        return DiscoveryAction('ignore')
    try:
        class_name = str(values[4]).upper()
        type_name = str(values[5]).upper()
    except (IndexError, AttributeError):
        return DiscoveryAction('ignore')
    trigger = (('PROTOCOL' in class_name and 'NEW_NODE_ONLINE' in type_name)
               or ('INFORMATION' in class_name and 'NODE_HEARTBEAT' in type_name)
               or ('PROTOCOL' in class_name and 'WHO_IS_THERE_RESPONSE' in type_name))
    if not trigger:
        return DiscoveryAction('ignore')
    try:
        node_id = int(str(values[2]), 16)
    except (ValueError, TypeError):
        return DiscoveryAction('ignore')
    if node_id == controller_id:
        return DiscoveryAction('ignore')
    if node_id in known:
        return DiscoveryAction('touch', node_id)
    if node_id in pending:
        return DiscoveryAction('ignore')
    return DiscoveryAction('discover', node_id)


def classify_rows(rows: list, controller_id: int, known: set[int],
                  pending: set[int]) -> list[DiscoveryAction]:
    """Classifies a batch; 'discover' claims pending so later rows dedupe.

    Args:
        rows: Row dicts with a 'values' key (as passed to insert()).
        controller_id: Own nickname.
        known: Nicknames already listed (read-only here).
        pending: Scheduled nicknames; gains each newly discovered id.

    Returns:
        list: One DiscoveryAction per row, in order.
    """
    out = []
    for item in rows if isinstance(rows, list) else []:
        values = item.get('values', []) if isinstance(item, dict) else []
        action = classify_row(values, controller_id, known, pending)
        if 'discover' == action.kind:
            pending.add(action.node_id)
        out.append(action)
    return out
