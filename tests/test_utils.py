"""Behavioural tests for vscp.utils.search.

Expectations from the docstring (not from the code):
- found key -> value under default_key,
- unknown value -> None (not KeyError),
- empty list -> None.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'vscp'))

from utils import search


ROWS = [
    {'id': 10, 'name': 'Measurement', 'token': 'CLASS1.MEASUREMENT'},
    {'id': 15, 'name': 'Data', 'token': 'CLASS1.DATA'},
]


def test_found_returns_default_key_value():
    assert search(10, 'id', 'name', ROWS) == 'Measurement'
    assert search(15, 'id', 'token', ROWS) == 'CLASS1.DATA'


def test_found_by_string_key():
    assert search('Data', 'name', 'id', ROWS) == 15


def test_unknown_value_returns_none():
    assert search(99, 'id', 'name', ROWS) is None


def test_unknown_default_key_returns_none():
    assert search(10, 'id', 'missing', ROWS) is None


def test_empty_list_returns_none():
    assert search(10, 'id', 'name', []) is None


def test_first_match_wins_on_duplicates():
    rows = [{'id': 1, 'name': 'first'}, {'id': 1, 'name': 'second'}]
    assert search(1, 'id', 'name', rows) == 'first'


def test_row_missing_search_key_is_skipped():
    rows = [{'name': 'nokey'}, {'id': 7, 'name': 'found'}]
    assert search(7, 'id', 'name', rows) == 'found'
    assert search(99, 'id', 'name', rows) is None
