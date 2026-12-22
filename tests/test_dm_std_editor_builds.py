"""Live-Tk pin: full std editor builds without exceptions.

Covers the blank-panel regression: _update_info swallows ValueError,
KeyError and IndexError from create_dynamic_widgets, so a single bad
call inside _build_std_editor (e.g. an arity slip in _flag_origin_cell)
silently empties flags + Match + Action. This test builds the real
editor (only the CAN-bound action combo is stubbed) and asserts every
section lands in the host.

@file test_dm_std_editor_builds.py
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
    inst.after = tk_win.after
    import gui.tab_dm as _t
    _t.vscp = type('V', (), {
        'dictionary': type('D', (), {
            'class_types': staticmethod(lambda _c: []),
            'class_names': staticmethod(lambda: {}),
        })(),
    })()
    real_combo = RowEditor._build_action_combo
    RowEditor._build_action_combo = lambda self, code, cb, **kw: True
    real_param = RowEditor._build_action_param
    RowEditor._build_action_param = lambda self, code, cur, cb, **kw: None
    real_refresh = DMTab._refresh_std_row
    DMTab._refresh_std_row = lambda self, idx: None
    real_vis = DMTab._rebuild_ext_visibility
    DMTab._rebuild_ext_visibility = lambda self: None
    try:
        yield inst
    finally:
        RowEditor._build_action_combo = real_combo
        RowEditor._build_action_param = real_param
        DMTab._refresh_std_row = real_refresh
        DMTab._rebuild_ext_visibility = real_vis


def _host(inst):
    inst._editor_host = ctk.CTkFrame(inst.dynamic_frame)
    inst._editor_host.pack(fill='both', expand=True)
    return inst._editor_host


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


def test_std_editor_builds_all_sections(tab, tk_win):
    tab.std_rows = [{'std': {'oaddr': 0x0A, 'flags': 0xC0,
                             'class_mask': 0xFF, 'class_filter': 20,
                             'type_mask': 0, 'type_filter': 0,
                             'action': 5, 'action_par': 1},
                     'ext': None, 'dirty_std': False, 'dirty_ext': False,
                     'unread': False}]
    RowEditor._build_std_editor(tab._row_editor, 0)
    tk_win.update_idletasks()
    tk_win.update()
    texts = _texts(tab._editor_host)
    joined = '\n'.join(texts)
    assert 'Enabled' in joined
    assert 'Hardcoded sender' in joined
    assert 'Origin' in joined
    assert 'Match event' in joined
    assert 'Advanced: mask bytes' in joined
    assert '\nAction\n' in f'\n{joined}\n'
