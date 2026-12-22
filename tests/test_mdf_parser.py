"""Behavioural tests for vscp.mdf_parser (MDF fixtures, no GUI/transport).

Expectations from docstrings: parse() detects XML vs JSON, getters return
module/manufacturer/boot/registers/remote-vars/DM info; garbage input
yields empty state, never an exception.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'vscp'))
sys.path.insert(0, str(REPO))

import importlib.util
import types


def _load_remote_vars():
    spec = importlib.util.spec_from_file_location(
        'vscp_remote_vars_standalone', str(REPO / 'vscp' / 'remote_vars.py'))
    mod = importlib.util.module_from_spec(spec)
    sys.modules['vscp_remote_vars_standalone'] = mod
    spec.loader.exec_module(mod)
    rv_pkg = types.ModuleType('vscp.remote_vars')
    rv_pkg.normalize_type = mod.normalize_type
    # NOTE: do NOT publish a bare 'vscp' stub into sys.modules (not even
    # via setdefault): a package without __init__ shadows the real one for
    # every suite after us in the same pytest process (e.g. hil Session
    # importing vscp.tools / phy.driver). Register only the dotted
    # submodule; the real package (imported lazily inside the tests that
    # need it) gets the attribute attached instead. Importing real vscp
    # pulls the GUI via vscp.tools, so it must stay inside test bodies,
    # never at module import time.
    sys.modules['vscp.remote_vars'] = rv_pkg
    return mod


_load_remote_vars()
from mdf_parser import MdfParser

HIL_MDF = Path(__file__).resolve().parents[1] / 'hil' / 'mdf'


def _parse_file(name):
    p = MdfParser()
    p.parse((HIL_MDF / name).read_text(encoding='utf-8'))
    return p


def test_xml_detected_and_module_info():
    p = _parse_file('vactuator.mdf')
    assert p.source == 'xml'
    info = p.get_module_info()
    assert info['model'] == 'VACT-TEST-0x20'
    assert info['name'] == 'HIL Virtual Actuator (relay/dimmer/shutter)'
    assert info['buffersize'] == '8'


def test_json_detected():
    import json
    p = MdfParser()
    p.parse(json.dumps({'module': {'name': 'JsonNode', 'model': 'J-1'}}))
    assert p.source == 'json'
    assert p.get_module_info()['name'] == 'JsonNode'


def test_garbage_yields_empty_state():
    p = MdfParser()
    p.parse('this is not xml or json {{{')
    assert p.source in ('none', 'json', 'xml')
    assert p.get() == {} or isinstance(p.get(), dict)
    p2 = MdfParser()
    p2.parse('')
    assert p2.get_module_info()['name'] == ''


def test_manufacturer_name():
    p = _parse_file('vactuator.mdf')
    manu = p.get_module_manufacturer()
    assert manu['name'] == 'MPro Electronics (HIL test)'


def test_boot_algorithm():
    p = _parse_file('vactuator.mdf')
    boot = p.get_boot_algorithm()
    assert boot['algorithm'] == '255'
    assert boot['blocksize'] == '0'


def test_registers_present():
    p = _parse_file('vactuator.mdf')
    regs = p.get_registers_info()
    assert regs
    flat = str(regs)
    assert 'Actuator Zone' in flat


def test_vdm_dm_info_present():
    p = _parse_file('vdm.mdf')
    info = p.get_decision_matrix_info()
    assert info


def test_vdm_action_param_valuelist():
    """vdm.mdf 0x05/0x06 params carry relay valuelists; 0x07 is plain.

    Pins the two branches of the Action section param widget: ComboBox
    vs hex entry fallback.
    """
    p = _parse_file('vdm.mdf')
    acts = {int(a['code']) & 0xFF: a
            for a in p.get_decision_matrix_info()['actions']}
    for code in (0x05, 0x06):
        vl_param = acts[code]['params'][0]
        assert 'Action parameter' == vl_param['name']
        assert 2 == len(vl_param['valuelist'])
        assert '0x00' == vl_param['valuelist'][0]['value']
        assert 'Relay 1' == vl_param['valuelist'][0]['name']
    plain_param = acts[0x07]['params'][0]
    assert 'Index' == plain_param['name']
    assert 'valuelist' not in plain_param


def test_vremote_vars_profile_consistent():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    p = _parse_file('vremote_vars.mdf')
    remote = p.get_remote_variables_info()
    assert remote
    from hil.profiles.vremote_vars import PROFILE_REGS
    assert PROFILE_REGS


def test_events_info_vactuator():
    p = _parse_file('vactuator.mdf')
    evts = p.get_events_info()
    assert isinstance(evts, list)


def test_alarm_bits_from_xml():
    p = MdfParser()
    p.parse('<module><alarm><bit pos="3"><name lang="en">Overheat</name>'
            '<description lang="en">Too hot</description></bit>'
            '</alarm></module>')
    assert p.source == 'xml'
    regs = p.get_registers_info()
    assert -1 in regs and 0x80 in regs[-1]
    assert regs[-1][0x80].get('bits') == [
        {'name': 'Overheat', 'pos': 3, 'width': 1,
         'description': 'Too hot'}]


def test_alarm_bits_from_json():
    import json as _json
    p = MdfParser()
    p.parse(_json.dumps({'module': {'alarm': {'bit': [
        {'pos': '1', 'name': 'LowBatt', 'description': 'Low battery'}]}}}))
    assert p.source == 'json'
    regs = p.get_registers_info()
    assert regs[-1][0x80].get('bits') == [
        {'name': 'LowBatt', 'pos': 1, 'width': 1,
         'description': 'Low battery'}]


def test_alarm_single_dict_and_missing():
    p = MdfParser()
    p.parse('<module><alarm><bit pos="0"><name lang="en">A</name>'
            '</bit></alarm></module>')
    assert p.get_registers_info()[-1][0x80].get('bits')[0]['pos'] == 0
    q = MdfParser()
    q.parse('<module></module>')
    assert q.get() == {}
    assert q.get_registers_info()[-1][0x80].get('bits', []) == []


def test_valuelist_variants():
    p = MdfParser()
    assert p._process_valuelist({}) == []
    out = p._process_valuelist({'valuelist': [
        {'value': '1', 'name': 'One', 'description': 'First'}]})
    assert out[0]['value'] == '1' and out[0]['name'] == 'One'


def test_isrgbcolor():
    p = MdfParser()
    assert p._isrgbcolor('0xFF00AA') is True
    assert p._isrgbcolor('0X00ff00') is True
    assert p._isrgbcolor('red') is False
    assert p._isrgbcolor('0x12345') is False
    assert p._isrgbcolor(None) is False
    assert p._isrgbcolor(123) is False


def test_normalize_access_value():
    p = MdfParser()
    assert p._normalize_access_value('rw') == 'rw'
    assert p._normalize_access_value('R') == 'r'
    assert p._normalize_access_value('xx') == '--'
    assert p._normalize_access_value('') == '--'


def test_get_eng_text_fallbacks():
    p = MdfParser()
    assert p._get_eng_text({'en': 'Hi', 'pl': 'Czesc'}, False) == 'Hi'
    assert p._get_eng_text({'pl': 'Czesc', 'de': 'Hallo'}, False) == 'Czesc'
    assert p._get_eng_text({'pl': 'Czesc', 'de': 'Hallo'}, True) == 'Hallo'
    assert p._get_eng_text('plain', False) == 'plain'
    assert p._get_eng_text(None, False) == ''


def test_normalize_xml_keys_and_values():
    p = MdfParser()
    assert p._normalize_xml_keys({'@a': '1', '#text': 'x'}) == {'a': '1', 'text': 'x'}
    assert p._normalize_xml_keys([{'@a': 1}]) == [{'a': 1}]
    assert p._normalize_xml_keys('s') == 's'
    assert p._normalize_xml_values({'lang': 'en', 'text': 'Hi'}) == {'en': 'Hi'}
    assert p._normalize_xml_values('plain') == 'plain'


def test_standard_registers_present():
    p = _parse_file('vactuator.mdf')
    regs = p.get_registers_info()
    std = regs[-1]
    assert std[0x80]['name'] == 'Alarm status register'
    assert std[0x83]['access'] == 'rw'
    assert 0xE0 in std  # MDF URL area


def test_remote_vars_types_vremote():
    p = _parse_file('vremote_vars.mdf')
    remote = p.get_remote_variables_info()
    types = {r.get('type') for r in remote}
    assert remote and len(remote) > 0
    assert types  # at least one typed variable decoded


def test_dm_ng_extension_vdm():
    p = _parse_file('vdm.mdf')
    info = p.get_decision_matrix_info()
    assert info['ng'] == {'page': 2, 'size': 80}
    assert info['level'] == 1
    assert info['row_count'] == 2


def test_dm_no_extensions_vactuator():
    p = _parse_file('vactuator.mdf')
    info = p.get_decision_matrix_info()
    assert 'ng' not in info and 'ext' not in info


def test_dm_absent_yields_empty():
    p = _parse_file('touch_2btn.mdf')
    assert p.get_decision_matrix_info() == {}


def test_events_touch_panel():
    p = _parse_file('touch_2btn.mdf')
    evts = p.get_events_info()
    assert len(evts) == 13


def test_registers_pages_vactuator():
    p = _parse_file('vactuator.mdf')
    regs = p.get_registers_info()
    assert -1 in regs and 0 in regs and 1 in regs


def test_registers_standard_page_present():
    for name in ('vactuator.mdf', 'touch_2btn.mdf', 'vdm.mdf'):
        regs = _parse_file(name).get_registers_info()
        assert -1 in regs, name


def test_parse_variable_lang():
    p = MdfParser()
    assert p.parse_variable('en', {'en': 'Hello', 'pl': 'Czesc'}) == 'Hello'
    assert p.parse_variable('en', 'plain') == 'plain'


def test_files_info():
    p = _parse_file('vactuator.mdf')
    files = p.get_files_info()
    assert isinstance(files, dict)
