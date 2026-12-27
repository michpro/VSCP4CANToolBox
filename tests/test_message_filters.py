"""Live-Tk tests for gui.message_filters: exclude (NOT) rule support.

Pins the dialog wiring behind the pure matcher: the Exclude (NOT) checkbox
marks the added rule and resets, the active-rule list marks [EXCLUDE],
apply_filter hides matching events, and save/load keeps the optional
'exclude' key while legacy files without it load as include rules.

@file test_message_filters.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

ctk = pytest.importorskip('customtkinter')

import gui.message_filters as mf_mod  # noqa: E402


class _FakeTreeview:
    """Captures the filter condition instead of rendering rows."""

    def __init__(self):
        self.condition = None

    def filter_view(self, condition):
        """Stores the last applied condition."""
        self.condition = condition

    def clear_filters(self):
        """Drops the stored condition."""
        self.condition = None


@pytest.fixture(autouse=True)
def _no_real_icon(monkeypatch):
    """Drops the delayed icon bitmap call (no icon file in test env)."""
    monkeypatch.setattr(mf_mod, 'set_app_icon', lambda *a, **k: None)


@pytest.fixture()
def filters(tk_win):
    """MessageFilters toplevel on the shared session root."""
    window = mf_mod.MessageFilters(tk_win, _FakeTreeview())
    tk_win.update()
    yield window
    try:
        window.destroy()
    except Exception:  # noqa: BLE001 — teardown best effort
        pass


def _add_heartbeat_rule(window, exclude):
    """Builds and adds a CLASS1.INFORMATION / NODE_HEARTBEAT rule."""
    window.combo_class.set('CLASS1.INFORMATION')
    window._on_class_change('CLASS1.INFORMATION')
    window.type_checkboxes['NODE_HEARTBEAT'].set(1)
    window.var_exclude.set(1 if exclude else 0)
    window._add_rule()


def _row(cls='CLASS1.INFORMATION', typ='NODE_HEARTBEAT'):
    """Builds a row values list as used by the matcher."""
    return ['t', 'RX', '0x20', 'Normal high', cls, typ, '0x00']


def test_exclude_checkbox_marks_rule_and_resets(filters):
    _add_heartbeat_rule(filters, exclude=True)

    assert len(filters.active_rules) == 1
    rule = filters.active_rules[0]
    assert rule['exclude'] is True
    assert rule['class'] == 'CLASS1.INFORMATION'
    assert rule['types'] == {'NODE_HEARTBEAT'}
    assert rule['nodes'] is None
    assert len(rule['priorities']) == 8
    assert filters.var_exclude.get() == 0


def test_display_marks_exclude_rule_header(filters):
    _add_heartbeat_rule(filters, exclude=True)
    text = filters.txt_rules.get('1.0', 'end')
    assert 'RULE #1 [EXCLUDE]:' in text
    assert 'NODE_HEARTBEAT' in text


def test_include_rule_has_no_exclude_marker(filters):
    _add_heartbeat_rule(filters, exclude=False)
    text = filters.txt_rules.get('1.0', 'end')
    assert 'RULE #1:' in text
    assert '[EXCLUDE]' not in text


def test_apply_filter_hides_excluded_event(filters):
    _add_heartbeat_rule(filters, exclude=True)
    filters.apply_filter()

    condition = filters.treeview.condition
    assert condition('', _row()) is False
    assert condition('', _row(cls='CLASS1.MEASUREMENT',
                              typ='TEMPERATURE')) is True


def test_save_writes_exclude_only_when_true(filters, tmp_path, monkeypatch):
    _add_heartbeat_rule(filters, exclude=False)
    _add_heartbeat_rule(filters, exclude=True)

    target = tmp_path / 'rules.json'
    monkeypatch.setattr(mf_mod.filedialog, 'asksaveasfilename',
                        lambda **kwargs: str(target))
    filters._save_rules_to_file()

    saved = json.loads(target.read_text(encoding='utf-8'))
    assert len(saved) == 2
    assert 'exclude' not in saved[0]
    assert saved[1]['exclude'] is True


def test_load_keeps_exclude_flag(filters, tmp_path, monkeypatch):
    _add_heartbeat_rule(filters, exclude=True)

    target = tmp_path / 'rules.json'
    monkeypatch.setattr(mf_mod.filedialog, 'asksaveasfilename',
                        lambda **kwargs: str(target))
    filters._save_rules_to_file()

    filters._reset_rules()
    monkeypatch.setattr(mf_mod.filedialog, 'askopenfilename',
                        lambda **kwargs: str(target))
    filters._load_rules_from_file()

    assert len(filters.active_rules) == 1
    assert filters.active_rules[0]['exclude'] is True
    assert filters.active_rules[0]['types'] == {'NODE_HEARTBEAT'}


def test_load_legacy_file_defaults_to_include(filters, tmp_path, monkeypatch):
    target = tmp_path / 'legacy.json'
    target.write_text(json.dumps([{
        'nodes': None,
        'priorities': ['Normal high'],
        'class': 'CLASS1.MEASUREMENT',
        'types': [],
    }]), encoding='utf-8')
    monkeypatch.setattr(mf_mod.filedialog, 'askopenfilename',
                        lambda **kwargs: str(target))

    filters._load_rules_from_file()

    assert len(filters.active_rules) == 1
    assert filters.active_rules[0]['exclude'] is False
    assert 'RULE #1:' in filters.txt_rules.get('1.0', 'end')
