"""Integration tests: CTkWrapTable model + selection + inline edit.

Pins the DM canvas grid behind tab_dm: row/group insertion with values,
selection events driving _update_info, Action double-click editing with
permission gating, and group folding. Needs a display (skipped headless).

@file test_wrap_table.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

ctk = pytest.importorskip('customtkinter')

from gui.wrap_table import CTkWrapTable  # noqa: E402

HEADER = [('address', 'Row', 90, 90, 'center', 'center'),
          ('match', 'Match', 120, 120, 'center', 'center'),
          ('access', 'Access', 45, 45, 'center', 'center'),
          ('value', 'Action', 70, 70, 'center', 'center'),
          ('toSync', 'To Sync', 45, 45, 'center', 'center'),
          ('name', 'Description', 300, 300, 'w', 'w')]

LONG = ('When class mask 0x0FF filter 20, any type, zone must match, '
        '-> action 0x05 par 0x01; row enabled.')


@pytest.fixture(scope='module')
def app(tk_root):
    """Module root alias (single shared Tk per session)."""
    return tk_root


@pytest.fixture()
def win(tk_win):
    """Fresh toplevel per test on the shared root (isolated geometry)."""
    return tk_win


@pytest.fixture()
def view(win):
    table = CTkWrapTable(win, HEADER, xscroll=False)
    table.pack(fill='both', expand=True)
    win.update()
    kids = [{'text': 'Row 0', 'values': ['C20 anyT', 'rw', '0x05', '*', LONG]},
            {'text': 'Row 1', 'values': ['C30 T5', 'rw', '0xFF', '*', 'short']}]

    table.insert_items([{'text': 'Standard rows', 'child': kids,
                         'open': True,
                         'values': ['2 rows', '', '', '', 'C20; C30']}],
                       auto_scroll=False)
    win.update()
    win.update_idletasks()
    yield table


def test_groups_and_children(view):
    roots = view.get_children()
    assert 1 == len(roots)
    assert 2 == len(view.get_children(roots[0]))
    assert '' == view.parent(roots[0])
    assert roots[0] == view.parent(view.get_children(roots[0])[0])


def test_row_selection_event_and_focus(view, win):
    seen = []
    view.bind('<<TreeviewSelect>>', lambda _e: seen.append(view.focus()))
    child = view.get_children(view.get_children()[0])[0]
    view._on_cell_click(None, child, 1)
    win.update()
    assert [child] == seen
    assert child == view.focus()
    assert (child,) == view.selection()
    assert view.exists(child)
    assert not view.exists('I999')


def test_set_updates_cell(view, win):
    child = view.get_children(view.get_children()[0])[1]
    view.set(child, 'value', '0x06')
    win.update()
    assert '0x06' == view.item(child, 'values')[2]
    view.set(child, '#2', 'C99')
    assert 'C99' == view.item(child, 'values')[1]


class _Click:
    def __init__(self, state=0, x_root=0, y_root=0):
        self.state = state
        self.x_root = x_root
        self.y_root = y_root


def test_ctrl_click_multiselect(view, win):
    kids = view.get_children(view.get_children()[0])
    view._on_cell_click(_Click(), kids[0], 1)
    view._on_cell_click(_Click(state=0x0004), kids[1], 1)
    win.update()
    assert set(view.selection()) == {kids[0], kids[1]}
    view._on_cell_click(_Click(state=0x0004), kids[0], 1)
    assert (kids[1],) == view.selection()


def test_shift_click_range_select(view, win):
    kids = view.get_children(view.get_children()[0])
    view._on_cell_click(_Click(), kids[0], 1)
    view._on_cell_click(_Click(state=0x0001), kids[1], 1)
    assert set(view.selection()) == {kids[0], kids[1]}


def test_right_click_selects_and_forwards_menu(view, win):
    seen = []

    def on_menu(event):
        seen.append((event.x, event.y, event.widget is view.canvas))

    view.bind('<Button-3>', on_menu)
    kids = view.get_children(view.get_children()[0])
    win.update()
    win.update_idletasks()
    cx, cy = view.canvas.winfo_rootx() + 5, view.canvas.winfo_rooty() + 5
    view._on_right_click(_Click(x_root=cx, y_root=cy), kids[1])
    win.update()
    assert (kids[1],) == view.selection()
    assert 1 == len(seen)
    assert True is seen[0][2]


def test_identify_resolves_row_under_cursor(view, win):
    kids = view.get_children(view.get_children()[0])
    win.update()
    win.update_idletasks()
    found = None
    for widget in view.body.grid_slaves():
        if getattr(widget, '_wrap_row_id', None) == kids[0] \
                and 'C20 anyT' == str(widget.cget('text')):
            found = widget
            break
    assert found is not None
    cx = found.winfo_rootx() - view.canvas.winfo_rootx() + 2
    cy = found.winfo_rooty() - view.canvas.winfo_rooty() + 2
    assert kids[0] == view.identify('row', cx, cy)
    assert '' == view.identify('cell', cx, cy)


def test_sync_dot_uses_compact_font(view, win):
    assert ('TkDefaultFont', 10) == view._cell_font('toSync', '●')
    assert ('TkDefaultFont', 10) == view._cell_font('toSync', '⬤')
    assert view._cell_font('value', '0x05') is None


def test_group_toggle_folds(win):
    table = CTkWrapTable(win, HEADER, xscroll=False)
    table.pack(fill='both', expand=True)
    win.update()
    table.insert_items([{'text': 'G', 'open': True, 'child': [
        {'text': 'A', 'values': ['m', 'rw', '0x01', '*', 'd']},
        {'text': 'B', 'values': ['m', 'rw', '0x02', '*', 'd']}]}],
                       auto_scroll=False)
    win.update()
    root = table.get_children()[0]
    assert 2 == len(table._visible_rows()) - 1
    table._on_group_toggle(root)
    win.update()
    assert 0 == len(table._visible_rows()) - 1
    table._on_group_toggle(root)


def test_inline_edit_commits_action(win):
    table = CTkWrapTable(win, HEADER, xscroll=False)
    table.pack(fill='both', expand=True)
    win.update()
    committed = []
    table.enable_cell_editing(
        columns=['value'],
        edit_callback=lambda row, col, old, new, _data: committed.append(
            (row, col, old, new)) or '0x09',
        permission_callback=lambda _r, c, _v, _d: 'value' == c,
        input_validation=lambda text, _r=None, _c=None: True,
        format_callback=lambda text: text)
    table.insert_items([{'text': 'Row 0',
                         'values': ['C20', 'rw', '0x05', '*', 'd']}],
                       auto_scroll=False)
    win.update()
    win.update_idletasks()
    row = table.get_children()[0]
    label = None
    for widget in table.body.grid_slaves():
        if 0 < int(widget.grid_info().get('row', 0)) \
                and '0x05' == str(widget.cget('text')):
            label = widget
            break
    assert label is not None
    table._open_editor(label, row, 'value', '0x05')
    entry, var = table._edit_popup[0], table._edit_popup[1]
    var.set('0x09')
    table._commit_editor(entry, var)
    win.update()
    assert [(row, 'value', '0x05', '0x09')] == committed
    assert '0x09' == table.item(row, 'values')[2]
