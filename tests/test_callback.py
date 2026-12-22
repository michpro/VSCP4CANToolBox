"""Behavioural tests for vscp.callback (CAN -> VSCP dispatch, no bus needed).

Expectations from docstrings: extended-ID frames are parsed to VSCP dicts
and fanned out to callbacks; standard-ID frames are ignored; a raising
callback does not break the rest; on_error never raises.
"""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tests'))
sys.path.insert(0, str(REPO / 'vscp'))

import can
import numpy as np


def _callback_mod():
    from vscp_dict_loader import load_dictionary
    _dict_mod, instance = load_dictionary()
    msg_pkg = types.ModuleType('vscp_cb_msg_pkg')
    msg_pkg.__path__ = [str(REPO / 'vscp')]
    msg_pkg.dictionary = instance
    sys.modules['vscp_cb_msg_pkg'] = msg_pkg
    src = (REPO / 'vscp' / 'message.py').read_text(encoding='utf-8')
    src = src.replace('from .dictionary import dictionary',
                      'from vscp_cb_msg_pkg import dictionary')
    # stub phy (driver.bus only used by send()); saved + restored by the
    # cbmod fixture teardown so later suites see the real phy.driver.
    saved_phy = sys.modules.get('phy')
    saved_driver = sys.modules.get('phy.driver')
    phy_stub = types.ModuleType('phy')
    driver_stub = types.ModuleType('phy.driver')
    driver_stub.bus = None
    phy_stub.driver = driver_stub
    sys.modules['phy'] = phy_stub
    sys.modules['phy.driver'] = driver_stub
    spec = importlib.util.spec_from_loader('vscp_cb_message_standalone',
                                           loader=None)
    message_mod = importlib.util.module_from_spec(spec)
    exec(compile(src, str(REPO / 'vscp' / 'message.py'), 'exec'),
         message_mod.__dict__)
    cb_src = (REPO / 'vscp' / 'callback.py').read_text(encoding='utf-8')
    cb_src = cb_src.replace('from .message import Message as VSCPMsg',
                            'from vscp_cb_message_standalone import Message as VSCPMsg')
    sys.modules['vscp_cb_message_standalone'] = message_mod
    cb_spec = importlib.util.spec_from_loader('vscp_callback_standalone',
                                              loader=None)
    cb_mod = importlib.util.module_from_spec(cb_spec)
    exec(compile(cb_src, str(REPO / 'vscp' / 'callback.py'), 'exec'),
         cb_mod.__dict__)
    return cb_mod, saved_phy, saved_driver


@pytest.fixture(scope='module')
def cbmod():
    mod, saved_phy, saved_driver = _callback_mod()
    yield mod
    # restore real phy modules (or absence) for suites running after us
    # in the same pytest process (e.g. hil/tests/test_vbootloader, which
    # needs phy.driver.configure from the real driver).
    if saved_phy is None:
        sys.modules.pop('phy', None)
    else:
        sys.modules['phy'] = saved_phy
    if saved_driver is None:
        sys.modules.pop('phy.driver', None)
    else:
        sys.modules['phy.driver'] = saved_driver


def _frame(can_id, data=(1, 2, 3), extended=True):
    return can.Message(arbitration_id=can_id, data=list(data),
                       is_extended_id=extended)


def test_extended_frame_dispatched(cbmod):
    seen = []
    cb = cbmod.Callback(cb=[seen.append])
    can_id = (3 << 26) | (10 << 16) | (6 << 8) | 0x2A
    cb.on_message_received(_frame(can_id))
    assert len(seen) == 1
    msg = seen[0]
    assert msg['class']['id'] == 10 and msg['type']['id'] == 6
    assert msg['nickName'] == 0x2A
    assert msg['data'] == [1, 2, 3]
    assert msg['dataLen'] == 3
    assert msg['dir'] in ('RX', 'TX')


def test_standard_frame_ignored(cbmod):
    seen = []
    cb = cbmod.Callback(cb=[seen.append])
    cb.on_message_received(_frame(0x123, extended=False))
    assert seen == []


def test_no_callbacks_safe(cbmod):
    cb = cbmod.Callback(cb=None)
    cb.on_message_received(_frame((3 << 26) | (10 << 16) | (6 << 8) | 1))
    cb2 = cbmod.Callback(cb=[None])
    cb2.on_message_received(_frame((3 << 26) | (10 << 16) | (6 << 8) | 1))


def test_raising_callback_does_not_break_others(cbmod, capsys):
    seen = []
    boom = lambda m: (_ for _ in ()).throw(RuntimeError('boom'))  # noqa: E731
    cb = cbmod.Callback(cb=[boom, seen.append, None])
    cb.on_message_received(_frame((3 << 26) | (20 << 16) | (3 << 8) | 1))
    assert len(seen) == 1
    assert 'exception' in capsys.readouterr().out


def test_on_error_never_raises(cbmod):
    cb = cbmod.Callback(cb=[])
    cb.on_error(RuntimeError('bus gone'))
    cb.on_error(ValueError('bad frame'))
