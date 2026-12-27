"""
GUI Common Utilities Module.

This module provides common utility functions and shared state management
for the GUI application. It handles callback registration for scan widget updates
and references to main UI handles.


@file common.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""


import sys
from typing import Callable


_set_scan_widget_state_cb: object = None
_neighbours_handle: object = None
_event_info_handle: object = None
_progress_observers: list = []
_progress_scopes: list = []
_filter_blocking_observers = []
_auto_discovery_enabled: bool = False


def add_progress_observer(observer: Callable[[float], None]) -> None:
    """
    Registers a callback function to observe scan or operation progress.

    Args:
        observer: A function that accepts a float (0.0 to 1.0).
    """
    if callable(observer):
        _progress_observers.append(observer)


def update_progress(progress_val: float, scope: object | None = None) -> None:
    """
    Notifies all registered observers of the current progress.

    When at least one progress scope is active (see begin_progress_scope),
    only updates carrying the token of the most recently opened scope are
    delivered. Updates from other tasks (legacy unscoped calls, low-level
    VSCP helpers, other tabs) are ignored while the scope runs, so one
    multi-step operation keeps one continuous sweep on the status bar.

    Args:
        progress_val: Progress value between 0.0 and 1.0.
        scope: Optional scope token from begin_progress_scope(); None keeps
            the legacy unscoped behavior.
    """
    if _progress_scopes:
        if scope is None or _progress_scopes[-1] is not scope:
            return
    elif scope is not None:
        return
    for observer in _progress_observers:
        observer(progress_val)


def begin_progress_scope() -> object:
    """
    Opens a progress scope and returns its opaque token.

    While at least one scope is open, update_progress() delivers only
    updates that carry the token of the most recently opened scope.
    Close the scope with end_progress_scope(token) when the operation ends.

    Returns:
        object: Token identifying the opened scope.
    """
    token = object()
    _progress_scopes.append(token)
    return token


def end_progress_scope(token: object) -> None:
    """
    Closes a progress scope opened by begin_progress_scope().

    Closing an unknown or already closed token is a no-op.

    Args:
        token: Scope token returned by begin_progress_scope().
    """
    try:
        _progress_scopes.remove(token)
    except ValueError:
        pass


def add_set_state_callback(callback: Callable[[str], None]) -> None:
    """
    Registers a callback function to update the scan widget state.

    Args:
        callback: The function to call when the scan state changes.
    """
    if callable(callback):
        global _set_scan_widget_state_cb # pylint: disable=global-statement
        _set_scan_widget_state_cb = callback


def call_set_scan_widget_state(state) -> None:
    """
    Invokes the registered scan widget state callback.

    Args:
        state: The new state to set for the scan widget.
    """
    if callable(_set_scan_widget_state_cb):
        _set_scan_widget_state_cb(state)


def add_neighbours_handle(handle: object) -> None:
    """
    Stores a reference to the neighbours UI component handle.

    Args:
        handle: The neighbours UI object.
    """
    if isinstance(handle, object):
        global _neighbours_handle # pylint: disable=global-statement
        _neighbours_handle = handle


def neighbours_handle() -> object:
    """
    Retrieves the stored neighbours UI component handle.

    Returns:
        object: The neighbours UI object, or None if not set.
    """
    return _neighbours_handle


def add_event_info_handle(handle: object) -> None:
    """
    Stores a reference to the event info UI component handle.

    Args:
        handle: The event info UI object.
    """
    if isinstance(handle, object):
        global _event_info_handle # pylint: disable=global-statement
        _event_info_handle = handle


def event_info_handle() -> object:
    """
    Retrieves the stored event info UI component handle.

    Returns:
        object: The event info UI object, or None if not set.
    """
    return _event_info_handle


def add_filter_blocking_observer(callback: Callable[[bool], None]):
    """
    Register a callback to be notified when filters should be blocked/unblocked.

    Args:
        callback: Function to call with boolean block state.
    """
    _filter_blocking_observers.append(callback)


def call_set_filter_blocking(block: bool):
    """
    Notify all observers to set filter blocking state.

    Args:
        block: True to block all, False to apply filters.
    """
    for callback in _filter_blocking_observers:
        callback(block)


def set_auto_discovery(enabled: bool) -> None:
    """
    Sets the state of the auto-discovery feature.

    Args:
        enabled: True to enable passive node discovery.
    """
    global _auto_discovery_enabled # pylint: disable=global-statement
    _auto_discovery_enabled = enabled


def is_auto_discovery_enabled() -> bool:
    """Checks if auto-discovery is enabled."""
    return _auto_discovery_enabled


def set_app_icon(window, icon_path: str):
    """Sets the window icon across different OS.

    Args:
        window: Tk/Toplevel widget to decorate.
        icon_path: Path to a .ico (Windows) or image file (other OSes).
    """
    if sys.platform.startswith("win"):
        window.iconbitmap(icon_path)
    else:
        try:
            from PIL import Image, ImageTk # pylint: disable=import-outside-toplevel
            image = Image.open(icon_path).convert("RGBA")
            window._app_icon = ImageTk.PhotoImage(image) # Keep a reference to prevent garbage collection # pylint: disable=protected-access
            window.tk.call('wm', 'iconphoto', window._w, "-default", window._app_icon) # Bypass python wrappers to avoid Pylance false positives # pylint: disable=protected-access
        except Exception: # pylint: disable=broad-exception-caught
            pass
