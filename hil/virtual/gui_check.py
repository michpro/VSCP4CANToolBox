"""
HIL GUI availability check with actionable errors (TEST ONLY).

A missing customtkinter means a broken install, and no display means a
headless host — both cases print one fix command (--no-gui stays for
SSH/CI with no display).

@file gui_check.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import sys


def gui_missing_message(cause: BaseException) -> str:
    """
    Builds an actionable GUI-missing error message.

    Args:
        cause: Original import failure.

    Returns:
        str: Multi-line message (interpreter, reinstall fix, --no-gui).
    """
    exe = sys.executable
    return "\n".join([f"GUI backend unavailable: {cause}",
                      f"Interpreter: {exe}",
                      r"Fix: .venv\Scripts\pip.exe install -r requirements.txt",
                      "Headless (no GUI needed): rerun with --no-gui."])


def display_missing_message(cause: BaseException) -> str:
    """
    Builds a no-display error message (import OK, window failed).

    Args:
        cause: Original window-creation failure.

    Returns:
        str: Message (display hint + headless fallback).
    """
    return (f"No display for GUI window: {cause}\n"
            "Headless (SSH/CI/no X server): rerun with --no-gui.")


def require_gui() -> None:
    """
    Raises ImportError with an actionable message when GUI is missing.

    Returns:
        None.

    Raises:
        ImportError: customtkinter cannot be imported here.
    """
    try:
        import customtkinter  # noqa: F401
    except Exception as exc:
        raise ImportError(gui_missing_message(exc)) from exc
