"""
Remote Variables codec module.

Pure encode/decode logic for VSCP Remote Variables (abstractions over
8-bit registers, big-endian / MSB first). No GUI, no transport — the GUI
tab (`gui/tab_remote_vars.py`) and tests consume this module.

Supported types follow the VSCP register abstraction model
(vscp_register_abstraction_model.md, section "Remote variables") plus the
synonyms and numeric codes used by real-world MDF files.

Type reference (canonical name, storage, accepted MDF keywords):

    string:   size bytes UTF-8, zero-padded. MDF: string + size. Code 1.
    block:    size bytes, space-separated hex, zero-padded. Toolbox
              extension (not in the reference parser).
    bool:     1 register, bitpos bit (default 0). MDF: bool. Code 2.
    int8_t:   1 byte signed. MDF: int8/int8_t/char. Code 5.
    uint8_t:  1 byte unsigned. MDF: uint8/uint8_t/byte. Code 6.
    int16_t:  2 bytes signed BE. MDF: int16/int16_t/short/integer. Code 7/10.
    uint16_t: 2 bytes unsigned BE. MDF: uint16/uint16_t. Code 8.
    int32_t:  4 bytes signed BE. MDF: int32/int32_t/long. Code 9.
    uint32_t: 4 bytes unsigned BE. MDF: uint32/uint32_t/unsigned/number. Code 11/12.
    int64_t:  8 bytes signed BE. MDF: int64/int64_t/longlong. Code 13.
    uint64_t: 8 bytes unsigned BE. MDF: uint64/uint64_t. Code 14.
    float:    4 bytes IEEE-754 BE. MDF: float.
    double:   8 bytes IEEE-754 BE. MDF: double.
    date:     4 bytes YY YY MM DD (16-bit year, MSB first). MDF: date.
              Code 3. Display/input DD-MM-YYYY (full year 0000-9999).
    time:     3 bytes HH MM SS. MDF: time. Code 4. Display/input HH:MM:SS.

Type 0 (unassigned) and anything else normalize to "unknown".

Date/time layout follows the VSCP register abstraction model as fixed
per grodansparadis/vscp#331 (spec 0b75fb5, code 1408d459e): date is four
consecutive registers with a 16-bit big-endian year, time is three
consecutive registers. Strict separators: date '-', time ':'. Calendar
validation enforces month 1-12 and day against month length including
leap years (Gregorian rules); year range is the full 0000-9999 the
16-bit field can express.

Storage sizes: string/block = size from MDF (default 1 when missing),
bool/int8/uint8 = 1, int16/uint16 = 2, int32/uint32/float = 4,
int64/uint64/double = 8, date = 4, time = 3.

@file remote_vars.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

import struct
from typing import Any


# Canonical type name -> storage size in bytes (string/block resolved via size).
_TYPE_SIZES = {
    'bool':     1,
    'int8_t':   1,
    'uint8_t':  1,
    'int16_t':  2,
    'uint16_t': 2,
    'int32_t':  4,
    'uint32_t': 4,
    'int64_t':  8,
    'uint64_t': 8,
    'float':    4,
    'double':   8,
    'date':     4,
    'time':     3,
}

# Synonym (lowercase, no _t variants included) -> canonical type name.
_TYPE_SYNONYMS = {
    'bool': 'bool', 'boolean': 'bool',
    'int8': 'int8_t', 'int8_t': 'int8_t', 'char': 'int8_t',
    'uint8': 'uint8_t', 'uint8_t': 'uint8_t', 'byte': 'uint8_t',
    'int16': 'int16_t', 'int16_t': 'int16_t', 'short': 'int16_t',
    'integer': 'int16_t',
    'uint16': 'uint16_t', 'uint16_t': 'uint16_t',
    'int32': 'int32_t', 'int32_t': 'int32_t', 'long': 'int32_t',
    'uint32': 'uint32_t', 'uint32_t': 'uint32_t', 'unsigned': 'uint32_t',
    'number': 'uint32_t',
    'int64': 'int64_t', 'int64_t': 'int64_t', 'longlong': 'int64_t',
    'uint64': 'uint64_t', 'uint64_t': 'uint64_t',
    'float': 'float',
    'double': 'double',
    'string': 'string',
    'date': 'date',
    'time': 'time',
    'block': 'block',
}

# Numeric type codes (remotevariablecodes.h) -> canonical type name.
_TYPE_CODES = {
    1: 'string', 2: 'bool', 3: 'date', 4: 'time',
    5: 'int8_t', 6: 'uint8_t', 7: 'int16_t', 8: 'uint16_t',
    9: 'int32_t', 10: 'int16_t', 11: 'uint32_t', 12: 'uint32_t',
    13: 'int64_t', 14: 'uint64_t',
}

# Canonical type -> struct format (big-endian, for fixed-size numerics).
_STRUCT_FORMATS = {
    'int8_t': '>b', 'uint8_t': '>B',
    'int16_t': '>h', 'uint16_t': '>H',
    'int32_t': '>i', 'uint32_t': '>I',
    'int64_t': '>q', 'uint64_t': '>Q',
    'float': '>f', 'double': '>d',
}

# Canonical type -> (min, max) for range validation of plain numerics.
_TYPE_RANGES = {
    'int8_t':   (-128, 127),
    'uint8_t':  (0, 255),
    'int16_t':  (-32768, 32767),
    'uint16_t': (0, 65535),
    'int32_t':  (-2147483648, 2147483647),
    'uint32_t': (0, 4294967295),
    'int64_t':  (-9223372036854775808, 9223372036854775807),
    'uint64_t': (0, 18446744073709551615),
}


def normalize_type(raw: Any) -> str:
    """
    Normalize an MDF type declaration to a canonical type name.

    Accepts canonical names, synonyms (case-insensitive), and numeric codes
    (int or numeric string). Unknown values map to 'unknown'.

    Args:
        raw: The raw type value from the MDF (str, int, or None).

    Returns:
        str: Canonical type name or 'unknown'.
    """
    result = 'unknown'
    if isinstance(raw, bool):
        pass
    elif isinstance(raw, int):
        result = _TYPE_CODES.get(raw, 'unknown')
    elif isinstance(raw, str):
        text = raw.strip().lower()
        if text in _TYPE_SYNONYMS:
            result = _TYPE_SYNONYMS[text]
        else:
            try:
                result = _TYPE_CODES.get(int(text, 0), 'unknown')
            except (ValueError, TypeError):
                pass
    return result


def type_size(rv_type: str, size_attr: int = 0) -> int:
    """
    Return storage size in bytes for a canonical type.

    Args:
        rv_type: Canonical type name (see normalize_type).
        size_attr: MDF size attribute (used for string/block).

    Returns:
        int: Byte count, 0 for unknown types.
    """
    result = 0
    if 'string' == rv_type or 'block' == rv_type:
        try:
            result = max(int(size_attr), 1)
        except (ValueError, TypeError):
            result = 1
    elif rv_type in _TYPE_SIZES:
        result = _TYPE_SIZES[rv_type]
    return result


def decode_value(rv_type: str, raw_bytes: bytes, bitpos: int = 0) -> str:
    """
    Decode register bytes to a display string.

    Args:
        rv_type: Canonical type name.
        raw_bytes: Bytes read from the device (MSB first).
        bitpos: Bit position for bool (default bit 0).

    Returns:
        str: Human-readable value; '' on decode failure.
    """
    result = ''
    try:
        if 'bool' == rv_type:
            bit = bitpos & 7
            value = raw_bytes[0] & (1 << bit)
            result = 'true' if 0 != value else 'false'
        elif 'string' == rv_type:
            result = bytes(raw_bytes).split(b'\x00')[0].decode('utf-8', errors='replace')
        elif 'block' == rv_type:
            result = ' '.join(f'{byte:02X}' for byte in raw_bytes)
        elif 'date' == rv_type:
            year = (raw_bytes[0] << 8) | raw_bytes[1]
            result = f'{raw_bytes[3]:02d}-{raw_bytes[2]:02d}-{year:04d}'
        elif 'time' == rv_type:
            result = f'{raw_bytes[0]:02d}:{raw_bytes[1]:02d}:{raw_bytes[2]:02d}'
        elif rv_type in _STRUCT_FORMATS:
            value = struct.unpack(_STRUCT_FORMATS[rv_type], bytes(raw_bytes[:struct.calcsize(_STRUCT_FORMATS[rv_type])]))[0]
            result = str(value)
    except (IndexError, struct.error, ValueError, TypeError, OverflowError):
        pass
    return result


def _is_leap_year(year: int) -> bool:
    """Gregorian leap-year rule (divisible by 4, not by 100 unless by 400)."""
    return 0 == year % 4 and (0 != year % 100 or 0 == year % 400)


def _days_in_month(year: int, month: int) -> int:
    """Days in month for year (February honors leap years)."""
    if 2 == month:
        result = 29 if _is_leap_year(year) else 28
    elif month in (4, 6, 9, 11):
        result = 30
    else:
        result = 31
    return result


def _parse_date(text: str) -> tuple | None:
    """
    Parse DD-MM-YYYY (strict '-', 4-digit year) to (yyHi, yyLo, mm, dd).

    Full Gregorian validation: year 0000-9999, month 1-12, day against
    month length including leap-year February. Parts are decimal
    (int(x, 10)): leading zeros never mean octal. Two-digit years are
    rejected: with a 16-bit year on the wire a short year would be
    ambiguous, so the GUI always writes the full year it displays.

    Args:
        text: User text in DD-MM-YYYY form.

    Returns:
        tuple | None: (yyHi, yyLo, mm, dd) or None when invalid.
    """
    parts = text.strip().split('-')
    result = None
    if 3 == len(parts) and 4 == len(parts[2].strip()):
        try:
            day = int(parts[0], 10)
            month = int(parts[1], 10)
            year = int(parts[2], 10)
            if 0 <= year <= 9999 and 1 <= month <= 12 and \
                    1 <= day <= _days_in_month(year, month):
                result = (year >> 8, year & 0xFF, month, day)
        except ValueError:
            pass
    return result


def _parse_time(text: str) -> tuple | None:
    """Parse HH:MM:SS (strict ':') to (hh, mm, ss) or None.

    Args:
        text: User text in HH:MM:SS form.

    Returns:
        tuple | None: (hh, mm, ss) or None when out of range/malformed.
    """
    parts = text.strip().split(':')
    result = None
    if 3 == len(parts):
        try:
            hour = int(parts[0], 10)
            minute = int(parts[1], 10)
            second = int(parts[2], 10)
            if 0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59:
                result = (hour, minute, second)
        except ValueError:
            pass
    return result


def encode_value(rv_type: str, text: str, size: int = 0,
                 bitpos: int = 0, current: bytes = b'') -> bytes | None:
    """
    Encode a user-entered string to register bytes (MSB first).

    Numeric input accepts decimal or 0x-prefixed hex (per spec: hex iff
    it starts with "0x"). String input is UTF-8 encoded, truncated is
    rejected (returns None when longer than size). Block input is
    space-separated hex bytes. Date/time use strict separators
    ('-' for date, ':' for time). Bool accepts true/false/1/0.

    Args:
        rv_type: Canonical type name.
        text: User input string.
        size: MDF size attribute (string/block capacity).
        bitpos: Bit position for bool RMW cycle.
        current: Current register bytes (bool read-modify-write base).

    Returns:
        bytes | None: Encoded bytes, or None when input is invalid.
    """
    result = None
    try:
        if 'bool' == rv_type:
            lowered = text.strip().lower()
            if lowered in ('true', '1'):
                flag = True
            elif lowered in ('false', '0'):
                flag = False
            else:
                return None
            base = current[0] if 0 < len(current) else 0
            bit = bitpos & 7
            if True is flag:
                result = bytes([base | (1 << bit)])
            else:
                result = bytes([base & ~(1 << bit)])
        elif 'string' == rv_type:
            capacity = type_size('string', size)
            encoded = text.encode('utf-8')
            if len(encoded) <= capacity:
                result = encoded + b'\x00' * (capacity - len(encoded))
        elif 'block' == rv_type:
            capacity = type_size('block', size)
            tokens = text.strip().split()
            if 0 < len(tokens) <= capacity:
                values = [int(token, 16) for token in tokens]
                if all(0 <= value <= 0xFF for value in values):
                    result = bytes(values) + b'\x00' * (capacity - len(values))
        elif 'date' == rv_type:
            parsed = _parse_date(text)
            if parsed is not None:
                result = bytes(parsed)
        elif 'time' == rv_type:
            parsed = _parse_time(text)
            if parsed is not None:
                result = bytes(parsed)
        elif 'float' == rv_type or 'double' == rv_type:
            fmt = _STRUCT_FORMATS[rv_type]
            value = float(text.strip())
            result = struct.pack(fmt, value)
        elif rv_type in _STRUCT_FORMATS:
            fmt = _STRUCT_FORMATS[rv_type]
            value = int(text.strip(), 0)
            low, high = _TYPE_RANGES[rv_type]
            if low <= value <= high:
                result = struct.pack(fmt, value)
    except (ValueError, struct.error, TypeError, OverflowError):
        result = None
    return result


def validate_value(rv_type: str, text: str, size: int = 0,
                   min_raw: Any = None, max_raw: Any = None) -> str | None:
    """
    Validate user input, honoring MDF min/max when present.

    Args:
        rv_type: Canonical type name.
        text: User input string.
        size: MDF size attribute (string/block capacity).
        min_raw: MDF min attribute (numeric types only).
        max_raw: MDF max attribute (numeric types only).

    Returns:
        str | None: None when valid, otherwise an error message naming
        the expected format.
    """
    result = None
    if 'bool' == rv_type:
        if text.strip().lower() not in ('true', 'false', '1', '0'):
            result = 'Expected true/false'
    elif 'string' == rv_type:
        capacity = type_size('string', size)
        if len(text.encode('utf-8')) > capacity:
            result = f'Too long (max {capacity:d} bytes UTF-8)'
    elif 'block' == rv_type:
        capacity = type_size('block', size)
        tokens = text.strip().split()
        if 0 == len(tokens) or capacity < len(tokens):
            result = f'Expected 1..{capacity:d} hex bytes (e.g. 01 0A FF)'
        else:
            try:
                values = [int(token, 16) for token in tokens]
                if not all(0 <= value <= 0xFF for value in values):
                    result = 'Each byte must be 00..FF'
            except ValueError:
                result = 'Expected hex bytes (e.g. 01 0A FF)'
    elif 'date' == rv_type:
        if _parse_date(text) is None:
            result = 'Expected DD-MM-YYYY (years 0000-9999)'
    elif 'time' == rv_type:
        if _parse_time(text) is None:
            result = 'Expected HH:MM:SS (24-hour clock)'
    elif rv_type in _STRUCT_FORMATS or 'float' == rv_type or 'double' == rv_type:
        encoded = encode_value(rv_type, text, size)
        if encoded is None:
            if rv_type in _TYPE_RANGES:
                low, high = _TYPE_RANGES[rv_type]
                result = f'Expected integer {low:d}..{high:d} (decimal or 0x hex)'
            else:
                result = 'Expected a floating-point number'
        elif min_raw is not None or max_raw is not None:
            try:
                if rv_type in _STRUCT_FORMATS:
                    value = int(text.strip(), 0)
                else:
                    value = float(text.strip())
                if min_raw is not None and value < float(str(min_raw)):
                    result = f'Below MDF minimum ({min_raw})'
                elif max_raw is not None and value > float(str(max_raw)):
                    result = f'Above MDF maximum ({max_raw})'
            except (ValueError, TypeError):
                result = 'MDF min/max are not numeric'
    else:
        result = f'Unsupported type {rv_type}'
    return result
