"""Pure reactive-action matcher (no Tk): which actions fire on a row.

_gui.message_actions.MessageActions.process_incoming_message keeps the Tk
shell (after() delays, _execute_action calls); the decision of WHAT each
row triggers lives here, testable without a GUI: match_action() checks
one action, matching_actions() scans the list in order.

@file action_match.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations


def parse_data_bytes(data_str: str) -> list[int]:
    """Parses '0x01 0x02 ...' into ints; garbage yields the valid prefix.

    Args:
        data_str: Space-separated hex bytes as shown in the log.

    Returns:
        list: Parsed byte values (empty when nothing parses).
    """
    out = []
    if not isinstance(data_str, str):
        return out
    for token in data_str.split():
        if not token.startswith('0x'):
            continue
        try:
            out.append(int(token, 16))
        except ValueError:
            pass
    return out


def match_action(action: dict, node: int, class_name: str, type_name: str,
                 data: list[int]) -> bool:
    """True when the row fires this reactive, unpaused action.

    Args:
        action: Action dict with trigger_type/trigger_cfg (class, type,
            node, payload_match [{offset, length, value}], or None).
        node: Sender nickname as int.
        class_name: VSCP class name from the row.
        type_name: VSCP type name from the row.
        data: Parsed payload bytes.

    Returns:
        bool: True when class/type/node/payload all match (None = any).
    """
    if action.get('trigger_type') != 'Reactive' or action.get('paused'):
        return False
    cfg = action.get('trigger_cfg', {})
    if cfg.get('class') is not None and cfg['class'] != class_name:
        return False
    if cfg.get('type') is not None and cfg['type'] != type_name:
        return False
    if cfg.get('node') is not None and cfg['node'] != node:
        return False
    for matcher in cfg.get('payload_match', []):
        offset = matcher['offset']
        length = matcher['length']
        if len(data) < offset + length:
            return False
        chunk = bytes(data[offset:offset + length])
        if int.from_bytes(chunk, 'big') != matcher['value']:
            return False
    return True


def matching_actions(actions: list, values: list) -> list[dict]:
    """Reactive, unpaused actions fired by this log row, in order.

    Args:
        actions: Configured action dicts.
        values: [timestamp, dir, id, prio, class, type, data_str]; only
            RX rows with 7+ cells are considered.

    Returns:
        list: Firing action dicts (parsed payload is attached by the
            Tk shell, not here).
    """
    if not isinstance(values, list) or 7 > len(values):
        return []
    if 'RX' != values[1]:
        return []
    try:
        node = int(values[2], 16) if isinstance(values[2], str) else values[2]
    except (ValueError, TypeError):
        return []
    data = parse_data_bytes(values[6]) if 6 < len(values) else []
    return [a for a in actions
            if match_action(a, node, values[4], values[5], data)]
