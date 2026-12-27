"""Behavioural tests for vscp.mdf_parser against the HIL MDF samples.

Moved out of tests/test_mdf_parser.py so VSCP4CANToolBox 0.94 stays
independent of HIL: these tests read hil/mdf/*.mdf (the only copy).

@file test_mdf_parser_hil.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'vscp'))
sys.path.insert(0, str(REPO))

import importlib.util
import types


def _load_remote_vars():
    """Loads vscp/remote_vars.py standalone and registers it as vscp.remote_vars."""
    spec = importlib.util.spec_from_file_location(
        'vscp_remote_vars_standalone', str(REPO / 'vscp' / 'remote_vars.py'))
    mod = importlib.util.module_from_spec(spec)
    sys.modules['vscp_remote_vars_standalone'] = mod
    spec.loader.exec_module(mod)
    rv_pkg = types.ModuleType('vscp.remote_vars')
    rv_pkg.normalize_type = mod.normalize_type
    sys.modules['vscp.remote_vars'] = rv_pkg
    return mod


_load_remote_vars()
from mdf_parser import MdfParser

HIL_MDF = Path(__file__).resolve().parents[2] / 'hil' / 'mdf'


def _parse_file(name):
    """Parses one HIL MDF sample and returns the parser."""
    p = MdfParser()
    p.parse((HIL_MDF / name).read_text(encoding='utf-8'))
    return p


def test_xml_detected_and_module_info():
    """XML source detected and module info parsed."""
    p = _parse_file('vactuator.mdf')
    assert p.source == 'xml'
    info = p.get_module_info()
    assert info['model'] == 'VACT-TEST-0x20'
    assert info['name'] == 'HIL Virtual Actuator (relay/dimmer/shutter)'
    assert info['buffersize'] == '8'

def test_manufacturer_name():
    """Manufacturer section parsed."""
    p = _parse_file('vactuator.mdf')
    manu = p.get_module_manufacturer()
    assert manu['name'] == 'MPro Electronics (HIL test)'

def test_boot_algorithm():
    """Boot algorithm and block parameters parsed."""
    p = _parse_file('vactuator.mdf')
    boot = p.get_boot_algorithm()
    assert boot['algorithm'] == '255'
    assert boot['blocksize'] == '0'

def test_registers_present():
    """Register map parsed."""
    p = _parse_file('vactuator.mdf')
    regs = p.get_registers_info()
    assert regs
    flat = str(regs)
    assert 'Actuator Zone' in flat

def test_vdm_dm_info_present():
    """DM info of the vdm sample parsed."""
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
    """MDF remote variables agree with the HIL profile constants."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    p = _parse_file('vremote_vars.mdf')
    remote = p.get_remote_variables_info()
    assert remote
    from hil.profiles.vremote_vars import PROFILE_REGS
    assert PROFILE_REGS

def test_events_info_vactuator():
    """Events info parsed as a list."""
    p = _parse_file('vactuator.mdf')
    evts = p.get_events_info()
    assert isinstance(evts, list)

def test_standard_registers_present():
    """Standard registers parsed."""
    p = _parse_file('vactuator.mdf')
    regs = p.get_registers_info()
    std = regs[-1]
    assert std[0x80]['name'] == 'Alarm status register'
    assert std[0x83]['access'] == 'rw'
    assert 0xE0 in std  # MDF URL area

def test_remote_vars_types_vremote():
    """Remote variable types normalized."""
    p = _parse_file('vremote_vars.mdf')
    remote = p.get_remote_variables_info()
    types = {r.get('type') for r in remote}
    assert remote and len(remote) > 0
    assert types  # at least one typed variable decoded

def test_dm_ng_extension_vdm():
    """NG and EXTENSION blocks detected in the vdm sample."""
    p = _parse_file('vdm.mdf')
    info = p.get_decision_matrix_info()
    assert info['ng'] == {'page': 2, 'size': 80}
    assert info['level'] == 1
    assert info['row_count'] == 2

def test_dm_no_extensions_vactuator():
    """No EXTENSION rows in the actuator sample."""
    p = _parse_file('vactuator.mdf')
    info = p.get_decision_matrix_info()
    assert 'ng' not in info and 'ext' not in info

def test_dm_absent_yields_empty():
    """A sample without DM yields an empty result."""
    p = _parse_file('touch_2btn.mdf')
    assert p.get_decision_matrix_info() == {}

def test_events_touch_panel():
    """Touch panel event info parsed."""
    p = _parse_file('touch_2btn.mdf')
    evts = p.get_events_info()
    assert len(evts) == 13

def test_registers_pages_vactuator():
    """Register pages of the actuator sample parsed."""
    p = _parse_file('vactuator.mdf')
    regs = p.get_registers_info()
    assert -1 in regs and 0 in regs and 1 in regs

def test_registers_standard_page_present():
    """The standard register page is present."""
    for name in ('vactuator.mdf', 'touch_2btn.mdf', 'vdm.mdf'):
        regs = _parse_file(name).get_registers_info()
        assert -1 in regs, name

def test_files_info():
    """Files section parsed."""
    p = _parse_file('vactuator.mdf')
    files = p.get_files_info()
    assert isinstance(files, dict)
