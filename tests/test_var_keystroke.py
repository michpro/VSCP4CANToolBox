"""Tests for gui.var_keystroke: per-type intermediate-state validation.

Pins what the tab accepts while typing (before the codec validates the
final value): string capacity, date/time charset+length, bool prefixes,
int/hex charset, empty always allowed.

@file test_var_keystroke.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

from gui_leaf_loader import load_gui_leaf

keystroke_allowed = load_gui_leaf('var_keystroke').keystroke_allowed


def test_empty_always_allowed():
    for typ in ('string', 'date', 'time', 'bool', 'int16_t', 'unknown'):
        assert keystroke_allowed(typ, '', 10) is True


def test_string_capacity():
    assert keystroke_allowed('string', 'ab', 2) is True
    assert keystroke_allowed('string', 'abc', 2) is False


def test_date_charset_and_length():
    assert keystroke_allowed('date', '2026-11-2', 0) is True
    assert keystroke_allowed('date', '2026/11/2', 0) is False
    assert keystroke_allowed('date', '2026-11-299', 0) is False


def test_time_charset_and_length():
    assert keystroke_allowed('time', '12:30', 0) is True
    assert keystroke_allowed('time', '12-30', 0) is False
    assert keystroke_allowed('time', '12:30:999', 0) is False


def test_bool_prefixes():
    assert keystroke_allowed('bool', 'tr', 0) is True
    assert keystroke_allowed('bool', 'xyz', 0) is False


def test_int_and_hex():
    assert keystroke_allowed('int16_t', '-12', 0) is True
    assert keystroke_allowed('uint8_t', '0xFF', 0) is True
    assert keystroke_allowed('uint8_t', '0xZZ', 0) is False
    assert keystroke_allowed('int16_t', '12a', 0) is False
