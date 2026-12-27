"""Behavioural tests for gui.common progress scopes (no Tk, no CAN).

A progress scope lets one multi-step operation own the shared status bar:
while a scope is active only updates carrying the most recent scope token
reach the observers, so concurrent tasks and inner VSCP helpers cannot
reset the bar in the middle of a register read/write.
"""
import asyncio
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import gui.common as common  # noqa: E402
import gui.tab_registers as tab_registers  # noqa: E402

# The HIL bootstrap replaces gui.common with a no-op stub when hil/tests and
# tests/ share one pytest process; these tests need the real observer list.
pytestmark = pytest.mark.skipif(
    not hasattr(common, 'add_progress_observer'),
    reason='HIL gui.common stub active; run tests/ in its own process')


@pytest.fixture(autouse=True)
def _isolate_progress_state():
    """Keeps the shared observer/scope lists untouched across tests."""
    saved_observers = list(common._progress_observers)  # pylint: disable=protected-access
    saved_scopes = list(common._progress_scopes)  # pylint: disable=protected-access
    common._progress_observers.clear()  # pylint: disable=protected-access
    common._progress_scopes.clear()  # pylint: disable=protected-access
    yield
    common._progress_observers[:] = saved_observers  # pylint: disable=protected-access
    common._progress_scopes[:] = saved_scopes  # pylint: disable=protected-access


def _record():
    """Registers a recording observer and returns the events list."""
    seen = []
    common.add_progress_observer(seen.append)
    return seen


def _make_tab(snapshot):
    """Builds an uninitialized RegistersTab without Tk widgets."""
    tab = tab_registers.RegistersTab.__new__(tab_registers.RegistersTab)
    tab.node_id = 1
    tab.registers_data = snapshot
    tab._update_treeview_value = lambda *a, **k: None
    tab._notify_remote_vars = lambda: None
    return tab


def test_unscoped_updates_reach_observers():
    seen = _record()
    common.update_progress(0.25)
    assert seen == [0.25]


def test_scope_filters_unscoped_and_foreign_updates():
    seen = _record()
    scope = common.begin_progress_scope()
    common.update_progress(0.1)
    common.update_progress(0.2, object())
    common.update_progress(0.3, scope)
    common.end_progress_scope(scope)
    common.update_progress(0.4)
    common.update_progress(0.5, scope)
    assert seen == [0.3, 0.4]


def test_nested_scopes_last_open_wins():
    seen = _record()
    outer = common.begin_progress_scope()
    inner = common.begin_progress_scope()
    common.update_progress(0.1, outer)
    common.update_progress(0.2, inner)
    common.end_progress_scope(inner)
    common.update_progress(0.3, outer)
    common.end_progress_scope(outer)
    assert seen == [0.2, 0.3]
    assert common._progress_scopes == []  # pylint: disable=protected-access


def test_end_scope_unknown_and_double_release():
    scope = common.begin_progress_scope()
    common.end_progress_scope(object())
    assert len(common._progress_scopes) == 1  # pylint: disable=protected-access
    common.end_progress_scope(scope)
    common.end_progress_scope(scope)
    assert common._progress_scopes == []  # pylint: disable=protected-access


def test_execute_read_registers_keeps_one_sweep(monkeypatch):
    seen = _record()

    async def fake_probe(_nickname):
        common.update_progress(0.0)  # helper noise (unscoped)
        return 1

    async def fake_read(_nickname, _page, _start, count):
        common.update_progress(0.0)  # inner resets (unscoped)
        common.update_progress(0.5)
        common.update_progress(1.0)
        return [0x00] * count

    monkeypatch.setattr(tab_registers.vscp, 'probe_node', fake_probe)
    monkeypatch.setattr(tab_registers.vscp, 'extended_page_read_register', fake_read)
    monkeypatch.setattr(tab_registers.vscp, 'set_async_work', lambda _flag: None)
    snapshot = {
        0: {i: {'value': '0x00', 'to_sync': tab_registers.vscp.mdf.sync_read,
                'name': f'R{i}'} for i in range(6)},
    }
    tab = _make_tab(snapshot)
    asyncio.run(tab._execute_read_registers({0: list(range(6))}))
    # 6 contiguous registers -> 2 chunks; outer sweep only, no inner resets.
    assert seen == [0.0, 0.1, 0.55, 1.0, 1.0]
    assert all(a <= b for a, b in zip(seen, seen[1:]))
    assert common._progress_scopes == []  # pylint: disable=protected-access


def test_execute_write_registers_keeps_one_sweep(monkeypatch):
    seen = _record()

    async def fake_probe(_nickname):
        common.update_progress(0.0)
        return 1

    async def fake_write(_nickname, _page, _start, values):
        common.update_progress(0.0)
        common.update_progress(1.0)
        return list(values)

    monkeypatch.setattr(tab_registers.vscp, 'probe_node', fake_probe)
    monkeypatch.setattr(tab_registers.vscp, 'extended_page_write_register', fake_write)
    monkeypatch.setattr(tab_registers.vscp, 'set_async_work', lambda _flag: None)
    snapshot = {
        0: {
            0x02: {'value': '0x00', 'to_sync': tab_registers.vscp.mdf.sync_read,
                   'name': 'R2'},
            0x03: {'value': '0x00', 'to_sync': tab_registers.vscp.mdf.sync_read,
                   'name': 'R3'},
        },
    }
    tab = _make_tab(snapshot)
    report = asyncio.run(tab._execute_write_registers({0: {0x02: 0x10, 0x03: 0x20}}))
    assert report['written'] == [(0, 0x02, 0x10), (0, 0x03, 0x20)]
    assert seen == [0.0, 0.1, 1.0, 1.0]
    assert all(a <= b for a, b in zip(seen, seen[1:]))
    assert common._progress_scopes == []  # pylint: disable=protected-access


def test_concurrent_legacy_operation_ignored_during_scoped_read(monkeypatch):
    seen = _record()
    legacy_done = None

    async def fake_probe(_nickname):
        return 1

    async def legacy_task():
        for value in (0.0, 0.5, 1.0):
            common.update_progress(value)
            await asyncio.sleep(0)
        legacy_done.set()

    async def fake_read(_nickname, _page, _start, count):
        if not legacy_done.is_set():
            await legacy_done.wait()
        return [0x00] * count

    monkeypatch.setattr(tab_registers.vscp, 'probe_node', fake_probe)
    monkeypatch.setattr(tab_registers.vscp, 'extended_page_read_register', fake_read)
    monkeypatch.setattr(tab_registers.vscp, 'set_async_work', lambda _flag: None)
    snapshot = {
        0: {i: {'value': '0x00', 'to_sync': tab_registers.vscp.mdf.sync_read,
                'name': f'R{i}'} for i in range(6)},
    }
    tab = _make_tab(snapshot)

    async def scenario():
        nonlocal legacy_done
        legacy_done = asyncio.Event()
        task = asyncio.create_task(legacy_task())
        await tab._execute_read_registers({0: list(range(6))})
        await task

    asyncio.run(scenario())
    assert seen == [0.0, 0.1, 0.55, 1.0, 1.0]


def test_scope_released_when_operation_raises(monkeypatch):
    seen = _record()

    async def fake_probe(_nickname):
        return 1

    async def fake_read(_nickname, _page, _start, _count):
        raise RuntimeError('boom')

    monkeypatch.setattr(tab_registers.vscp, 'probe_node', fake_probe)
    monkeypatch.setattr(tab_registers.vscp, 'extended_page_read_register', fake_read)
    monkeypatch.setattr(tab_registers.vscp, 'set_async_work', lambda _flag: None)
    snapshot = {0: {0: {'value': '0x00',
                        'to_sync': tab_registers.vscp.mdf.sync_read,
                        'name': 'R0'}}}
    tab = _make_tab(snapshot)
    with pytest.raises(RuntimeError):
        asyncio.run(tab._execute_read_registers({0: [0]}))
    assert common._progress_scopes == []  # pylint: disable=protected-access
    seen.clear()
    common.update_progress(0.25)
    assert seen == [0.25]
