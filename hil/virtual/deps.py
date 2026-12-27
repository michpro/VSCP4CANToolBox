"""
HIL third-party dependency guard with actionable errors (TEST ONLY).

A bare ModuleNotFoundError tells the operator *what* is missing but not
*what to install*; this helper maps the module to its pip spec so every
HIL entry point fails with one command to copy-paste instead of a
traceback.

@file deps.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import sys


#: Module -> pip spec (installed from requirements.txt or
#: requirements-test.txt).
KNOWN: dict[str, str] = {
    "yaml": "pyyaml",
    "can": "python-can==4.5.0",
    "numpy": "numpy",
    "pytest": "pytest",
    "serial": "pyserial",
    "usb": "pyusb",
    "customtkinter": "customtkinter",
    "cv2": "opencv-python",
}

_INSTALL_RUNTIME = r".venv\Scripts\pip.exe install -r requirements.txt"
_INSTALL_TEST = r".venv\Scripts\pip.exe install -r requirements-test.txt"


def install_hint(pip_spec: str) -> str:
    """
    One-line install command for a missing spec.

    Args:
        pip_spec: Pip package spec.

    Returns:
        str: Copy-paste install command.
    """
    if pip_spec in ("pytest", "opencv-python"):
        return f"{_INSTALL_TEST}  # or: .venv\\Scripts\\pip.exe install {pip_spec}"
    return f"{_INSTALL_RUNTIME}  # or: .venv\\Scripts\\pip.exe install {pip_spec}"


def missing_message(modname: str, cause: BaseException) -> str:
    """
    Builds an actionable missing-dependency message.

    Args:
        modname: Module that failed to import.
        cause: Original import failure.

    Returns:
        str: Multi-line message (interpreter, fix command).
    """
    pip_spec = KNOWN.get(modname, modname)
    return "\n".join([f"Missing dependency {modname!r}: {cause}",
                      f"Interpreter: {sys.executable}",
                      f"Fix: {install_hint(pip_spec)}"])


def require(*modnames: str) -> None:
    """
    Imports modules or raises ImportError with an actionable message.

    Args:
        modnames: Module names to ensure importable.

    Raises:
        ImportError: With interpreter + install command when missing.
    """
    import importlib

    for name in modnames:
        try:
            importlib.import_module(name)
        except Exception as exc:
            raise ImportError(missing_message(name, exc)) from exc
