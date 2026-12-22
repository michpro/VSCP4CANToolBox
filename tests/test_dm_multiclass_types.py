"""Live-Tk pin: merged type picker for multi-class picks.

The picker merges types of all picked classes (sorted by type id,
GENERAL deduped by id), co-selects entries sharing one type id
(SEGCTRL_HEARTBEAT C0:1 <-> WARNING C1:1), and synthesizes the 8-bit
type mask/filter from the checked ids.

@file test_dm_multiclass_types.py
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


CLASSES = [
    {'id': 0, 'class': 'PROTOCOL'},
    {'id': 1, 'class': 'ALARM'},
    {'id': 2, 'class': 'SECURITY'},
]
TYPES = {
    0: [{'id': 0, 'type': 'GENERAL'},
        {'id': 1, 'type': 'SEGCTRL_HEARTBEAT',
         'descr': {'str': 'Segment Controller Heartbeat'}}],
    1: [{'id': 0, 'type': 'GENERAL'},
        {'id': 1, 'type': 'WARNING', 'descr': {'str': 'Warning'}},
        {'id': 2, 'type': 'AAA_TYPE'}],
    2: [{'id': 0, 'type': 'GENERAL'},
        {'id': 3, 'type': 'INTRUSION'}],
}


@pytest.fixture()
def tab(tk_win):
    """Bare DMTab with a two-class stub dictionary (no CAN traffic)."""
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
    inst._row_editor._sync_match_pick_frames = \
        RowEditor._sync_match_pick_frames.__get__(inst._row_editor)
    # Synchronous idle rebuild: deterministic without waiting 30 ms.
    inst.after = lambda _ms, fn: fn()
    import gui.tab_dm as _t
    real_vscp = _t.vscp
    _t.vscp = type('V', (), {
        'dictionary': type('D', (), {
            'class_types': staticmethod(lambda cid: TYPES.get(int(cid), [])),
            'get': staticmethod(lambda: list(CLASSES)),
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
    # Editor created AFTER the dictionary stub: its host closures read
    # vscp at call time, but the build below must see the stub too.
    inst._row_editor = RowEditor(inst._row_host())
    try:
        yield inst
    finally:
        _t.vscp = real_vscp
        RowEditor._hex_entry_row = real_hex


def _host(inst):
    inst._editor_host = ctk.CTkFrame(inst.dynamic_frame)
    inst._editor_host.pack(fill='both', expand=True)
    return inst._editor_host


def _build(inst, std):
    touched = []
    RowEditor._build_match_section(inst._row_editor, 0, std, lambda: touched.append(True),
                               {'advanced_masks': False})
    return touched


def _boxes(frame):
    """{caption: checkbox} of the direct CTkCheckBox children."""
    out = {}
    for child in frame.winfo_children():
        if 'CheckBox' in type(child).__name__:
            try:
                out[str(child.cget('text'))] = child
            except Exception:  # noqa: BLE001 — probe best effort
                pass
    return out


def _labels(frame):
    """Caption texts of direct label children."""
    out = []
    for child in frame.winfo_children():
        if 'Label' in type(child).__name__:
            try:
                out.append(str(child.cget('text')))
            except Exception:  # noqa: BLE001 — probe best effort
                pass
    return out


def test_merged_types_across_two_classes(tab, tk_win):
    std = {'oaddr': 0, 'flags': 0, 'class_mask': 0, 'class_filter': 0,
           'type_mask': 0, 'type_filter': 0, 'action': 0, 'action_par': 0}
    _build(tab, std)
    tk_win.update_idletasks()
    tk_win.update()
    _, class_frame, _, type_frame, _, _ = tab._row_editor._match_pick_frames
    assert '(pick a class to filter types)' in _labels(type_frame)

    boxes = _boxes(class_frame)
    assert 3 == len(boxes)
    # Class labels use the same fixed-width 'NNN: name' format as the
    # type list (leading spaces prove the 3-char right-aligned id).
    assert ['  0: PROTOCOL', '  1: ALARM', '  2: SECURITY'] == list(boxes)
    list(boxes.values())[0].toggle()
    list(boxes.values())[1].toggle()
    tk_win.update_idletasks()
    tk_win.update()

    types = _boxes(type_frame)
    # Format 'NNN: human name' with fixed-width right-aligned id;
    # the human name is descr.str (readable form of the internal type
    # name), falling back to the type name when no description exists
    # (GENERAL). Sorted by type id first, then class id — same-id
    # types sit together (SEGCTRL_HEARTBEAT C0:1 + WARNING C1:1
    # adjacent); AAA_TYPE sorts last on id 2 despite its name.
    assert ['  0: GENERAL',
            '  1: Segment Controller Heartbeat',
            '  1: Warning',
            '  2: AAA_TYPE'] == list(types)
    assert 1 == sum(1 for name in types if name.endswith('GENERAL'))


def test_shared_id_co_selects(tab, tk_win):
    std = {'oaddr': 0, 'flags': 0, 'class_mask': 0, 'class_filter': 0,
           'type_mask': 0, 'type_filter': 0, 'action': 0, 'action_par': 0}
    _build(tab, std)
    tk_win.update_idletasks()
    tk_win.update()
    _, class_frame, _, type_frame, _, _ = tab._row_editor._match_pick_frames
    for box in _boxes(class_frame).values():
        box.toggle()
    tk_win.update_idletasks()
    tk_win.update()

    types = _boxes(type_frame)
    types['  1: Warning'].toggle()
    tk_win.update_idletasks()
    tk_win.update()

    # Same type id co-selects the sibling entry immediately.
    assert 1 == types['  1: Segment Controller Heartbeat'].get()
    assert 0xFF == std['type_mask']
    assert 0x01 == std['type_filter']


def test_adding_class_expands_coverage(tab, tk_win):
    """Checking a second class re-synthesizes the mask (never drops it).

    With class 0 caught (0x1FF/0x00), checking class 2 must leave BOTH
    caught ({0,2} -> 0x1FD/0x00 catches 0, 2, 16, 18...). A click that
    only toggles the box without re-synthesizing leaves the mask at the
    old single-class value and the box reverts on the next rebuild.
    """
    from gui.dm_write import coverage_of
    std = {'oaddr': 0, 'flags': 0, 'class_mask': 0x1FF, 'class_filter': 0x00,
           'type_mask': 0, 'type_filter': 0, 'action': 0, 'action_par': 0}
    _build(tab, std)
    tk_win.update_idletasks()
    tk_win.update()
    _, class_frame, _, _, _, _ = tab._row_editor._match_pick_frames
    boxes = _boxes(class_frame)
    assert 3 == len(boxes)
    first, _second, third = list(boxes.values())
    # Row starts as exactly class 0 (first box checked, others not).
    assert 1 == first.get()
    assert 0 == third.get()
    third.toggle()
    tk_win.update_idletasks()
    tk_win.update()
    assert 1 == third.get()
    caught = coverage_of(std['class_mask'], std['class_filter'], 9)
    assert 0 in caught
    assert 2 in caught


def test_unchecking_class_excludes_it(tab, tk_win):
    """Unchecking a class narrows the mask until it is no longer caught.

    Keeping every other checked id still catches the unchecked one when
    a mask bit is shared (0,2,3,13,20 keeps catching 1: bit 0 can never
    enter the mask). The toggle excludes it best-effort, sacrificing the
    fewest other classes, so after the click the mask no longer matches
    it and the box stays off.
    """
    from gui.dm_write import coverage_of
    std = {'oaddr': 0, 'flags': 0, 'class_mask': 0x1E0, 'class_filter': 0,
           'type_mask': 0, 'type_filter': 0, 'action': 0, 'action_par': 0}
    _build(tab, std)
    tk_win.update_idletasks()
    tk_win.update()
    _, class_frame, _, _, _, _ = tab._row_editor._match_pick_frames
    boxes = _boxes(class_frame)
    assert 3 == len(boxes)
    first = list(boxes.values())[0]
    # Row starts catching 0 and 1 (mask 0x1E0), those boxes checked.
    assert 1 == first.get()
    assert 0 in coverage_of(std['class_mask'], std['class_filter'], 9)
    first.toggle()
    tk_win.update_idletasks()
    tk_win.update()
    assert 0 == first.get()
    assert 0 not in coverage_of(std['class_mask'], std['class_filter'], 9)