"""Behavioural tests for vscp.message (CAN ID <-> VSCP, queue; no bus needed).

Expectations from docstrings + VSCP_MSG_* bit layout in message.py:
- parse_id splits the 29-bit extended ID into priority/hardcoded/class/type/nickname,
- prepare_id is the inverse of parse_id (roundtrip),
- queue is FIFO from the front, LIFO from the back, None when empty,
- send() without an active bus returns True without crashing (bus None path).
"""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'vscp'))
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))


def _message_mod():
    from vscp_dict_loader import load_dictionary
    _dict_mod, dictionary_instance = load_dictionary()
    # stub phy: only driver.bus is touched by send(); saved + restored by
    # the msgmod fixture teardown so later suites see the real phy.driver.
    saved_phy = sys.modules.get('phy')
    saved_driver = sys.modules.get('phy.driver')
    phy_stub = types.ModuleType('phy')
    driver_stub = types.ModuleType('phy.driver')
    driver_stub.bus = None
    phy_stub.driver = driver_stub
    sys.modules['phy'] = phy_stub
    sys.modules['phy.driver'] = driver_stub
    # package stub carrying the dictionary *instance*
    # (message.py does `from .dictionary import dictionary`)
    dict_pkg = types.ModuleType('vscp_msg_dict_pkg')
    dict_pkg.__path__ = [str(REPO / 'vscp')]
    dict_pkg.dictionary = dictionary_instance
    sys.modules['vscp_msg_dict_pkg'] = dict_pkg
    src = (REPO / 'vscp' / 'message.py').read_text(encoding='utf-8')
    src = src.replace('from .dictionary import dictionary',
                      'from vscp_msg_dict_pkg import dictionary')
    spec = importlib.util.spec_from_loader('vscp_message_standalone',
                                           loader=None)
    mod = importlib.util.module_from_spec(spec)
    mod.__dict__['__name__'] = 'vscp_message_standalone'
    exec(compile(src, str(REPO / 'vscp' / 'message.py'), 'exec'), mod.__dict__)
    return mod, saved_phy, saved_driver


@pytest.fixture(scope='module')
def msgmod():
    mod, saved_phy, saved_driver = _message_mod()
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


@pytest.fixture()
def msg(msgmod):
    m = msgmod.Message()
    m.flush()
    return m


def test_parse_id_splits_fields(msg):
    # prio 3, hardcoded 0, class 10, type 6, nickname 0x2A
    can_id = (3 << 26) | (10 << 16) | (6 << 8) | 0x2A
    out = msg.parse_id(can_id)
    assert out['class']['id'] == 10
    assert out['type']['id'] == 6
    assert out['priority']['id'] == 3
    assert out['nickName'] == 0x2A
    assert out['isHardCoded'] is False


def test_parse_id_hardcoded_and_names(msg):
    can_id = (0 << 26) | (1 << 25) | (20 << 16) | (9 << 8) | 0x01
    out = msg.parse_id(can_id)
    assert out['isHardCoded'] is True
    assert out['class']['id'] == 20
    assert isinstance(out['class']['name'], str) and out['class']['name']
    assert isinstance(out['type']['name'], str) and out['type']['name']
    assert isinstance(out['priority']['name'], str) and out['priority']['name']


def test_prepare_id_roundtrip(msg):
    can_id = (5 << 26) | (0 << 25) | (30 << 16) | (5 << 8) | 0x10
    parsed = msg.parse_id(can_id)
    rebuilt = int(msg.prepare_id({'class': {'id': 30, 'name': None},
                                  'type': {'id': 5, 'name': None},
                                  'priority': {'id': 5, 'name': None},
                                  'nickName': 0x10,
                                  'isHardCoded': False}))
    assert rebuilt == can_id


def test_prepare_id_by_names(msg):
    can_id = int(msg.prepare_id({'class': {'id': None, 'name': 'CLASS1.MEASUREMENT'},
                                 'type': {'id': None, 'name': 'TEMPERATURE'},
                                 'priority': {'id': None, 'name': 'Normal high'},
                                 'nickName': 0x01,
                                 'isHardCoded': False}))
    assert (can_id >> 16) & 0x1FF == 10
    assert (can_id >> 8) & 0xFF == 6
    assert (can_id >> 26) & 0x07 == 3


def test_queue_fifo_lifo(msg):
    assert msg.available() == 0
    assert msg.pop_front() is None
    assert msg.pop_back() is None
    assert msg.peek_front() is None
    msg.push_back({'n': 1})
    msg.push_back({'n': 2})
    assert msg.available() == 2
    assert msg.peek_front() == {'n': 1}
    assert msg.pop_front() == {'n': 1}
    assert msg.pop_back() == {'n': 2}
    assert msg.available() == 0


def test_flush_clears(msg):
    msg.push_back({'n': 1})
    msg.flush()
    assert msg.available() == 0


def test_feeder_toggle(msg):
    msg.enable_feeder()
    msg.disable_feeder()
    msg.disable_feeder(flush=True)
    assert msg.available() == 0


def test_send_without_bus_returns_true(msg):
    ok = msg.send({'class': {'id': 10, 'name': None},
                   'type': {'id': 6, 'name': None},
                   'priority': {'id': 3, 'name': None},
                   'nickName': 0x01,
                   'isHardCoded': False,
                   'data': [0x80, 0x01]})
    assert ok is True
