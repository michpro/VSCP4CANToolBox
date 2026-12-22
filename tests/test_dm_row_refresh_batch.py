"""Pins: DM row refresh batches cells; rows top-align; groups stay one line.

A row refresh writes the model once per row (set_many, single rebuild)
instead of one set() per column, each re-gridding the whole table.
Data cells top-align ('n'/'nw') so short text in a tall wrapped row
sits at the top instead of floating centered; group Description stays
one line so group rows never stretch.

@file test_dm_row_refresh_batch.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import ast
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))


def _func(name: str) -> ast.AST:
    """Finds a function def in gui/tab_dm.py by name."""
    tree = ast.parse((REPO / 'gui' / 'tab_dm.py').read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and node.name == name:
            return node
    raise AssertionError(f'{name} not found in tab_dm.py')


class _SetCallFinder(ast.NodeVisitor):
    """Collects .set() calls, ignoring nested def/lambda bodies."""

    def __init__(self):
        self.set_calls = []
        self.set_many_calls = []
        self._depth = 0

    def visit_FunctionDef(self, node):
        if 0 < self._depth:
            return
        self._depth += 1
        self.generic_visit(node)
        self._depth -= 1

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        return

    def visit_Call(self, node):
        if 0 < self._depth:
            target = node.func
            name = ''
            if isinstance(target, ast.Attribute):
                name = target.attr
            elif isinstance(target, ast.Name):
                name = target.id
            if 'set' == name:
                self.set_calls.append(getattr(node, 'lineno', -1))
            elif 'set_many' == name:
                self.set_many_calls.append(getattr(node, 'lineno', -1))
        self.generic_visit(node)


def test_refresh_std_row_batches_cells():
    """_refresh_std_row writes each row once (set_many), never per-cell set()."""
    finder = _SetCallFinder()
    finder.visit(_func('_refresh_std_row'))
    assert [] == finder.set_calls
    assert 2 == len(finder.set_many_calls)


def test_header_data_cells_top_align():
    """Data cell anchors are top ('n'/'nw'); header anchors untouched."""
    tree = ast.parse((REPO / 'gui' / 'tab_dm.py').read_text(encoding='utf-8'))
    header = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and 'DMTab' == node.name:
            for stmt in node.body:
                if isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name) and 'HEADER' == target.id:
                            header = ast.literal_eval(stmt.value)
    assert header is not None
    cells = [col[5] for col in header]
    heads = [col[4] for col in header]
    assert ['center', 'center', 'center', 'center', 'center', 'w'] == heads
    assert all(anchor in ('n', 'nw') for anchor in cells)


def test_group_rows_stay_single_line():
    """Group rows build single-line Description (no wrap_lines)."""
    tree = ast.parse((REPO / 'gui' / 'tab_dm.py').read_text(encoding='utf-8'))
    func = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and '_insert_dm_data' == node.name:
            func = node
            break
    assert func is not None
    calls = [n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id
             for n in ast.walk(func)
             if isinstance(n, ast.Call) and isinstance(n.func, (ast.Attribute, ast.Name))]
    assert 'wrap_lines' not in calls


def test_set_many_single_rebuild(tk_win):
    """wrap_table.set_many re-grids once for a full row update."""
    ctk = pytest.importorskip('customtkinter')
    from gui.wrap_table import CTkWrapTable  # noqa: E402
    header = [('address', 'Row', 90, 90, 'center', 'n'),
              ('match', 'Match', 120, 120, 'center', 'n'),
              ('access', 'Access', 60, 60, 'center', 'n'),
              ('value', 'Action', 70, 70, 'center', 'n'),
              ('toSync', 'To Sync', 55, 55, 'center', 'n'),
              ('name', 'Description', 300, 300, 'w', 'nw')]
    table = CTkWrapTable(tk_win, header, xscroll=False)
    table.pack(fill='both', expand=True)
    table.insert_items([{'text': 'Row 0',
                         'values': ['C20 anyT', 'rw', '0x05', '*', 'short']}])
    tk_win.update()
    calls = []
    real = CTkWrapTable._rebuild
    CTkWrapTable._rebuild = lambda self: calls.append(1)
    try:
        table.set_many(table.get_children()[0],
                       {'match': 'C30 T5', 'access': 'rw', 'value': '0x06',
                        'toSync': '*', 'name': 'longer'})
        assert 1 == len(calls)
    finally:
        CTkWrapTable._rebuild = real
    tk_win.update()


def _row_heights(table):
    """{grid row: tallest cell px} for data rows."""
    rows = {}
    for widget in table.body.grid_slaves():
        row = int(widget.grid_info().get('row', 0))
        if 0 < row:
            rows[row] = max(rows.get(row, 0), widget.winfo_height())
    return rows


def test_dynamic_row_heights(tk_win):
    """Rows size to content: 1-line tight, wrapped rows grow, no clipping.

    Cell labels cap to lines * linespace, so a one-line row is one text
    line (no CTkLabel 28 px padding) and only a genuinely wrapped
    description stretches its row. A segment wider than the wrap width
    re-wraps on word breaks — such labels keep their natural height
    (never clipped to the pre-split count).
    """
    ctk = pytest.importorskip('customtkinter')
    from gui.wrap_table import CTkWrapTable  # noqa: E402
    header = [('address', 'Row', 90, 90, 'center', 'n'),
              ('match', 'Match', 120, 120, 'center', 'n'),
              ('access', 'Access', 60, 60, 'center', 'n'),
              ('value', 'Action', 70, 70, 'center', 'n'),
              ('toSync', 'To Sync', 55, 55, 'center', 'n'),
              ('name', 'Description', 300, 300, 'w', 'nw')]
    table = CTkWrapTable(tk_win, header, xscroll=False)
    table.pack(fill='both', expand=True)
    # Two short explicit lines: both fit the 288 px wrap width.
    two_lines = 'When class mask 0x1EA filter 0,\n-> action 0x05 par 0x01.'
    # One 58-char line: wider than 288 px, wraps on word breaks.
    wide_line = ('When class mask 0x1EA filter 0, any type, zone must match,')
    table.insert_items([
        {'text': 'Standard rows',
         'child': [{'text': 'Row 0', 'values': ['C20 anyT', 'rw', '0x05', '*',
                                                two_lines]},
                   {'text': 'Row 1', 'values': ['C30 T5', 'rw', '0xFF', '*',
                                                'short']},
                   {'text': 'Row 2', 'values': ['C40 T1', 'rw', '0x06', '*',
                                                wide_line]}],
         'open': True, 'values': ['3 rows', '', '', '', '']}])
    tk_win.update()
    tk_win.update_idletasks()
    heights = _row_heights(table)
    group_h = heights[1]
    wrapped_h = heights[2]
    short_h = heights[3]
    wide_h = heights[4]
    # One-line rows are one text line tall (no 28 px label padding).
    assert 20 > group_h
    assert 20 > short_h
    # Two explicit lines grow only their own row: exactly 2 lines.
    assert group_h < wrapped_h
    assert 25 < wrapped_h < 40
    # A wide segment re-wraps; natural height, never clipped.
    assert wrapped_h <= wide_h
