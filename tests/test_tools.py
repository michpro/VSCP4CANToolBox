"""Behavioural tests for vscp.tools (no CAN, no GUI).

Covers node registry, nickname clamp, guid formatting, async-work flag,
observer notification, and the bus paths with a scripted in-memory
feeder (probe/get_node_info/scan): ACK present, silence timeout,
partial multi-packet responses, and foreign-nickname filtering.
Bus functions needing live CAN (firmware upload) stay out of scope.
"""
import asyncio
import importlib.util
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tests'))


def _tools_mod():
    from vscp_dict_loader import load_dictionary
    dict_mod, instance = load_dictionary()
    # stub vscp.message with a no-op Message (tools only needs the class)
    pkg = types.ModuleType('vscp_tools_pkg')
    pkg.__path__ = [str(REPO / 'vscp')]
    pkg.dictionary = instance
    sys.modules.setdefault('vscp_tools_pkg', pkg)
    msg_stub = types.ModuleType('vscp_tools_pkg.message')

    class _StubMessage:
        def __init__(self, *a, **k):
            pass

        def enable_feeder(self):
            pass

        def disable_feeder(self, *a, **k):
            pass

    msg_stub.Message = _StubMessage
    # _wait_for_ack arms the waiter through the message module; the stub
    # is a no-op (ack_event None -> polling sleep path).
    msg_stub.arm_ack_wait = lambda _p: None
    msg_stub.ack_event = lambda: None
    sys.modules['vscp_tools_pkg.message'] = msg_stub
    # Stub only the leaf gui.common (progress callback): never publish a
    # bare 'gui' stub — gui/ is a real package and a stub without
    # __path__/submodules breaks every later 'import gui.X' in the same
    # pytest process (e.g. test_stale_sweeper importing gui.app_settings).
    # Saved + restored by the fixture teardown.
    saved_gui = sys.modules.get('gui')
    saved_common = sys.modules.get('gui.common')
    common_stub = types.ModuleType('gui.common')
    common_stub.update_progress = lambda *a, **k: None
    sys.modules['gui.common'] = common_stub
    src = (REPO / 'vscp' / 'tools.py').read_text(encoding='utf-8')
    src = src.replace('from . import message as _message_module',
                      'from vscp_tools_pkg import message as _message_module')
    src = src.replace('from .message import Message',
                      'from vscp_tools_pkg.message import Message')
    spec = importlib.util.spec_from_loader('vscp_tools_standalone',
                                           loader=None)
    mod = importlib.util.module_from_spec(spec)
    exec(compile(src, str(REPO / 'vscp' / 'tools.py'), 'exec'), mod.__dict__)
    return mod, saved_gui, saved_common


@pytest.fixture(scope='module')
def tools():
    mod, saved_gui, saved_common = _tools_mod()
    yield mod
    if saved_gui is None:
        sys.modules.pop('gui', None)
    else:
        sys.modules['gui'] = saved_gui
    if saved_common is None:
        sys.modules.pop('gui.common', None)
    else:
        sys.modules['gui.common'] = saved_common


@pytest.fixture(autouse=True)
def _clean_registry(tools):
    tools.clear_nodes()
    tools._node_id_observers.clear()
    tools.set_this_node_nickname(0)
    yield
    tools.clear_nodes()
    tools._node_id_observers.clear()
    tools.set_this_node_nickname(0)


def test_guid_str(tools):
    assert tools.guid_str([0xFF] * 16) == ':'.join(['FF'] * 16)
    assert tools.guid_str([0x00, 0x01, 0xAB]) == '00:01:AB'


def test_nickname_clamp(tools):
    tools.set_this_node_nickname(300)
    assert tools.get_this_node_nickname() == 254
    tools.set_this_node_nickname(-5)
    assert tools.get_this_node_nickname() == 0
    tools.set_this_node_nickname(0x10)
    assert tools.get_this_node_nickname() == 0x10


def test_node_registry_crud(tools):
    assert tools.is_node_on_list(0x10) is False
    tools.append_node({'id': 0x10, 'name': 'panel'})
    assert tools.is_node_on_list(0x10) is True
    tools.append_node({'id': 0x20, 'name': 'sensor'})
    assert [n['id'] for n in tools.get_nodes()] == [0x10, 0x20]
    tools.append_node({'no-id': True})  # ignored without 'id'
    assert len(tools.get_nodes()) == 2
    tools.clear_nodes()
    assert tools.get_nodes() == []


def test_update_node_id_moves_entry_and_notifies(tools):
    seen = []
    tools.add_node_id_observer(lambda o, n: seen.append((o, n)))
    tools.add_node_id_observer('not-callable')  # ignored
    tools.append_node({'id': 0x10, 'name': 'panel'})
    tools.update_node_id(0x10, 0x11)
    assert tools.is_node_on_list(0x10) is False
    assert tools.is_node_on_list(0x11) is True
    assert tools.get_nodes()[0]['id'] == 0x11
    assert seen == [(0x10, 0x11)]
    before = list(seen)
    tools.update_node_id(0x99, 0x98)  # unknown -> no notify
    assert seen == before


def test_async_work_flag(tools):
    assert tools.is_async_work() is False
    tools.set_async_work(True)
    assert tools.is_async_work() is True
    tools.set_async_work(False)
    assert tools.is_async_work() is False


def test_append_stamps_last_seen(tools):
    tools.append_node({'id': 0x20})
    assert 'last_seen' in tools.get_nodes()[0]


def test_touch_refreshes_known_node(tools):
    tools.append_node({'id': 0x20})
    tools._nodes[0x20]['last_seen'] -= 100.0
    old = tools._nodes[0x20]['last_seen']
    tools.touch_node(0x20)
    assert tools._nodes[0x20]['last_seen'] >= old
    tools.touch_node(0x99)  # unknown: no crash


def test_remove_node_single(tools):
    tools.append_node({'id': 0x20})
    tools.append_node({'id': 0x21})
    assert tools.remove_node(0x20) is True
    assert tools.remove_node(0x20) is False
    assert [n['id'] for n in tools.get_nodes()] == [0x21]


class _Feeder:
    """In-memory stand-in for vscp.message: scripted RX queue."""

    def __init__(self):
        self.queue: list = []
        self.sent: list = []

    def available(self):
        return len(self.queue)

    def pop_front(self):
        return self.queue.pop(0) if self.queue else None

    def flush(self):
        self.queue.clear()

    def enable_feeder(self):  # noqa: D102 — test stub
        pass

    def disable_feeder(self, *_a):  # noqa: D102 — test stub
        pass

    def send(self, msg):
        self.sent.append(msg)


@pytest.fixture()
def bus_tools(tools, monkeypatch):
    """tools module with the feeder replaced by a scripted queue."""
    import vscp_dict_loader  # noqa: F401 — ensures sys.path via conftest
    feeder = _Feeder()
    monkeypatch.setattr(tools, '_message', feeder)
    monkeypatch.setattr(tools, 'PROBE_RETRIES_SHORT', 3)
    monkeypatch.setattr(tools, 'PROBE_RETRIES_LONG', 3)
    return tools, feeder


def _ack(nickname=0x20):
    return {'class': {'name': 'CLASS1.PROTOCOL'}, 'type': {'name': 'PROBE_ACK'},
            'nickName': nickname, 'isHardCoded': False, 'data': [nickname]}


def _whois_response(nickname, index, payload):
    return {'class': {'name': 'CLASS1.PROTOCOL'},
            'type': {'name': 'WHO_IS_THERE_RESPONSE'}, 'nickName': nickname,
            'isHardCoded': False, 'data': [index] + list(payload)}


def test_probe_ack_returns_nickname(bus_tools):
    tools, feeder = bus_tools
    feeder.queue.append(_ack(0x20))
    assert asyncio.run(tools.probe_node(0x20)) == 0x20


def test_probe_silence_returns_none(bus_tools):
    tools, feeder = bus_tools
    assert asyncio.run(tools.probe_node(0x20)) is None


def test_probe_accepts_any_ack_on_segment(bus_tools):
    # probe_node takes the first PROBE_ACK regardless of sender: the ACK
    # carries the claiming nickname, so any reply proves a node answered
    # the probe for this slot. Pinned: do not "fix" by filtering.
    tools, feeder = bus_tools
    feeder.queue.append(_ack(0x21))
    assert asyncio.run(tools.probe_node(0x20)) == 0x21


def test_get_node_info_full_response(bus_tools):
    tools, feeder = bus_tools
    guid = list(range(16))
    mdf = [ord(c) for c in 'http://x'] + [0]
    blob = guid + mdf
    while len(blob) % 7:
        blob.append(0)
    for idx in range(7):
        feeder.queue.append(_whois_response(0x20, idx, blob[idx * 7:(idx + 1) * 7]))
    info = asyncio.run(tools.get_node_info(0x20))
    assert info['id'] == 0x20
    assert info['guid']['val'] == guid
    assert info['mdf'] == 'http://x'


def test_get_node_info_partial_returns_empty(bus_tools):
    tools, feeder = bus_tools
    for idx in range(3):  # only 3 of 7 packets
        feeder.queue.append(_whois_response(0x20, idx, [0] * 7))
    assert asyncio.run(tools.get_node_info(0x20)) == {}


def _chunk_reply(nickname, kind):
    return {'class': {'name': 'CLASS1.PROTOCOL'}, 'type': {'name': kind},
            'nickName': nickname, 'isHardCoded': False, 'data': []}


def test_chunk_ack_sends_once(bus_tools):
    tools, feeder = bus_tools
    feeder.queue.append(_chunk_reply(0x20, 'BLOCK_CHUNK_ACK'))
    assert asyncio.run(tools._firmware_send_data_chunk(0x20, 0, [1, 2])) is True
    assert len(feeder.sent) == 1


def test_chunk_silence_counts_as_sent(bus_tools):
    # No ACK/NACK at all counts the chunk as sent; the block CRC
    # verifies integrity afterwards. Pinned: do not "fix" by failing.
    tools, feeder = bus_tools
    assert asyncio.run(tools._firmware_send_data_chunk(0x20, 0, [1])) is True


def test_chunk_nack_retries_then_gives_up(bus_tools):
    tools, feeder = bus_tools
    for _ in range(tools.FIRMWARE_CHUNK_WRITE_RETRIES + 1):
        feeder.queue.append(_chunk_reply(0x20, 'BLOCK_CHUNK_NACK'))
    assert asyncio.run(tools._firmware_send_data_chunk(0x20, 0, [1])) is False
    assert len(feeder.sent) == tools.FIRMWARE_CHUNK_WRITE_RETRIES


def test_start_block_ack_and_nack(bus_tools):
    tools, feeder = bus_tools
    feeder.queue.append(_chunk_reply(0x20, 'START_BLOCK_ACK'))
    assert asyncio.run(tools._firmware_send_start_data_block(0x20, 3)) is True
    feeder.queue.append(_chunk_reply(0x20, 'START_BLOCK_NACK'))
    assert asyncio.run(tools._firmware_send_start_data_block(0x20, 3)) is False
    assert asyncio.run(tools._firmware_send_start_data_block(0x20, 3)) is False


def test_get_node_info_ignores_foreign_nickname(bus_tools):
    tools, feeder = bus_tools
    for idx in range(7):
        feeder.queue.append(_whois_response(0x21, idx, [0] * 7))
    assert asyncio.run(tools.get_node_info(0x20)) == {}
