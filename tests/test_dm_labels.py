"""Tests for gui.dm_labels: one-line DM summaries without Tk.

Pins the Match/Location/Action cell text behind tab_dm so a refactor of
the Tk tab cannot silently change what the operator sees: disabled rows,
anyC/anyT wildcards, NG cond counts, page/offset math, MDF name lookup
with 'custom' fallback, and word-wrapping of long rule descriptions for
multi-line tree rows.

@file test_dm_labels.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

from gui_leaf_loader import load_gui_leaf

_labels = load_gui_leaf('dm_labels')
shorten = _labels.shorten
std_match_short = _labels.std_match_short
ng_match_short = _labels.ng_match_short
loc_text = _labels.loc_text
action_name = _labels.action_name
wrap_lines = _labels.wrap_lines


def test_shorten_clips():
    assert shorten('abcdef', 4) == 'abc…'
    assert shorten('abc', 10) == 'abc'


def test_std_disabled():
    assert std_match_short({'flags': 0}) == 'DISABLED'


def test_std_full_match():
    std = {'flags': 0x80 | 0x02, 'class_mask': 0xFF,
           'class_filter': 0x14, 'type_mask': 0xFF, 'type_filter': 9}
    assert std_match_short(std) == 'C20 T9'


def test_std_low_byte_mask_reads_as_class():
    std = {'flags': 0x80, 'class_mask': 0xFF,
           'class_filter': 0x14, 'type_mask': 0x00, 'type_filter': 0}
    assert std_match_short(std) == 'C20 anyT'


def test_std_partial_mask_keeps_explicit_form():
    std = {'flags': 0x80, 'class_mask': 0xF0,
           'class_filter': 0x10, 'type_mask': 0x00, 'type_filter': 0}
    assert std_match_short(std) == 'Cm0F0 anyT'


def test_std_wildcards():
    std = {'flags': 0xC0, 'class_mask': 0, 'class_filter': 0,
           'type_mask': 0, 'type_filter': 0}
    assert std_match_short(std) == 'anyC anyT'


def test_ng_counts():
    assert ng_match_short({'valid': True, 'conditions': [1, 2]}) == 'WHEN 2 conds'
    assert ng_match_short({'valid': True, 'conditions': [1]}) == 'WHEN 1 cond'
    assert ng_match_short({'valid': False}) == 'MALFORMED'


def test_loc_text():
    matrix = {'rows': 2, 'page': 1, 'offset': 0}
    assert loc_text(matrix, 0, False) == 'Page 1, Offset 0x00'
    assert loc_text(None, 0, False) == ''


def test_action_name_lookup():
    actions = [{'code': '0x01', 'name': 'Sleep'}]
    assert action_name(actions, 0x01) == 'Sleep'
    assert action_name(actions, 0x09) == 'custom'
    empty = [{'code': '0x02', 'name': ''}]
    assert action_name(empty, 0x02) == 'custom'


def test_wrap_lines_breaks_on_words():
    assert wrap_lines('aa bb cc', 5) == 'aa bb\ncc'
    assert wrap_lines('abcdef', 5) == 'abcdef'
    assert wrap_lines('', 5) == ''
    assert wrap_lines('a b c', 1) == 'a\nb\nc'


def test_wrap_lines_keeps_short_text():
    assert wrap_lines('C20 anyT', 55) == 'C20 anyT'
