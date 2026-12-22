"""Tests for gui.model_key: "left:right" parsing shared by tabs.

Pins the split-and-validate core behind tab_registers/tab_dm _parse_key:
int pairs, kind-prefixed pairs, and every malformed shape -> None.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

from gui_leaf_loader import load_gui_leaf

_keys = load_gui_leaf('model_key')
split_key = _keys.split_key
split_int_key = _keys.split_int_key
split_kind_key = _keys.split_kind_key


def test_split_key():
    assert split_key('1:2') == ('1', '2')
    assert split_key('std:0') == ('std', '0')
    assert split_key('nocolon') is None
    assert split_key('a:b:c') is None
    assert split_key(None) is None
    assert split_key(42) is None


def test_split_int_key():
    assert split_int_key('1:2') == (1, 2)
    assert split_int_key('-1:0') == (-1, 0)
    assert split_int_key('a:2') is None
    assert split_int_key('std:0') is None
    assert split_int_key('1') is None


def test_split_kind_key():
    assert split_kind_key('std:3') == ('std', 3)
    assert split_kind_key('ng:1') == ('ng', 1)
    assert split_kind_key('page:0') is None
    assert split_kind_key('std:x') is None
    assert split_kind_key('std:0', kinds=('ext',)) is None
