"""Live-Tk tests for gui.reg_config_dialog (Save/Load configuration profile).

Covers the export selection dialog (default all checked, text filter,
All/None on visible rows, Save callback) and the import preview dialog
(hard block, invalid entries checked by default and required to be
unchecked, warnings, Apply callback).
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

ctk = pytest.importorskip('customtkinter')

import gui.reg_config_dialog as dialog_mod  # noqa: E402
from vscp import reg_config as rc  # noqa: E402


def _reg(name='Reg', access='rw', type_='std', value=0, width=8, min_=None, max_=None):
    """Builds a register snapshot record."""
    record = {
        'access': access, 'type': type_, 'value': f'0x{value:02X}',
        'width': width, 'span': 1, 'name': name,
        'to_sync': '●',
    }
    if min_ is not None:
        record['min'] = min_
    if max_ is not None:
        record['max'] = max_
    return record


def _data():
    """Small register snapshot with valid/read-only/bounded registers."""
    return {
        0: {
            0x00: _reg('Device: Zone', value=0x00),
            0x02: _reg('Global: Control', value=0x37, max_='0xFF'),
            0x03: _reg('Read only', access='r', value=0x11),
            0x04: _reg('Bounded', value=0x15, min_='0x10', max_='0x20'),
        },
        1: {
            0x00: _reg('Page 1 reg', value=0x01),
        },
    }


_INFO = {'name': 'Panel X', 'model': 'PX-1', 'version': '2.0.0'}
_MAKER = {'name': 'MPro'}


@pytest.fixture(autouse=True)
def _no_real_icon(monkeypatch):
    """Drops the delayed icon bitmap call (no icon file in test env)."""
    monkeypatch.setattr(dialog_mod, 'set_app_icon', lambda *a, **k: None)


def _texts(widget):
    """All label/checkbox captions in a widget subtree."""
    out = []
    stack = [widget]
    while stack:
        node = stack.pop()
        try:
            if 'text' in node.keys():
                text = str(node.cget('text'))
                if text:
                    out.append(text)
        except Exception:  # noqa: BLE001 — probe best effort
            pass
        try:
            stack.extend(node.winfo_children())
        except Exception:  # noqa: BLE001 — destroyed widget
            pass
    return out


def _make_profile(registers=None):
    """Builds a valid profile dict for the fixture snapshot."""
    data = _data()
    selected = [(0, 0x00), (0, 0x02), (0, 0x04), (1, 0x00)]
    pairs = selected if registers is None else registers
    profile = rc.build_profile(
        _INFO, _MAKER, data, selected=pairs,
        profile='Panel ogolny', tool='0.96', created='2026-12-27T13:45:17Z')
    return profile, data


# ---------------------------------------------------------------------------
# Pure formatting helper
# ---------------------------------------------------------------------------

def test_entry_row_text_states():
    same = {'page': 0, 'offset': 0x02, 'value': 0x37, 'valid': True,
            'problem': '', 'current_name': 'Global: Control',
            'current_value': 0x37, 'same': True}
    write = dict(same, value=0x00, current_value=0x37, same=False)
    invalid = dict(same, valid=False, problem='target register is read-only')
    text_same = dialog_mod.entry_row_text(same)
    assert '0:0x02' in text_same and '0x37 -> 0x37' in text_same
    assert 'no change' in text_same
    assert 'write' in dialog_mod.entry_row_text(write)
    text_invalid = dialog_mod.entry_row_text(invalid)
    assert 'INVALID: target register is read-only' in text_invalid
    missing = dict(same, page=None, offset=None, current_value=None, value=None)
    text_missing = dialog_mod.entry_row_text(missing)
    assert text_missing.startswith('?')
    assert '-- -> --' in text_missing


# ---------------------------------------------------------------------------
# SaveConfigDialog
# ---------------------------------------------------------------------------

def test_save_dialog_defaults_filter_and_visible_actions(tk_win):
    data = _data()
    candidates = rc.config_candidates(data)
    identity = rc.device_identity(_INFO, _MAKER, data)
    calls = []
    dialog = dialog_mod.SaveConfigDialog(
        tk_win, 1, data, candidates, identity,
        lambda selected, label: calls.append((selected, label)) or True)
    try:
        tk_win.update_idletasks()
        assert len(dialog._vars) == len(candidates) == 4
        assert len(dialog._selected_pairs()) == 4
        assert 'Selected: 4 / 4' in dialog.count_label.cget('text')

        dialog._filter_var.set('zone')
        tk_win.update_idletasks()
        visible_offsets = [
            item['offset'] for item in dialog._items
            if item['kind'] == 'reg' and item['widget'].winfo_manager()
        ]
        assert visible_offsets == [0x00]

        dialog._set_visible(False)
        assert len(dialog._selected_pairs()) == 3
        dialog._set_visible(True)
        assert len(dialog._selected_pairs()) == 4

        dialog._filter_var.set('0x04')
        tk_win.update_idletasks()
        visible_offsets = [
            item['offset'] for item in dialog._items
            if item['kind'] == 'reg' and item['widget'].winfo_manager()
        ]
        assert visible_offsets == [0x04]

        dialog._filter_var.set('')
        tk_win.update_idletasks()
        visible_rows = [
            item['widget'].grid_info()['row'] for item in dialog._items
            if item['kind'] == 'reg' and item['widget'].winfo_manager()
        ]
        assert len(visible_rows) == 4
        assert visible_rows == sorted(visible_rows)
        assert len([
            item for item in dialog._items
            if item['kind'] == 'header' and item['widget'].winfo_manager()
        ]) == 2

        dialog._on_save()
        tk_win.update_idletasks()
        assert calls == [(candidates, '')]
        assert not dialog.winfo_exists()
    finally:
        if dialog.winfo_exists():
            dialog._close()


def test_save_dialog_validation_callback_and_stays_on_false(tk_win):
    data = _data()
    candidates = rc.config_candidates(data)
    identity = rc.device_identity(_INFO, _MAKER, data)
    calls = []
    dialog = dialog_mod.SaveConfigDialog(
        tk_win, 1, data, candidates, identity,
        lambda selected, label: calls.append((selected, label)) or False)
    try:
        tk_win.update_idletasks()
        for var in dialog._vars.values():
            var.set(False)
        dialog._update_count()
        dialog._on_save()
        assert calls == []
        assert 'Select at least one' in dialog.status_label.cget('text')
        assert dialog.winfo_exists()

        dialog._vars[(0, 0x02)].set(True)
        dialog._label_var.set('My Panel')
        dialog._on_save()
        assert calls == [([(0, 0x02)], 'My Panel')]
        assert dialog.winfo_exists()
    finally:
        if dialog.winfo_exists():
            dialog._close()


# ---------------------------------------------------------------------------
# LoadConfigDialog
# ---------------------------------------------------------------------------

def test_load_dialog_blocked_plan_shows_reason_without_apply(tk_win):
    profile, data = _make_profile()
    blocked = rc.validate_profile(
        profile, data, {'name': 'Actuator', 'model': 'DIN-8I8O',
                        'version': '0.2.2'}, {'name': 'MPro'})
    assert blocked['blocked'] is True
    dialog = dialog_mod.LoadConfigDialog(tk_win, 1, blocked, 'panel.json', lambda e: True)
    try:
        tk_win.update_idletasks()
        texts = '\n'.join(_texts(dialog))
        assert 'Cannot apply this profile' in texts
        assert 'mismatch' in texts
        assert not hasattr(dialog, 'btn_apply')
        assert dialog._vars == []
    finally:
        if dialog.winfo_exists():
            dialog._close()


def test_load_dialog_invalid_entries_must_be_unchecked(tk_win):
    profile, data = _make_profile(registers=[(0, 0x00), (0, 0x02), (0, 0x04)])
    # Add an invalid entry (read-only register) to the validated profile.
    profile['registers'].append({'page': 0, 'offset': '0x03', 'value': '0x11'})
    plan = rc.validate_profile(profile, data, _INFO, _MAKER)
    assert plan['blocked'] is False
    assert any(not e['valid'] for e in plan['entries'])
    applied = []
    dialog = dialog_mod.LoadConfigDialog(
        tk_win, 1, plan, 'panel.json',
        lambda entries: applied.append(entries) or True)
    try:
        tk_win.update_idletasks()
        assert len(dialog._vars) == len(plan['entries'])
        assert dialog.btn_apply.cget('state') == 'disabled'
        assert 'Uncheck 1 invalid' in dialog.state_label.cget('text')
        texts = '\n'.join(_texts(dialog))
        assert 'INVALID: target register is read-only' in texts
        assert 'Skipped registers (left untouched): 1' in texts

        dialog._uncheck_invalid()
        tk_win.update_idletasks()
        assert dialog.btn_apply.cget('state') == 'normal'
        assert 'Ready: 3 register(s)' in dialog.state_label.cget('text')

        dialog._on_apply()
        tk_win.update_idletasks()
        assert len(applied) == 1
        assert len(applied[0]) == 3
        assert all(True is e['valid'] for e in applied[0])
        assert not dialog.winfo_exists()
    finally:
        if dialog.winfo_exists():
            dialog._close()


def test_load_dialog_warnings_and_apply_false_keeps_dialog(tk_win):
    profile, data = _make_profile()
    # Change the target map so validation produces a fingerprint warning.
    changed = {0: dict(data[0]), 1: dict(data[1])}
    changed[0][0x20] = _reg('New reg', value=0x00)
    plan = rc.validate_profile(profile, changed, _INFO, _MAKER)
    assert plan['blocked'] is False and plan['warnings']
    applied = []
    dialog = dialog_mod.LoadConfigDialog(
        tk_win, 1, plan, 'panel.json',
        lambda entries: applied.append(entries) or False)
    try:
        tk_win.update_idletasks()
        texts = '\n'.join(_texts(dialog))
        assert 'fingerprint' in texts
        assert dialog.btn_apply.cget('state') == 'normal'
        dialog._on_apply()
        tk_win.update_idletasks()
        assert len(applied) == 1
        assert dialog.winfo_exists()
    finally:
        if dialog.winfo_exists():
            dialog._close()


def test_load_dialog_empty_profile_has_no_apply(tk_win):
    profile, data = _make_profile(registers=[])
    plan = rc.validate_profile(profile, data, _INFO, _MAKER)
    dialog = dialog_mod.LoadConfigDialog(tk_win, 1, plan, 'empty.json', lambda e: True)
    try:
        tk_win.update_idletasks()
        assert dialog._vars == []
        assert dialog.btn_apply.cget('state') == 'disabled'
        assert 'Select at least one' in dialog.state_label.cget('text')
        assert 'Profile contains no registers.' in '\n'.join(_texts(dialog))
    finally:
        if dialog.winfo_exists():
            dialog._close()
