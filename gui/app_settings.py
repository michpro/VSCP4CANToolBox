"""Persistent application settings (JSON file, stdlib only).

@file app_settings.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import json
from pathlib import Path

_path = Path.home() / '.vscp_toolbox.json'
_DEFAULTS = {'nodes': {'stale_timeout_s': 90.0, 'sweep_interval_s': 10.0}}
_cache: dict | None = None


def _load() -> dict:
    """Reads the file; missing or corrupt means defaults."""
    global _cache  # pylint: disable=global-statement
    if _cache is not None:
        return _cache
    data = {}
    try:
        if _path.is_file():
            data = json.loads(_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    merged = {section: dict(defaults) | dict(data.get(section, {}))
              for section, defaults in _DEFAULTS.items()}
    _cache = merged
    return merged


def _save() -> None:
    """Writes the cache to disk (best effort)."""
    try:
        _path.parent.mkdir(parents=True, exist_ok=True)
        _path.write_text(json.dumps(_load(), indent=2), encoding='utf-8')
    except OSError:
        pass


def _get(section: str, key: str) -> float:
    value = _load()[section][key]
    return value if isinstance(value, (int, float)) else _DEFAULTS[section][key]


def _set(section: str, key: str, value: float, minimum: float) -> float:
    clamped = max(minimum, float(value))
    _load()[section][key] = clamped
    _save()
    return clamped


def get_stale_timeout_s() -> float:
    """Seconds without a heartbeat before a node turns suspect (0 disables)."""
    return _get('nodes', 'stale_timeout_s')


def set_stale_timeout_s(value: float) -> float:
    """Stores and persists the stale timeout; returns the applied value.

    Args:
        value: Requested timeout in seconds (clamped to >= 0).

    Returns:
        float: Applied value.
    """
    return _set('nodes', 'stale_timeout_s', value, 0.0)


def get_sweep_interval_s() -> float:
    """Seconds between stale sweeps (at least 1)."""
    return max(1.0, _get('nodes', 'sweep_interval_s'))


def set_sweep_interval_s(value: float) -> float:
    """Stores and persists the sweep interval; returns the applied value.

    Args:
        value: Requested interval in seconds (clamped to >= 1).

    Returns:
        float: Applied value.
    """
    return _set('nodes', 'sweep_interval_s', value, 1.0)


def reset_for_tests() -> None:
    """Drops the cache (tests only)."""
    global _cache  # pylint: disable=global-statement
    _cache = None
