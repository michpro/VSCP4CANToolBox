"""Pure DM write-path helpers (no Tk): spans, payloads, pending keys, NG blob.

gui.tab_dm.DMTab keeps the Tk shell (treeview, editors, progress); the
address math it needs for read/write (which bus span a key maps to,
which dirty keys to write, how big the NG blob is) is computed here,
testable without a GUI. Codec is loaded lazily from file (never
`import vscp`, whose package __init__ pulls the Tk chain).

@file dm_write.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations


def _codec():
    """Loads vscp/dm_codec.py from file (no package import)."""
    import importlib.util as _ilu
    import sys as _sys
    from pathlib import Path as _Path
    key = 'dm_write_dm_codec'
    mod = _sys.modules.get(key)
    if mod is None:
        path = _Path(__file__).resolve().parents[1] / 'vscp' / 'dm_codec.py'
        spec = _ilu.spec_from_file_location(key, str(path))
        mod = _ilu.module_from_spec(spec)
        _sys.modules[key] = mod
        spec.loader.exec_module(mod)
    return mod


def _rows(matrix) -> int:
    """Standard row count (0 when offline).

    Args:
        matrix: GET_MATRIX_INFO result dict or None.

    Returns:
        int: Row count.
    """
    if matrix is None:
        return 0
    return int(matrix.get('rows', 0))


def _page(matrix) -> int:
    """DM start page (1 when offline).

    Args:
        matrix: GET_MATRIX_INFO result dict or None.

    Returns:
        int: Start page.
    """
    if matrix is None:
        return 1
    return int(matrix.get('page', 1))


def _offset(matrix) -> int:
    """DM start offset (0 when offline).

    Args:
        matrix: GET_MATRIX_INFO result dict or None.

    Returns:
        int: Start offset.
    """
    if matrix is None:
        return 0
    return int(matrix.get('offset', 0))


def is_hex_byte_text(text: str) -> bool:
    """Keystroke validator for 0xHH byte entries (scan-fields style).

    Accepts every state that can still become '0xHH' (empty text, the
    bare '0x' prefix, one or two hex digits, digits without the prefix
    yet while the user types over a selection). Rejecting a partial
    state makes Tk drop the keystroke AND disable validation for the
    widget permanently, so only impossible input is refused here; the
    entry commit handler checks the final value.

    Args:
        text: Proposed full entry content (%P).

    Returns:
        bool: True when the keystroke may land.
    """
    result = False
    try:
        low = str(text).lower()
        if low.startswith('0x'):
            result = 4 >= len(low) \
                and all(ch in '0123456789abcdef' for ch in low[2:])
        else:
            result = 2 >= len(low) \
                and all(ch in '0123456789abcdef' for ch in low)
    except (ValueError, TypeError, AttributeError):
        result = False
    return result


def is_modified(std_rows: list, ng_dirty: bool, parsed: tuple | None) -> bool:
    """Whether the model key has unsynced edits.

    Args:
        std_rows: Tab std_rows (each with dirty_std / dirty_ext flags).
        ng_dirty: NG blob dirty flag.
        parsed: ('std'|'ext'|'ng', int) or None when malformed.

    Returns:
        bool: True when pending write.
    """
    result = False
    if parsed is not None:
        kind, num = parsed
        if 'std' == kind and 0 <= num < len(std_rows):
            result = True is std_rows[num].get('dirty_std', False)
        elif 'ext' == kind and 0 <= num < len(std_rows):
            result = True is std_rows[num].get('dirty_ext', False)
        elif 'ng' == kind:
            result = True is ng_dirty
    return result


def read_span_for(matrix, parsed: tuple | None) -> tuple | None:
    """Bus span for a standard / extension row (NG uses blob reads).

    Args:
        matrix: GET_MATRIX_INFO result (None when offline).
        parsed: ('std'|'ext'|'ng', int) or None when malformed.

    Returns:
        tuple | None: (page, offset, length) or None (NG / unknown).
    """
    result = None
    codec = _codec()
    if parsed is not None and matrix is not None:
        kind, num = parsed
        rows = _rows(matrix)
        page = _page(matrix)
        offset = _offset(matrix)
        if 'std' == kind and 0 <= num < rows:
            loc_page, loc_off = codec.std_row_location(num, page, offset)
            result = (loc_page, loc_off, codec.ROW_SIZE)
        elif 'ext' == kind and 0 <= num < rows:
            loc_page, loc_off = codec.ext_row_location(num, rows, page, offset)
            result = (loc_page, loc_off, codec.ROW_SIZE)
    return result


def write_payload_for(matrix, std_rows: list, parsed: tuple | None) -> tuple | None:
    """Bus payload for a modified standard / extension row.

    Args:
        matrix: GET_MATRIX_INFO result (None when offline).
        std_rows: Tab std_rows with 'std' / 'ext' dicts + dirty flags.
        parsed: ('std'|'ext'|'ng', int) or None when malformed.

    Returns:
        tuple | None: (page, offset, bytes) or None when clean/NG.
    """
    result = None
    codec = _codec()
    if parsed is not None and matrix is not None:
        kind, num = parsed
        rows = _rows(matrix)
        page = _page(matrix)
        offset = _offset(matrix)
        if 'std' == kind and 0 <= num < len(std_rows):
            rec = std_rows[num]
            if True is rec.get('dirty_std', False):
                encoded = codec.encode_std_row(rec.get('std', {}))
                if encoded is not None:
                    loc_page, loc_off = codec.std_row_location(num, page, offset)
                    result = (loc_page, loc_off, encoded)
        elif 'ext' == kind and 0 <= num < len(std_rows):
            rec = std_rows[num]
            if True is rec.get('dirty_ext', False) and rec.get('ext') is not None:
                encoded = codec.encode_ext_row(rec.get('ext', {}))
                if encoded is not None:
                    loc_page, loc_off = codec.ext_row_location(num, rows, page, offset)
                    result = (loc_page, loc_off, encoded)
    return result


def pending_std_ext_keys(all_keys: list, std_rows: list, ng_dirty: bool,
                         parsed_of: dict) -> list:
    """Modified std/ext keys in display order (NG writes as one blob).

    Args:
        all_keys: Model keys in display order (std, ext, ng).
        std_rows: Tab std_rows with dirty flags.
        ng_dirty: NG blob dirty flag.
        parsed_of: {key: parsed tuple} (malformed keys skipped).

    Returns:
        list: ["std:i"/"ext:i", ...] keys ready to write.
    """
    result = []
    for key in all_keys:
        parsed = parsed_of.get(key, None)
        if parsed is not None and parsed[0] in ('std', 'ext'):
            if True is is_modified(std_rows, ng_dirty, parsed) and key not in result:
                result.append(key)
    return result


def encode_ng_blob(ng_rules: list, ng_size: int) -> tuple:
    """Encodes the NG rule list to a padded rule-set blob (no dialogs).

    Sizes the blob from the MDF <dm-ng size/>; oversize or unencodable
    rules refuse — the tab maps the refusal to its error box, this helper
    only reports which one.

    Args:
        ng_rules: Decoded NG rule list.
        ng_size: Rule-set area size from the MDF declaration.

    Returns:
        tuple: (blob | None, error | None); error is ('encode', pos) when
        rule pos cannot be encoded, ('oversize', size, ng_size) when the
        blob does not fit, None on success or silent refusal.
    """
    result = (None, None)
    codec = _codec()
    try:
        encoded_rules = []
        for pos, rule in enumerate(ng_rules):
            conditions = []
            for cond in rule.get('conditions', []):
                entry = {'logic': cond.get('logic', 'LAST'),
                         'basic': cond.get('basic', 'EQUAL'),
                         'par': cond.get('par', 'UNDEFINED'),
                         'value': int(cond.get('value', 0))}
                if cond.get('index') is not None:
                    entry['index'] = int(cond.get('index'))
                conditions.append(entry)
            built = codec.encode_ng_rule(int(rule.get('action', 0)),
                                         int(rule.get('action_par', 0)), conditions)
            if built is None:
                return (None, ('encode', pos))
            encoded_rules.append(built)
        size = 1 + sum(len(item) for item in encoded_rules)
        if int(ng_size) < size:
            return (None, ('oversize', size, int(ng_size)))
        blob = bytes([len(encoded_rules)]) + b''.join(encoded_rules)
        result = (blob + bytes(int(ng_size) - len(blob)), None)
    except (ValueError, TypeError, AttributeError):
        pass
    return result


def toggle_ext_flag(std_row: dict, bit: int, enabled: bool) -> dict:
    """Flip one EXT match flag in the std row actionPar (pure).

    The EXT flag byte lives in the std row actionPar (vscp_dm.h
    VSCP_DM_EXTFLAG_*); flipping it dirties both the std row (actionPar
    travels with it) and the EXT row (flags gate matching).

    Args:
        std_row: Writable std row dict ('std' sub-dict with action_par).
        bit: Flag bit to set/clear.
        enabled: New flag state.

    Returns:
        dict: {'std_action_par': int, 'dirty_std': True, 'dirty_ext': True}.
    """
    current = int(std_row.get('std', {}).get('action_par', 0)) & 0xFF
    if True is enabled:
        updated = current | int(bit)
    else:
        updated = current & ~int(bit)
    return {'std_action_par': int(updated) & 0xFF,
            'dirty_std': True, 'dirty_ext': True}


def coverage_of(mask: int, filt: int, bits: int) -> list:
    """Lists every id one mask/filter pair catches (no Tk).

    Args:
        mask: Mask value (already width-clamped by the caller domain).
        filt: Filter value (bits outside the mask are ignored).
        bits: Address width: 9 for classes, 8 for types.

    Returns:
        list: Ascending caught ids.
    """
    result = []
    try:
        width = int(bits)
        full = (1 << width) - 1
        mval = int(mask) & full
        fval = int(filt) & mval
        result = [cand for cand in range(1 << width)
                  if fval == (cand & mval)]
    except (ValueError, TypeError, AttributeError):
        pass
    return result


def split_class9(mask9: int, filter9: int) -> dict:
    """Splits a 9-bit class mask/filter into bus bytes (no Tk).

    The 9th bit travels in the std row flags (vscp_dm.h
    CLASS_MASK_BIT8/CLASS_FILTER_BIT8); the low byte in class_mask /
    class_filter. The editor writes through this split so the codec,
    the bus payload and the checkbox coverage never diverge.

    Args:
        mask9: 9-bit class mask.
        filter9: 9-bit class filter.

    Returns:
        dict: {'mask_lo', 'filter_lo', 'flag_mask_bit', 'flag_filter_bit'}.
    """
    result = {'mask_lo': 0, 'filter_lo': 0,
              'flag_mask_bit': False, 'flag_filter_bit': False}
    try:
        mval = int(mask9) & 0x1FF
        fval = int(filter9) & mval
        result = {'mask_lo': mval & 0xFF, 'filter_lo': fval & 0xFF,
                  'flag_mask_bit': True if 0 != mval & 0x100 else False,
                  'flag_filter_bit': True if 0 != fval & 0x100 else False}
    except (ValueError, TypeError, AttributeError):
        pass
    return result


def synthesize_mask(values: list, bits: int) -> dict:
    """Builds one DM mask/filter pair from a multi-select value set.

    A mask bit survives only when every selected value agrees on it
    (shared-bit AND); filter carries those shared bits, zeroed outside
    the mask. The firmware compares `filter != (mask & class)`, so a
    stray filter bit would silence the row — zeroing is load-bearing.

    Args:
        values: Selected class/type ids (ints, empty means match-all).
        bits: Address width: 9 for classes, 8 for types.

    Returns:
        dict: {'mask', 'filter', 'exact', 'extra'}; exact is True when
        the pair catches exactly the selected set, extra lists caught
        non-selected ids (ascending) when the set is no boolean cube.
    """
    result = {'mask': 0, 'filter': 0, 'exact': True, 'extra': []}
    try:
        width = int(bits)
        picked = sorted({int(val) for val in values
                         if 0 <= int(val) < (1 << width)})
        if not picked:
            return result
        full = (1 << width) - 1
        mask = full
        first = picked[0]
        for val in picked[1:]:
            mask &= ~(first ^ val) & full
        filt = first & mask
        caught = coverage_of(mask, filt, width)
        picked_set = set(picked)
        extra = [cand for cand in caught if cand not in picked_set]
        result = {'mask': mask & full, 'filter': filt & full,
                  'exact': not extra, 'extra': extra}
    except (ValueError, TypeError, AttributeError):
        pass
    return result


def exclude_from_mask(keep: list, drop: int, bits: int) -> dict:
    """Narrows a mask so one id is no longer caught (best effort).

    One DM mask/filter pair cannot express every set: keeping 0,2,3,13,20
    still catches 1 because 1 differs from 2/3 only in bit 0 while 2 and
    3 differ in that same bit (the bit can never enter the mask). When
    the plain mask of `keep` still catches `drop`, this searches for the
    smallest extra set of kept ids whose removal makes `drop` unreachable
    — the user asked for exclusion, so sacrificing the fewest other ids
    is the honest best effort. Deterministic: tries removals by
    increasing size, lexicographic order.

    Args:
        keep: Ids the user keeps selected.
        drop: Id the user just unchecked (must stop being caught).
        bits: Address width (9 classes, 8 types).

    Returns:
        dict: {'mask', 'filter', 'kept', 'removed', 'possible'}; kept is
        the final id set, removed lists sacrificed ids (empty when no
        sacrifice was needed), possible is False when even an empty set
        cannot exclude drop (cannot happen for a positive id, but the
        caller must not loop forever).
    """
    result = {'mask': 0, 'filter': 0, 'kept': [], 'removed': [],
              'possible': True}
    try:
        from itertools import combinations
        width = int(bits)
        full = (1 << width) - 1
        drop_id = int(drop) & full
        kept = sorted({int(val) & full for val in keep if 0 <= int(val) < (1 << width)})
        kept = [val for val in kept if val != drop_id]

        def pair_for(values):
            if not values:
                return {'mask': 0, 'filter': 0}
            mask = full
            first = values[0]
            for val in values[1:]:
                mask &= ~(first ^ val) & full
            return {'mask': mask & full, 'filter': first & mask & full}

        def catches(pair):
            return drop_id in coverage_of(pair['mask'], pair['filter'], width)

        pair = pair_for(kept)
        removed = []
        possible = True
        if catches(pair):
            possible = False
            for size in range(1, len(kept) + 1):
                found = None
                for victims in combinations(kept, size):
                    trial = [val for val in kept if val not in victims]
                    trial_pair = pair_for(trial)
                    if not catches(trial_pair):
                        found = (victims, trial, trial_pair)
                        break
                if found is not None:
                    removed = list(found[0])
                    kept = found[1]
                    pair = found[2]
                    possible = True
                    break
        result = {'mask': pair['mask'], 'filter': pair['filter'],
                  'kept': kept, 'removed': removed, 'possible': possible}
    except (ValueError, TypeError, AttributeError):
        pass
    return result


def ng_remove_condition(conditions: list, pos: int) -> list:
    """
    Drops one NG condition, keeping the chain semantics intact.

    In the NG rule format a condition carries the logic operator that
    combines it with the NEXT condition (the engine evaluates the
    previous row's operator against the current row). Removing a row
    hands its operator to the previous row, because that is the
    operator of the surviving connection; removing the last row marks
    the new last row LAST.

    Args:
        conditions: List of condition dicts ('logic', 'basic', 'par',
            'index', 'value', 'first').
        pos: 0-based index to remove.

    Returns:
        list: New condition list (input unchanged).
    """
    items = [dict(cond) for cond in conditions]
    if not 0 <= pos < len(items):
        return items
    dropped = items.pop(pos)
    if 0 < pos < len(items):
        items[pos - 1]['logic'] = dropped.get('logic', 'LAST')
    for index, cond in enumerate(items):
        cond['first'] = 0 == index
    if items:
        items[-1]['logic'] = 'LAST'
    return items


def ng_move_condition(conditions: list, pos: int, delta: int) -> list:
    """
    Moves one NG condition up/down, keeping operators at their positions.

    The operator between two neighbours belongs to the earlier row, so a
    move swaps the condition content only: each position keeps its
    operator (which describes the connection at that position), and the
    boundaries stay FIRST (no operator shown) and LAST (chain end).

    Args:
        conditions: List of condition dicts.
        pos: 0-based index to move.
        delta: -1 up, +1 down.

    Returns:
        list: New condition list (input unchanged).
    """
    items = [dict(cond) for cond in conditions]
    target = pos + int(delta)
    if not (0 <= pos < len(items) and 0 <= target < len(items)):
        return items
    op_pos = items[pos].get('logic', 'LAST')
    op_target = items[target].get('logic', 'LAST')
    items[pos], items[target] = items[target], items[pos]
    items[pos]['logic'] = op_pos
    items[target]['logic'] = op_target
    for index, cond in enumerate(items):
        cond['first'] = 0 == index
    if items:
        items[-1]['logic'] = 'LAST'
    return items
