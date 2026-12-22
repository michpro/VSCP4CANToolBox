"""
Decision Matrix codec module.

Pure encode/decode logic for VSCP Decision Matrix variants. No GUI, no
transport — the GUI tab (`gui/tab_dm.py`) and tests consume this module.

Three variants (detection order matters — see `detect()`):

1. Standard Level I rows (spec `vscp_decision_matrix.md`):
   8 bytes [oaddr|flags|classMask|classFilter|typeMask|typeFilter|action|actionPar].
   Class match is 9-bit: flags bit1 = mask bit8, flags bit0 = filter bit8.

2. DM EXTENSION (BlueAndi-only, NOT in the spec — see `vscp_dm.h`):
   +8 bytes per row in a second PS area ([zone|subZone|par0|par3|par4|par5|action|actionPar]).
   Active per-row: standard row action == 0xFF (VSCP_DM_ACTION_EXTENDED_DM),
   standard actionPar becomes extFlags (MATCH_PAR_0/3/4/5, zone/subzone from
   the EXT row instead of the node config).

3. DM NEXT GENERATION (BlueAndi-only, NOT in the spec — see `vscp_dm_ng.h`):
   binary rule set on its own page: [ruleCnt][rule...],
   rule = [size][actionId][actionPar][cond...],
   cond = [logicOp|basicOp][parId][dataIndex?][value] (+2nd value byte for CLASS).
   Operators: basicOp = byte & 0x0F (7 variants), logicOp = byte & 0xF0
   (LAST/AND/OR). First condition initializes the result; AND/OR combine
   with short-circuit. Any format error makes the rule false.

Detection (all passive reads, no writes):
- GET_MATRIX_INFO (Type 33 -> Type 34): data = [rows, offset, pageMSB, pageLSB].
  rows == 0 -> no standard DM (node may still have NG — check separately).
  The firmware always answers (vscp_core.c always sends Type 34, zeros when
  ENABLE_DM is off), so no response means offline — not "no DM".
- EXT: any standard row with action == 0xFF. The EXT bytes live in a
  separate PS area (vscp_ps.c VSCP_PS_ADDR_DM_EXTENSION) with no bus
  register window of its own: the tool reads/writes them through the
  page AFTER the last standard row page (offset 0), mirroring the PS
  layout (std block, then ext block of the same size).
- NG: byte 0 of the MDF-declared <dm-ng> page > 0 (rule count). Without
  the declaration the tab never probes for NG: a blind read could
  misparse unrelated registers as rules (and overwrite them on write).
  The rule-set size comes from the same <dm-ng size/> attribute.

Type reference (canonical names used by `gui/tab_dm.py`):

    std row fields: oaddr, flags, class_mask, class_filter, type_mask,
        type_filter, action, action_par
    flags bits: ENABLE=0x80, CHECK_OADDR=0x40, HARDCODED=0x20,
        MATCH_ZONE=0x10, MATCH_SUBZONE=0x08, CLASS_MASK_BIT8=0x02,
        CLASS_FILTER_BIT8=0x01
    ext row fields: zone, sub_zone, par0, par3, par4, par5, action, action_par
    ext flags (stored in std action_par when action == 0xFF):
        MATCH_PAR_0=0x01, MATCH_PAR_3=0x02, MATCH_PAR_4=0x04,
        MATCH_PAR_5=0x08
    NG basic ops: UNDEFINED=0, EQUAL=1, LOWER=2, GREATER=3,
        LOWER_EQUAL=4, GREATER_EQUAL=5, MASK=6
    NG logic ops: LAST=0x00, AND=0x10, OR=0x20
    NG par ids: 0 UNDEFINED, 1 CLASS, 2 TYPE, 3 OADDR, 4 HARD_CODED,
        5 PRIORITY, 6 ZONE, 7 SUB_ZONE, 8 DATA_NUM, 9..15 DATA0..DATA6,
        16 DATA (+index byte), 17 = count (invalid)

@file dm_codec.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from typing import Any


# ------------------------------------------------------------------
# Standard Level I row
# ------------------------------------------------------------------

FLAG_ENABLE = 0x80
FLAG_CHECK_OADDR = 0x40
FLAG_HARDCODED = 0x20
FLAG_MATCH_ZONE = 0x10
FLAG_MATCH_SUBZONE = 0x08
FLAG_CLASS_MASK_BIT8 = 0x02
FLAG_CLASS_FILTER_BIT8 = 0x01

ACTION_NOP = 0x00
ACTION_EXTENDED_DM = 0xFF

ROW_SIZE = 8

_STD_FIELDS = ('oaddr', 'flags', 'class_mask', 'class_filter',
               'type_mask', 'type_filter', 'action', 'action_par')


def decode_std_row(raw: bytes | list) -> dict | None:
    """
    Decode 8 register bytes to a standard DM row dict.

    Args:
        raw: 8 bytes (MSB first, bus order).

    Returns:
        dict | None: Row fields, or None when input is not 8 bytes.
    """
    result = None
    try:
        data = list(bytes(raw))
        if ROW_SIZE == len(data):
            result = dict(zip(_STD_FIELDS, data))
    except (ValueError, TypeError):
        pass
    return result


def encode_std_row(row: dict) -> bytes | None:
    """
    Encode a standard DM row dict to 8 bytes.

    Args:
        row: Dict with _STD_FIELDS keys (missing keys default to 0).

    Returns:
        bytes | None: 8 bytes, or None when a value is out of byte range.
    """
    result = None
    try:
        values = [int(row.get(name, 0)) & 0xFF for name in _STD_FIELDS]
        if all(0 <= int(row.get(name, 0)) <= 0xFF for name in _STD_FIELDS):
            result = bytes(values)
    except (ValueError, TypeError, AttributeError):
        pass
    return result


def class_match(row: dict) -> tuple[int, int]:
    """
    Combine 9-bit class mask/filter (flags carry bit 8).

    Args:
        row: Decoded standard row dict.

    Returns:
        tuple: (mask9, filter9) as 9-bit ints.
    """
    mask = int(row.get('class_mask', 0)) & 0xFF
    filt = int(row.get('class_filter', 0)) & 0xFF
    flags = int(row.get('flags', 0)) & 0xFF
    if 0 != flags & FLAG_CLASS_MASK_BIT8:
        mask |= 0x100
    if 0 != flags & FLAG_CLASS_FILTER_BIT8:
        filt |= 0x100
    return mask, filt


def describe_std_row(row: dict) -> str:
    """
    One-paragraph human description of a standard row.

    Args:
        row: Decoded standard row dict.

    Returns:
        str: Human-readable rule description.
    """
    if row.get('action', 0) == ACTION_NOP and not row.get('flags', 0) & FLAG_ENABLE:
        return 'Empty row (disabled, action NOP).'
    parts = []
    if row.get('flags', 0) & FLAG_ENABLE:
        parts.append('enabled')
    else:
        parts.append('DISABLED')
    mask, filt = class_match(row)
    if 0 == mask:
        parts.append('any class')
    elif 0x1FF == mask:
        parts.append(f'class {filt:d}')
    else:
        parts.append(f'class mask 0x{mask:03X} filter {filt:d}')
    type_mask = int(row.get('type_mask', 0)) & 0xFF
    type_filter = int(row.get('type_filter', 0)) & 0xFF
    if 0 == type_mask:
        parts.append('any type')
    else:
        parts.append(f'type mask 0x{type_mask:02X} filter {type_filter:d}')
    if row.get('flags', 0) & FLAG_CHECK_OADDR:
        parts.append(f"only from node 0x{int(row.get('oaddr', 0)):02X}")
    if row.get('flags', 0) & FLAG_MATCH_ZONE:
        parts.append('zone must match')
    if row.get('flags', 0) & FLAG_MATCH_SUBZONE:
        parts.append('sub-zone must match')
    if row.get('action', 0) == ACTION_EXTENDED_DM:
        parts.append('-> EXTENSION row (see ext flags 0x%02X)' % (int(row.get('action_par', 0)) & 0xFF))
    else:
        parts.append('-> action 0x%02X par 0x%02X' % (int(row.get('action', 0)) & 0xFF,
                                                     int(row.get('action_par', 0)) & 0xFF))
    return 'When ' + ', '.join(parts[1:]) + '; row ' + parts[0] + '.'


# ------------------------------------------------------------------
# DM EXTENSION row
# ------------------------------------------------------------------

EXTFLAG_MATCH_PAR_0 = 0x01
EXTFLAG_MATCH_PAR_3 = 0x02
EXTFLAG_MATCH_PAR_4 = 0x04
EXTFLAG_MATCH_PAR_5 = 0x08

_EXT_FIELDS = ('zone', 'sub_zone', 'par0', 'par3', 'par4', 'par5',
               'action', 'action_par')


def decode_ext_row(raw: bytes | list) -> dict | None:
    """
    Decode 8 register bytes to an EXTENSION row dict.

    Args:
        raw: 8 bytes (MSB first, bus order).

    Returns:
        dict | None: Row fields, or None when input is not 8 bytes.
    """
    result = None
    try:
        data = list(bytes(raw))
        if ROW_SIZE == len(data):
            result = dict(zip(_EXT_FIELDS, data))
    except (ValueError, TypeError):
        pass
    return result


def encode_ext_row(row: dict) -> bytes | None:
    """
    Encode an EXTENSION row dict to 8 bytes.

    Args:
        row: Dict with _EXT_FIELDS keys (missing keys default to 0).

    Returns:
        bytes | None: 8 bytes, or None when a value is out of range.
    """
    result = None
    try:
        values = [int(row.get(name, 0)) & 0xFF for name in _EXT_FIELDS]
        if all(0 <= int(row.get(name, 0)) <= 0xFF for name in _EXT_FIELDS):
            result = bytes(values)
    except (ValueError, TypeError, AttributeError):
        pass
    return result


def describe_ext_row(ext: dict, ext_flags: int = 0) -> str:
    """
    Human description of an EXTENSION row.

    Args:
        ext: Decoded EXT row dict.
        ext_flags: extFlags from the linked standard row actionPar.

    Returns:
        str: Human-readable description.
    """
    parts = []
    if ext_flags & (EXTFLAG_MATCH_PAR_0 | EXTFLAG_MATCH_PAR_3 | EXTFLAG_MATCH_PAR_4 | EXTFLAG_MATCH_PAR_5):
        checks = []
        if ext_flags & EXTFLAG_MATCH_PAR_0:
            checks.append('data[0]==0x%02X' % (int(ext.get('par0', 0)) & 0xFF))
        if ext_flags & EXTFLAG_MATCH_PAR_3:
            checks.append('data[3]==0x%02X' % (int(ext.get('par3', 0)) & 0xFF))
        if ext_flags & EXTFLAG_MATCH_PAR_4:
            checks.append('data[4]==0x%02X' % (int(ext.get('par4', 0)) & 0xFF))
        if ext_flags & EXTFLAG_MATCH_PAR_5:
            checks.append('data[5]==0x%02X' % (int(ext.get('par5', 0)) & 0xFF))
        parts.append('payload ' + ' and '.join(checks))
    parts.append('zone 0x%02X sub-zone 0x%02X' % (int(ext.get('zone', 0)) & 0xFF,
                                                 int(ext.get('sub_zone', 0)) & 0xFF))
    parts.append('-> action 0x%02X par 0x%02X' % (int(ext.get('action', 0)) & 0xFF,
                                                 int(ext.get('action_par', 0)) & 0xFF))
    return 'EXT: ' + ', '.join(parts) + '.'


# ------------------------------------------------------------------
# DM NEXT GENERATION rule set
# ------------------------------------------------------------------

NG_BASIC_UNDEFINED = 0
NG_BASIC_EQUAL = 1
NG_BASIC_LOWER = 2
NG_BASIC_GREATER = 3
NG_BASIC_LOWER_EQUAL = 4
NG_BASIC_GREATER_EQUAL = 5
NG_BASIC_MASK = 6
NG_BASIC_MAX = 7

NG_LOGIC_LAST = 0x00
NG_LOGIC_AND = 0x10
NG_LOGIC_OR = 0x20

NG_PAR_UNDEFINED = 0
NG_PAR_CLASS = 1
NG_PAR_TYPE = 2
NG_PAR_OADDR = 3
NG_PAR_HARD_CODED = 4
NG_PAR_PRIORITY = 5
NG_PAR_ZONE = 6
NG_PAR_SUB_ZONE = 7
NG_PAR_DATA_NUM = 8
NG_PAR_DATA0 = 9
NG_PAR_DATA6 = 15
NG_PAR_DATA = 16
NG_PAR_MAX = 17

# DATA0..DATA6 are dedicated par ids (fixed index, no extra index byte).
_DATA_ALIAS = {'DATA0': 0, 'DATA1': 1, 'DATA2': 2, 'DATA3': 3,
               'DATA4': 4, 'DATA5': 5, 'DATA6': 6}
_DATA_ALIAS_REV = {idx: name for name, idx in _DATA_ALIAS.items()}

NG_SIZE_MIN = 6
NG_RULE_MAX_SIZE = 40

NG_BASIC_NAMES = {0: 'UNDEFINED', 1: 'EQUAL', 2: 'LOWER', 3: 'GREATER',
                  4: 'LOWER_EQUAL', 5: 'GREATER_EQUAL', 6: 'MASK'}
NG_LOGIC_NAMES = {0x00: 'LAST', 0x10: 'AND', 0x20: 'OR'}
NG_PAR_NAMES = {0: 'UNDEFINED', 1: 'CLASS', 2: 'TYPE', 3: 'OADDR',
                4: 'HARD_CODED', 5: 'PRIORITY', 6: 'ZONE', 7: 'SUB_ZONE',
                8: 'DATA_NUM', 9: 'DATA0', 10: 'DATA1', 11: 'DATA2',
                12: 'DATA3', 13: 'DATA4', 14: 'DATA5', 15: 'DATA6',
                16: 'DATA[x]'}


def decode_ng_ruleset(blob: bytes | list) -> dict:
    """
    Decode a raw NG rule-set byte string to rules.

    Mirrors vscp_dm_ng_getFirstRule/getNextRule + getDecisionResult parsing
    (bounds-checked; malformed rules are reported, not raised).

    Args:
        blob: Full rule-set bytes (byte 0 = rule count).

    Returns:
        dict: {'rule_count': int, 'rules': [rule, ...], 'errors': [(rule_no, pos), ...]}
        where rule = {'size': int, 'action': int, 'action_par': int,
                      'conditions': [{'logic': str, 'basic': str, 'par': str,
                                     'index': int|None, 'value': int}, ...],
                      'raw': bytes, 'valid': bool}.
    """
    result: dict[str, Any] = {'rule_count': 0, 'rules': [], 'errors': []}
    try:
        data = list(bytes(blob))
    except (ValueError, TypeError):
        return result
    if not data:
        return result
    declared = data[0]
    result['rule_count'] = declared
    cursor = 1
    rule_no = 0
    while cursor < len(data) and rule_no < declared:
        rule_no += 1
        if cursor >= len(data):
            result['errors'].append((rule_no, 0))
            break
        size = data[cursor]
        if size < NG_SIZE_MIN or NG_RULE_MAX_SIZE < size or len(data) - cursor < size:
            result['errors'].append((rule_no, cursor))
            break
        raw = bytes(data[cursor:cursor + size])
        rule = _decode_ng_rule(raw)
        rule['raw'] = raw
        result['rules'].append(rule)
        if False is rule.get('valid', False):
            result['errors'].append((rule_no, rule.get('error_pos', 0)))
        cursor += size
    return result


def _decode_ng_rule(raw: bytes) -> dict:
    """
    Decode one NG rule (size byte included).

    Args:
        raw: Rule bytes starting with the size byte.

    Returns:
        dict: Rule record (see decode_ng_ruleset), valid=False on format error.
    """
    rule: dict[str, Any] = {'size': raw[0] if raw else 0, 'action': 0,
                             'action_par': 0, 'conditions': [], 'valid': False,
                             'error_pos': 0}
    try:
        if len(raw) < NG_SIZE_MIN or raw[0] != len(raw) or NG_RULE_MAX_SIZE < len(raw):
            rule['error_pos'] = 0
            return rule
        rule['action'] = raw[1]
        rule['action_par'] = raw[2]
        idx = 3
        first = True
        prev_logic = NG_LOGIC_LAST
        done = False
        while not done:
            if len(raw) - idx < 2:
                rule['error_pos'] = idx
                return rule
            op_byte = raw[idx]
            idx += 1
            basic = op_byte & 0x0F
            logic = op_byte & 0xF0
            if NG_BASIC_MAX <= basic or logic not in (NG_LOGIC_LAST, NG_LOGIC_AND, NG_LOGIC_OR):
                rule['error_pos'] = idx - 1
                return rule
            par_id = raw[idx]
            idx += 1
            if NG_PAR_MAX <= par_id:
                rule['error_pos'] = idx - 1
                return rule
            data_index = None
            if NG_PAR_DATA == par_id:
                if len(raw) <= idx:
                    rule['error_pos'] = idx
                    return rule
                data_index = raw[idx]
                idx += 1
            if len(raw) <= idx:
                rule['error_pos'] = idx
                return rule
            value = raw[idx]
            idx += 1
            if NG_PAR_CLASS == par_id:
                if len(raw) <= idx:
                    rule['error_pos'] = idx
                    return rule
                value = (value << 8) | raw[idx]
                idx += 1
            cond = {'logic': NG_LOGIC_NAMES[logic], 'basic': NG_BASIC_NAMES[basic],
                    'par': NG_PAR_NAMES.get(par_id, '?%d' % par_id),
                    'index': data_index, 'value': value, 'first': first}
            rule['conditions'].append(cond)
            if True is first and NG_LOGIC_LAST != logic:
                # First condition must chain LAST only implicitly; the next
                # condition's logic byte decides combination. Accept and move on.
                pass
            first = False
            # LAST ends the rule only as chain logic (not on the first
            # condition, whose logic byte is implicit — see comment above).
            # A single-condition rule ends by consuming the buffer.
            if NG_LOGIC_LAST == logic and 1 < len(rule['conditions']):
                done = True
            elif idx >= len(raw):
                done = True
            prev_logic = logic
            _ = prev_logic
        # Trailing bytes beyond the LAST condition mean a malformed rule.
        if idx != len(raw):
            rule['error_pos'] = idx
            return rule
        # Trailing bytes beyond the LAST condition mean a malformed rule.
        if idx != len(raw):
            rule['error_pos'] = idx
            return rule
        rule['valid'] = True
    except (IndexError, TypeError):
        rule['error_pos'] = 0
    return rule


def describe_ng_rule(rule: dict, number: int = 1) -> str:
    """
    One-paragraph human description of a decoded NG rule.

    Args:
        rule: Decoded rule dict (see decode_ng_ruleset).
        number: 1-based rule number for the prefix.

    Returns:
        str: Human-readable description.
    """
    if False is rule.get('valid', False):
        return 'Rule %d: MALFORMED at byte %d (raw %s).' % (
            number, rule.get('error_pos', 0),
            ' '.join('%02X' % b for b in rule.get('raw', b'')))
    parts = []
    for cond in rule.get('conditions', []):
        text = '%s %s %d' % (cond['par'], cond['basic'], cond['value'])
        if cond.get('index') is not None:
            text = '%s[%d] %s %d' % (cond['par'], cond['index'], cond['basic'], cond['value'])
        if False is cond.get('first', False):
            text = cond['logic'] + ' ' + text
        parts.append(text)
    prefix = 'WHEN ' + ' '.join(parts) if parts else 'WHEN <no conditions>'
    return 'Rule %d: %s -> action 0x%02X par 0x%02X.' % (
        number, prefix, rule.get('action', 0) & 0xFF, rule.get('action_par', 0) & 0xFF)


def encode_ng_rule(action: int, action_par: int, conditions: list) -> bytes | None:
    """
    Encode one NG rule from structured conditions.

    Args:
        action: Action id byte.
        action_par: Action parameter byte.
        conditions: [{'logic': 'LAST'|'AND'|'OR', 'basic': name|int,
            'par': name|int, 'index': int|None (DATA only),
            'value': int}, ...]. CLASS value may be 0..511 (2 bytes).

    Returns:
        bytes | None: Rule bytes (size byte included), or None when invalid.
    """
    result = None
    try:
        logic_map = {'LAST': NG_LOGIC_LAST, 'AND': NG_LOGIC_AND, 'OR': NG_LOGIC_OR}
        basic_map = {name: code for code, name in NG_BASIC_NAMES.items()}
        par_map = {name: code for code, name in NG_PAR_NAMES.items() if '?' not in name}
        out = [0, int(action) & 0xFF, int(action_par) & 0xFF]
        for pos, cond in enumerate(conditions):
            logic = cond.get('logic', 'LAST')
            logic_code = logic_map.get(str(logic).upper(), NG_LOGIC_LAST) if isinstance(logic, str) else int(logic)
            basic = cond.get('basic', 'EQUAL')
            basic_code = basic_map.get(str(basic).upper(), NG_BASIC_EQUAL) if isinstance(basic, str) else int(basic)
            par = cond.get('par', 'UNDEFINED')
            par_code = NG_PAR_UNDEFINED
            if isinstance(par, str):
                par_name = str(par).upper()
                if par_name in _DATA_ALIAS:
                    # DATA0..DATA6 are dedicated par ids (no index byte).
                    par_code = NG_PAR_DATA0 + _DATA_ALIAS[par_name]
                elif 'DATA' == par_name:
                    par_code = NG_PAR_DATA  # generic DATA + index byte
                else:
                    par_code = par_map.get(par_name, NG_PAR_UNDEFINED)
            else:
                par_code = int(par)
            if not 0 <= basic_code < NG_BASIC_MAX or logic_code not in (NG_LOGIC_LAST, NG_LOGIC_AND, NG_LOGIC_OR):
                return None
            if not 0 <= par_code < NG_PAR_MAX:
                return None
            if 0 == pos and NG_LOGIC_LAST != logic_code:
                # The first condition has nothing before it, but its
                # byte still chains to the NEXT condition (the engine
                # reads it as logicOpPrev), so AND/OR stays.
                pass
            out.append((logic_code & 0xF0) | (basic_code & 0x0F))
            out.append(par_code & 0xFF)
            value = int(cond.get('value', 0))
            if NG_PAR_DATA == par_code:
                # Generic DATA[x]: extra index byte + 1 value byte.
                index = int(cond.get('index', 0))
                out.append(index & 0xFF)
                if not 0 <= value <= 0xFF:
                    return None
                out.append(value & 0xFF)
            elif NG_PAR_CLASS == par_code:
                if not 0 <= value <= 0x1FF:
                    return None
                out.append((value >> 8) & 0xFF)
                out.append(value & 0xFF)
            else:
                if not 0 <= value <= 0xFF:
                    return None
                out.append(value & 0xFF)
            if pos == len(conditions) - 1 and NG_LOGIC_LAST != logic_code:
                return None
        out[0] = len(out)
        if out[0] < NG_SIZE_MIN or NG_RULE_MAX_SIZE < out[0]:
            return None
        result = bytes(out)
    except (ValueError, TypeError, AttributeError, KeyError):
        pass
    return result


# ------------------------------------------------------------------
# Bus address helpers (mirror vscp_dm.c page math, BlueAndi-only parts)
# ------------------------------------------------------------------


def std_row_location(row_index: int, start_page: int, start_offset: int) -> tuple[int, int]:
    """
    Register location of one standard row.

    Mirrors the non-paged branch of vscp_dm_calculateMatrixIndex: a linear
    byte index from the DM start.

    Args:
        row_index: 0-based row number.
        start_page: DM start page (from GET_MATRIX_INFO).
        start_offset: DM start offset (from GET_MATRIX_INFO).

    Returns:
        tuple: (page, offset) of the row's first byte.
    """
    linear = int(start_offset) + int(row_index) * ROW_SIZE
    return int(start_page) + linear // 256, linear % 256


def ext_row_location(row_index: int, row_count: int, start_page: int,
                      start_offset: int) -> tuple[int, int]:
    """
    Register location of one EXT row.

    The EXT block is a second PS area of the same size, exposed through
    the register window right after the standard block: same row index,
    shifted by row_count * 8 bus bytes from the standard start.

    Args:
        row_index: 0-based row number.
        row_count: Standard row count (defines the EXT block shift).
        start_page: DM start page (from GET_MATRIX_INFO).
        start_offset: DM start offset (from GET_MATRIX_INFO).

    Returns:
        tuple: (page, offset) of the EXT row's first byte.
    """
    linear = int(start_offset) + (int(row_count) + int(row_index)) * ROW_SIZE
    return int(start_page) + linear // 256, linear % 256


def detect_variants(matrix_info: dict | None, std_rows: list,
                     ng_rule_count: int | None) -> dict:
    """
    Decide which DM blocks the tab may render (adaptive layout input).

    Args:
        matrix_info: GET_MATRIX_INFO result (None when offline).
        std_rows: Decoded standard rows ([] when unread).
        ng_rule_count: Byte 0 of the NG page (None when unchecked).

    Returns:
        dict: {'std': bool, 'ext': bool, 'paged': bool, 'ng': bool,
               'rows': int, 'page': int, 'offset': int} — no block is
               rendered for a False flag, so a plain node shows std only
               (or a friendly 'no DM' state when rows == 0 and no NG).
    """
    rows = int(matrix_info.get('rows', 0)) if matrix_info else 0
    page = int(matrix_info.get('page', 1)) if matrix_info else 1
    offset = int(matrix_info.get('offset', 0)) if matrix_info else 0
    has_std = 0 < rows
    has_ext = has_std and any(
        ACTION_EXTENDED_DM == int(row.get('action', 0)) for row in std_rows)
    has_ng = ng_rule_count is not None and 0 < int(ng_rule_count)
    return {'std': has_std, 'ext': has_ext, 'paged': False,
            'ng': has_ng, 'rows': rows, 'page': page, 'offset': offset}
