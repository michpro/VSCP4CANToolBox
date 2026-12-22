"""Preferences window (Settings menu).

@file preferences.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import os

import customtkinter as ctk
from CTkMessagebox import CTkMessagebox

from gui import app_settings
from gui.common import set_app_icon


class PreferencesWindow(ctk.CTkToplevel):
    """Single-instance preferences editor."""

    _open_instance = None

    def __init__(self, parent):
        """Shows the window, or focuses the existing one.

        Args:
            parent: Parent widget/window.
        """
        if PreferencesWindow._open_instance is not None and \
                PreferencesWindow._open_instance.winfo_exists():
            PreferencesWindow._open_instance.focus()
            PreferencesWindow._open_instance.lift()
            return
        super().__init__(parent)
        PreferencesWindow._open_instance = self
        self.title("Preferences")
        current_path = os.path.dirname(os.path.realpath(__file__))
        icon_path = os.path.join(current_path, 'icons', 'vscp_logo.ico')
        self.after(250, lambda: set_app_icon(self, icon_path))
        self.geometry("380x220")
        self.resizable(width=False, height=False)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._stale_var = ctk.StringVar(
            value=str(app_settings.get_stale_timeout_s()))
        self._sweep_var = ctk.StringVar(
            value=str(app_settings.get_sweep_interval_s()))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=12)

        ctk.CTkLabel(body, text="Stale node timeout [s]",
                     anchor="w").grid(row=0, column=0, sticky="w", pady=6)
        self._stale_entry = ctk.CTkEntry(body, textvariable=self._stale_var,
                                        width=100)
        self._stale_entry.grid(row=0, column=1, sticky="e", pady=6)
        ctk.CTkLabel(body, text="0 = never remove",
                     anchor="w").grid(row=1, column=0, columnspan=2,
                                     sticky="w")
        ctk.CTkLabel(body, text="Sweep interval [s]",
                     anchor="w").grid(row=2, column=0, sticky="w", pady=6)
        self._sweep_entry = ctk.CTkEntry(body, textvariable=self._sweep_var,
                                        width=100)
        self._sweep_entry.grid(row=2, column=1, sticky="e", pady=6)
        body.grid_columnconfigure(0, weight=1)

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkButton(buttons, text="Apply", width=100,
                      command=self._on_apply).pack(side="right", padx=(8, 0))
        ctk.CTkButton(buttons, text="Close", width=100,
                      command=self._on_close).pack(side="right")

    def _on_apply(self) -> None:
        """Validates, persists, and refreshes; rejects bad input."""
        try:
            stale = float(self._stale_var.get())
            sweep = float(self._sweep_var.get())
        except ValueError:
            CTkMessagebox(title="Invalid value",
                          message="Both fields must be numbers.",
                          icon="cancel")
            self._reset_fields()
            return
        if 0.0 > stale or 1.0 > sweep:
            CTkMessagebox(title="Out of range",
                          message="Timeout >= 0, sweep interval >= 1.",
                          icon="cancel")
            self._reset_fields()
            return
        app_settings.set_stale_timeout_s(stale)
        app_settings.set_sweep_interval_s(sweep)
        self._reset_fields()

    def _reset_fields(self) -> None:
        """Reloads entries from the persisted values."""
        self._stale_var.set(str(app_settings.get_stale_timeout_s()))
        self._sweep_var.set(str(app_settings.get_sweep_interval_s()))

    def _on_close(self) -> None:
        """Closes the window and clears the singleton."""
        PreferencesWindow._open_instance = None
        self.destroy()
