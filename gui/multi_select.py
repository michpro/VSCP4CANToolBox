"""
Multi-select combo (CTkComboBox look, several values at once).

CustomTkinter has no multi-select combo: a plain tk.Listbox is ugly,
ignores the app theme and pushes the editor layout around. This widget
IS a CTkComboBox — same entry, attached chevron button, corners and
theme colors as the Action combo — with its dropdown slot occupied by
checkbuttons inside the CTk DropdownMenu, so item font, hover color,
borders, min-width padding and the open/close toggle are exactly the
Action combo's (no click logic of our own). Value is the OR of the
checked bits, so a byte of independent flags maps 1:1.

@file multi_select.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import sys
import tkinter as tk
import customtkinter as ctk
from customtkinter.windows.widgets.ctk_combobox import DropdownMenu


class CheckDropdownMenu(DropdownMenu): # pylint: disable=too-many-ancestors
    """CTk DropdownMenu whose entries are checkbuttons, not commands.

    Everything else is inherited from the combo dropdown (platform
    styling, min width, open/close), so the multi-select list looks
    exactly like the Action list.
    """

    def __init__(self, *args, flags=None, value_get=None, toggle_cb=None,
                 **kwargs):
        """
        Initializes the checkbutton menu.

        Args:
            flags: [(label, bit), ...] entries.
            value_get: Callable returning the current value (bits set).
            toggle_cb: Callback(bit, var) per checkbutton toggle.
            *args, **kwargs: Forwarded to DropdownMenu.
        """
        self._flags = [(str(label), int(bit)) for label, bit in (flags or [])]
        self._value_get = value_get if value_get is not None else lambda: 0
        self._toggle_cb = toggle_cb
        self._menu_vars = {}
        super().__init__(*args, **kwargs)

    def _add_menu_commands(self):
        """Rebuilds the menu as one checkbutton per flag (same padding)."""
        self.delete(0, 'end')
        self._menu_vars = {}
        try:
            value = int(self._value_get()) & 0xFF
        except Exception: # pylint: disable=broad-except
            value = 0
        for label, bit in self._flags:
            var = tk.IntVar(value=1 if 0 != value & bit else 0)
            self._menu_vars[bit] = var
            if sys.platform.startswith('linux'):
                text = '  ' + label.ljust(self._min_character_width) + '  '
            else:
                text = label.ljust(self._min_character_width)
            self.add_checkbutton(label=text, variable=var, compound='left',
                                 command=lambda bit=bit, var=var:
                                     self._toggle_cb(bit, var))


class CTkMultiSelect(ctk.CTkComboBox): # pylint: disable=too-many-instance-attributes
    """
    Combo-shaped multi-select with a checkbutton dropdown.

    Values are (label, bit) pairs; the widget value is the OR of the
    bits of every checked entry. get()/set() use that integer, while the
    entry displays the chosen labels (or the placeholder when empty).
    """

    def __init__(self, master, values=None, value: int = 0,
                 on_change=None, placeholder: str = 'none', **kwargs):
        """
        Initializes the multi-select.

        Args:
            master: Parent widget.
            values: [(label, bit), ...] entries.
            value: Initial integer (bits set).
            on_change: Callback(int) after every toggle.
            placeholder: Text when nothing is selected.
            **kwargs: Forwarded to CTkComboBox (width/height/colors...).
        """
        self._entries = [(str(label), int(bit)) for label, bit in (values or [])]
        self._value = int(value) & 0xFF
        self._on_change = on_change
        self._placeholder = str(placeholder)
        labels = [label for label, _bit in self._entries] or ['']
        super().__init__(master, values=labels, state='readonly', **kwargs)
        # Swap the single-select dropdown for checkbuttons in the SAME
        # slot: the base click handler (arrow + right part) and its
        # _close_on_next_click toggle then behave exactly like Action.
        try:
            self._dropdown_menu.destroy()
        except Exception: # pylint: disable=broad-except
            pass
        self._dropdown_menu = CheckDropdownMenu(
            master=self,
            flags=self._entries,
            value_get=lambda: self._value,
            toggle_cb=self._on_toggle)
        self._sync_entry()

    # Value API: the OR of the checked bits, not the entry text.
    def get(self) -> int:
        """Current value (OR of the checked bits)."""
        return int(self._value)

    def set(self, value: int) -> None:
        """Sets the value without firing the change callback.

        Args:
            value: New integer (bits set).
        """
        self._value = int(value) & 0xFF
        self._sync_entry()

    def _summary(self) -> str:
        """Entry text: chosen labels, or the placeholder when none."""
        picked = [label for label, bit in self._entries
                  if 0 != self._value & bit]
        return ', '.join(picked) if picked else self._placeholder

    def _sync_entry(self) -> None:
        """Writes the summary into the combo entry (readonly-safe)."""
        try:
            self._entry.configure(state='normal')
            self._entry.delete(0, 'end')
            self._entry.insert(0, self._summary())
            self._entry.configure(state='readonly')
        except Exception: # pylint: disable=broad-except
            pass

    def _on_toggle(self, bit: int, var) -> None:
        """Applies one menu toggle to the value and reports it.

        Args:
            bit: Bit index owned by the toggled checkbutton.
            var: Tk IntVar of that checkbutton (0/1).
        """
        if 1 == var.get():
            self._value |= int(bit)
        else:
            self._value &= ~int(bit)
        self._value &= 0xFF
        self._sync_entry()
        if self._on_change is not None:
            try:
                self._on_change(int(self._value))
            except Exception: # pylint: disable=broad-except
                pass

    def destroy(self):
        """Closes the dropdown before tearing down."""
        try:
            self._dropdown_menu.destroy()
        except Exception: # pylint: disable=broad-except
            pass
        super().destroy()
