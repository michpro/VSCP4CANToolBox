"""
Application Menu Module.

Menu bar with File and Settings cascades.

@file menu.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

from CTkMenuBar import CTkMenuBar, CustomDropdownMenu

from gui.preferences import PreferencesWindow

class Menu: # pylint: disable=too-few-public-methods
    """Main menu bar."""

    def __init__(self, parent):
        """Builds File and Settings cascades.

        Args:
            parent: The parent widget (typically the main Application window).
        """
        self.parent = parent
        menu = CTkMenuBar(parent)
        entry_file = menu.add_cascade("File")
        # entry_edit = menu.add_cascade("Edit")
        entry_settings = menu.add_cascade("Settings")
        # entry_about = menu.add_cascade("About")

        dropdown_file = CustomDropdownMenu(widget=entry_file, corner_radius=0)
        dropdown_file.add_separator()
        dropdown_file.add_option(option="Exit", command=self.exit_app)

        dropdown_settings = CustomDropdownMenu(widget=entry_settings, corner_radius=0)
        dropdown_settings.add_option(option="Preferences",
                                     command=self.open_preferences)
        dropdown_settings.add_option(option="Update")

        self.menu = menu


    def open_preferences(self):
        """Opens the Preferences window."""
        PreferencesWindow(self.parent)


    def exit_app(self):
        """Closes the application."""
        self.parent.destroy()
