"""Tests for gui.valuelist: MDF valuelist normalization without Tk.

Pins the dict/list/plain shapes behind ConfigTabBase._valuelist_items:
dict {val: {...}}, list of {'value', 'name'} dicts, plain list with
index-as-value, hex values, garbage skipped.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

from gui_leaf_loader import load_gui_leaf

valuelist_items = load_gui_leaf('valuelist').valuelist_items


def test_dict_shape():
    vl = {'0': {'name': 'Off'}, '1': {'name': 'On', 'description': 'd'}}
    assert valuelist_items(vl) == [(0, 'Off', ''), (1, 'On', 'd')]


def test_hex_keys():
    vl = {'0x0A': {'name': 'Ten'}}
    assert valuelist_items(vl) == [(10, 'Ten', '')]


def test_list_of_dicts():
    vl = [{'value': '2', 'name': 'Two'}, {'name': 'NoValue'}]
    assert valuelist_items(vl) == [(2, 'Two', '')]


def test_plain_list_index_as_value():
    assert valuelist_items(['A', 'B']) == [(0, 'A', ''), (1, 'B', '')]


def test_garbage_skipped():
    assert valuelist_items({'zz': {'name': 'X'}}) == []
    assert valuelist_items(None) == []
    assert valuelist_items('junk') == []
