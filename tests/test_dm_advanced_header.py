"""Live-Tk pin: Advanced checkbox lives in the Match header row.

Builds the Match section on a bare DMTab (no CAN traffic), then proves:
the header row holds exactly [title left, Advanced checkbox right], the
initial simple mode shows pickers + hides hex, ON hides pickers + shows
hex, OFF restores — all via outer _parent_frame managers, because the
CTkScrollableFrame itself always reports 'canvas' (it lives on a canvas
window; its override hides the outer frame, so winfo_manager on the
widget itself lies). Covers the header move + the pack_forget no-op fix.

@file test_dm_advanced_header.py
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


@pytest.fixture()
def tab(tk_win):
    """Bare DMTab bound to a fresh toplevel (no CAN traffic)."""
    inst = DMTab.__new__(DMTab)
    inst.container_bg_color = 'transparent'
    inst.dynamic_frame = ctk.CTkFrame(tk_win)
    inst.dynamic_frame.pack(fill='both', expand=True)
    inst._row_editor = RowEditor(inst._row_host())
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
    inst._editor_host = None
    inst._editor_parent = lambda: inst._editor_host or _host(inst)
    inst._editor_scroll = lambda: None
    inst._row_editor._refit_match_lists = lambda: None
    inst._row_editor._sync_match_pick_frames = \
        RowEditor._sync_match_pick_frames.__get__(inst._row_editor)
    inst.after = tk_win.after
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
        inst._row_editor = RowEditor(inst._row_host())
        yield inst
    finally:
        RowEditor._hex_entry_row = real_hex


def _host(inst):
    inst._editor_host = ctk.CTkFrame(inst.dynamic_frame)
    inst._editor_host.pack(fill='both', expand=True)
    return inst._editor_host


def _build(inst, advanced: bool):
    std = {'oaddr': 0, 'flags': 0, 'class_mask': 0xFF,
           'class_filter': 20, 'type_mask': 0, 'type_filter': 0,
           'action': 0, 'action_par': 0}
    RowEditor._build_match_section(inst._row_editor, 0, std, lambda: None,
                               {'advanced_masks': advanced})


def _texts(widget):
    """Visible captions under a header cell (label or checkbox)."""
    out = []
    for child in widget.winfo_children():
        try:
            if 'text' in child.keys():
                out.append(str(child.cget('text')))
        except Exception:  # noqa: BLE001 — probe best effort
            pass
        if 'CheckBox' in type(child).__name__:
            for grand in child.winfo_children():
                try:
                    if 'text' in grand.keys():
                        out.append(str(grand.cget('text')))
                except Exception:  # noqa: BLE001 — probe best effort
                    pass
    return out


def _outer_mgr(frame):
    parent = getattr(frame, '_parent_frame', None)
    if parent is None:
        return ''
    try:
        return parent.winfo_manager()
    except Exception:  # noqa: BLE001 — destroyed widget
        return ''


def test_advanced_checkbox_in_header_row(tab, tk_win):
    _build(tab, False)
    tk_win.update_idletasks()
    tk_win.update()
    section = tab._editor_host.winfo_children()[0]
    header = section.winfo_children()[0]
    kids = header.winfo_children()
    assert 3 == len(kids)
    assert 'left' == kids[0].pack_info()['side']
    assert 'Match event' in _texts(kids[0])
    # Reversed layout like Auto-discovery: caption label left of the
    # box, the box itself far right (pack right-to-left: box first,
    # label second — packing the label first would push the box
    # leftwards). kids[1] is the box, kids[2] the caption.
    assert 'right' == kids[1].pack_info()['side']
    assert 'CheckBox' in type(kids[1]).__name__
    assert 'right' == kids[2].pack_info()['side']
    assert any('Advanced' in text for text in _texts(kids[2]))


def test_advanced_toggle_hides_and_restores_pickers(tab, tk_win):
    _build(tab, False)
    tk_win.update_idletasks()
    tk_win.update()
    slot, class_frame, _, type_frame, _, cover = tab._row_editor._match_pick_frames
    mask_host = tab._row_editor._match_mask_host
    slot_kids = lambda: [(type(w).__name__, str(w.grid_info().get('row'))
                          if 'row' in str(w.grid_info()) else '?')
                         for w in slot.grid_slaves()]
    mask_visible = lambda: '' != mask_host.winfo_manager()
    assert False is mask_visible()
    assert 'grid' == _outer_mgr(class_frame)
    assert 'grid' == _outer_mgr(type_frame)
    assert 'grid' == cover.winfo_manager()
    assert '3' == dict((t, r) for t, r in slot_kids()
                       if 'CTkLabel' == t)['CTkLabel']

    tab._row_editor._toggle_masks(True)
    tk_win.update_idletasks()
    tk_win.update()
    assert 'grid' == mask_host.winfo_manager()
    assert '' == _outer_mgr(class_frame)
    assert '' == _outer_mgr(type_frame)
    assert 'grid' == cover.winfo_manager()
    rows = dict((t, r) for t, r in slot_kids())
    assert '2' == rows.get('CTkFrame')
    assert '3' == rows.get('CTkLabel')

    tab._row_editor._toggle_masks(False)
    tk_win.update_idletasks()
    tk_win.update()
    assert False is mask_visible()
    assert 'grid' == _outer_mgr(class_frame)
    assert 'grid' == _outer_mgr(type_frame)
    assert 'grid' == cover.winfo_manager()


def test_advanced_initial_state_starts_hidden(tab, tk_win):
    _build(tab, True)
    tk_win.update_idletasks()
    tk_win.update()
    _, class_frame, _, type_frame, _, _ = tab._row_editor._match_pick_frames
    assert 'grid' == tab._row_editor._match_mask_host.winfo_manager()
    assert '' == _outer_mgr(class_frame)
    assert '' == _outer_mgr(type_frame)
