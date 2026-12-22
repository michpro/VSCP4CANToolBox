"""
Custom popup window module.

Provides a floating window class for CustomTkinter that can be used for menus
or temporary dialogs.

@file popup.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
# pylint: disable=too-many-instance-attributes, line-too-long


import sys
import customtkinter as ctk


class CTkFloatingWindow(ctk.CTkToplevel): # pylint: disable=too-few-public-methods
    """
    On-screen popup window class for customtkinter.
    
    Based on work by Akascape. Handles platform-specific transparency and focus behavior.
    """

    def __init__(self,
                 master=None,
                 corner_radius=15,
                 border_width=1,
                 close_on_release=True,
                 **kwargs):
        """
        Initialize the floating window.

        Args:
            master: The parent window.
            corner_radius: Corner radius of the popup frame.
            border_width: Width of the border around the frame.
            close_on_release: When True a mouse release inside the popup
                dismisses it (menu behaviour). Scrollable content passes
                False: releasing after a scrollbar drag must keep the
                popup open so the scrolled-to entry stays pickable.
            kwargs: Extra CTkFrame options (forwarded to the inner frame).

        The 'False' above is a value of close_on_release, not a parameter.
        """
        super().__init__(takefocus=1)

        self.focus()
        self.master_window = master
        self.corner = corner_radius
        self.border = border_width
        self.hidden = True

        # add transparency to suitable platforms
        if sys.platform.startswith("win"):
            self.after(200, lambda: self.overrideredirect(True))
            self.transparent_color = self._apply_appearance_mode(self._fg_color)
            self.attributes("-transparentcolor", self.transparent_color)
        elif sys.platform.startswith("darwin"):
            self.overrideredirect(True)
            self.transparent_color = 'systemTransparent'
            self.attributes("-transparent", True)
        else:
            self.attributes("-type", "splash")
            self.transparent_color = '#000001'
            self.corner = 0
            self.withdraw()

        self.frame = ctk.CTkFrame(self, bg_color=self.transparent_color, corner_radius=self.corner,
                                  border_width=self.border, **kwargs)
        self.frame.pack(expand=True, fill="both")

        self.master.bind("<Button-1>", lambda event: self._withdraw(), add="+")  # dismiss on outside click
        if True is close_on_release:
            self.bind("<ButtonRelease-1>", lambda event: self._withdraw(), add="+")  # dismiss on inside click (release reaches toplevel after the command)
        self.master.bind("<Configure>", lambda event: self._withdraw())  # dismiss when master moves/resizes

        self.resizable(width=False, height=False)
        self.transient(self.master_window)

        self.update_idletasks()

        self.withdraw()


    def _withdraw(self):
        """Hide the window and mark it as hidden."""
        self.withdraw()
        self.hidden = True


    def hide(self):
        """Hides the popup menu."""
        self._withdraw()


    def popup(self, x=None, y=None):
        """
        Show the popup window at specific coordinates.

        Args:
            x: Screen X coordinate.
            y: Screen Y coordinate.
        """
        # pylint: disable=attribute-defined-outside-init
        self.x = x
        self.y = y
        # pylint: enable=attribute-defined-outside-init
        # Position BEFORE deiconify: a window shown first and moved after
        # flashes at its old spot on the first open (later opens looked
        # correct only because the previous position was close).
        self.geometry(f'+{self.x}+{self.y}')
        self.deiconify()
        # The window is not mapped yet right after deiconify; focusing it
        # now is a no-op, so the popup would never take focus and clicks
        # inside it would not reach its buttons.
        self.update_idletasks()
        self.focus_force()
        self.hidden = False
