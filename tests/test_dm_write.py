"""Tests for gui.dm_write: DM write-path address math without Tk.

Pins the exact bus spans and payloads the tab writes: std row address
math across page boundaries, EXT block location after the std block,
dirty-only pending keys, and NG blob sizing from the MDF declaration.
A refactor of the Tk tab must not silently move a write address.

@file test_dm_write.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

from gui_leaf_loader import load_gui_leaf

_write = load_gui_leaf('dm_write')
is_modified = _write.is_modified
read_span_for = _write.read_span_for
write_payload_for = _write.write_payload_for
pending_std_ext_keys = _write.pending_std_ext_keys
encode_ng_blob = _write.encode_ng_blob
toggle_ext_flag = _write.toggle_ext_flag
ng_remove_condition = _write.ng_remove_condition
ng_move_condition = _write.ng_move_condition

STD = {'oaddr': 0x00, 'flags': 0x90, 'class_mask': 0xFF, 'class_filter': 0x14,
       'type_mask': 0x00, 'type_filter': 0x00, 'action': 0x05, 'action_par': 0x01}
EXT = {'zone': 0x01, 'sub_zone': 0x02, 'par0': 0x01, 'par3': 0x05,
       'par4': 0x00, 'par5': 0x00, 'action': 0x06, 'action_par': 0x02}


def _rec(dirty_std=False, dirty_ext=False, ext=None):
    return {'std': dict(STD), 'ext': dict(ext) if ext is not None else None,
            'dirty_std': dirty_std, 'dirty_ext': dirty_ext}


def test_read_span_std_page_math():
    matrix = {'rows': 2, 'page': 1, 'offset': 0}
    assert read_span_for(matrix, ('std', 0)) == (1, 0, 8)
    assert read_span_for(matrix, ('std', 1)) == (1, 8, 8)


def test_read_span_wraps_page():
    matrix = {'rows': 40, 'page': 1, 'offset': 250}
    assert read_span_for(matrix, ('std', 1)) == (2, 2, 8)


def test_read_span_ext_after_std_block():
    matrix = {'rows': 2, 'page': 1, 'offset': 0}
    assert read_span_for(matrix, ('ext', 1)) == (1, 0x18, 8)


def test_read_span_ng_and_unknown_refuse():
    matrix = {'rows': 2, 'page': 1, 'offset': 0}
    assert read_span_for(matrix, ('ng', 1)) is None
    assert read_span_for(matrix, None) is None
    assert read_span_for(None, ('std', 0)) is None


def test_write_payload_clean_refuses():
    matrix = {'rows': 2, 'page': 1, 'offset': 0}
    rows = [_rec()]
    assert write_payload_for(matrix, rows, ('std', 0)) is None
    assert write_payload_for(matrix, rows, ('ext', 0)) is None


def test_write_payload_std_dirty_encodes():
    matrix = {'rows': 2, 'page': 1, 'offset': 0}
    rows = [_rec(dirty_std=True), _rec()]
    page, off, raw = write_payload_for(matrix, rows, ('std', 0))
    assert (page, off) == (1, 0)
    assert bytes(raw) == bytes([0x00, 0x90, 0xFF, 0x14, 0x00, 0x00, 0x05, 0x01])


def test_write_payload_ext_needs_ext_dict():
    matrix = {'rows': 2, 'page': 1, 'offset': 0}
    rows = [_rec(), _rec(dirty_ext=True)]
    assert write_payload_for(matrix, rows, ('ext', 1)) is None
    rows[1]['ext'] = dict(EXT)
    page, off, raw = write_payload_for(matrix, rows, ('ext', 1))
    assert (page, off) == (1, 0x18)
    assert bytes(raw) == bytes([0x01, 0x02, 0x01, 0x05, 0x00, 0x00, 0x06, 0x02])


def test_is_modified_flags():
    rows = [_rec(dirty_std=True), _rec(dirty_ext=True, ext=dict(EXT))]
    assert True is is_modified(rows, False, ('std', 0))
    assert False is is_modified(rows, False, ('std', 1))
    assert True is is_modified(rows, False, ('ext', 1))
    assert True is is_modified(rows, True, ('ng', 1))
    assert False is is_modified(rows, False, ('ng', 1))
    assert False is is_modified(rows, False, None)


def test_pending_only_dirty_std_ext():
    rows = [_rec(dirty_std=True), _rec(dirty_ext=True, ext=dict(EXT))]
    keys = ['std:0', 'std:1', 'ext:1', 'ng:1']
    parsed = {'std:0': ('std', 0), 'std:1': ('std', 1),
              'ext:1': ('ext', 1), 'ng:1': ('ng', 1)}
    assert ['std:0', 'ext:1'] == pending_std_ext_keys(keys, rows, True, parsed)


def test_encode_ng_blob_pads_to_declared_size():
    rules = [{'action': 0x05, 'action_par': 0x01, 'conditions': [
        {'logic': 'LAST', 'basic': 'EQUAL', 'par': 'CLASS', 'value': 20}]}]
    blob, error = encode_ng_blob(rules, 80)
    assert error is None
    assert 80 == len(blob)
    assert 1 == blob[0]


def test_encode_ng_blob_reports_bad_rule():
    rules = [{'action': 0x05, 'action_par': 0x01, 'conditions': []}]
    blob, error = encode_ng_blob(rules, 80)
    assert blob is None
    assert ('encode', 0) == error


def test_encode_ng_blob_reports_oversize():
    rules = [{'action': 0x05, 'action_par': 0x01, 'conditions': [
        {'logic': 'LAST', 'basic': 'EQUAL', 'par': 'CLASS', 'value': 20}]}]
    blob, error = encode_ng_blob(rules, 4)
    assert blob is None
    assert 'oversize' == error[0]


def test_toggle_ext_flag_sets_and_clears():
    row = {'std': {'action_par': 0x00}}
    out = toggle_ext_flag(row, 0x01, True)
    assert 0x01 == out['std_action_par']
    assert True is out['dirty_std'] and True is out['dirty_ext']
    row2 = {'std': {'action_par': 0x03}}
    out2 = toggle_ext_flag(row2, 0x01, False)
    assert 0x02 == out2['std_action_par']


def test_is_hex_byte_text_accepts_scan_style():
    is_hex = _write.is_hex_byte_text
    # Every state that can still become '0xHH' passes: Tk disables the
    # validator permanently after one rejection.
    for text in ('', '0', '0x', '0xF', '0xFF', '0x00', '0x1a', '0x0', 'FF'):
        assert True is is_hex(text), text
    for text in ('0xG1', '0xFFF', '0x1XY', '000'):
        assert False is is_hex(text), text


def _conds():
    return [{'logic': 'LAST', 'basic': 'EQUAL', 'par': 'CLASS',
             'index': None, 'value': 1, 'first': True},
            {'logic': 'AND', 'basic': 'EQUAL', 'par': 'TYPE',
             'index': None, 'value': 2, 'first': False},
            {'logic': 'OR', 'basic': 'LOWER', 'par': 'DATA0',
             'index': None, 'value': 3, 'first': False},
            {'logic': 'LAST', 'basic': 'GREATER', 'par': 'ZONE',
             'index': None, 'value': 4, 'first': False}]


def test_ng_remove_middle_keeps_chain_operator():
    """Removing a middle row hands its operator to the previous row.

    The operator belongs to the earlier row (it connects to the next),
    so the surviving link keeps the removed row's AND/OR.
    """
    out = ng_remove_condition(_conds(), 2)
    assert ['CLASS', 'TYPE', 'ZONE'] == [c['par'] for c in out]
    assert ['LAST', 'OR', 'LAST'] == [c['logic'] for c in out]
    assert [True, False, False] == [c['first'] for c in out]


def test_ng_remove_last_marks_new_last():
    out = ng_remove_condition(_conds(), 3)
    assert 3 == len(out)
    assert 'LAST' == out[-1]['logic']


def test_ng_remove_first_keeps_semantics():
    out = ng_remove_condition(_conds(), 0)
    assert ['TYPE', 'DATA0', 'ZONE'] == [c['par'] for c in out]
    assert True is out[0]['first']
    assert 'LAST' == out[-1]['logic']


def test_ng_remove_does_not_mutate_input():
    src = _conds()
    ng_remove_condition(src, 1)
    assert ['LAST', 'AND', 'OR', 'LAST'] == [c['logic'] for c in src]


def test_ng_move_swaps_content_keeps_operators_at_positions():
    """A move swaps condition content; operators stay at their position.

    Position i's operator describes the connection after position i,
    so it must not travel with the moved condition.
    """
    out = ng_move_condition(_conds(), 1, +1)
    assert ['CLASS', 'DATA0', 'TYPE', 'ZONE'] == [c['par'] for c in out]
    assert ['LAST', 'AND', 'OR', 'LAST'] == [c['logic'] for c in out]
    assert [True, False, False, False] == [c['first'] for c in out]


def test_ng_move_up_and_bounds():
    out = ng_move_condition(_conds(), 2, -1)
    assert ['CLASS', 'DATA0', 'TYPE', 'ZONE'] == [c['par'] for c in out]
    unchanged = ng_move_condition(_conds(), 0, -1)
    assert ['CLASS', 'TYPE', 'DATA0', 'ZONE'] == [c['par'] for c in unchanged]
