"""Runtime unit conversion for VSCP measurement types.

Data comes from vscp/units_generated.py (committed table produced by
tools/gen_units.py from vscp-classes XML). This module needs no XML,
no network and no eval - pure arithmetic on (scale, offset) pairs
through the SI base unit: base = scale * value + offset.

Display symbols are the generated ones, except for SYMBOL_OVERRIDES:
entries where the hand-kept dictionary symbol is clearer than the
upstream one (decided case by case, see the table comments). Overrides
affect display only - conversion always uses the generated record.

@file units.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
try:
    from .units_generated import UNITS
except ImportError:  # loaded as a top-level module (tests)
    from units_generated import UNITS


# (class, type, unit) -> symbol, or (name, symbol), shown instead of the
# generated ones. Criteria: the dictionary form is unambiguously clearer,
# or upstream has no symbol at all. Equivalent spellings were decided
# individually.
SYMBOL_OVERRIDES = {
    # Readability: typographic forms or names the upstream table shortens.
    (10, 6, 1): '°C', (10, 6, 2): '°F',
    (10, 14, 1): 'HP (met)', (10, 14, 2): 'HP (imp)',
    (10, 18, 0): 'Ω',
    (10, 20, 1): 'Oe',
    (10, 28, 0): 'm³', (10, 29, 0): 'W/m²', (10, 30, 1): '°',
    (10, 30, 2): '′', (10, 30, 3): '″',
    (10, 31, 0): 'λ', (10, 31, 1): 'φ',
    (10, 33, 0): 'm/s²', (10, 36, 0): 'm³/s',
    (10, 39, 0): 'Pa·s', (10, 40, 0): 'Pa·s/m', (10, 41, 0): 'Pa·s/m³',
    (10, 42, 0): 'F⁻¹', (10, 44, 0): 'cd/m²', (10, 45, 0): 'mol/m³',
    (10, 46, 0): 'kg/m³', (10, 49, 1): '°C', (10, 49, 2): '°F',
    (10, 52, 0): 'm²', (10, 52, 1): 'are', (10, 52, 3): 'km²',
    (10, 54, 0): 'W/(sr·m²)', (10, 55, 0): 'W/m²',
    (10, 56, 0): 'W·sr⁻¹·m⁻²·nm⁻¹', (10, 56, 1): 'W·sr⁻¹·m⁻³',
    (10, 56, 2): 'W·sr⁻¹·m⁻²·Hz⁻¹',
    (10, 57, 0): 'W·m⁻²·nm⁻¹', (10, 57, 1): 'W·m⁻³', (10, 57, 2): 'W·m⁻²·Hz⁻¹',
    (10, 63, 0): 'cos φ',
    # Upstream writes the pressure unit of water as a bare 'cmH2O'; the
    # typographic subscript matches how it is printed elsewhere.
    (10, 12, 6): ('centimetre of water', 'cm H₂O'),
    # Upstream has no symbol for these units.
    (10, 4, 2): '', (10, 4, 3): '',
    (15, 5, 0): '%', (15, 6, 0): '%', (15, 6, 2): 'dBm',
}


def unit_info(class_id, type_id, unit_id):
    """Return the unit record dict; raises KeyError for unknown keys.

    Args:
        class_id: VSCP class id (10..15 for measurement/data units).
        type_id: VSCP type id within the class.
        unit_id: Unit id within the type.

    Returns:
        dict: {'name', 'symbol', 'convertible', 'scale', 'offset'} with
        'symbol' already resolved through SYMBOL_OVERRIDES.
    """
    record = UNITS[(class_id, type_id, unit_id)]
    override = SYMBOL_OVERRIDES.get((class_id, type_id, unit_id))
    if override is None:
        return record
    if isinstance(override, tuple):
        name, symbol = override
        return {**record, 'name': name, 'symbol': symbol}
    return {**record, 'symbol': override}


def convert(value, class_id, type_id, from_unit, to_unit):
    """Convert value between units of the same (class, type).

    Args:
        value: Numeric value expressed in from_unit.
        class_id: VSCP class id.
        type_id: VSCP type id.
        from_unit: Source unit id.
        to_unit: Target unit id.

    Returns:
        float: Value expressed in to_unit.

    Raises:
        KeyError: Unknown (class, type, unit) key.
        ValueError: Unit flagged non-convertible in the source XML.
    """
    if from_unit == to_unit:
        unit_info(class_id, type_id, from_unit)  # validate key exists
        return value
    src = unit_info(class_id, type_id, from_unit)
    dst = unit_info(class_id, type_id, to_unit)
    if not src['convertible'] or not dst['convertible']:
        raise ValueError('non-convertible unit: (%r, %r, %r) -> (%r, %r, %r)'
                         % (class_id, type_id, from_unit, class_id, type_id, to_unit))
    base = src['scale'] * value + src['offset']
    return (base - dst['offset']) / dst['scale']
