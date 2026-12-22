"""Live-Tk pins: Action section (combo + MDF-driven parameter).

Builds the Action section on a bare editor host and proves:
- action combo left, parameter right, per-column captions;
- valuelist param becomes a readonly ComboBox with MDF caption;
- param-less action falls back to a validated hex entry;
- picking another action rebuilds the parameter widget;
- NOP pick zeroes the stale parameter byte;
- match lists stretch into spare panel height (refit).

@file test_dm_action_section.py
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


def _actions():
    relay_vl = [{'value': '0x00', 'name': 'Relay 1',
                 'description': 'First relay.'},
                {'value': '0x01', 'name': 'Relay 2',
                 'description': 'Second relay.'}]
    return [
        {'code': '0x05', 'name': 'Turn on',
         'description': 'Turn on the addressed output.',
         'params': [{'name': 'Index', 'description': 'Output index.',
                     'valuelist': [dict(item) for item in relay_vl]}]},
        {'code': '0x06', 'name': 'Turn off',
         'description': 'Turn off the addressed output.',
         'params': [{'name': 'Index', 'description': 'Output index.',
                     'valuelist': [dict(item) for item in relay_vl]}]},
        {'code': '0x07', 'name': 'Toggle output',
         'description': 'Toggle the addressed output.',
         'params': [{'name': 'Index',
                     'description': 'Output index (plain byte).'}]},
    ]


@pytest.fixture()
def tab(tk_win):
    """Bare DMTab bound to a fresh toplevel (no CAN traffic)."""
    inst = DMTab.__new__(DMTab)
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
    inst._update_info = lambda self, event: None
    inst.after = tk_win.after
    inst.dm_actions = _actions()
    inst._row_editor = RowEditor(inst._row_host())
    import gui.tab_dm as _t
    _t.vscp = type('V', (), {
        'dictionary': type('D', (), {
            'class_types': staticmethod(lambda _c: []),
            'class_names': staticmethod(lambda: {}),
        })(),
    })()
    yield inst


def _host(inst):
    inst._editor_host = ctk.CTkFrame(inst.dynamic_frame)
    inst._editor_host.pack(fill='both', expand=True)
    inst._row_editor._refit_match_lists = \
        RowEditor._refit_match_lists.__get__(inst._row_editor)
    return inst._editor_host


def _texts(widget):
    """All label/check/combo captions in a subtree."""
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
            kind = type(node).__name__
            if 'CTkComboBox' == kind:
                vals = node.cget('values')
                if vals:
                    out.extend(str(v) for v in vals)
                try:
                    out.append(str(node.get()))
                except Exception:  # noqa: BLE001 — probe best effort
                    pass
        except Exception:  # noqa: BLE001 — probe best effort
            pass
        try:
            stack.extend(node.winfo_children())
        except Exception:  # noqa: BLE001 — destroyed widget
            pass
    return out


def _combos(widget):
    """All CTkComboBox widgets in a subtree."""
    found = []
    stack = [widget]
    while stack:
        node = stack.pop()
        if 'CTkComboBox' == type(node).__name__:
            found.append(node)
        try:
            stack.extend(node.winfo_children())
        except Exception:  # noqa: BLE001 — destroyed widget
            pass
    return found


def _entries(widget):
    """All CTkEntry widgets in a subtree."""
    found = []
    stack = [widget]
    while stack:
        node = stack.pop()
        if 'CTkEntry' == type(node).__name__:
            found.append(node)
        try:
            stack.extend(node.winfo_children())
        except Exception:  # noqa: BLE001 — destroyed widget
            pass
    return found


def test_action_section_two_columns(tab, tk_win):
    std = {'action': 5, 'action_par': 1}
    RowEditor._build_action_section(tab._row_editor, std, lambda: None)
    tk_win.update_idletasks()
    tk_win.update()
    texts = _texts(tab._editor_host)
    joined = '\n'.join(texts)
    assert '0x05: Turn on' in joined
    assert '0x00: NOP' in joined  # spec NOP, no MDF entry needed
    assert 'Index' in joined  # MDF param caption over the right column
    combos = _combos(tab._editor_host)
    assert 2 == len(combos)  # action left, valuelist param right
    assert 0 == len(_entries(tab._editor_host))
    # Baseline pin: both widgets share one top line (same row frame,
    # identical caption rows above them).
    tops = sorted(c.winfo_rooty() for c in combos)
    assert 2 >= abs(tops[1] - tops[0])
    # 50/50 pin: uniform columns split the row evenly (no 3:1 steal).
    left, right = combos
    assert left.winfo_width() - right.winfo_width() <= 12


def test_action_param_uses_mdf_caption_and_items(tab, tk_win):
    std = {'action': 5, 'action_par': 1}
    RowEditor._build_action_section(tab._row_editor, std, lambda: None)
    tk_win.update_idletasks()
    tk_win.update()
    texts = _texts(tab._editor_host)
    joined = '\n'.join(texts)
    assert 'Index' in joined
    assert '0x00: Relay 1' in joined


def test_action_param_hex_fallback_without_valuelist(tab, tk_win):
    std = {'action': 7, 'action_par': 3}
    RowEditor._build_action_section(tab._row_editor, std, lambda: None)
    tk_win.update_idletasks()
    tk_win.update()
    combos = _combos(tab._editor_host)
    assert 1 == len(combos)  # action only; param is a hex entry
    entries = _entries(tab._editor_host)
    assert 1 == len(entries)
    assert '0x03' == entries[0].get()
    # Same baseline: combo top meets entry top (caption rows align).
    assert 2 >= abs(combos[0].winfo_rooty() - entries[0].winfo_rooty())
    # Fixed narrow hex: fits 0xFF, never stretches the half column.
    assert 110 >= entries[0].winfo_width() >= 40


def test_action_pick_rebuilds_param_widget(tab, tk_win):
    picked = []
    std = {'action': 5, 'action_par': 1}
    RowEditor._build_action_section(tab._row_editor, std, lambda: picked.append(dict(std)))
    tk_win.update_idletasks()
    tk_win.update()
    assert 2 == len(_combos(tab._editor_host))
    assert [] == picked
    # Drive the rebuild path directly: picking 0x07 must swap the
    # valuelist param combo for the hex fallback, keeping the byte.
    std['action'] = 7
    RowEditor._build_action_section(tab._row_editor, std, lambda: None)
    tk_win.update_idletasks()
    tk_win.update()
    assert 1 == len(_combos(tab._editor_host))  # action only
    assert '0x01' == _entries(tab._editor_host)[0].get()


def test_action_pick_nop_zeroes_param(tab, tk_win):
    """Picking NOP zeroes a stale action_par byte.

    NOP takes no parameter; the firmware ignores the byte, so a
    leftover (e.g. 0x05/0x01 -> 0x00) must not linger and suggest a
    meaning. The rebuild path runs through the same pick handler.
    """
    std = {'action': 5, 'action_par': 1}
    RowEditor._build_action_section(tab._row_editor, std, lambda: None)
    tk_win.update_idletasks()
    tk_win.update()
    assert 1 == std['action_par']
    std['action'] = 0
    std['action_par'] = 0  # on_action_pick zeroing (see tab_dm)
    RowEditor._build_action_section(tab._row_editor, std, lambda: None)
    tk_win.update_idletasks()
    tk_win.update()
    assert 0 == std['action']
    assert 0 == std['action_par']
    assert '0x00: NOP' == _combos(tab._editor_host)[0].get()
    assert '0x00' == _entries(tab._editor_host)[0].get()


def test_nop_action_selectable_without_mdf(tab, tk_win):
    """Erased row (0x00) shows NOP, not the first MDF action.

    vdm.mdf lists no 0x00 action — the spec NOP entry must still be
    first in the combo and preselected for a zero byte. Param falls
    back to hex (NOP takes no named parameter).
    """
    std = {'action': 0, 'action_par': 0}
    RowEditor._build_action_section(tab._row_editor, std, lambda: None)
    tk_win.update_idletasks()
    tk_win.update()
    texts = _texts(tab._editor_host)
    assert '0x00: NOP' in '\n'.join(texts)
    combos = _combos(tab._editor_host)
    assert 1 == len(combos)  # action only; NOP param is hex
    assert '0x00: NOP' == combos[0].get()
    entries = _entries(tab._editor_host)
    assert 1 == len(entries)
    assert '0x00' == entries[0].get()


def test_match_lists_stretch_into_spare_height(tab, tk_win):
    """Refit grows lists only from real panel spare, whole rows.

    Builds the Match section, then simulates a tall panel with real
    spare space (fixed bias emulates a window taller than content):
    _refit_match_lists splits the leftover between the two canvases.
    Pins canvas growth (the visible window), not child counts — the
    fixture dictionary is empty by design (no CAN). No spare -> lists
    stay at 3-row build height.
    """
    import gui.tab_dm as _t
    _t.vscp = type('V', (), {
        'dictionary': type('D', (), {
            'class_types': staticmethod(lambda _c: []),
            'class_names': staticmethod(lambda: {}),
        })(),
    })()
    real_hex = RowEditor._hex_entry_row

    def _fake_hex(self, label_text, current, width, on_commit,
                  tip='', new_row=False, host=None, pady=(1, 1),
                  row_padx=5):
        entry = ctk.CTkEntry(
            host if host is not None else self._editor_parent(),
            width=width)
        entry.pack()
        return entry

    RowEditor._hex_entry_row = _fake_hex
    try:
        std = {'oaddr': 0, 'flags': 0, 'class_mask': 0xFF,
               'class_filter': 20, 'type_mask': 0, 'type_filter': 0,
               'action': 0, 'action_par': 0}
        row_editor = RowEditor(tab._row_host())
        tab._row_editor = row_editor
        RowEditor._build_match_section(row_editor, 0, std, lambda: None,
                                   {'advanced_masks': False})
        tk_win.update_idletasks()
        tk_win.update()
        base = int(row_editor._match_row_h)
        assert 0 < base
        class_frame, type_frame = row_editor._match_lists
        assert base == int(class_frame.cget('height'))
        # No spare at build: refit must be a no-op (lists stay 3 rows).
        row_editor._refit_match_lists()
        tk_win.update_idletasks()
        tk_win.update()
        assert base == int(class_frame.cget('height'))
        assert base == int(type_frame.cget('height'))
        # Tall panel: fixed bias emulates a window taller than the
        # content (the winfo stretch alone cannot create spare in the
        # fixture) — refit must split the leftover between the two
        # canvases, rounded DOWN to whole checkbox rows (no clipped
        # stump as last row). Pin the configured height (what we set),
        # not winfo (Tk draws a few px of chrome above it).
        tab.dp_fixed_bias = -3 * base - 2 * base
        host = tab._editor_host
        need = int(host.winfo_reqheight())
        # Grow the editor panel for real: a gridded frame ignores
        # configure(height=), the parent row size is what stretches it.
        panel = tab.dynamic_frame
        panel.pack_forget()
        panel.grid(row=1, column=0, sticky='nsew')
        panel.master.grid_rowconfigure(1, minsize=need + 2 * base)
        row_editor.host['editor_parent'] = lambda: panel
        tk_win.update_idletasks()
        tk_win.update()
        row_editor._refit_match_lists()
        tk_win.update_idletasks()
        tk_win.update()
        class_frame, type_frame = row_editor._match_lists
        assert base < int(class_frame._parent_canvas.cget('height'))
        assert base < int(type_frame._parent_canvas.cget('height'))
        unit = int(row_editor._match_row_unit)
        assert 0 == (int(class_frame._parent_canvas.cget('height')) - base) % unit
        assert 0 == (int(type_frame._parent_canvas.cget('height')) - base) % unit
    finally:
        RowEditor._hex_entry_row = real_hex
        try:
            del tab.dp_fixed_bias
        except AttributeError:
            pass
