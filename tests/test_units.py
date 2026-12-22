"""Unit conversion tests for vscp.units (generated from vscp-classes XML).

RED phase: vscp/units.py and vscp/units_generated.py do not exist yet.
Expected pins (from class_10_measurement.xml, verified Nov 2026):
- psi <-> Pa (6894.757293168), km/h <-> m/s (/3.6), C <-> K (+273.15),
  metric vs imperial HP (735.49875 vs 745.69987158227),
- convertible=False rejected (yymdhms, ppm),
- M2-02 pin: molar concentration unit 1 is mol/L.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'vscp'))
sys.path.insert(0, str(REPO))


def _units():
    import units
    return units


def test_psi_to_pascal():
    u = _units()
    assert u.convert(1.0, 10, 12, 2, 0) == pytest.approx(6894.757293168)


def test_pascal_to_psi_roundtrip():
    u = _units()
    assert u.convert(u.convert(14.7, 10, 12, 0, 2), 10, 12, 2, 0) == pytest.approx(14.7)


def test_kmh_to_ms():
    u = _units()
    assert u.convert(36.0, 10, 32, 1, 0) == pytest.approx(10.0)


def test_celsius_to_kelvin_offset():
    u = _units()
    assert u.convert(0.0, 10, 6, 1, 0) == pytest.approx(273.15)
    assert u.convert(273.15, 10, 6, 0, 1) == pytest.approx(0.0)


def test_horsepower_metric_vs_imperial_differ():
    u = _units()
    met = u.convert(1.0, 10, 14, 1, 0)
    imp = u.convert(1.0, 10, 14, 2, 0)
    assert met == pytest.approx(735.49875)
    assert imp == pytest.approx(745.69987158227)
    assert met != pytest.approx(imp)


def test_nonconvertible_rejected():
    u = _units()
    with pytest.raises(ValueError):
        u.convert(2026.0, 10, 4, 2, 0)  # yymdhms
    with pytest.raises(ValueError):
        u.convert(400.0, 10, 45, 2, 0)  # ppm


def test_molar_unit1_is_mol_per_litre():
    u = _units()
    info = u.unit_info(10, 45, 1)
    assert info['symbol'] in ('mol/L', 'mol/L ')
    assert u.convert(1.0, 10, 45, 1, 0) == pytest.approx(1000.0)


def test_same_unit_passthrough():
    u = _units()
    assert u.convert(42.5, 10, 12, 2, 2) == pytest.approx(42.5)


def test_unknown_key_raises():
    u = _units()
    with pytest.raises(KeyError):
        u.convert(1.0, 10, 99, 0, 1)
    with pytest.raises(KeyError):
        u.convert(1.0, 10, 12, 9, 0)


def _dictionary():
    from vscp_dict_loader import load_dictionary
    _mod, instance = load_dictionary()
    return instance


def test_parse_data_default_keeps_sender_unit():
    d = _dictionary()
    # Type=6 temperature, coding normalized int (0x80), unit 0 (K), value 26.4
    out = d.parse_data(10, 6, [0x80, 0x81, 0x01, 0x07])
    assert out[0][0] == 'Temperature'
    assert 'K' in out[1][1]


def test_parse_data_display_unit_converts():
    d = _dictionary()
    # same payload in K, request display in C (unit 1)
    out = d.parse_data(10, 6, [0x80, 0x81, 0x01, 0x07], display_unit=1)
    assert 'C' in out[1][1] or '°C' in out[1][1]
    assert '-246.85' in out[1][1]  # 26.3 K -> -246.85 C (0x0107=263 x10^-1)


def test_parse_data_display_unit_nonconvertible_falls_back():
    d = _dictionary()
    before = d.parse_data(10, 6, [0x80, 0x81, 0x01, 0x07], display_unit=9)
    plain = d.parse_data(10, 6, [0x80, 0x81, 0x01, 0x07])
    assert before[1][1] == plain[1][1]


def test_parse_zoned_speed_plain_value_matches_plain_class():
    d = _dictionary()
    # class 65 payload: [dev_idx, zone, subzone] + class-10 coding + value
    zoned = d.parse_data(65, 32, [0x00, 0x01, 0x00, 0x88, 0x82, 0x13, 0x88])
    plain = d.parse_data(10, 32, [0x88, 0x82, 0x13, 0x88])
    assert zoned[0][0] == 'Speed'
    zoned_value = [row[1] for row in zoned[1:] if 'Value' == row[0].strip()][0]
    plain_value = [row[1] for row in plain[1:] if 'Value' == row[0].strip()][0]
    # plain appends a 'Sensor index' line; compare the numeric first lines
    assert zoned_value.splitlines()[0] == plain_value.splitlines()[0] == '50 km/h'


def test_parse_zoned_display_unit_converts():
    d = _dictionary()
    # coding 0x88 = unit 1 (km/h); display_unit=0 converts to m/s
    zoned_ms = d.parse_data(65, 32, [0x00, 0x01, 0x00, 0x88, 0x82, 0x13, 0x88],
                             display_unit=0)
    zoned_plain = d.parse_data(65, 32, [0x00, 0x01, 0x00, 0x88, 0x82, 0x13, 0x88])
    zoned_ms_value = [row[1] for row in zoned_ms[1:] if 'Value' == row[0].strip()][0]
    zoned_plain_value = [row[1] for row in zoned_plain[1:] if 'Value' == row[0].strip()][0]
    assert '13.8889' in zoned_ms_value and 'm/s' in zoned_ms_value  # 50 km/h -> m/s
    assert zoned_plain_value.splitlines()[0] == '50 km/h'


def test_unit_selector_is_readonly():
    """The unit combo must not accept free text.

    A typed value that is not on the list (e.g. 'Pas') would be sent as a
    display unit the table cannot resolve; the selector is therefore
    read-only and only offers convertible units.
    """
    import inspect
    from gui import panel_right
    source = inspect.getsource(panel_right)
    call = source.split('self._unit_combo = ctk.CTkComboBox(')[1].split(')')[0]
    assert "state='readonly'" in call


def test_unit_selector_inherits_the_panel_background():
    """The combo blends with the info panel, like the DM editors do."""
    import inspect
    from gui import panel_right
    source = inspect.getsource(panel_right)
    call = source.split('self._unit_combo = ctk.CTkComboBox(')[1].split(')')[0]
    assert 'fg_color=temp_fg_color' in call
    assert 'bg_color=temp_fg_color' in call


def test_cmh2o_displayed_with_subscript():
    """The water-column pressure unit reads 'cm H₂O', not the raw 'cmH2O'."""
    from vscp import units
    info = units.unit_info(10, 12, 6)
    assert 'cm H₂O' == info['symbol']
    assert 'centimetre of water' == info['name']
    # conversion math is untouched by the display override
    assert units.convert(1.0, 10, 12, 6, 0) == pytest.approx(98.0665, rel=1e-3)


@pytest.mark.parametrize('class_id,type_id,payload,unit_id', [
    (65, 12, [0x00, 0x01, 0x00, 0x90, 0x82, 0x06, 0x10], 2),   # pressure, psi
    (65, 32, [0x00, 0x01, 0x00, 0x88, 0x82, 0x16, 0xC0], 1),   # speed, km/h
    (65, 12, [0x00, 0x01, 0x00, 0x90, 0x82, 0x06, 0x10], 0),   # pressure, Pa
])
def test_zoned_display_unit_always_shows_the_symbol(class_id, type_id, payload, unit_id):
    """Selecting any unit shows its symbol, including the sender's own unit.

    The zoned path used to return early when display_unit equalled the
    coding byte's unit, printing the bare number ('14.7' instead of
    '14.7 psi').
    """
    from vscp import units
    d = _dictionary()
    out = d.parse_data(class_id, type_id, payload, display_unit=unit_id)
    value = [row[1] for row in out[1:] if 'Value' == row[0].strip()][0]
    assert units.unit_info(10, type_id, unit_id)['symbol'] in value.splitlines()[0]


def _dictionary_source():
    return (REPO / 'vscp' / 'dictionary.py').read_text(encoding='utf-8')


def test_measurement_unit_labels_come_from_the_unit_table():
    """The dictionary no longer stores its own copy of unit symbols.

    The `uni` map may still carry structural entries (a data type such as
    {'t': 'dtime2'}), but plain symbol strings would be a second source of
    truth next to vscp/units_generated.py (see tests/test_unit_sources.py).
    """
    import ast
    tree = ast.parse(_dictionary_source())
    text_symbols = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
                getattr(t, 'id', '').startswith('_class_') for t in node.targets):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Dict):
                    for k, v in zip(sub.keys, sub.values):
                        if isinstance(k, ast.Constant) and k.value == 'uni' \
                                and isinstance(v, ast.Dict):
                            for sym in v.values:
                                if isinstance(sym, ast.Constant) and '' != sym.value:
                                    text_symbols.append((getattr(node.targets[0], 'id', '?'), sym.value))
    assert not text_symbols, f'unit symbols stored in the dictionary: {text_symbols[:10]}'


def test_measurecoding_reads_the_unit_label_from_the_table():
    """A coding byte's unit label is resolved through vscp.units.

    The dictionary is loaded standalone (no vscp package), so the label is
    checked through the same call the decoding path uses, with the class
    and type ids supplied.
    """
    d = _dictionary()
    from vscp import units as units_mod
    # coding 0x88 -> unit 1 of SPEED (class 10, type 32); the dictionary
    # holds no text for it anymore, the table provides 'km/h'.
    out = d._convert_measurecoding([0x88], {}, 10, 32)
    expected = units_mod.unit_info(10, 32, 1)['symbol']
    assert expected == out['unit']
