"""Shared loader: gui pure-logic modules without the Tk package init.

`import gui.X` executes gui/__init__.py, which builds the whole Tk app.
This loader exec-loads the leaf module file instead, registering only
'gui_leaf_*' keys — the real 'vscp'/'can'/'usb' packages are never
shadowed, so later suites (HIL bootloader) see genuine modules. Leaf
modules must import vscp.* lazily from file, not at module top level.

@file gui_leaf_loader.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import importlib.util
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _ensure_vscp_codec(name: str):
    """Loads vscp/<name>.py under a stub package (no GUI chain)."""
    pkg_key = 'gui_leaf_vscp_pkg'
    pkg = sys.modules.get(pkg_key)
    if pkg is None:
        pkg = types.ModuleType(pkg_key)
        pkg.__path__ = [str(REPO / 'vscp')]
        sys.modules[pkg_key] = pkg
    key = f'{pkg_key}.{name}'
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, str(REPO / 'vscp' / f'{name}.py'))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


def load_gui_leaf(name: str):
    """Exec-loads gui/<name>.py, returns the module.

    Only 'gui_leaf_*' keys are registered; the real 'vscp', 'can',
    'usb', 'serial', 'phy' packages are NEVER shadowed, so suites
    importing them later (HIL bootloader) see the genuine modules.
    Leaf modules must therefore import vscp.* lazily (inside functions
    via importlib file location) instead of at module top level.
    """
    key = f'gui_leaf_{name}'
    if key in sys.modules:
        return sys.modules[key]
    pkg = sys.modules.get('gui_leaf_pkg')
    if pkg is None:
        pkg = types.ModuleType('gui_leaf_pkg')
        pkg.__path__ = [str(REPO / 'gui')]
        sys.modules['gui_leaf_pkg'] = pkg
    spec = importlib.util.spec_from_file_location(
        key, str(REPO / 'gui' / f'{name}.py'))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod
