"""Static guard: DM editor never refreshes info from event handlers.

Covers the 2026-11-30 "(brak odpowiedzi)" freeze: _toggle_masks called
_update_info during _build_std_editor, which rebuilds the editor —
unbounded recursion, thousands of widgets, dead Tk mainloop. Same for
apply_classes (filter checkbox clicks): _update_info rebuilds the whole
editor mid-click, and the running <Configure> refit measures a
half-built layout — the Action section falls off the panel. Handlers
must never call _update_info; they only touch model + tree row
(touch()) and update readouts in place. Full editor rebuild happens on
row select only.

@file test_dm_build_acyclic.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import ast
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


def _builders() -> dict:
    """Parse the DM editor modules, return {func name: node} for builders."""
    found = {}
    for module in ('tab_dm.py', 'row_editor.py', 'ng_editor.py'):
        tree = ast.parse((REPO / 'gui' / module).read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in ('_build_std_editor', '_build_match_section',
                                 '_build_ext_editor', '_build_ng_editor',
                                 '_toggle_masks', 'rebuild_types', 'refresh_cover',
                                 'apply_classes'):
                    found[node.name] = node
    return found


def test_builders_present():
    found = _builders()
    assert '_build_std_editor' in found
    assert '_build_match_section' in found
    assert '_toggle_masks' in found
    assert 'apply_classes' in found


class _NestedDefStopper(ast.NodeVisitor):
    """Collects _update_info calls, ignoring nested def/lambda bodies."""

    def __init__(self):
        self.bad = []
        self._depth = 0

    def _check(self, node: ast.Call) -> None:
        target = node.func
        name = ''
        if isinstance(target, ast.Attribute):
            name = target.attr
        elif isinstance(target, ast.Name):
            name = target.id
        if '_update_info' == name:
            self.bad.append(getattr(node, 'lineno', -1))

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
            self._check(node)
        self.generic_visit(node)


def _sync_update_calls(func: ast.AST) -> list:
    """_update_info calls in the builder body itself (not event handlers)."""
    visitor = _NestedDefStopper()
    visitor.visit(func)
    return visitor.bad


def test_toggle_masks_never_refreshes_info():
    """_toggle_masks only repacks frames, never refreshes tree or info.

    Any _update_info call from the toggle handler rebuilds the editor
    under the user's click (loses the checkbox state, blanks the tree
    during build). Any _refresh_std_row call re-enters _update_info for
    the focused row with the same effect. Keep the toggle to pure
    pack/grid visibility changes; tree rows refresh via touch().
    """
    found = _builders()
    node = found['_toggle_masks']
    calls = [n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id
             for n in ast.walk(node)
             if isinstance(n, ast.Call) and isinstance(n.func, (ast.Attribute, ast.Name))]
    assert '_update_info' not in calls
    assert '_refresh_std_row' not in calls
    assert '_sync_match_pick_frames' in calls


def test_apply_classes_never_refreshes_info():
    """Filter clicks update model + readout, never rebuild the editor.

    apply_classes runs on every class/type checkbox click. _update_info
    there rebuilds flags + Match + Action mid-click; the running
    <Configure> refit then measures a half-built layout and the Action
    section falls off the panel (Action disappears after filter
    clicks). touch() + refresh_cover() are the whole
    update; the tree row refreshes via touch().
    """
    found = _builders()
    node = found['apply_classes']
    calls = [n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id
             for n in ast.walk(node)
             if isinstance(n, ast.Call) and isinstance(n.func, (ast.Attribute, ast.Name))]
    assert '_update_info' not in calls
    assert '_refresh_std_row' not in calls
    assert 'touch' in calls
    assert 'refresh_cover' in calls


def test_match_section_has_no_sync_update():
    """Match build path never refreshes info synchronously."""
    found = _builders()
    assert [] == _sync_update_calls(found['_build_match_section'])


def test_std_builder_has_no_sync_update():
    """Std editor build never refreshes info synchronously."""
    found = _builders()
    assert [] == _sync_update_calls(found['_build_std_editor'])
