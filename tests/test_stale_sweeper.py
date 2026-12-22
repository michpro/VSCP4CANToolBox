"""Tests for the stale-node sweeper: sweep_step state machine, wiring
GUI -> package API, node stamps in vscp.tools, JSON settings.

@file test_stale_sweeper.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

from gui_leaf_loader import load_gui_leaf as _load_gui_leaf

sweep_step = _load_gui_leaf('stale_sweep').sweep_step


def test_suspect_then_remove_two_cycles():
    nodes = [{'id': 0x20, 'last_seen': 1000.0}]
    remove, suspect, changed = sweep_step(nodes, set(), 1095.0, 90.0)
    assert remove == [] and suspect == {0x20} and changed is True
    remove, suspect, changed = sweep_step(nodes, suspect, 1100.0, 90.0)
    assert remove == [0x20] and suspect == set() and changed is True


def test_heartbeat_clears_suspect():
    nodes = [{'id': 0x20, 'last_seen': 1095.0}]
    remove, suspect, changed = sweep_step(nodes, {0x20}, 1095.0, 90.0)
    assert remove == [] and suspect == set() and changed is True


def test_quiet_cycle_no_change():
    nodes = [{'id': 0x20, 'last_seen': 1000.0}]
    remove, suspect, changed = sweep_step(nodes, set(), 1050.0, 90.0)
    assert remove == [] and suspect == set() and changed is False


def test_disabled_timeout_freezes():
    nodes = [{'id': 0x20, 'last_seen': 0.0}]
    remove, suspect, changed = sweep_step(nodes, {0x20}, 9999.0, 0.0)
    assert remove == [] and suspect == {0x20} and changed is False


def test_missing_stamp_counts_as_now():
    nodes = [{'id': 0x20}]
    remove, suspect, changed = sweep_step(nodes, set(), 1000.0, 90.0)
    assert remove == [] and suspect == set() and changed is False


def test_sweep_never_raises_on_garbage():
    remove, suspect, changed = sweep_step([{}], set(), 1000.0, 90.0)
    assert remove == [] and changed is False


def test_package_exports_sweeper_api():
    # GUI calls vscp.touch_node / vscp.remove_node / vscp.get_nodes
    # (see panel_right.py); missing re-exports in vscp/__init__.py fail
    # silently inside the broad excepts around discovery/sweep paths.
    # Read the names statically: importing vscp pulls the GUI via
    # vscp.tools, which a headless test must not do.
    import ast
    src = (REPO / 'vscp' / '__init__.py').read_text(encoding='utf-8')
    tree = ast.parse(src)
    exported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                exported.add(alias.asname or alias.name)
    for name in ('touch_node', 'remove_node', 'append_node',
                 'is_node_on_list', 'get_nodes'):
        assert name in exported, f"vscp/__init__.py does not export {name}"


def test_gui_wiring_uses_package_api():
    # The Tk shell must call the package API, not the module: vscp.tools
    # is not imported by the GUI, so a direct tools.touch_node reference
    # would NameError at runtime inside the swallowed excepts.
    src = (REPO / 'gui' / 'panel_right.py').read_text(encoding='utf-8')
    assert 'vscp.touch_node' in src
    assert 'vscp.remove_node' in src
    assert 'vscp.get_nodes' in src
    assert 'tools.touch_node' not in src
    assert 'tools.remove_node' not in src
    assert callable(sweep_step)


def test_settings_defaults_and_clamping(tmp_path, monkeypatch):
    settings = _load_gui_leaf('app_settings')
    monkeypatch.setattr(settings, '_path', tmp_path / 'test.json')
    settings.reset_for_tests()
    assert settings.get_stale_timeout_s() == pytest.approx(90.0)
    assert settings.get_sweep_interval_s() == pytest.approx(10.0)
    assert settings.set_stale_timeout_s(-5.0) == pytest.approx(0.0)
    assert settings.set_sweep_interval_s(0.2) == pytest.approx(1.0)
    assert settings.get_stale_timeout_s() == pytest.approx(0.0)
    stored = json.loads((tmp_path / 'test.json').read_text(encoding='utf-8'))
    assert stored['nodes']['stale_timeout_s'] == pytest.approx(0.0)
    settings.reset_for_tests()
