"""
HIL Bootstrap Module.

Prepares a headless environment for VSCP4CANToolBox so it can run without
GUI. Solves two problems, both WITHOUT touching ToolBox code:

1. libusb backend: pyusb needs libusb-1.0.dll on PATH at the first
   usb.core.find(). The `libusb` PyPI package (in the single ToolBox
   venv) ships it; we prepend its directory to PATH before anything
   imports phy.
2. gui.common stub: vscp/tools.py does `from gui.common import
   update_progress`, which triggers gui/__init__ -> application ->
   customtkinter (unavailable headless). We inject a stub gui.common
   with a no-op update_progress into sys.modules BEFORE importing vscp.
   Progress observers can be attached via hil.core.session.on_progress().

Import this module FIRST: `import hil` before `import vscp` / `import phy`.

@file __init__.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

import os
import sys
import types
from pathlib import Path

_TOOLBOX_ROOT = Path(__file__).resolve().parent.parent
_VENV_SITE = _TOOLBOX_ROOT / ".venv" / "Lib" / "site-packages"
_LIBUSB_DLL_DIR = (_VENV_SITE / "libusb" / "_platform" / "windows" / "x86_64")

if sys.platform == "win32" and _LIBUSB_DLL_DIR.is_dir():
    _dll_dir = str(_LIBUSB_DLL_DIR)
    if _dll_dir not in os.environ.get("PATH", ""):
        os.environ["PATH"] = _dll_dir + os.pathsep + os.environ.get("PATH", "")

if "gui.common" not in sys.modules:
    # Stub only the leaf gui.common: vscp/tools.py does
    # `from gui.common import update_progress`. Never publish a bare 'gui'
    # stub — gui/ is a real package and a stub without a valid __path__
    # breaks every later 'import gui.X' in the same pytest process
    # (e.g. tests importing gui.app_settings). If a real gui package is
    # already imported, attach the stub as its attribute instead.
    import importlib.util as _ilu
    _common_stub = types.ModuleType("gui.common")

    def _noop_progress(_value: float, _scope: object | None = None) -> None:
        """
        Headless progress sink (replaced by on_progress observers).

        Args:
            _value: Progress value between 0.0 and 1.0 (ignored).
            _scope: Optional progress scope token (ignored).
        """

    def _noop_begin_progress_scope() -> object:
        """
        Headless progress scope token (the stub never filters updates).

        Returns:
            object: Opaque scope token.
        """
        return object()

    def _noop_end_progress_scope(_token: object) -> None:
        """
        Headless progress scope release (no-op in the stub).

        Args:
            _token: Scope token returned by _noop_begin_progress_scope.
        """

    def _noop_set_app_icon(_window: object, _icon_path: str) -> None:
        """
        Headless icon setter (no-op in the stub).

        Args:
            _window: Tk/Toplevel window handle (ignored).
            _icon_path: Path to the icon file (ignored).
        """

    _common_stub.update_progress = _noop_progress
    _common_stub.begin_progress_scope = _noop_begin_progress_scope
    _common_stub.end_progress_scope = _noop_end_progress_scope
    _common_stub.set_app_icon = _noop_set_app_icon
    _real_gui = sys.modules.get("gui")
    if _real_gui is not None and hasattr(_real_gui, "__path__"):
        _real_gui.common = _common_stub
    else:
        _gui_stub = types.ModuleType("gui")
        _gui_stub.__path__ = [str(_TOOLBOX_ROOT / "gui")]
        _gui_stub.common = _common_stub
        sys.modules["gui"] = _gui_stub
    sys.modules["gui.common"] = _common_stub
