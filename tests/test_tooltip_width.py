"""Live-Tk pin: tooltip label width is 350 px.

A tooltip carries the full Catches class list (the one-line readout
shows only a prefix), so its text must fit comfortably on one line:
the label requests 350 px width with a 340 px wraplength.

@file test_tooltip_width.py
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

from gui.tooltip import ToolTip  # noqa: E402


def test_tooltip_label_is_350_wide(tk_win):
    """The tooltip label requests 350 px width / 340 px wraplength."""
    label_widget = ctk.CTkLabel(tk_win, text='host')
    label_widget.pack()
    tip = ToolTip(label_widget, 'Catches (3): C0, C1, C20 — also catches C4, C16')
    tip.show_tip()
    tk_win.update()
    tip_window = tip.tip_window
    assert tip_window is not None
    labels = [child for child in tip_window.winfo_children()
              if 'Label' in type(child).__name__]
    assert 1 == len(labels)
    try:
        assert 350 == int(labels[0].cget('width'))
    finally:
        tip.hide_tip()
    assert tip.tip_window is None
