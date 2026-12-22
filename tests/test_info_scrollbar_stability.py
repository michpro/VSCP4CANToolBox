"""Live-Tk pin: info panel scrollbar check settles (no refresh loop).

Covers the 2026-12-12 freeze: selecting a DM row hung the editor in an
infinite refresh loop. Root cause was AutoScrollableFrame._check_scrollbar
running synchronously inside Configure handlers — mid-layout
winfo_height() reports transient values (43 px content measured 28 px),
the scrollbar flipped, and the flip's width change re-triggered
Configure forever. The check now runs as one coalesced, double-read
after_idle pass and only toggles when both reads agree.

@file test_info_scrollbar_stability.py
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

from gui.info_widget import AutoScrollableFrame, ScrollableInfoTable  # noqa: E402


def _pump(win, seconds: float) -> int:
    """Pumps the event loop, returns scrollbar toggle count."""
    import time
    flips = 0
    last = None
    t0 = time.time()
    while time.time() - t0 < seconds:
        win.update()
        try:
            state = win._auto_frame.scrollbar.winfo_ismapped()
            if last is not None and state != last:
                flips += 1
            last = state
        except Exception:  # noqa: BLE001 — teardown races
            pass
        time.sleep(0.01)
    return flips


def test_scrollbar_check_settles_after_update(tk_win):
    """Repeated update_data + fit_to_content settles: no toggle storm.

    The repro content is small (fits the canvas) — with the old
    synchronous check the scrollbar flipped forever and the app froze
    (RecursionError through nested Tk dispatches). The final state must
    be hidden: a hide threshold larger than fit_to_content's margin
    pins the scrollbar visible forever (leftover fragment report).
    """
    container = ctk.CTkFrame(tk_win, width=350)
    container.pack(side='right', fill='y')
    container.grid_propagate(False)
    container.grid_columnconfigure(0, weight=1)
    container.grid_rowconfigure(0, weight=1)
    info = ScrollableInfoTable(container, data={}, col1_width=110)
    info.grid(row=0, column=0, sticky='nsew', padx=10, pady=10)
    tk_win._auto_frame = info.scroll_frame
    tk_win.update()

    data = {'header': '<b>Standard row 0</b>',
            'rows': [('<b>Location</b>:', 'page 1, offset 0x00 (row 0)')],
            'footer': ''}
    for _ in range(3):
        info.update_data({})
        info.update_data(data)
        info.fit_to_content()
        tk_win.update()

    flips = _pump(tk_win, 1.2)
    assert 0 == flips
    # Content fits: no scrollbar fragment may remain visible.
    assert not info.scroll_frame.scrollbar.winfo_ismapped()


def test_scrollbar_hides_after_shrink_while_unmapped(tk_win):
    """A hide that lands while the panel is hidden is not lost.

    The apply pass used to gate on winfo_ismapped() (a transient: 0
    while the tab is switched away or the window is withdrawn), so a
    shrink during a rebuild was skipped and never re-checked when the
    panel returned. The scrollbar then sat gridded over content that
    fits (measured: content 24 px, canvas 520 px, bar still gridded).
    """
    container = ctk.CTkFrame(tk_win, width=350)
    container.pack(side='right', fill='y')
    container.grid_propagate(False)
    container.grid_columnconfigure(0, weight=1)
    container.grid_rowconfigure(0, weight=1)
    empty = {'header': '<b>Standard row 0</b>', 'rows': [], 'footer': ''}
    info = ScrollableInfoTable(container, data=empty, col1_width=110)
    info.grid(row=0, column=0, sticky='nsew', padx=10, pady=10)
    tk_win.update()

    tall = {'header': '<b>Standard row 0</b>',
            'rows': [(f'<b>Key {i}</b>:', 'value ' * 6) for i in range(30)],
            'footer': ''}
    info.update_data(tall)
    tk_win.update()
    tk_win.update()
    assert info.scroll_frame.scrollbar.winfo_ismapped()

    tk_win.withdraw()
    tk_win.update()
    info.update_data(empty)
    info.fit_to_content()
    tk_win.update()
    tk_win.update()

    tk_win.deiconify()
    tk_win.update()
    tk_win.update()
    assert not info.scroll_frame.scrollbar.grid_info()
    info.destroy()


def test_scrollbar_check_settles_with_tall_content(tk_win):
    """Same for content that needs the scrollbar (many rows)."""
    container = ctk.CTkFrame(tk_win, width=350)
    container.pack(side='right', fill='y')
    container.grid_propagate(False)
    container.grid_columnconfigure(0, weight=1)
    container.grid_rowconfigure(0, weight=1)
    info = ScrollableInfoTable(container, data={}, col1_width=110)
    info.grid(row=0, column=0, sticky='nsew', padx=10, pady=10)
    tk_win._auto_frame = info.scroll_frame
    tk_win.update()

    tall = {'header': '<b>Standard row 0</b>',
            'rows': [(f'<b>Key {i}</b>:', 'value ' * 6) for i in range(30)],
            'footer': ''}
    info.update_data(tall)
    info.fit_to_content()
    tk_win.update()

    flips = _pump(tk_win, 1.2)
    assert 1 >= flips
    # Content really overflows the clamp: the scrollbar is needed.
    assert info.scroll_frame.scrollbar.winfo_ismapped()


def test_double_read_only_toggles_on_agreement(tk_win):
    """Probe/apply pass toggles only when both idle reads agree."""
    frame = AutoScrollableFrame(tk_win)
    frame.pack(fill='both', expand=True)
    tk_win.update()

    calls = []
    orig_needed = AutoScrollableFrame._scrollbar_needed

    def _flip_needed(self):
        calls.append(1)
        return len(calls) % 2 == 1  # disagree every other read

    AutoScrollableFrame._scrollbar_needed = _flip_needed
    try:
        frame._check_scrollbar()
        tk_win.update()
        tk_win.update()
        assert not frame.scrollbar.winfo_ismapped()
    finally:
        AutoScrollableFrame._scrollbar_needed = orig_needed

    # agreeing reads (all False) still settle without toggling
    frame._check_scrollbar()
    tk_win.update()
    tk_win.update()
    assert not frame.scrollbar.winfo_ismapped()
    frame.destroy()
