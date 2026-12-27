"""Behavioural tests for the RegistersTab configuration restore helpers.

Uses an uninitialized RegistersTab (no Tk widgets) and a scripted in-memory
transport: verifies the write report (verified / mismatches / no response /
abort), snapshot+UI updates, profile-to-map conversion and the restore
summary/restart messages.
"""
import asyncio
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import gui.tab_registers as tab_registers  # noqa: E402


@pytest.fixture(autouse=True)
def _no_progress(monkeypatch):
    """Silences GUI progress observers during transport tests."""
    monkeypatch.setattr(tab_registers, 'update_progress', lambda *a, **k: None)


def _reg(value=0):
    """Minimal register snapshot record used by the write path."""
    return {
        'value': f'0x{value:02X}',
        'to_sync': tab_registers.vscp.mdf.sync_read,
        'access': 'rw',
        'type': 'std',
    }


def _make_tab(snapshot):
    """Builds an uninitialized RegistersTab with the given snapshot."""
    tab = tab_registers.RegistersTab.__new__(tab_registers.RegistersTab)
    tab.node_id = 1
    tab.registers_data = snapshot
    tab.updated = []
    tab.notified = 0
    tab._update_treeview_value = (
        lambda page, addr, hex_value, set_sync=None:
        tab.updated.append((page, addr, hex_value, set_sync)))
    tab._notify_remote_vars = lambda: setattr(tab, 'notified', tab.notified + 1)
    return tab


def test_execute_write_registers_report_and_snapshot(monkeypatch):
    snapshot = {
        0: {0x02: _reg(), 0x03: _reg(), 0x04: _reg()},
        1: {0x00: _reg()},
    }
    calls = []

    async def fake_probe(nickname):
        return nickname

    async def fake_write(nickname, page, start, values):
        calls.append((nickname, page, start, list(values)))
        if 0 == page:
            return [0x10, 0x21, 0x30]      # 0x03 readback mismatch
        return [0x05]

    monkeypatch.setattr(tab_registers.vscp, 'probe_node', fake_probe)
    monkeypatch.setattr(tab_registers.vscp, 'extended_page_write_register', fake_write)
    tab = _make_tab(snapshot)

    report = asyncio.run(tab._execute_write_registers({
        0: {0x02: 0x10, 0x03: 0x20, 0x04: 0x30},
        1: {0x00: 0x05},
    }))
    assert report['probed'] is True
    assert report['aborted'] is False
    assert report['errors'] == []
    assert report['written'] == [(0, 0x02, 0x10), (0, 0x04, 0x30), (1, 0x00, 0x05)]
    assert report['mismatches'] == [{
        'page': 0, 'offset': 0x03, 'requested': 0x20, 'readback': 0x21}]
    assert calls == [
        (1, 0, 0x02, [0x10, 0x20, 0x30]),
        (1, 1, 0x00, [0x05]),
    ]
    assert snapshot[0][0x02]['value'] == '0x10'
    assert snapshot[0][0x03]['value'] == '0x21'
    assert snapshot[0][0x04]['value'] == '0x30'
    assert snapshot[1][0x00]['value'] == '0x05'
    assert snapshot[0][0x03]['to_sync'] == tab_registers.vscp.mdf.sync_read
    assert tab.updated == [
        (0, 0x02, '0x10', tab_registers.vscp.mdf.sync_read),
        (0, 0x03, '0x21', tab_registers.vscp.mdf.sync_read),
        (0, 0x04, '0x30', tab_registers.vscp.mdf.sync_read),
        (1, 0x00, '0x05', tab_registers.vscp.mdf.sync_read),
    ]
    assert tab.notified == 1


def test_execute_write_registers_short_readback(monkeypatch):
    snapshot = {0: {0x02: _reg(0x11), 0x03: _reg(0x22)}}

    async def fake_probe(nickname):
        return nickname

    async def fake_write(nickname, page, start, values):
        return [0x10]

    monkeypatch.setattr(tab_registers.vscp, 'probe_node', fake_probe)
    monkeypatch.setattr(tab_registers.vscp, 'extended_page_write_register', fake_write)
    tab = _make_tab(snapshot)

    report = asyncio.run(tab._execute_write_registers({0: {0x02: 0x10, 0x03: 0x20}}))
    assert report['written'] == [(0, 0x02, 0x10)]
    assert report['mismatches'] == [{
        'page': 0, 'offset': 0x03, 'requested': 0x20, 'readback': None}]
    assert snapshot[0][0x02]['value'] == '0x10'
    assert snapshot[0][0x03]['value'] == '0x22'
    assert len(tab.updated) == 1


def test_execute_write_registers_stop_on_error(monkeypatch):
    snapshot = {0: {0x02: _reg(), 0x10: _reg()}}
    calls = []

    async def fake_probe(nickname):
        return nickname

    async def fake_write(nickname, page, start, values):
        calls.append((start, list(values)))
        if 0x02 == start:
            return None
        return [0x20]

    monkeypatch.setattr(tab_registers.vscp, 'probe_node', fake_probe)
    monkeypatch.setattr(tab_registers.vscp, 'extended_page_write_register', fake_write)
    registers_map = {0: {0x02: 0x10, 0x10: 0x20}}

    tab = _make_tab(snapshot)
    report = asyncio.run(tab._execute_write_registers(registers_map, stop_on_error=True))
    assert report['aborted'] is True
    assert report['errors'] == [{
        'page': 0, 'offset': 0x02, 'count': 1, 'reason': 'no response'}]
    assert report['written'] == []
    assert calls == [(0x02, [0x10])]

    calls.clear()
    tab = _make_tab(snapshot)
    report = asyncio.run(tab._execute_write_registers(registers_map, stop_on_error=False))
    assert report['aborted'] is False
    assert report['errors'] == [{
        'page': 0, 'offset': 0x02, 'count': 1, 'reason': 'no response'}]
    assert report['written'] == [(0, 0x10, 0x20)]
    assert calls == [(0x02, [0x10]), (0x10, [0x20])]


def test_execute_write_registers_probe_failure_and_empty(monkeypatch):
    snapshot = {0: {0x02: _reg()}}
    called = []

    async def fake_probe(nickname):
        return None

    async def fake_write(*_args, **_kwargs):
        called.append(True)
        return [0]

    monkeypatch.setattr(tab_registers.vscp, 'probe_node', fake_probe)
    monkeypatch.setattr(tab_registers.vscp, 'extended_page_write_register', fake_write)
    tab = _make_tab(snapshot)

    empty = asyncio.run(tab._execute_write_registers({}))
    assert empty['probed'] is False and empty['errors'] == []
    assert called == []

    failed = asyncio.run(tab._execute_write_registers({0: {0x02: 0x10}}))
    assert failed['probed'] is False
    assert failed['written'] == []
    assert failed['errors'] == [{
        'page': None, 'offset': None, 'count': 0, 'reason': 'node probe failed'}]
    assert called == []


def test_apply_profile_builds_map_and_schedules(monkeypatch):
    tab = _make_tab({})
    restore_calls = []
    scheduled = []

    def fake_restore(registers_map, total, same):
        restore_calls.append((registers_map, total, same))
        return 'restore-task'

    tab._restore_configuration = fake_restore
    monkeypatch.setattr(
        tab_registers.tae, 'async_execute',
        lambda coro, **kwargs: scheduled.append((coro, kwargs)))
    entries = [
        {'page': 0, 'offset': 0x02, 'value': 0x10, 'valid': True, 'same': False},
        {'page': 0, 'offset': 0x04, 'value': 0x20, 'valid': True, 'same': True},
        {'page': 0, 'offset': 0x03, 'value': 0x11, 'valid': False, 'same': False},
        {'page': None, 'offset': None, 'value': None, 'valid': True, 'same': False},
    ]
    assert tab._apply_profile(entries) is True
    assert restore_calls == [({0: {0x02: 0x10, 0x04: 0x20}}, 2, 1)]
    assert len(scheduled) == 1 and scheduled[0][0] == 'restore-task'

    restore_calls.clear()
    scheduled.clear()
    assert tab._apply_profile([entries[2], entries[3]]) is False
    assert restore_calls == [] and scheduled == []


def test_show_restore_report_and_restart_offer(monkeypatch):
    tab = _make_tab({})
    messages = []
    restarts = []

    class FakeMessagebox:
        def __init__(self, **kwargs):
            messages.append(kwargs)

        def get(self):
            return 'No'

    monkeypatch.setattr(tab_registers, 'CTkMessagebox', FakeMessagebox)
    monkeypatch.setattr(tab, '_offer_device_restart', lambda: restarts.append(True))

    report = {
        'probed': True,
        'written': [(0, 0x02, 0x10)],
        'mismatches': [{'page': 0, 'offset': 0x03,
                        'requested': 0x20, 'readback': 0x21}],
        'errors': [{'page': 0, 'offset': 0x10, 'count': 4,
                    'reason': 'no response'}],
        'aborted': True,
    }
    tab._show_restore_report(report, total=5, same=1)
    assert len(messages) == 1
    msg = messages[0]
    assert msg['icon'] == 'warning'
    for part in ('Registers selected: 5', 'Written and verified: 1',
                 'Already equal before write: 1', 'Readback mismatches: 1',
                 'Transfer errors: 1', 'Aborted at the first failed transfer',
                 'mismatch page 0 offset 0x03: requested 0x20, read 0x21',
                 'error page 0 offset 0x10 (4 reg): no response'):
        assert part in msg['message']
    assert restarts == [True]

    messages.clear()
    restarts.clear()
    tab._show_restore_report({
        'probed': True, 'written': [(0, 0x02, 0x10)],
        'mismatches': [], 'errors': [], 'aborted': False}, total=1, same=0)
    assert messages[0]['icon'] == 'info'
    assert restarts == [True]

    messages.clear()
    restarts.clear()
    tab._show_restore_report({
        'probed': False, 'written': [], 'mismatches': [],
        'errors': [{'page': None, 'offset': None, 'count': 0,
                    'reason': 'node probe failed'}], 'aborted': False},
        total=1, same=0)
    assert messages[0]['icon'] == 'warning'
    assert 'error: node probe failed' in messages[0]['message']
    assert restarts == []
