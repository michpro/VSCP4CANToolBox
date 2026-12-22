"""Pure stale-node sweep step (no Tk): decides suspect/remove/refresh.

_gui.panel_right.Messages._sweep_stale_nodes is a thin Tk shell around
sweep_step: it reads the timeout, passes the live node list, applies the
returned removals through vscp.remove_node, and stores the suspect set
back on the Neighbours widget. All branching lives here, testable
without a GUI.

@file stale_sweep.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations


def sweep_step(nodes: list, suspect: set, now: float, timeout: float):
    """One sweep cycle over the node list.

    Args:
        nodes: Live node dicts with 'id' and optional 'last_seen'.
        suspect: Nicknames flagged in the previous cycle (mutated in place
            by the caller convention; this function returns the new sets).
        now: Current monotonic time.
        timeout: Seconds of silence before suspect (0 disables).

    Returns:
        tuple: (remove_ids, new_suspect, changed) — nicknames to drop
            from the store, the suspect set for the next cycle, and
            whether anything changed (caller reloads the list then).
    """
    if 0.0 >= timeout:
        return [], set(suspect), False
    remove = []
    new_suspect = set(suspect)
    changed = False
    for node in nodes:
        nid = node.get('id')
        last = node.get('last_seen', now)
        if now - last <= timeout:
            if nid in new_suspect:
                new_suspect.discard(nid)
                changed = True
            continue
        if nid in new_suspect:
            remove.append(nid)
            new_suspect.discard(nid)
            changed = True
        else:
            new_suspect.add(nid)
            changed = True
    return remove, new_suspect, changed
