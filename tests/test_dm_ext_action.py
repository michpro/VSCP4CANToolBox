"""Live-Tk pins: EXTENSION row entry in the Action list + ext row editor.

The std row action 0xFF (ACTION_EXTENDED_DM) hands matching to the EXT
row of the same index; its action_par then carries extFlags (which
payload bytes the EXT row compares) instead of an action parameter.
Pins:
- 0xFF offered only when the device can hold EXT rows (MDF <dm-ext> or a
  read row already using 0xFF) — never on a plain node, and never inside
  the EXT row editor (nothing further to extend there);
- the extFlags byte has one editing surface: the EXT editor's
  flag/value pairs; the std parameter column for 0xFF stays empty;
- CTkMultiSelect stays a tested library widget (gui/multi_select.py);
- any other action keeps the MDF parameter widget (valuelist/hex).

@file test_dm_ext_action.py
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

from gui.tab_dm import DMTab
from gui.row_editor import RowEditor  # noqa: E402
from gui.multi_select import CheckDropdownMenu, CTkMultiSelect  # noqa: E402


def _actions():
    return [
        {'code': '0x05', 'name': 'Turn on', 'description': 'on',
         'params': [{'name': 'Index', 'description': 'Output index.',
                     'valuelist': [{'value': '0x01', 'name': 'Relay 1',
                                    'description': 'First relay.'}]}]},
        {'code': '0x06', 'name': 'Turn off', 'description': 'off',
         'params': [{'name': 'Index', 'description': 'Output index.'}]},
    ]


def _make(tk_win):
    inst = DMTab.__new__(DMTab)
    inst.tk = tk_win.tk  # Tcl interpreter: entry.register() needs it
    inst.container_bg_color = tk_win.cget('fg_color')
    inst.dynamic_frame = ctk.CTkFrame(tk_win)
    inst.dynamic_frame.pack(fill='both', expand=True)
    for attr in ('bind', 'unbind', 'update_idletasks', 'winfo_exists'):
        try:
            setattr(inst, attr, getattr(tk_win, attr))
        except Exception:  # noqa: BLE001 — fixture best effort
            pass
    inst._row_editor._flag_frame = None
    inst._row_editor._flag_count = 0
    inst._row_editor._origin_cell = None
    inst._row_editor._origin_cell_pos = None
    inst._row_editor._match_pick_frames = None
    inst._row_editor._match_mask_host = None
    inst._row_editor._match_slot = None
    inst._row_editor._match_row_h = 0
    inst._row_editor._match_row_unit = 0
    inst._row_editor._match_fixed_h = -1
    inst._row_editor._match_lists = ()
    inst._row_editor._toggle_masks = None
    inst._action_section_frame = None
    inst._editor_host = None
    inst._editor_parent = lambda: inst._editor_host or _host(inst)
    inst._editor_scroll = lambda: None
    inst._row_editor._refit_match_lists = lambda: None
    inst._update_info = lambda self, event: None
    inst.after = tk_win.after
    inst.dm_actions = _actions()
    inst.dm_ext_loc = None
    inst.variant = {'std': True, 'ext': False, 'paged': False, 'ng': False,
                    'rows': 1, 'page': 1, 'offset': 0}
    inst.std_rows = [{'std': {'oaddr': 0, 'flags': 0, 'class_mask': 0,
                              'class_filter': 0, 'type_mask': 0,
                              'type_filter': 0, 'action': 5,
                              'action_par': 1},
                      'ext': None, 'dirty_std': False, 'dirty_ext': False,
                      'unread': False}]
    inst.ng_rules = []
    inst.ng_dirty = False
    return inst


def _host(inst):
    frame = ctk.CTkFrame(inst.dynamic_frame)
    frame.pack(fill='both', expand=True)
    inst._editor_host = frame
    return frame


def _combo_values(widget):
    """Values of the first CTkComboBox in a subtree."""
    stack = [widget]
    while stack:
        node = stack.pop()
        if 'CTkComboBox' == type(node).__name__:
            return list(node.cget('values'))
        try:
            stack.extend(node.winfo_children())
        except Exception:  # noqa: BLE001 — destroyed widget
            pass
    return []


def _widgets_of(widget, class_name):
    """All descendants whose Python class name matches (CTk subclasses)."""
    found = []
    stack = [widget]
    while stack:
        node = stack.pop()
        if class_name == type(node).__name__:
            found.append(node)
        try:
            stack.extend(node.winfo_children())
        except Exception:  # noqa: BLE001 — destroyed widget
            pass
    return found


def _var(value):
    """Tiny stand-in for a CTk IntVar (only .get() is used by the toggle)."""
    return type('Var', (), {'get': lambda self: value})()


def _texts(widget):
    """All label/check captions in a subtree."""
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


def _label_by_text(widget, text):
    """First widget in the subtree whose 'text' matches exactly."""
    stack = [widget]
    while stack:
        node = stack.pop()
        try:
            if text == node.cget('text'):
                return node
        except Exception:  # noqa: BLE001 — widgets without 'text'
            pass
        try:
            stack.extend(node.winfo_children())
        except Exception:  # noqa: BLE001 — destroyed widget
            pass
    return None


def test_no_ext_action_without_ext_support(tk_win):
    """Plain node (no MDF <dm-ext>, no 0xFF row): 0xFF is not offered."""
    inst = _make(tk_win)
    labels, _ = RowEditor._action_combo_values(inst._row_editor)
    assert not any(label.startswith('0xFF') for label in labels)


def test_ext_action_offered_with_mdf_ext_location(tk_win):
    """MDF <dm-ext> declares the block: 0xFF becomes selectable."""
    inst = _make(tk_win)
    inst.dm_ext_loc = {'page': 1, 'offset': 24}
    labels, code_map = RowEditor._action_combo_values(inst._row_editor)
    ext = [label for label in labels if label.startswith('0xFF')]
    assert 1 == len(ext)
    assert 0xFF == code_map[ext[0]]


def test_ext_action_offered_when_row_already_uses_it(tk_win):
    """A read row already carrying 0xFF proves the block exists."""
    inst = _make(tk_win)
    inst.std_rows[0]['std']['action'] = 0xFF
    inst._row_editor = RowEditor(inst._row_host())
    labels, _ = RowEditor._action_combo_values(inst._row_editor)
    assert any(label.startswith('0xFF') for label in labels)


def test_multi_select_widget_matches_action_look(tk_win):
    """CTkMultiSelect keeps the Action combo look (library widget).

    A CTkComboBox subclass: attached chevron, a native CTk dropdown of
    checkbuttons — no raw Listbox, no floating Toplevel. Never posted
    in tests: posting runs a modal event loop until dismissed.
    """
    inst = _make(tk_win)
    picker = CTkMultiSelect(
        _host(inst),
        values=[('data[0]', 0x01), ('data[3]', 0x02),
                ('data[4]', 0x04), ('data[5]', 0x08)],
        value=0x01, on_change=lambda _v: None)
    tk_win.update_idletasks()
    tk_win.update()

    assert isinstance(picker, ctk.CTkComboBox)
    assert [] == _widgets_of(picker, 'Listbox')
    assert [] == _widgets_of(picker, 'Toplevel')
    assert 0x01 == picker.get()
    assert 'data[0]' == picker._entry.get()  # noqa: SLF001 — pin summary

    # The dropdown IS the CTk combo dropdown (same font, hover color,
    # borders and min-width padding as the Action list), with
    # checkbuttons instead of commands.
    from customtkinter.windows.widgets.ctk_combobox import DropdownMenu
    menu = picker._dropdown_menu  # noqa: SLF001 — pin menu class
    assert isinstance(menu, DropdownMenu)
    assert isinstance(menu, CheckDropdownMenu)
    assert 4 == menu.index('end') + 1


def test_multi_select_toggle_ors_the_flag_byte(tk_win):
    """Each toggle ORs/clears its bit; the summary lists checked names.

    The value is the flag byte: bits 0x01/0x02/0x04/0x08 map to the
    data[0]/data[3]/data[4]/data[5] labels.
    """
    inst = _make(tk_win)
    got = []
    picker = CTkMultiSelect(
        _host(inst),
        values=[('data[0]', 0x01), ('data[3]', 0x02),
                ('data[4]', 0x04), ('data[5]', 0x08)],
        value=0x01, on_change=lambda total: got.append(int(total) & 0xFF))
    picker._on_toggle(0x04, _var(1))  # noqa: SLF001 — pin toggle logic
    tk_win.update()
    assert [0x05] == got
    assert 'data[0], data[4]' == picker._entry.get()  # noqa: SLF001
    picker._on_toggle(0x01, _var(0))  # noqa: SLF001
    tk_win.update()
    assert [0x05, 0x04] == got
    assert 'data[4]' == picker._entry.get()  # noqa: SLF001


def test_std_0xff_param_column_is_empty(tk_win):
    """Action 0xFF in the std editor leaves the parameter column empty.

    The extFlags byte is edited only in the EXT editor (Match payload
    byte / Compare value pairs): one byte, one editing surface.
    """
    inst = _make(tk_win)
    host = _host(inst)
    RowEditor._build_action_param(inst._row_editor, 0xFF, 0x03, lambda _v: None,
                              host=host)
    tk_win.update()
    assert [] == host.winfo_children()


def test_std_0xff_action_section_stays_compact(tk_win):
    """Action 0xFF: the Action combo stays and the section keeps height.

    The parameter column is empty for 0xFF (extFlags live in the EXT
    editor), and an empty CTkFrame requests its default 200px — a
    ballooned section pushes the combo below the panel edge, taking
    away the only way back from 0xFF to a normal row.
    """
    inst = _make(tk_win)
    inst.dm_ext_loc = {'page': 1, 'offset': 24}
    std = inst.std_rows[0]['std']
    std['action'] = 0xFF
    host_frame = _host(inst)
    RowEditor._build_action_section(inst._row_editor, std, lambda: None)
    tk_win.update_idletasks()
    tk_win.update()
    combos = _widgets_of(host_frame, 'CTkComboBox')
    assert 1 == len(combos)
    assert '0xFF: EXTENSION row' == combos[0].get()
    assert 100 > inst._row_editor._action_section_frame.winfo_reqheight()


def test_dropdown_toggles_on_repeated_click(tk_win):
    """Click opens, next click closes — the Action combo's toggle.

    The flag-based toggle of CTkComboBox (_close_on_next_click) is what
    makes the second click close; a widget that re-opens on every click
    never closes.
    """
    inst = _make(tk_win)
    picker = CTkMultiSelect(_host(inst), values=[('data[0]', 1)],
                            value=0, on_change=lambda _v: None)
    events = []
    menu = picker._dropdown_menu  # noqa: SLF001 — stub posting (modal)
    menu.open = lambda _x, _y: events.append('open')
    menu.close = lambda: events.append('close')
    picker._clicked()
    picker._clicked()
    picker._clicked()
    assert ['open', 'close', 'open'] == events


def test_action_combo_selects_ext_entry_for_0xff(tk_win):
    """Action 0xFF selects the EXTENSION entry, never falls back to NOP.

    _build_action_combo matches the label by code, so an action whose
    display name differs from the combo label (0xFF: 'custom' from
    action_name vs 'EXTENSION row' synthetic entry) still preselects
    correctly.
    """
    inst = _make(tk_win)
    inst.dm_ext_loc = {'page': 1, 'offset': 24}
    inst._row_editor = RowEditor(inst._row_host())
    RowEditor._build_action_combo(inst._row_editor, 0xFF, lambda _c: None,
                              host=_host(inst))
    tk_win.update()
    combos = _widgets_of(inst._editor_host, 'CTkComboBox')
    assert 1 == len(combos)
    assert '0xFF: EXTENSION row' == combos[0].get()


def test_other_action_keeps_parameter_widget(tk_win):
    """A regular action still gets the MDF valuelist combo, not flags."""
    inst = _make(tk_win)
    RowEditor._build_action_param(inst._row_editor, 0x05, 0x01, lambda val: None,
                              host=_host(inst))
    tk_win.update_idletasks()
    tk_win.update()
    values = _combo_values(inst._editor_host)
    assert any('Relay 1' in str(item) for item in values)
    assert not any('data[0]' in str(item) for item in values)


def test_ext_editor_matches_std_layout(tk_win):
    """EXT editor mirrors the std editor: match header + Action columns.

    Matched values sit under a bold section header (like std 'Match
    event'), the action takes the shared two-column Action section
    (combo + MDF param widget) and no bare 'Action parameter' hex
    entry remains among the match values.
    """
    inst = _make(tk_win)
    inst.std_rows[0]['ext'] = {'zone': 1, 'sub_zone': 2, 'par0': 1,
                               'par3': 5, 'par4': 0, 'par5': 0,
                               'action': 5, 'action_par': 1}
    RowEditor._build_ext_editor(inst._row_editor, 0)
    tk_win.update_idletasks()
    tk_win.update()
    texts = _texts(inst._editor_host)
    assert 'Match values' in texts
    # Action 0x05 carries the MDF param 'Index'; a stray bare parameter
    # entry would caption the same column 'Action parameter'.
    assert 'Index' in texts
    assert 'Action parameter' not in texts
    # Two combos: action picker + MDF valuelist param.
    assert 2 == len(_widgets_of(inst._editor_host, 'CTkComboBox'))
    # Six match values only: zone, sub-zone, compare value 0/3/4/5.
    assert 6 == len(_widgets_of(inst._editor_host, 'CTkEntry'))


def test_ext_row_action_param_is_plain_byte(tk_win):
    """An EXT row's action_par is a parameter byte: plain hex for 0xFF.

    extFlags live in the std row's action_par and are edited in the EXT
    editor's flag/value pairs; the EXT row itself carries plain
    parameter bytes, so 0xFF there stays a hex byte.
    """
    inst = _make(tk_win)
    RowEditor._build_action_param(inst._row_editor, 0xFF, 0x03, lambda _v: None,
                              host=_host(inst), is_std_row=False)
    tk_win.update()
    assert [] == _widgets_of(inst._editor_host, 'CTkMultiSelect')
    assert 1 == len(_widgets_of(inst._editor_host, 'CTkEntry'))


def test_ext_action_list_has_no_extension_entry(tk_win):
    """EXT row editors never offer the 0xFF EXTENSION redirect.

    Only a std row can hand matching to an EXT row; inside the EXT row
    there is nothing further to extend, so the synthetic entry is
    suppressed. An MDF-defined 0xFF action stays — it is a real device
    action.
    """
    inst = _make(tk_win)
    inst.dm_ext_loc = {'page': 1, 'offset': 24}
    labels, _ = RowEditor._action_combo_values(inst._row_editor, is_std_row=False)
    assert not any('EXTENSION' in label for label in labels)
    assert any(label.startswith('0x05') for label in labels)
    RowEditor._build_action_combo(inst._row_editor, 5, lambda _c: None,
                              host=_host(inst), is_std_row=False)
    values = _combo_values(inst._editor_host)
    assert not any('EXTENSION' in str(item) for item in values)


def test_ext_editor_pairs_flag_with_compare_value(tk_win):
    """Each Match payload byte shares its grid row with one value entry.

    Values form one column under a single 'Compare value' caption (no
    per-row duplicates); each pair row is compact — checkbox and entry
    only. Zone and Sub-zone share one line.
    """
    inst = _make(tk_win)
    inst.std_rows[0]['ext'] = {'zone': 1, 'sub_zone': 2, 'par0': 1,
                               'par3': 5, 'par4': 0, 'par5': 0,
                               'action': 5, 'action_par': 1}
    RowEditor._build_ext_editor(inst._row_editor, 0)
    tk_win.update_idletasks()
    tk_win.update()

    texts = _texts(inst._editor_host)
    assert 1 == len([t for t in texts if 'Compare value' == t])
    assert not any(t.startswith('Compare value ') for t in texts)

    for n in (0, 3, 4, 5):
        checks = [w for w in _widgets_of(inst._editor_host, 'CTkCheckBox')
                  if str(w.cget('text')) == f'Match payload byte {n}']
        assert 1 == len(checks)
        grid = checks[0].master
        row = int(checks[0].grid_info()['row'])
        same = [w for w in _widgets_of(grid, 'CTkEntry')
                if row == int(w.grid_info()['row'])]
        assert 1 == len(same)
        # Compact pair row: checkbox + entry only (a captioned cell
        # balloons the row to ~48px).
        assert 34 >= grid.grid_bbox(0, row)[3]

    # Zone + Sub-zone: captioned entries in one shared wrap row.
    zone_box = _label_by_text(inst._editor_host, 'Zone').master
    sub_box = _label_by_text(inst._editor_host, 'Sub-zone').master
    assert zone_box.master is sub_box.master
    assert 2 == len(zone_box.master.winfo_children())
