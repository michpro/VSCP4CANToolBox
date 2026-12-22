"""Pure keystroke validation for remote-variable editing (no Tk).

_gui.tab_remote_vars validates intermediate states (empty, partial date)
and rejects only input that can never become valid for the type. The
final commit goes through vscp.remote_vars.validate_value; this gates
keystrokes.

@file var_keystroke.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations


def _string_capacity(size: int) -> int:
    """Loads vscp.remote_vars.type_size without the package import.

    Args:
        size: Declared string size in registers.

    Returns:
        int: Byte capacity for the string type.
    """
    import importlib.util as _ilu
    import sys as _sys
    from pathlib import Path as _Path
    key = 'var_keystroke_remote_vars'
    mod = _sys.modules.get(key)
    if mod is None:
        path = _Path(__file__).resolve().parents[1] / 'vscp' / 'remote_vars.py'
        spec = _ilu.spec_from_file_location(key, str(path))
        mod = _ilu.module_from_spec(spec)
        _sys.modules[key] = mod
        spec.loader.exec_module(mod)
    return mod.type_size('string', size)


def keystroke_allowed(rv_type: str, input_str: str, size: int = 0) -> bool:
    """True when the keystroke can still become a valid value.

    Args:
        rv_type: Normalized remote-variable type.
        input_str: Current entry text.
        size: Declared size (string capacity).

    Returns:
        bool: False only when no completion of the input is valid.
    """
    if 'string' == rv_type:
        if len(input_str.encode('utf-8')) > _string_capacity(size):
            return False
    elif 'date' == rv_type:
        if not all(char.isdigit() or '-' == char for char in input_str):
            return False
        if 10 < len(input_str):
            return False
    elif 'time' == rv_type:
        if not all(char.isdigit() or ':' == char for char in input_str):
            return False
        if 8 < len(input_str):
            return False
    elif 'bool' == rv_type:
        lowered = input_str.strip().lower()
        prefixes = ('true', 'false', '1', '0')
        if input_str and not any(word.startswith(lowered) for word in prefixes):
            return False
    elif rv_type in ('int8_t', 'uint8_t', 'int16_t', 'uint16_t',
                     'int32_t', 'uint32_t', 'int64_t', 'uint64_t'):
        cleaned = input_str.strip()
        if cleaned.startswith('-'):
            cleaned = cleaned[1:]
        if cleaned.lower().startswith('0x'):
            cleaned = cleaned[2:]
            if not all(char in '0123456789abcdefABCDEF' for char in cleaned):
                return False
        elif cleaned and not cleaned.isdigit():
            return False
        if 22 < len(input_str):
            return False
    return True
