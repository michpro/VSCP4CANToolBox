"""Behavioural tests for vscp.reg_config (pure profile logic, no GUI/CAN).

Expectations from the module docstring and docs/internal/REG_CONFIG_PLAN.md:
- only MDF std/rw application registers (page >= 0, 0x00-0x7F) are eligible,
- sparse profile semantics, deterministic canonical JSON (one entry per line),
- L1 identity block (name/model/manufacturer), L2 map hash warning,
- L3 per-entry validity (missing/RO/type/range/width/min/max),
- schema errors and duplicate entries block the whole file.
"""
import copy
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'vscp'))

import reg_config as rc  # noqa: E402
from mdf_parser import MdfParser  # noqa: E402


def _reg(name='Reg', access='rw', type_='std', value=0, width=8, span=1,
         default=None, min_=None, max_=None):
    """Builds a register record shaped like MdfParser.get_registers_info()."""
    record = {
        'access': access,
        'type': type_,
        'value': f'0x{value:02X}',
        'width': width,
        'span': span,
        'name': name,
    }
    if default is not None:
        record['default'] = f'0x{default:02X}'
    if min_ is not None:
        record['min'] = min_
    if max_ is not None:
        record['max'] = max_
    return record


def _snapshot():
    """Mixed snapshot: standard page, writable user regs and rejected kinds."""
    return {
        1: {
            0x00: _reg('Page 1 reg', value=0x01),
        },
        -1: {
            0x80: _reg('Alarm status', access='r', value=0),
            0x84: _reg('User id 0', access='rw', value=0),
        },
        0: {
            0x0A: _reg('Another rw', value=0xAA),
            0x00: _reg('Device: Zone', value=0),
            0x02: _reg('Global: Control', value=0x37, default=0x37,
                       min_=0, max_='0xFF'),
            0x03: _reg('Read only', access='r', value=0x11),
            0x04: _reg('Write only', access='w', value=0),
            0x05: _reg('Block reg', type_='block', value=0),
            0x06: _reg('Matrix reg', type_='dmatrix1', value=0),
            0x07: _reg('Nibble', width=4, value=0x05),
            0x08: _reg('Bounded', min_='0x10', max_='0x20', value=0x15),
            0x09: _reg('Byte max', max_=0x7F, value=0x7F),
        },
    }


_MODULE_INFO = {'name': 'Panel X', 'model': 'PX-1', 'version': '2.0.0'}
_MANUFACTURER = {'name': 'MPro'}
_CREATED = '2026-12-27T13:45:17Z'


def _profile(selected=None, **kwargs):
    """Builds a profile from the shared snapshot with fixed defaults."""
    params = {
        'profile': 'General panel',
        'tool': '0.96',
        'source': {'guid': 'AA:BB', 'nickname': 1,
                   'mdf_url': 'http://vscp.local/panel.mdf'},
        'created': _CREATED,
    }
    params.update(kwargs)
    return rc.build_profile(_MODULE_INFO, _MANUFACTURER, _snapshot(),
                            selected=selected, **params)


def test_is_config_candidate_rules():
    assert rc.is_config_candidate(0, 0x02, _reg()) is True
    assert rc.is_config_candidate(1, 0x00, _reg()) is True
    assert rc.is_config_candidate(-1, 0x84, _reg()) is False
    assert rc.is_config_candidate(0, 0x80, _reg()) is False
    assert rc.is_config_candidate(0, -1, _reg()) is False
    assert rc.is_config_candidate(0, 0x02, _reg(access='r')) is False
    assert rc.is_config_candidate(0, 0x02, _reg(access='w')) is False
    assert rc.is_config_candidate(0, 0x02, _reg(type_='block')) is False
    assert rc.is_config_candidate(0, 0x02, _reg(type_='dmatrix1')) is False
    assert rc.is_config_candidate(0, 0x02, None) is False
    assert rc.is_config_candidate(0, 0x02, 'not-a-dict') is False


def test_config_candidates_sorted():
    assert rc.config_candidates(_snapshot()) == [
        (0, 0x00), (0, 0x02), (0, 0x07), (0, 0x08),
        (0, 0x09), (0, 0x0A), (1, 0x00),
    ]


def test_build_profile_filters_and_sorts():
    profile = _profile()
    assert profile['format'] == rc.FORMAT_NAME
    assert profile['version'] == rc.FORMAT_VERSION
    assert profile['created'] == _CREATED
    assert profile['tool'] == '0.96'
    assert profile['profile'] == 'General panel'
    assert profile['source'] == {
        'guid': 'AA:BB', 'nickname': 1,
        'mdf_url': 'http://vscp.local/panel.mdf'}
    assert profile['device'] == {
        'name': 'Panel X',
        'model': 'PX-1',
        'manufacturer': 'MPro',
        'mdf_version': '2.0.0',
        'register_map_sha256': rc.register_map_sha256(_snapshot()),
    }
    assert [(r['page'], r['offset'], r['value'], r['name'])
            for r in profile['registers']] == [
        (0, '0x00', '0x00', 'Device: Zone'),
        (0, '0x02', '0x37', 'Global: Control'),
        (0, '0x07', '0x05', 'Nibble'),
        (0, '0x08', '0x15', 'Bounded'),
        (0, '0x09', '0x7F', 'Byte max'),
        (0, '0x0A', '0xAA', 'Another rw'),
        (1, '0x00', '0x01', 'Page 1 reg'),
    ]


def test_build_profile_explicit_selection_filters_invalid():
    profile = _profile(selected=[
        (0, 0x0A), (0, 0x02),
        (0, 0x03),   # read-only
        (0, 0x05),   # block
        (-1, 0x84),  # standard page
        (0, 0x7F),   # missing from MDF
    ])
    assert [(r['page'], r['offset']) for r in profile['registers']] == [
        (0, '0x02'), (0, '0x0A')]


def test_build_profile_value_error_and_defaults(monkeypatch):
    bad = _snapshot()
    bad[0][0x02]['value'] = 'xyz'
    with pytest.raises(ValueError):
        rc.build_profile(_MODULE_INFO, _MANUFACTURER, bad)
    profile = rc.build_profile(_MODULE_INFO, 'MPro', _snapshot())
    assert re.match(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$',
                    profile['created'])
    assert profile['source'] == {'guid': '', 'nickname': None, 'mdf_url': ''}
    assert profile['device']['manufacturer'] == 'MPro'


def test_register_map_sha256_stable_and_sensitive():
    snap = _snapshot()
    base = rc.register_map_sha256(snap)
    assert len(base) == 64 and re.match(r'^[0-9a-f]{64}$', base)

    reordered = {page: dict(reversed(list(regs.items())))
                 for page, regs in reversed(list(snap.items()))}
    assert rc.register_map_sha256(reordered) == base

    doc = copy.deepcopy(snap)
    doc[0][0x02]['name'] = 'Renamed'
    doc[0][0x02]['description'] = 'docs only'
    assert rc.register_map_sha256(doc) == base

    value_only = copy.deepcopy(snap)
    value_only[0][0x02]['value'] = '0x99'
    assert rc.register_map_sha256(value_only) == base

    standard = copy.deepcopy(snap)
    standard[-1][0x84]['access'] = 'r'
    assert rc.register_map_sha256(standard) == base

    out_of_range = copy.deepcopy(snap)
    out_of_range[0][0x80] = _reg('High', value=0)
    assert rc.register_map_sha256(out_of_range) == base

    for mutate in (
        lambda m: m[0][0x02].__setitem__('access', 'r'),
        lambda m: m[0][0x02].__setitem__('type', 'block'),
        lambda m: m[0][0x02].__setitem__('width', 4),
        lambda m: m[0][0x02].__setitem__('span', 2),
        lambda m: m[0][0x02].__setitem__('default', '0x00'),
        lambda m: m[0][0x02].__setitem__('min', '0x01'),
        lambda m: m[0][0x02].__setitem__('max', '0x80'),
    ):
        changed = copy.deepcopy(snap)
        mutate(changed)
        assert rc.register_map_sha256(changed) != base


def test_device_identity_and_compare_identity():
    current = rc.device_identity(_MODULE_INFO, _MANUFACTURER, _snapshot())
    assert current == {
        'name': 'Panel X', 'model': 'PX-1', 'manufacturer': 'MPro',
        'mdf_version': '2.0.0',
        'register_map_sha256': rc.register_map_sha256(_snapshot()),
    }
    assert rc.compare_identity(current, current) == (True, '')

    for field, value in (('name', 'Other Name'), ('model', 'OTHER'),
                         ('manufacturer', 'Other Maker')):
        file_device = dict(current)
        file_device[field] = value
        ok, reason = rc.compare_identity(file_device, current)
        assert ok is False
        assert field in reason
        assert value in reason

    for field in ('name', 'model', 'manufacturer'):
        file_device = dict(current)
        file_device[field] = ''
        ok, reason = rc.compare_identity(file_device, current)
        assert ok is False and 'missing' in reason

    assert rc.compare_identity(None, current)[0] is False
    assert rc.compare_identity(current, None)[0] is False


def test_identity_warnings():
    current = rc.device_identity(_MODULE_INFO, _MANUFACTURER, _snapshot())
    assert rc.identity_warnings(current, current) == []

    version = dict(current)
    version['mdf_version'] = '2.1.0'
    warnings = rc.identity_warnings(version, current)
    assert len(warnings) == 1 and 'MDF version' in warnings[0]

    changed_hash = dict(current)
    changed_hash['register_map_sha256'] = '0' * 64
    warnings = rc.identity_warnings(changed_hash, current)
    assert len(warnings) == 1 and 'fingerprint' in warnings[0]

    no_hash = dict(current)
    no_hash.pop('register_map_sha256')
    warnings = rc.identity_warnings(no_hash, current)
    assert len(warnings) == 1 and 'fingerprint' in warnings[0]

    assert rc.identity_warnings(None, current) == []
    assert rc.identity_warnings(current, None) == []


def test_dumps_profile_canonical_and_roundtrip(tmp_path):
    profile = _profile()
    text = rc.dumps_profile(profile)
    assert text.endswith('\n')
    assert json.loads(text) == profile
    register_lines = [line for line in text.splitlines() if '"page":' in line]
    assert len(register_lines) == len(profile['registers'])
    assert all(line.startswith('    {"page":') for line in register_lines)
    assert rc.dumps_profile(profile) == text
    assert text == rc.dumps_profile(json.loads(text))

    path = tmp_path / 'panel.vscpreg.json'
    rc.save_file(path, profile)
    loaded = rc.load_file(path)
    assert loaded == profile
    assert loaded['registers'] == profile['registers']

    empty_text = rc.dumps_profile({
        'format': rc.FORMAT_NAME, 'version': 1, 'registers': []})
    assert '"registers": []' in empty_text
    assert json.loads(empty_text)['registers'] == []


def test_load_file_errors(tmp_path):
    missing = tmp_path / 'missing.json'
    with pytest.raises(ValueError):
        rc.load_file(missing)

    broken = tmp_path / 'broken.json'
    broken.write_text('{not json', encoding='utf-8')
    with pytest.raises(ValueError):
        rc.load_file(broken)

    array = tmp_path / 'array.json'
    array.write_text('[1, 2, 3]', encoding='utf-8')
    with pytest.raises(ValueError):
        rc.load_file(array)


def test_validate_profile_roundtrip_plan():
    profile = _profile(selected=[(0, 0x02), (1, 0x00)])
    plan = rc.validate_profile(profile, _snapshot(), _MODULE_INFO,
                               _MANUFACTURER)
    assert plan['blocked'] is False
    assert plan['block_reason'] == ''
    assert plan['warnings'] == []
    assert plan['profile'] == 'General panel'
    assert plan['device'] == profile['device']
    assert plan['current_device'] == rc.device_identity(
        _MODULE_INFO, _MANUFACTURER, _snapshot())
    assert plan['source'] == profile['source']
    assert [(e['page'], e['offset']) for e in plan['entries']] == [
        (0, 0x02), (1, 0x00)]
    entry = plan['entries'][0]
    assert entry['value'] == 0x37
    assert entry['name'] == 'Global: Control'
    assert entry['current_name'] == 'Global: Control'
    assert entry['current_value'] == 0x37
    assert entry['valid'] is True and entry['problem'] == ''
    assert entry['same'] is True

    skipped = {(s['page'], s['offset']) for s in plan['skipped']}
    candidates = set(rc.config_candidates(_snapshot()))
    assert skipped == candidates - {(0, 0x02), (1, 0x00)}
    assert all('name' in s and 'value' in s for s in plan['skipped'])


def test_validate_profile_same_false_when_value_differs():
    profile = _profile(selected=[(0, 0x02)])
    profile['registers'][0]['value'] = '0x00'
    plan = rc.validate_profile(profile, _snapshot(), _MODULE_INFO,
                               _MANUFACTURER)
    assert plan['blocked'] is False
    assert plan['entries'][0]['valid'] is True
    assert plan['entries'][0]['same'] is False


def test_validate_profile_identity_block():
    profile = _profile()
    actuator_info = {'name': 'Actuator 8in/8out', 'model': 'DIN-8I8O',
                     'version': '0.2.2'}
    actuator_regs = {0: {0x00: _reg('Zone', value=0)}}
    plan = rc.validate_profile(profile, actuator_regs, actuator_info,
                               {'name': 'MPro'})
    assert plan['blocked'] is True
    assert 'mismatch' in plan['block_reason']

    same_name = copy.deepcopy(profile)
    same_name['device']['name'] = actuator_info['name']
    plan = rc.validate_profile(same_name, actuator_regs, actuator_info,
                               {'name': 'MPro'})
    assert plan['blocked'] is True
    assert 'model' in plan['block_reason']

    no_device = _profile()
    no_device.pop('device')
    plan = rc.validate_profile(no_device, _snapshot(), _MODULE_INFO,
                               _MANUFACTURER)
    assert plan['blocked'] is True
    assert 'device' in plan['block_reason']


def test_validate_profile_map_hash_is_warning_not_block():
    profile = _profile(selected=[(0, 0x02)])
    changed = _snapshot()
    changed[0][0x30] = _reg('New reg', value=0)
    plan = rc.validate_profile(profile, changed, _MODULE_INFO, _MANUFACTURER)
    assert plan['blocked'] is False
    assert any('fingerprint' in warning for warning in plan['warnings'])
    assert plan['entries'][0]['valid'] is True


def test_validate_profile_schema_blocks():
    cases = [
        ([], 'JSON object'),
        ('text', 'JSON object'),
        ({**_profile(), 'format': 'other'}, 'format'),
        ({**_profile(), 'version': 2}, 'version'),
        ({**_profile(), 'version': 'abc'}, 'version'),
        ({k: v for k, v in _profile().items() if k != 'version'}, 'version'),
        ({**_profile(), 'registers': {'0': {}}}, 'registers'),
        ({**_profile(), 'device': 'bad'}, 'device'),
    ]
    for data, expected in cases:
        plan = rc.validate_profile(data, _snapshot(), _MODULE_INFO,
                                   _MANUFACTURER)
        assert plan['blocked'] is True
        assert expected in plan['block_reason']
        assert plan['entries'] == []

    string_version = _profile(selected=[(0, 0x02)])
    string_version['version'] = '1'
    assert rc.validate_profile(string_version, _snapshot(), _MODULE_INFO,
                               _MANUFACTURER)['blocked'] is False


def _validate_entries(entries, snapshot=None, **kwargs):
    """Validates a profile carrying only the supplied entries."""
    profile = _profile(selected=[], **kwargs)
    profile['registers'] = entries
    return rc.validate_profile(profile, snapshot or _snapshot(),
                               _MODULE_INFO, _MANUFACTURER)


def test_validate_entry_access_type_and_missing():
    snap = _snapshot()
    plan = _validate_entries([
        {'page': 0, 'offset': '0x02', 'value': '0x37', 'name': 'Control'},
        {'page': 0, 'offset': '0x03', 'value': '0x00'},
        {'page': 0, 'offset': '0x04', 'value': '0x00'},
        {'page': 0, 'offset': '0x05', 'value': '0x00'},
        {'page': 0, 'offset': '0x06', 'value': '0x00'},
        {'page': 0, 'offset': '0x7F', 'value': '0x00'},
    ], snapshot=snap)
    assert plan['blocked'] is False
    by_offset = {entry['offset']: entry for entry in plan['entries']}
    assert by_offset[0x02]['valid'] is True
    assert by_offset[0x02]['problem'] == ''
    assert by_offset[0x03]['valid'] is False
    assert 'read-only' in by_offset[0x03]['problem']
    assert by_offset[0x04]['valid'] is False
    assert 'write-only' in by_offset[0x04]['problem']
    assert by_offset[0x05]['valid'] is False
    assert 'not supported' in by_offset[0x05]['problem']
    assert by_offset[0x06]['valid'] is False
    assert 'not supported' in by_offset[0x06]['problem']
    assert by_offset[0x7F]['valid'] is False
    assert 'not present' in by_offset[0x7F]['problem']
    assert by_offset[0x7F]['current_name'] == ''
    assert by_offset[0x7F]['current_value'] is None


def test_validate_entry_ranges_width_min_max():
    snap = {
        0: {
            0x00: _reg('Nibble', width=4, value=0x05),
            0x01: _reg('MinMax', min_='0x10', max_='0x20', value=0x15),
            0x02: _reg('MinOnly', min_=0x10, value=0x15),
            0x03: _reg('MaxOnly', max_=0x20, value=0x15),
            0x04: _reg('Byte', value=0x00),
        },
    }
    entries = [
        {'page': 0, 'offset': '0x00', 'value': '0x05'},
        {'page': 0, 'offset': '0x00', 'value': '0x20'},
    ]
    # Two entries with the same key would block as duplicates, so validate
    # each width case in its own profile.
    plan = _validate_entries([entries[0]], snapshot=snap)
    assert plan['entries'][0]['valid'] is True
    plan = _validate_entries([entries[1]], snapshot=snap)
    assert plan['entries'][0]['valid'] is False
    assert 'above maximum 0x0F' in plan['entries'][0]['problem']

    plan = _validate_entries([
        {'page': 0, 'offset': '0x01', 'value': '0x0F'},
        {'page': 0, 'offset': '0x02', 'value': '0x00'},
        {'page': 0, 'offset': '0x03', 'value': '0x21'},
        {'page': 0, 'offset': '0x04', 'value': '0x100'},
    ], snapshot=snap)
    by_offset = {entry['offset']: entry for entry in plan['entries']}
    assert 'below minimum 0x10' in by_offset[0x01]['problem']
    assert 'below minimum 0x10' in by_offset[0x02]['problem']
    assert 'above maximum 0x20' in by_offset[0x03]['problem']
    assert 'byte range' in by_offset[0x04]['problem']
    assert plan['blocked'] is False

    plan = _validate_entries(
        [{'page': 0, 'offset': '0x01', 'value': '0x21'}], snapshot=snap)
    assert 'above maximum 0x20' in plan['entries'][0]['problem']

    plan = _validate_entries(
        [{'page': 0, 'offset': '0x04', 'value': '-1'}], snapshot=snap)
    assert 'byte range' in plan['entries'][0]['problem']


def test_validate_entry_malformed_fields():
    plan = _validate_entries([
        'not-an-object',
        {'offset': '0x02', 'value': '0x01'},
        {'page': 0, 'value': '0x01'},
        {'page': 0, 'offset': '0x02', 'value': 'xyz'},
        {'page': -1, 'offset': '0x00', 'value': '0x01'},
        {'page': 0, 'offset': '0x80', 'value': '0x01'},
    ])
    assert plan['blocked'] is False
    problems = [entry['problem'] for entry in plan['entries']]
    assert any('not an object' in text for text in problems)
    assert any('missing or invalid page' in text for text in problems)
    assert any('missing or invalid offset' in text for text in problems)
    assert any('missing or invalid value' in text for text in problems)
    assert any('outside application pages' in text for text in problems)
    assert any('outside 0x00..0x7F' in text for text in problems)
    assert all(entry['valid'] is False for entry in plan['entries'])


def test_validate_duplicate_entries_block_file():
    plan = _validate_entries([
        {'page': 0, 'offset': '0x02', 'value': '0x37'},
        {'page': 0, 'offset': '0x02', 'value': '0x00'},
    ])
    assert plan['blocked'] is True
    assert 'duplicate' in plan['block_reason']
    assert '0x02' in plan['block_reason']
    assert len(plan['entries']) == 2


def _parse_mdf(name):
    """Parses a repository MDF fixture with a fresh parser."""
    parser = MdfParser()
    parser.parse((REPO / 'mdf' / name).read_text(encoding='utf-8'))
    return parser


def test_real_mdf_panel_and_actuator_profiles():
    panel = _parse_mdf('touch_switch.mdf')
    actuator = _parse_mdf('din_rel_8i8o.mdf')
    panel_regs = panel.get_registers_info()
    panel_info = panel.get_module_info()
    panel_maker = panel.get_module_manufacturer()
    candidates = rc.config_candidates(panel_regs)
    assert len(candidates) > 100

    profile = rc.build_profile(
        panel_info, panel_maker, panel_regs, selected=candidates,
        profile='General panel', tool='0.96', created=_CREATED)
    assert len(profile['registers']) == len(candidates)
    assert profile['device']['model'] == 'TouchPanel-RGB-1B/2B'

    panel_plan = rc.validate_profile(profile, panel_regs, panel_info,
                                     panel_maker)
    assert panel_plan['blocked'] is False
    assert panel_plan['warnings'] == []
    assert all(entry['valid'] for entry in panel_plan['entries'])
    assert panel_plan['skipped'] == []

    actuator_regs = actuator.get_registers_info()
    actuator_info = actuator.get_module_info()
    actuator_maker = actuator.get_module_manufacturer()
    blocked = rc.validate_profile(profile, actuator_regs, actuator_info,
                                  actuator_maker)
    assert blocked['blocked'] is True
    assert 'mismatch' in blocked['block_reason']

    actuator_profile = rc.build_profile(
        actuator_info, actuator_maker, actuator_regs, selected=None,
        profile='Actuator ogolny', tool='0.96', created=_CREATED)
    actuator_plan = rc.validate_profile(actuator_profile, actuator_regs,
                                        actuator_info, actuator_maker)
    assert actuator_plan['blocked'] is False
    assert actuator_plan['warnings'] == []
    assert all(entry['valid'] for entry in actuator_plan['entries'])

    reverse = rc.validate_profile(actuator_profile, panel_regs, panel_info,
                                  panel_maker)
    assert reverse['blocked'] is True
    assert 'mismatch' in reverse['block_reason']
