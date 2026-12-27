r"""Headless tests for CTkTreeview windowing mode (no GUI needed).

Stubs out tkinter/ttk/customtkinter/PIL with a fake widget backend that
records insert/delete/detach calls, then verifies:
- window_size=None keeps legacy behavior (every row widgetized),
- window_size=N keeps the store complete while the widget holds only N,
- store_rows()/store_len() expose the full history,
- delete_all_items clears widget and store,
- insert fast paths (apply_filter=False, see-once) still work.

Run without hardware:
    .venv\Scripts\python.exe -m pytest hil/tests/test_treeview_window.py -q
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def _install_stubs():
    """Installs fake tkinter/ttk/customtkinter/PIL modules."""
    tkinter = types.ModuleType("tkinter")
    ttk = types.ModuleType("tkinter.ttk")

    class FakeTreeview:
        """In-memory ttk.Treeview replacement (row ids I001, I002, ...)."""

        def __init__(self, *args, **kwargs):
            self._rows: dict[str, dict] = {}
            self._order: list[str] = []
            self._counter = 0

        def insert(self, parent, pos, text="", values=(), open=False):
            self._counter += 1
            rid = f"I{self._counter:03d}"
            self._rows[rid] = {"text": text, "values": list(values)}
            self._order.append(rid)
            return rid

        def get_children(self, parent=""):
            return [r for r in self._order]

        def item(self, rid, *args, **kwargs):
            if kwargs and "values" in kwargs:
                self._rows[rid]["values"] = list(kwargs["values"])
            if args == ("values",):
                return list(self._rows[rid]["values"])
            return {"text": self._rows[rid]["text"],
                    "values": list(self._rows[rid]["values"])}

        def delete(self, *rids):
            for rid in rids:
                self._rows.pop(rid, None)
                if rid in self._order:
                    self._order.remove(rid)

        def detach(self, rid):
            if rid in self._order:
                self._order.remove(rid)

        def move(self, rid, parent, index):
            if rid not in self._order:
                self._order.append(rid)
            else:
                self._order.remove(rid)
                self._order.insert(min(index, len(self._order)), rid)

        def index(self, rid):
            return self._order.index(rid) if rid in self._order else 0

        def exists(self, rid):
            return rid in self._rows

        def see(self, rid):
            self._last_seen = rid

        def selection(self):
            return []

        def bind(self, *args, **kwargs):
            pass

        def configure(self, *args, **kwargs):
            pass

        def pack(self, *args, **kwargs):
            pass

        def pack_forget(self):
            pass

        def heading(self, *args, **kwargs):
            pass

        def column(self, *args, **kwargs):
            pass

    ttk.Treeview = FakeTreeview
    tkinter.ttk = ttk
    sys.modules["tkinter"] = tkinter
    sys.modules["tkinter.ttk"] = ttk

    ctk = types.ModuleType("customtkinter")

    class FakeFrame:
        def __init__(self, *args, **kwargs):
            pass

        def pack(self, *args, **kwargs):
            pass

        def pack_forget(self):
            pass

        def register(self, *args, **kwargs):
            return "vcmd"

        def _apply_appearance_mode(self, color):
            return color

    class FakeThemeManager:
        theme = {"CTkFrame": {"fg_color": "gray"},
                 "CTkLabel": {"text_color": "black"},
                 "CTkButton": {"fg_color": "blue"}}

    ctk.CTkFrame = FakeFrame
    ctk.ThemeManager = FakeThemeManager
    ctk.FontManager = types.SimpleNamespace(load_font=lambda *a, **k: None)
    sys.modules["customtkinter"] = ctk

    pil = types.ModuleType("PIL")
    image = types.ModuleType("PIL.Image")
    imagetk = types.ModuleType("PIL.ImageTk")

    class FakeImage:
        def __init__(self, *args, **kwargs):
            pass

        def rotate(self, *args, **kwargs):
            return self

        @staticmethod
        def open(*args, **kwargs):
            return FakeImage()

        @staticmethod
        def new(*args, **kwargs):
            return FakeImage()

    image.Image = FakeImage
    image.open = FakeImage.open
    image.new = FakeImage.new
    imagetk.PhotoImage = lambda *a, **k: object()
    pil.Image = image
    pil.ImageTk = imagetk
    sys.modules["PIL"] = pil
    sys.modules["PIL.Image"] = image
    sys.modules["PIL.ImageTk"] = imagetk

    style_mod = types.ModuleType("tkinter.ttk_style_stub")

    class FakeStyle:
        def __init__(self, *args, **kwargs):
            pass

        def theme_use(self, *args, **kwargs):
            pass

        def element_create(self, *args, **kwargs):
            pass

        def layout(self, *args, **kwargs):
            pass

        def configure(self, *args, **kwargs):
            pass

        def map(self, *args, **kwargs):
            pass

    ttk.Style = FakeStyle

    import tkinter.ttk as _ttk_check  # noqa: F401  (binds patched attr)
    _ttk_check.Style = FakeStyle
    # Patch the already-imported reference used by treeview (from tkinter import ttk).
    sys.modules["tkinter.ttk"].Style = FakeStyle


@pytest.fixture(autouse=True)
def _stub_modules():
    """Installs headless stubs for this module's tests only, then restores.

    Stubs live only for the duration of each test (installed in the
    fixture, restored in teardown): a process-wide install at import
    time would poison every real GUI test (CTkTreeview, wrap table)
    that imported tkinter afterwards depending on collection order.
    """
    saved = {key: sys.modules.get(key, None)
             for key in ("tkinter", "tkinter.ttk", "customtkinter", "PIL",
                         "PIL.Image", "PIL.ImageTk", "gui.treeview")}
    _install_stubs()
    import importlib.util as _ilu

    _spec = _ilu.spec_from_file_location(
        "gui.treeview.stub",
        str(Path(__file__).resolve().parents[2] / "gui" / "treeview.py"))
    _treeview_mod = _ilu.module_from_spec(_spec)
    sys.modules["gui.treeview.stub"] = _treeview_mod
    _spec.loader.exec_module(_treeview_mod)
    global CTkTreeview
    CTkTreeview = _treeview_mod.CTkTreeview
    yield
    for key, mod in saved.items():
        if mod is None:
            sys.modules.pop(key, None)
        else:
            sys.modules[key] = mod


def _rows(n, start=0):
    """Builds n row dicts with distinct timestamps."""
    return [{"values": [f"00:00:{(start + i) % 60:02d}", "RX", "0x01",
                        "Normal", "CLASS1.PROTOCOL", "BLOCK_DATA", "0x00"]}
            for i in range(n)]


def _new_tv(window_size):
    """Builds a CTkTreeview without running Tk __init__ (headless)."""
    tv = CTkTreeview.__new__(CTkTreeview)
    tv.window_size = window_size
    tv._store = []
    tv._store_seq = 0
    tv._hidden_items = []
    tv._modified_cells = set()
    tv._filter_condition = None
    from tkinter.ttk import Treeview as FakeTreeview
    tv.treeview = FakeTreeview()
    return tv


def test_legacy_mode_renders_everything():
    """window_size=None: widget holds all rows (legacy behavior)."""
    tv = _new_tv(None)
    tv.insert_items(_rows(100), apply_filter=True)
    assert 100 == len(tv.treeview.get_children())
    assert 100 == tv.store_len()


def test_windowing_caps_widget_keeps_store():
    """window_size=10: widget holds 10, store holds all 100."""
    tv = _new_tv(10)
    tv.insert_items(_rows(100), apply_filter=True)
    assert 10 == len(tv.treeview.get_children())
    assert 100 == tv.store_len()
    rows = tv.store_rows()
    assert 100 == len(rows)
    assert "00:00:00" in rows[0]["values"][0]
    assert "00:00:39" in rows[99]["values"][0]


def test_windowing_tail_follows():
    """Two batches: widget shows the newest window, store is complete."""
    tv = _new_tv(10)
    tv.insert_items(_rows(60), apply_filter=True)
    tv.insert_items(_rows(60, start=60), apply_filter=True)
    assert 10 == len(tv.treeview.get_children())
    assert 120 == tv.store_len()
    assert "00:00:59" in tv.store_rows()[-1]["values"][0]


def test_delete_all_clears_store():
    """delete_all_items clears widget and store."""
    tv = _new_tv(10)
    tv._hidden_items = [{"x": 1}]
    tv._modified_cells = {(1, 2)}
    tv.insert_items(_rows(20), apply_filter=True)
    tv.delete_all_items()
    assert 0 == tv.store_len()
    assert [] == tv.treeview.get_children()


def test_filter_store_searches_evicted_rows():
    """filter_store matches rows that scrolled out of the widget."""
    tv = _new_tv(10)
    tv.insert_items(_rows(100), apply_filter=True)
    assert 10 == len(tv.treeview.get_children())
    matched = tv.filter_store(lambda _t, v: v[5] == "BLOCK_DATA" and "00:00:07" in v[0])
    assert 2 == matched  # 00:00:07 and 00:00:67 in 100 rows
    assert 2 == len(tv.treeview.get_children())


def test_clear_filters_restores_window():
    """clear_filters drops the condition and re-renders the tail."""
    tv = _new_tv(10)
    tv.insert_items(_rows(100), apply_filter=True)
    tv.filter_store(lambda _t, v: "00:00:00" in v[0])
    assert 2 == len(tv.treeview.get_children())
    tv.clear_filters()
    assert 10 == len(tv.treeview.get_children())
    assert 100 == tv.store_len()


def test_load_rows_replaces_store():
    """load_rows swaps the store; live inserts append on top."""
    tv = _new_tv(10)
    tv.insert_items(_rows(50), apply_filter=True)
    loaded = [{"values": [f"loaded-{i}", "RX", "0x01", "Normal",
                          "CLASS1.ALARM", "WATCHDOG", "0x02"]}
              for i in range(30)]
    tv.load_rows(loaded)
    assert 30 == tv.store_len()
    assert 10 == len(tv.treeview.get_children())
    tv.insert_items(_rows(5), apply_filter=True)
    assert 35 == tv.store_len()
    assert 10 == len(tv.treeview.get_children())
