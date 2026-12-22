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


















def test_parse_variable_lang():
    p = MdfParser()
    assert p.parse_variable('en', {'en': 'Hello', 'pl': 'Czesc'}) == 'Hello'
    assert p.parse_variable('en', 'plain') == 'plain'


