"""
GUI package (lazy): `import gui.X` never builds the Tk app.

`app` (the application) and `server` (the HTTP server) load on first
attribute access (PEP 562 `__getattr__`), not at import time. Building
them eagerly would run the whole Tk chain for any `import gui.<leaf>`
in a headless process (pytest worker, HIL) and crash with "main thread
is not in main loop", poisoning every suite after it. Leaf modules stay
importable without side effects.

@file __init__.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import importlib as _importlib

__all__ = ['app', 'server']


def __getattr__(name: str):
    """Lazily loads application.app / http_server.server (PEP 562).

    Args:
        name: Attribute requested on the gui package.

    Returns:
        The cached singleton for 'app' or 'server'.

    Raises:
        AttributeError: For any other attribute.
    """
    mapping = {'app': 'gui.application', 'server': 'gui.http_server'}
    if name in mapping:
        module = _importlib.import_module(mapping[name])
        value = getattr(module, name)
        globals()[name] = value
        return value
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
