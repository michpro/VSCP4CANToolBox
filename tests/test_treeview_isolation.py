"""Integration test: wrapped rowheight never leaks to other treeviews.

Covers the 2026-11-30 Registers regression: set_wrapped_lines used the
shared 'Treeview' style, so opening the DM tab stretched every row of
every other tab (Registers groups became tall empty bands). Each
CTkTreeview owns its ttk style now; raising one leaves the other at the
default single-line height.

Needs a display (skipped headless). Run from the toolbox venv.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

ctk = pytest.importorskip('customtkinter')

from gui.treeview import CTkTreeview  # noqa: E402

HEADER = [('address', 'Row', 90, 90, 'center', 'center'),
          ('name', 'Description', 300, 300, 'w', 'w')]


@pytest.fixture(scope='module')
def app(tk_root):
    """Module root alias (single shared Tk per session)."""
    return tk_root


@pytest.fixture()
def win(tk_win):
    """Fresh toplevel per test on the shared root (isolated geometry)."""
    return tk_win


def test_rowheight_stays_local(win):
    host = ctk.CTkFrame(win)
    host.pack(fill='both', expand=True)
    plain = CTkTreeview(host, HEADER, xscroll=False)
    plain.pack(side='left', fill='both', expand=True)
    wrapped = CTkTreeview(host, HEADER, xscroll=False)
    wrapped.pack(side='right', fill='both', expand=True)
    win.update()
    win.update_idletasks()
    plain.treeview.insert('', 'end', text='Page 0', values=('reg', '0x00'))
    wrapped.treeview.insert('', 'end', text='Row 0',
                            values=('C20', 'one\ntwo\nthree'))
    wrapped.set_wrapped_lines(3)
    win.update()
    win.update_idletasks()
    plain_box = plain.treeview.bbox('I001')
    wrapped_box = wrapped.treeview.bbox('I001')
    assert plain_box, 'plain row not rendered'
    assert wrapped_box, 'wrapped row not rendered'
    assert int(plain_box[3]) < 30, plain_box
    assert int(wrapped_box[3]) >= 40, wrapped_box
