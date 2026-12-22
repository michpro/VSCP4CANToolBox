"""Behavioural tests for vscp.remote_vars (pure codec, no GUI/transport).

Expectations from the module docstring + MegaMemory concept
'remote-variables-codec' (4-byte date YY YY MM DD, 3-byte time HH MM SS).
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'vscp'))

import remote_vars as rv


def test_normalize_synonyms():
    assert rv.normalize_type('char') == 'int8_t'
    assert rv.normalize_type('BYTE') == 'uint8_t'
    assert rv.normalize_type('integer') == 'int16_t'
    assert rv.normalize_type('unsigned') == 'uint32_t'
    assert rv.normalize_type('number') == 'uint32_t'
    assert rv.normalize_type('boolean') == 'bool'
    assert rv.normalize_type('longlong') == 'int64_t'


def test_normalize_codes():
    assert rv.normalize_type(1) == 'string'
    assert rv.normalize_type(3) == 'date'
    assert rv.normalize_type(4) == 'time'
    assert rv.normalize_type('6') == 'uint8_t'


def test_normalize_unknown():
    assert rv.normalize_type('frobnicate') == 'unknown'
    assert rv.normalize_type(None) == 'unknown'
    assert rv.normalize_type(True) == 'unknown'
    assert rv.normalize_type(0) == 'unknown'
    assert rv.normalize_type(99) == 'unknown'


def test_type_sizes():
    assert rv.type_size('string', 10) == 10
    assert rv.type_size('string', 0) == 1
    assert rv.type_size('block', 4) == 4
    assert rv.type_size('int16_t') == 2
    assert rv.type_size('float') == 4
    assert rv.type_size('double') == 8
    assert rv.type_size('date') == 4
    assert rv.type_size('time') == 3
    assert rv.type_size('unknown') == 0


def test_int_roundtrip_big_endian():
    assert rv.decode_value('int16_t', bytes([0x01, 0x07])) == '263'
    assert rv.encode_value('int16_t', '263') == bytes([0x01, 0x07])
    assert rv.decode_value('uint32_t', bytes([0, 0, 0, 1])) == '1'
    assert rv.encode_value('uint8_t', '255') == bytes([0xFF])
    assert rv.encode_value('int8_t', '-128') == bytes([0x80])


def test_int_range_rejected():
    assert rv.encode_value('int8_t', '128') is None
    assert rv.encode_value('int8_t', '-129') is None
    assert rv.encode_value('uint8_t', '256') is None
    assert rv.encode_value('uint8_t', '-1') is None


def test_hex_input_accepted():
    assert rv.encode_value('uint16_t', '0x0107') == bytes([0x01, 0x07])
    assert rv.encode_value('uint8_t', '0xFF') == bytes([0xFF])


def test_float_roundtrip():
    raw = rv.encode_value('float', '26.5')
    assert raw is not None and len(raw) == 4
    assert abs(float(rv.decode_value('float', raw)) - 26.5) < 1e-5


def test_bool_bitpos():
    assert rv.decode_value('bool', bytes([0x04]), bitpos=2) == 'true'
    assert rv.decode_value('bool', bytes([0x04]), bitpos=0) == 'false'
    assert rv.encode_value('bool', 'true', bitpos=2) == bytes([0x04])
    assert rv.encode_value('bool', '0', bitpos=0, current=bytes([0xFF])) == bytes([0xFE])
    assert rv.encode_value('bool', 'maybe') is None


def test_string_zero_padded():
    assert rv.encode_value('string', 'AB', size=4) == b'AB\x00\x00'
    assert rv.decode_value('string', b'AB\x00\x00') == 'AB'
    assert rv.encode_value('string', 'ABCDE', size=4) is None  # no truncation


def test_block_hex():
    assert rv.encode_value('block', '01 0A FF', size=4) == bytes([1, 10, 255, 0])
    assert rv.decode_value('block', bytes([1, 10, 255])) == '01 0A FF'
    assert rv.encode_value('block', '01 ZZ', size=4) is None
    assert rv.encode_value('block', '', size=4) is None


def test_date_four_bytes():
    assert rv.encode_value('date', '27-11-2026') == bytes([0x07, 0xEA, 11, 27])
    assert rv.decode_value('date', bytes([0x07, 0xEA, 11, 27])) == '27-11-2026'


def test_date_validation():
    assert rv.encode_value('date', '29-02-2024') is not None  # leap year
    assert rv.encode_value('date', '29-02-2023') is None      # not leap
    assert rv.encode_value('date', '31-04-2026') is None      # April has 30
    assert rv.encode_value('date', '00-01-2026') is None
    assert rv.encode_value('date', '01-13-2026') is None
    assert rv.encode_value('date', '01/01/2026') is None      # strict dash
    assert rv.encode_value('date', '01-01-26') is None        # no short year


def test_time_three_bytes():
    assert rv.encode_value('time', '14:30:00') == bytes([14, 30, 0])
    assert rv.decode_value('time', bytes([14, 30, 0])) == '14:30:00'
    assert rv.encode_value('time', '24:00:00') is None
    assert rv.encode_value('time', '12:60:00') is None
    assert rv.encode_value('time', '12-30-00') is None        # strict colon


def test_validate_messages():
    assert rv.validate_value('bool', 'yes') == 'Expected true/false'
    assert rv.validate_value('bool', '1') is None
    assert rv.validate_value('date', 'xx') == 'Expected DD-MM-YYYY (years 0000-9999)'
    assert rv.validate_value('date', '27-11-2026') is None
    assert rv.validate_value('time', '25:00:00') == 'Expected HH:MM:SS (24-hour clock)'
    assert rv.validate_value('time', '23:59:59') is None
    assert 'Too long' in (rv.validate_value('string', 'ABCDE', size=4) or '')
    assert rv.validate_value('string', 'AB', size=4) is None
