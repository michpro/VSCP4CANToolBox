"""Static guard: every name called in the extracted modules is defined.

Extracting a method into another module can leave a call to a helper that
was never imported there (toggle_ext_flag, CTkMessagebox, _is_hex_byte_text,
...). Tk swallows exceptions raised inside callbacks, so such a bug flips a
checkbox but silently skips the model update: the row never gets the change
marker and the write actions stay disabled.

This guard parses the modules and reports calls to names that are neither
local, nor imported, nor builtins (and for self.*: neither a class method
nor a known Tk/container method).

@file test_extracted_modules_complete.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import ast
import builtins
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

MODULES = ('gui/row_editor.py', 'gui/ng_editor.py')

# Methods provided by Tk widget classes or by the builtin containers.
WIDGET_METHODS = {
    'bind', 'bind_all', 'unbind', 'after', 'after_idle', 'after_cancel',
    'update_idletasks', 'update', 'register', 'winfo_children',
    'winfo_exists', 'winfo_width', 'winfo_height', 'winfo_reqwidth',
    'winfo_reqheight', 'winfo_x', 'winfo_y', 'winfo_rootx', 'winfo_rooty',
    'winfo_manager', 'winfo_parent', 'winfo_toplevel', 'winfo_ismapped',
    'grid', 'grid_info', 'grid_configure', 'grid_remove', 'grid_forget',
    'grid_slaves', 'grid_propagate', 'grid_bbox', 'grid_size', 'grid_location',
    'pack', 'pack_info', 'pack_forget', 'pack_propagate', 'pack_slaves',
    'place', 'configure', 'cget', 'destroy', 'keys', 'focus', 'focus_set',
    'focus_get', 'winfo_class', 'event_generate', 'nametowidget', 'index',
    'icursor', 'insert', 'delete', 'get', 'set', 'invoke', 'toggle', 'select',
    'deselect', 'selection_present', 'selection_range', 'see', 'yview',
    'xview', 'yview_scroll', 'title', 'geometry', 'deiconify', 'withdraw',
    'state', 'attributes', 'resizable', 'transient', 'overrideredirect',
    'lift', 'lower', 'clipboard_clear', 'clipboard_append',
}
CONTAINER_METHODS = {
    'append', 'extend', 'items', 'values', 'copy', 'clear', 'pop', 'remove',
    'count', 'sort', 'reverse', 'setdefault', 'join', 'split', 'strip',
    'lower', 'upper', 'startswith', 'endswith', 'replace', 'format', 'isdigit',
    'isprintable', 'partition', 'rstrip', 'lstrip', 'find', 'encode',
    'decode', 'hex', 'to_bytes', 'from_bytes', 'union', 'intersection',
    'difference', 'add', 'discard', 'splitlines', 'title', 'zfill', 'isalpha',
    'splitlines', 'rsplit',
}


def _module_names(tree: ast.AST) -> set:
    """Top-level names: imports, functions, classes and assignments."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add((alias.asname or alias.name).split('.')[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names.add(alias.asname or alias.name)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
    return names


def _undefined_calls(path: Path) -> list:
    """(function, line, name) for calls to names not defined anywhere."""
    tree = ast.parse(path.read_text(encoding='utf-8'))
    module_names = _module_names(tree)
    class_methods = {node.name for node in ast.walk(tree)
                     if isinstance(node, ast.FunctionDef)}

    def params_of(_fn):
        # Every parameter name in the module: nested defs receive their
        # callbacks as parameters of an enclosing def, and we only need to
        # know that the name IS a parameter somewhere (a truly undefined
        # helper is never a parameter).
        found = set()
        for scope in ast.walk(tree):
            if isinstance(scope, ast.FunctionDef):
                found |= {arg.arg for arg in (scope.args.args
                                              + scope.args.kwonlyargs
                                              + scope.args.posonlyargs)}
                if scope.args.vararg:
                    found.add(scope.args.vararg.arg)
                if scope.args.kwarg:
                    found.add(scope.args.kwarg.arg)
        return found

    problems = []
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
        # A nested def sees its own params and those of every enclosing
        # def: collect from the whole tree and filter by the call site.
        params = params_of(fn)
        for call in ast.walk(fn):
            if not isinstance(call, ast.Call):
                continue
            func = call.func
            if isinstance(func, ast.Name):
                name = func.id
                if name not in params and name not in module_names \
                        and not hasattr(builtins, name):
                    problems.append((fn.name, call.lineno, name))
            elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) \
                    and 'self' == func.value.id:
                name = func.attr
                if name not in class_methods and name not in WIDGET_METHODS \
                        and name not in CONTAINER_METHODS:
                    problems.append((fn.name, call.lineno, 'self.' + name))
    return problems


def test_extracted_modules_have_no_undefined_calls():
    """Every called name in row_editor/ng_editor resolves."""
    problems = []
    for module in MODULES:
        problems.extend((module,) + item for item in _undefined_calls(REPO / module))
    assert [] == problems, problems
