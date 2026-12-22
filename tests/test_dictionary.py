"""Behavioural tests for vscp.dictionary (lookups, decode, construct).

Expectations from docstrings: lookups return names/ids or UNKNOWN/UNKNOWN_VALUE,
parse_data decodes payloads to [description, value] pairs, construct_data is
the inverse of parse_data.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tests'))

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vscp_dict_loader import load_dictionary

_mod, DICT = load_dictionary()

UNKNOWN_VALUE = 65534
UNKNOWN_NAME = 'UNKNOWN'


def test_priority_lookup():
    assert DICT.priority_id('Normal high') == 3
    assert DICT.priority_name(3) == 'Normal high'
    assert DICT.priority_name(99) == UNKNOWN_NAME
    assert isinstance(DICT.priority_id('NoSuchPriority'), int)


def test_class_lookup():
    assert DICT.class_id('CLASS1.MEASUREMENT') == 10
    assert DICT.class_name(10) == 'CLASS1.MEASUREMENT'
    assert DICT.class_name(999) == UNKNOWN_NAME
    assert DICT.class_id('CLASS9.NOPE') == UNKNOWN_VALUE


def test_type_lookup():
    assert DICT.type_id(20, 'ON') == 3
    assert DICT.type_name(20, 3) == 'ON'
    assert DICT.type_id(30, 'TURNON') == 5
    assert DICT.type_name(30, 5) == 'TURNON'
    assert DICT.type_name(20, 99) == UNKNOWN_NAME
    assert DICT.type_id(20, 'NOPE') == UNKNOWN_VALUE
    assert DICT.type_id(999, 'ON') == UNKNOWN_VALUE
    assert DICT.type_id('CLASS1.CONTROL', 'TURNON') == 5


def test_class_types_list():
    types20 = DICT.class_types(20)
    assert any(t['type'] == 'ON' and t['id'] == 3 for t in types20)
    assert DICT.class_types('CLASS1.CONTROL')
    assert DICT.class_types(999) == []


def test_parse_information_on():
    out = DICT.parse_data(20, 3, [0x05, 0x01, 0x02])
    assert out[0] == ['On', '']
    fields = {row[0].strip(): row[1] for row in out[1:]}
    assert 'Index' in fields and 'Zone' in fields and 'SubZone' in fields


def test_parse_control_turnon():
    out = DICT.parse_data(30, 5, [0x00, 0x01, 0x02])
    assert out[0][0] == 'Turn On'


def test_parse_unknown_type_returns_description_only():
    out = DICT.parse_data(10, 99, [0x00])
    assert isinstance(out, list) and out[0][1] == ''


def test_parse_empty_data_no_crash():
    out = DICT.parse_data(20, 3, [])
    assert out[0][0] == 'On'


def test_construct_information_on_roundtrip():
    raw = DICT.construct_data(20, 3, 5, 1, 2)
    assert raw == [5, 1, 2]
    out = DICT.parse_data(20, 3, raw)
    assert out[0][0] == 'On'


def test_construct_unknown_returns_empty():
    assert DICT.construct_data(999, 0) == []
    assert DICT.construct_data(20, 999) == []


def test_get_event_parameters_shape():
    params = DICT.get_event_parameters(20, 3)
    assert params
    first = params[0]
    assert {'name', 'type', 'length', 'constraint'} <= set(first.keys())
    assert DICT.get_event_parameters(999, 0) == []


def test_get_data_description_unknown():
    assert DICT._get_data_description(999, 0) == {}
