"""Pure DM label helpers (no Tk): one-line summaries for the DM tab.

_gui.tab_dm.DMTab keeps the Tk shell (treeview, editors); the text it
shows in Match/Location/Action cells is computed here, testable without
a GUI. Codec is loaded lazily from file (never `import vscp`, whose
package __init__ pulls the Tk chain).

@file dm_labels.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations


def _codec():
    """Loads vscp/dm_codec.py from file (no package import)."""
    import importlib.util as _ilu
    import sys as _sys
    from pathlib import Path as _Path
    key = 'dm_labels_dm_codec'
    mod = _sys.modules.get(key)
    if mod is None:
        path = _Path(__file__).resolve().parents[1] / 'vscp' / 'dm_codec.py'
        spec = _ilu.spec_from_file_location(key, str(path))
        mod = _ilu.module_from_spec(spec)
        _sys.modules[key] = mod
        spec.loader.exec_module(mod)
    return mod


_FLAG_ENABLE = 0x80


def wrap_lines(text: str, width: int) -> str:
    """Wraps text to lines of at most width characters (word boundary).

    ttk.Treeview renders embedded newlines as separate visual lines when
    the style rowheight fits them, so a long rule description stays fully
    visible in its tree row without tooltips or side-panel duplication.

    Args:
        text: Full text (single line).
        width: Maximum line length in characters.

    Returns:
        str: Text with newline breaks at word boundaries.
    """
    words = str(text).split()
    if not words:
        return ''
    width = max(int(width), 1)
    rows = [words[0]]
    for word in words[1:]:
        if len(rows[-1]) + 1 + len(word) <= width:
            rows[-1] = f'{rows[-1]} {word}'
        else:
            rows.append(word)
    return '\n'.join(rows)


def shorten(text: str, limit: int) -> str:
    """Clips a description to the tree column width.

    Args:
        text: Full description.
        limit: Max characters.

    Returns:
        str: Clipped text with an ellipsis when cut.
    """
    result = str(text)
    if limit < len(result):
        result = result[:limit - 1] + '…'
    return result


def std_match_short(std: dict) -> str:
    """One-glance match summary for a decoded standard row.

    A full low-byte mask (0xFF) reads as the exact class: the tab is a
    Level I tool and classes above 255 never appear in its dictionary.
    Partial masks keep the explicit CmXXX form (no single class fits).

    Args:
        std: Decoded standard row (flags, class/type mask/filter).

    Returns:
        str: e.g. 'C20 T9', 'C20 anyT', 'anyC anyT', 'DISABLED'.
    """
    if not int(std.get('flags', 0)) & _FLAG_ENABLE:
        return 'DISABLED'
    codec = _codec()
    mask, filt = codec.class_match(std)
    type_mask = int(std.get('type_mask', 0)) & 0xFF
    type_filter = int(std.get('type_filter', 0)) & 0xFF
    if 0 == mask:
        cls_text = 'anyC'
    elif 0x1FF == mask or 0xFF == (mask & 0xFF):
        cls_text = f'C{filt & 0xFF:d}'
    else:
        cls_text = f'Cm{mask:03X}'
    if 0 == type_mask:
        type_text = 'anyT'
    else:
        type_text = f'T{type_filter:d}'
    return f'{cls_text} {type_text}'


def ng_match_short(rule: dict) -> str:
    """One-glance summary for a decoded NG rule.

    Args:
        rule: Decoded NG rule (valid, conditions).

    Returns:
        str: e.g. 'WHEN 2 conds' or 'MALFORMED'.
    """
    if False is rule.get('valid', False):
        return 'MALFORMED'
    count = len(rule.get('conditions', []))
    return f'WHEN {count:d} cond{"s" if 1 != count else ""}'


def loc_text(matrix: dict | None, idx: int, is_ext: bool) -> str:
    """Bus location text for a row.

    Args:
        matrix: Matrix info dict (rows, page, offset) or None.
        idx: 0-based row number.
        is_ext: When True, EXT block location.

    Returns:
        str: e.g. 'Page 1, Offset 0x00', or '' without matrix info.
    """
    if matrix is None:
        return ''
    codec = _codec()
    rows = int(matrix.get('rows', 0))
    page = int(matrix.get('page', 1))
    offset = int(matrix.get('offset', 0))
    if True is is_ext:
        loc_page, loc_off = codec.ext_row_location(idx, rows, page, offset)
    else:
        loc_page, loc_off = codec.std_row_location(idx, page, offset)
    return f'Page {loc_page:d}, Offset 0x{loc_off:02X}'


def action_name(dm_actions: list, code: int) -> str:
    """Action name for a code: MDF name, spec NOP, or 'custom'.

    The spec reserves 0x00 as NOP (no operation) even when the MDF
    omits it — an erased row must still read truthfully instead of
    falling through to 'custom' (which _build_action_combo would then
    mispreselect as the first MDF entry). An MDF 0x00 name, when
    present, wins over the synthetic default.

    Args:
        dm_actions: MDF action dicts with 'code' and 'name'.
        code: Action code byte.
    """
    if 0 == int(code) & 0xFF:
        for action in dm_actions:
            try:
                if 0 == int(str(action.get('code', '-1')), 0) & 0xFF:
                    name = str(action.get('name', '')).strip()
                    return name if name else 'NOP'
            except (ValueError, TypeError):
                continue
        return 'NOP'
    result = 'custom'
    for action in dm_actions:
        try:
            if int(code) & 0xFF == int(str(action.get('code', '-1')), 0) & 0xFF:
                name = str(action.get('name', '')).strip()
                result = name if name else 'custom'
                break
        except (ValueError, TypeError):
            continue
    return result


def action_rec(dm_actions: list, code: int) -> dict:
    """MDF action record for a code, synthetic NOP, or {} when unknown.

    Code 0x00 without an MDF entry yields {'code': 0, 'name': 'NOP',
    'description': 'No operation.', 'params': []} so tooltips and the
    param fallback behave as if the MDF listed it.

    Args:
        dm_actions: MDF action dicts with 'code', 'name', 'params'.
        code: Action code byte.

    Returns:
        dict: The matching action record (never None).
    """
    for action in dm_actions:
        try:
            if isinstance(action, dict) \
                    and int(code) & 0xFF == int(str(action.get('code', '-1')), 0) & 0xFF:
                return action
        except (ValueError, TypeError):
            continue
    if 0 == int(code) & 0xFF:
        return {'code': 0, 'name': 'NOP', 'description': 'No operation.',
                'params': []}
    return {}


def action_param_rec(dm_actions: list, code: int) -> dict:
    """First MDF param record of an action, or {} when absent.

    Level I rows carry exactly one action parameter byte, so the first
    <param> of the action describes the whole Action parameter field. MDF
    structure allows a list, but only index 0 is addressable by the
    single byte.

    Args:
        dm_actions: MDF action dicts with 'code' and 'params'.
        code: Action code byte.

    Returns:
        dict: The first param record, or {} (plain hex entry fallback).
    """
    params = action_rec(dm_actions, code).get('params', [])
    if isinstance(params, dict):
        params = [params]
    if isinstance(params, list) and params \
            and isinstance(params[0], dict):
        return params[0]
    return {}


def action_param_label(dm_actions: list, code: int) -> str:
    """Caption for the Action parameter field from the MDF param name.

    Falls back to 'Action parameter' when the action or its param has no
    name (e.g. unknown action code, MDF without <dm> params).

    Args:
        dm_actions: MDF action dicts with 'code' and 'params'.
        code: Action code byte.

    Returns:
        str: MDF param name, or 'Action parameter'.
    """
    name = str(action_param_rec(dm_actions, code).get('name', '')).strip()
    return name if name else 'Action parameter'


def action_param_desc(dm_actions: list, code: int) -> str:
    """Tooltip text for the Action parameter field from the MDF param.

    Args:
        dm_actions: MDF action dicts with 'code' and 'params'.
        code: Action code byte.

    Returns:
        str: MDF param description (may be ''), never None.
    """
    return str(action_param_rec(dm_actions, code).get('description', '') or '')


def action_param_items(dm_actions: list, code: int) -> list:
    """Combo entries for the Action parameter valuelist, or [] for hex.

    Args:
        dm_actions: MDF action dicts with 'code' and 'params'.
        code: Action code byte.

    Returns:
        list: [(value_int, label, desc)] from the param valuelist, or
            [] when the param has no valuelist (plain hex fallback).
    """
    import sys as _sys
    from pathlib import Path as _Path
    import importlib.util as _ilu
    key = 'dm_labels_valuelist'
    mod = _sys.modules.get(key)
    if mod is None:
        path = _Path(__file__).resolve().parents[1] / 'gui' / 'valuelist.py'
        spec = _ilu.spec_from_file_location(key, str(path))
        mod = _ilu.module_from_spec(spec)
        _sys.modules[key] = mod
        spec.loader.exec_module(mod)
    return mod.valuelist_items(action_param_rec(dm_actions, code).get('valuelist', []))
