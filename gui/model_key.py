"""Pure model-key parsing (no Tk): "left:right" key helpers.

_gui.tab_registers and gui.tab_dm both key rows as two-part strings
("page:offset", "std:i"/"ext:i"/"ng:n"). The split-and-validate core is
shared; kind-specific interpretation stays in the tabs.

@file model_key.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations


def split_key(key: str) -> tuple[str, str] | None:
    """Splits a "left:right" key; None when malformed.

    Args:
        key: Raw model key.

    Returns:
        tuple | None: (left, right) strings, or None when the key has
            no single colon or is not a string.
    """
    try:
        left, right = str(key).split(':')
    except (ValueError, AttributeError):
        return None
    return left, right


def split_int_key(key: str) -> tuple[int, int] | None:
    """Splits a "page:offset" key into ints; None when malformed.

    Args:
        key: Raw model key.

    Returns:
        tuple | None: (page, offset) ints, or None.
    """
    parts = split_key(key)
    if parts is None:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except (ValueError, TypeError):
        return None


def split_kind_key(key: str, kinds: tuple = ('std', 'ext', 'ng')) -> tuple | None:
    """Splits a "kind:index" key with kind validation; None when malformed.

    Args:
        key: Raw model key.
        kinds: Allowed kind prefixes.

    Returns:
        tuple | None: (kind, index) or None.
    """
    parts = split_key(key)
    if parts is None:
        return None
    kind, num = parts
    if kind not in kinds:
        return None
    try:
        return kind, int(num)
    except (ValueError, TypeError):
        return None
