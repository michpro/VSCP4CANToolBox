"""Tests for dm_write.synthesize_mask: multi-select to mask synthesis.

Pins the mask math behind the DM editor multi-select: a shared mask bit
is set only when every selected value agrees on it, filter bits outside
the mask are zeroed (firmware compares `filter != (mask & class)`, so a
stray filter bit kills the row silently). Non-cube sets report their
overreach instead of silently widening the match.

@file test_mask_synth.py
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
synthesize_mask = _write.synthesize_mask


def test_empty_is_match_all():
    out = synthesize_mask([], 9)
    assert 0 == out['mask'] and 0 == out['filter']
    assert True is out['exact'] and [] == out['extra']


def test_single_is_exact():
    out = synthesize_mask([20], 9)
    assert 0x1FF == out['mask'] and 20 == out['filter']
    assert True is out['exact'] and [] == out['extra']


def test_adjacent_pair_is_exact():
    out = synthesize_mask([20, 21], 8)
    assert 0xFE == out['mask'] and 20 == out['filter']
    assert True is out['exact'] and [] == out['extra']


def test_split_pair_is_still_a_cube():
    out = synthesize_mask([20, 22], 8)
    assert 0xFD == out['mask'] and 20 == out['filter']
    assert True is out['exact'] and [] == out['extra']


def test_triple_reports_overreach():
    out = synthesize_mask([20, 21, 22], 8)
    assert 0xFC == out['mask'] and 20 == out['filter']
    assert False is out['exact']
    assert [23] == out['extra']


def test_filter_bits_outside_mask_are_zeroed():
    out = synthesize_mask([0xFF], 8)
    assert 0xFF == out['mask'] and 0xFF == out['filter']
    out = synthesize_mask([20, 22], 8)
    assert 0 == out['filter'] & ~out['mask'] & 0xFF


def test_full_range_is_match_all():
    out = synthesize_mask(list(range(256)), 8)
    assert 0 == out['mask'] and True is out['exact']


def test_coverage_of_lists_caught_ids():
    assert [20, 21] == _write.coverage_of(0xFE, 20, 8)
    assert 256 == len(_write.coverage_of(0, 0, 8))


def test_split_class9_low_and_bit8():
    out = _write.split_class9(0x1FF, 20)
    assert 0xFF == out['mask_lo'] and 20 == out['filter_lo']
    assert True is out['flag_mask_bit'] and False is out['flag_filter_bit']
    out = _write.split_class9(0x100, 0x100)
    assert 0x00 == out['mask_lo'] and 0x00 == out['filter_lo']
    assert True is out['flag_mask_bit'] and True is out['flag_filter_bit']
    out = _write.split_class9(0, 0xFF)
    assert 0 == out['filter_lo'] and False is out['flag_filter_bit']


def test_nine_bit_class_space():
    out = synthesize_mask([20], 9)
    assert 0x1FF == out['mask']
    out = synthesize_mask([20, 20 + 256], 9)
    assert 0xFF == out['mask'] and True is out['exact']
