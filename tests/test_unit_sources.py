"""Unit source consistency: dictionary symbols vs the generated unit table.

The VSCP dictionary (vscp/dictionary.py) keeps a hand-maintained `uni`
map per class-1 type; vscp/units_generated.py holds the table generated
from vscp-classes XML. They are two sources for the same symbols, so they
drift silently. This suite pins the relationship:

- every dictionary unit exists in the table (a missing key means a
  shifted unit id),
- the effective symbol (vscp.units.unit_info, overrides applied) equals
  the dictionary one, except for the known divergences below,
- every override in vscp.units.SYMBOL_OVERRIDES points at a real unit.

Decisions were taken entry by entry; each known divergence names which
side is authoritative. When upstream XML changes, re-run
tools/gen_units.py and re-decide before editing the lists.

@file test_unit_sources.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

# (class, type, unit): upstream is authoritative, the dictionary entry is
# stale (decided individually: physical correctness or standard notation).
UPSTREAM_WINS = {
    (10, 20, 0),  # A/m: 'H [A/m]' in the dictionary reads as flux density
    (10, 28, 1),  # L instead of dm3
    (10, 28, 2),  # ml instead of cm3
    (10, 28, 3),  # dl instead of 100cm3
    (10, 36, 1),  # L/s instead of l/s
    (10, 45, 1),  # mol/L: the dictionary entry was shifted by one unit id
    (10, 45, 2),  # ppm: same shift
    (10, 52, 2),  # ha is the standard symbol
}

# (class, type, unit): the dictionary symbol is authoritative (upstream is
# missing or less clear); it must be present in SYMBOL_OVERRIDES.
DICTIONARY_WINS = {
    (10, 57, 1),  # W.m-3 instead of W/(m2 m)
}

# (class, type, unit): upstream has no symbol, the dictionary supplies it.
UPSTREAM_EMPTY = {
    (15, 5, 0), (15, 6, 0), (15, 6, 2),
}


def _dictionary_instance():
    from vscp_dict_loader import load_dictionary
    _mod, instance = load_dictionary()
    return instance


def _units():
    from vscp import units
    return units


def _pairs():
    """Yields (key, dictionary_symbol, effective_symbol, upstream_symbol)."""
    units = _units()
    instance = _dictionary_instance()
    for cls in instance.get():
        class_id = int(cls.get('id', -1))
        if not (10 <= class_id <= 15):
            continue
        for vscp_type in cls.get('types', []):
            type_id = int(vscp_type.get('id', -1))
            uni = (vscp_type.get('descr') or {}).get('uni') or {}
            for unit_id, symbol in uni.items():
                key = (class_id, type_id, int(unit_id))
                if key not in units.UNITS or not isinstance(symbol, str):
                    continue
                upstream = (units.UNITS[key].get('symbol') or '').strip()
                effective = (units.unit_info(*key).get('symbol') or '').strip()
                yield key, symbol.strip(), effective, upstream


def test_every_dictionary_unit_exists_in_table():
    """A dictionary unit id without a table entry means a shifted id."""
    units = _units()
    instance = _dictionary_instance()
    missing = []
    for cls in instance.get():
        class_id = int(cls.get('id', -1))
        if not (10 <= class_id <= 15):
            continue
        for vscp_type in cls.get('types', []):
            type_id = int(vscp_type.get('id', -1))
            for unit_id in ((vscp_type.get('descr') or {}).get('uni') or {}):
                key = (class_id, type_id, int(unit_id))
                if key not in units.UNITS:
                    missing.append(key)
    assert not missing, f'dictionary units missing from the table: {missing}'


def test_symbols_agree_or_are_known_divergences():
    """Dictionary symbol == effective symbol, or the divergence is decided."""
    disagreements = []
    for key, dictionary_symbol, effective, upstream in _pairs():
        if dictionary_symbol == effective:
            continue
        if key in UPSTREAM_EMPTY and not upstream:
            continue
        if key in UPSTREAM_WINS:
            assert effective == upstream, \
                f'{key}: decided for upstream but effective is {effective!r}'
            continue
        if key in DICTIONARY_WINS:
            assert effective == dictionary_symbol, \
                f'{key}: decided for dictionary but effective is {effective!r}'
            continue
        disagreements.append(f'{key}: dictionary={dictionary_symbol!r} '
                              f'effective={effective!r} upstream={upstream!r}')
    assert not disagreements, '\n'.join(disagreements)


def test_dictionary_wins_are_overridden():
    """Every DICTIONARY_WINS entry is implemented as an override."""
    units = _units()
    missing = [key for key in DICTIONARY_WINS if key not in units.SYMBOL_OVERRIDES]
    assert not missing, f'DICTIONARY_WINS without override: {missing}'


def test_overrides_point_at_existing_units():
    """Every SYMBOL_OVERRIDES key is a real table entry."""
    units = _units()
    unknown = [key for key in units.SYMBOL_OVERRIDES if key not in units.UNITS]
    assert not unknown, f'overrides for unknown units: {unknown}'
