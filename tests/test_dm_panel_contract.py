"""Static guard: DM detail panel shows Location + full description only.

Covers the 2026-11-30 panel-duplication regression: info_rows repeated
Match/Action/Action parameter (already visible as tree columns) and info_footer
was emptied when the hover overlay landed, leaving a blank block. Contract:
rows carry Location only; footer carries the full describe_* text (the
panel RichTextLabel word-wraps it, so it stays readable without hover).

@file test_dm_panel_contract.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import ast
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def _func(name: str) -> ast.FunctionDef:
    """Finds a function def in gui/tab_dm.py by name."""
    tree = ast.parse((REPO / 'gui' / 'tab_dm.py').read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and node.name == name:
            return node
    raise AssertionError(f'{name} not found in tab_dm.py')


def _strings(func: ast.AST) -> list:
    """All string literals inside a function (including nested defs)."""
    return [node.value for node in ast.walk(func)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)]


def _calls(func: ast.AST) -> list:
    """Called names inside a function body, skipping nested defs/lambdas."""
    found = []

    class _Visitor(ast.NodeVisitor):
        def __init__(self):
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
                if isinstance(target, ast.Attribute):
                    found.append(target.attr)
                elif isinstance(target, ast.Name):
                    found.append(target.id)
            self.generic_visit(node)

    _Visitor().visit(func)
    return found


def test_info_rows_have_no_duplicated_columns():
    strings = _strings(_func('info_rows'))
    assert not any('<b>Match' in text for text in strings)
    assert not any('<b>Action' in text for text in strings)
    assert any('<b>Location' in text for text in strings)


def test_info_footer_is_empty():
    calls = _calls(_func('info_footer'))
    assert 'describe_std_row' not in calls
    assert 'describe_ext_row' not in calls
    assert 'describe_ng_rule' not in calls
