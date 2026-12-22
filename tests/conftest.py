"""Shared pytest bootstrap for the ToolBox suites (no hardware needed).

Centralises sys.path (repo root + tests) so each module passes standalone
and in any order. Repo root + tests only: adding vscp/ itself shadows the
package during its own __init__ (circular import via vscp.tools -> gui).

@file conftest.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# NOTE: repo root + tests only. Adding vscp/ itself to sys.path breaks
# `import vscp` (the directory shadows the package during its own
# __init__, i.e. circular import via vscp.tools -> gui -> vscp).
for _entry in (str(REPO), str(REPO / 'tests')):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)


def _tk_available():
    """Imports customtkinter (None when unavailable)."""
    try:
        import customtkinter as ctk
        return ctk
    except Exception:  # noqa: BLE001 — headless import failure
        return None


_ctk = _tk_available()


import pytest as _pytest


@_pytest.fixture(scope='session')
def tk_root():
    """One shared Tk root for all GUI tests (CTk singletons hate repeats)."""
    if _ctk is None:
        _pytest.skip('no customtkinter')
    try:
        root = _ctk.CTk()
    except Exception as exc:  # noqa: BLE001 — headless CI has no display
        _pytest.skip(f'no display: {exc}')
    root.geometry('900x600+100+100')
    root.deiconify()
    try:
        root.update()
    except Exception as exc:  # noqa: BLE001 — withdrawn/headless Tk
        _pytest.skip(f'no geometry: {exc}')
    yield root
    try:
        root.destroy()
    except Exception:  # noqa: BLE001, S110 — teardown best effort
        pass


@_pytest.fixture()
def tk_win(tk_root):
    """Fresh toplevel per test on the shared session root."""
    top = tk_root.nametowidget(tk_root.winfo_toplevel())
    win = _ctk.CTkToplevel(top)
    win.geometry('900x600')
    win.deiconify()
    win.update()
    yield win
    try:
        win.destroy()
    except Exception:  # noqa: BLE001, S110 — teardown best effort
        pass
