"""Behavioural tests for vscp.dm_codec (pure DM row logic, no GUI/transport).

Expectations from the module docstring: 8-byte STD rows, 8-byte EXT rows,
NG rule sets with size-prefixed rules, bus address helpers mirroring
vscp_dm.c page math.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'vscp'))

import dm_codec as dm


def test_std_row_roundtrip():
    row = {'oaddr': 0x10, 'flags': 0xC0, 'class_mask': 0xFF,
           'class_filter': 0x14, 'type_mask': 0xFF, 'type_filter': 0x06,
           'action': 0x01, 'action_par': 0x00}
    raw = dm.encode_std_row(row)
    assert raw == bytes([0x10, 0xC0, 0xFF, 0x14, 0xFF, 0x06, 0x01, 0x00])
    assert dm.decode_std_row(raw) == row


def test_std_row_bad_length():
    assert dm.decode_std_row(bytes([1, 2, 3])) is None
    assert dm.decode_std_row(bytes(range(9))) is None
    assert dm.decode_std_row([]) is None
    assert dm.decode_std_row(None) is None


def test_std_row_out_of_range_rejected():
    row = {'oaddr': 0x10, 'flags': 0xC0, 'class_mask': 0xFF,
           'class_filter': 0x14, 'type_mask': 0xFF, 'type_filter': 0x06,
           'action': 0x100, 'action_par': 0x00}
    assert dm.encode_std_row(row) is None


def test_class_match_9bit():
    row = {'class_mask': 0xFF, 'class_filter': 0x14,
           'flags': dm.FLAG_CLASS_MASK_BIT8 | dm.FLAG_CLASS_FILTER_BIT8}
    assert dm.class_match(row) == (0x1FF, 0x114)
    row2 = {'class_mask': 0, 'class_filter': 0, 'flags': 0}
    assert dm.class_match(row2) == (0, 0)


def test_class_match_exact_class():
    row = {'class_mask': 0xFF, 'class_filter': 0x14,
           'flags': dm.FLAG_CLASS_MASK_BIT8 | dm.FLAG_CLASS_FILTER_BIT8}
    mask, filt = dm.class_match(row)
    assert mask == 0x1FF and filt == 0x114


def test_describe_empty_row():
    assert 'Empty row' in dm.describe_std_row({'action': 0, 'flags': 0})


def test_describe_enabled_row():
    # 9-bit class: mask 0x1FF + filter low 0x14 + filter-bit8 -> filter 0x114 = 276
    row_full = {'oaddr': 0, 'flags': 0x80 | 0x02 | 0x01, 'class_mask': 0xFF,
                'class_filter': 0x14, 'type_mask': 0, 'type_filter': 0,
                'action': 1, 'action_par': 0}
    text = dm.describe_std_row(row_full)
    assert 'enabled' in text and 'class 276' in text


def test_describe_partial_mask():
    row = {'oaddr': 0, 'flags': 0x80, 'class_mask': 0xFF,
           'class_filter': 20, 'type_mask': 0, 'type_filter': 0,
           'action': 1, 'action_par': 0}
    text = dm.describe_std_row(row)
    assert 'class mask 0x0FF' in text


def test_ext_row_roundtrip():
    row = {'zone': 1, 'sub_zone': 2, 'par0': 5, 'par3': 0, 'par4': 0,
           'par5': 0, 'action': 3, 'action_par': 7}
    raw = dm.encode_ext_row(row)
    assert len(raw) == 8
    assert dm.decode_ext_row(raw) == row


def test_ext_row_bad_length():
    assert dm.decode_ext_row(bytes([1, 2])) is None
    assert dm.encode_ext_row({'zone': 300}) is None


def test_ng_rule_roundtrip_single_condition():
    conds = [{'logic': 'LAST', 'basic': 'EQUAL', 'par': 'TYPE', 'value': 6}]
    raw = dm.encode_ng_rule(0x01, 0x00, conds)
    assert raw is not None and raw[0] == len(raw)
    ruleset = dm.decode_ng_ruleset(bytes([1]) + raw)
    assert ruleset['rule_count'] == 1
    assert not ruleset['errors']
    rule = ruleset['rules'][0]
    assert rule['valid'] and rule['action'] == 0x01
    assert rule['conditions'][0]['par'] == 'TYPE'
    assert rule['conditions'][0]['value'] == 6


def test_ng_rule_class_two_byte_value():
    conds = [{'logic': 'LAST', 'basic': 'EQUAL', 'par': 'CLASS', 'value': 0x114}]
    raw = dm.encode_ng_rule(0x02, 0x00, conds)
    assert raw is not None
    ruleset = dm.decode_ng_ruleset(bytes([1]) + raw)
    assert ruleset['rules'][0]['conditions'][0]['value'] == 0x114


def test_ng_rule_and_chain():
    conds = [{'logic': 'LAST', 'basic': 'EQUAL', 'par': 'TYPE', 'value': 6},
             {'logic': 'AND', 'basic': 'EQUAL', 'par': 'ZONE', 'value': 1},
             {'logic': 'LAST', 'basic': 'EQUAL', 'par': 'SUB_ZONE', 'value': 2}]
    # last condition must carry LAST: encode keeps input chain, decode ok
    raw = dm.encode_ng_rule(0x03, 0x01, conds[:2] + [{'logic': 'LAST', 'basic': 'EQUAL', 'par': 'SUB_ZONE', 'value': 2}])
    assert raw is not None
    ruleset = dm.decode_ng_ruleset(bytes([1]) + raw)
    assert ruleset['rules'][0]['valid']
    assert len(ruleset['rules'][0]['conditions']) == 3


def test_ng_malformed_reported_not_raised():
    ruleset = dm.decode_ng_ruleset(bytes([1, 3, 0xFF]))
    assert ruleset['errors']
    ruleset2 = dm.decode_ng_ruleset(b'')
    assert ruleset2 == {'rule_count': 0, 'rules': [], 'errors': []}
    assert dm.decode_ng_ruleset(None) == {'rule_count': 0, 'rules': [], 'errors': []}


def test_ng_encode_invalid_rejected():
    assert dm.encode_ng_rule(0x01, 0x00, []) is None  # empty -> too short
    conds = [{'logic': 'LAST', 'basic': 'EQUAL', 'par': 'TYPE', 'value': 0xFF}]
    assert dm.encode_ng_rule(0x01, 0x00, conds) is not None  # TYPE 1 byte max
    conds_big = [{'logic': 'LAST', 'basic': 'EQUAL', 'par': 'TYPE', 'value': 0x100}]
    assert dm.encode_ng_rule(0x01, 0x00, conds_big) is None  # > 1 byte
    conds_bad = [{'logic': 'LAST', 'basic': 'EQUAL', 'par': 'CLASS', 'value': 0x200}]
    assert dm.encode_ng_rule(0x01, 0x00, conds_bad) is None  # class > 9 bits


def test_std_row_location_page_math():
    assert dm.std_row_location(0, 1, 0) == (1, 0)
    assert dm.std_row_location(1, 1, 0) == (1, 8)
    assert dm.std_row_location(32, 1, 0) == (2, 0)  # 32*8=256 -> next page
    assert dm.std_row_location(0, 1, 250) == (1, 250)
    assert dm.std_row_location(1, 1, 250) == (2, 2)  # 250+8 wraps page


def test_ext_row_location_after_std_block():
    assert dm.ext_row_location(0, 4, 1, 0) == (1, 32)  # 4 rows * 8
    assert dm.ext_row_location(1, 4, 1, 0) == (1, 40)


def test_detect_variants_plain_node():
    info = dm.detect_variants({'rows': 0, 'page': 1, 'offset': 0}, [], None)
    assert info['std'] is False and info['ext'] is False and info['ng'] is False


def test_detect_variants_ext_flag():
    rows = [{'action': 0xFF}, {'action': 0x01}]
    info = dm.detect_variants({'rows': 2, 'page': 1, 'offset': 0}, rows, None)
    assert info['std'] is True and info['ext'] is True and info['ng'] is False


def test_detect_variants_ng():
    info = dm.detect_variants({'rows': 0, 'page': 1, 'offset': 0}, [], 3)
    assert info['ng'] is True
    info2 = dm.detect_variants(None, [], None)
    assert info2['std'] is False and info2['ng'] is False


def test_ng_first_condition_keeps_chain_operator():
    """The first condition's AND/OR links it to the second one.

    The engine evaluates condition i's logic byte against condition i+1
    (logicOpPrev), so forcing LAST on the first condition silently turns
    a two-condition rule into a one-condition rule.
    """
    conds = [{'logic': 'AND', 'basic': 'EQUAL', 'par': 'TYPE', 'value': 6},
             {'logic': 'LAST', 'basic': 'EQUAL', 'par': 'ZONE', 'value': 1}]
    raw = dm.encode_ng_rule(0x01, 0x00, conds)
    assert raw is not None
    decoded = dm.decode_ng_ruleset(bytes([1]) + raw)['rules'][0]['conditions']
    assert 'AND' == decoded[0]['logic']
    assert 'LAST' == decoded[1]['logic']
