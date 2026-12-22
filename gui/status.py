"""
Status bar module.

Manages the bottom status bar, including the progress bar, PHY interface connection
controls, and status indicators.

@file status.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""


import os
import tkinter as tk
import customtkinter as ctk
from PIL import Image, ImageTk
import phy
import vscp.message
import vscp
import gui
from .common import call_set_scan_widget_state, add_progress_observer
from .popup import CTkFloatingWindow


class StatusFrame(ctk.CTkFrame): # pylint: disable=too-few-public-methods, too-many-ancestors, too-many-instance-attributes
    """
    Frame representing the application status bar.

    Contains controls for connecting/disconnecting hardware interfaces and displays
    scan progress.
    """

    def __init__(self, parent):
        # pylint: disable=line-too-long
        """
        Initialize the StatusFrame.

        Args:
            parent: The parent widget associated with this frame.
        """
        super().__init__(parent)

        elements_fg_color = parent._apply_appearance_mode(ctk.ThemeManager.theme['CTkFrame']['fg_color'])
        current_path = os.path.dirname(os.path.realpath(__file__))
        icon_dir = os.path.join(current_path, 'icons')
        icons = {'on':  (os.path.join(icon_dir, 'on_blue.png'),  os.path.join(icon_dir, 'on_green.png')),
                 'off': (os.path.join(icon_dir, 'off_gray.png'), os.path.join(icon_dir, 'off_red.png')),
                }

        widget_height = 26
        elements_pady = (2, 2)
        elements_height = widget_height - sum(list(elements_pady))

        self.widget = ctk.CTkFrame(parent, corner_radius=0, height=widget_height)
        self.widget.pack(side='top', anchor='s', fill='both', expand=False)

        self.progress = ctk.CTkProgressBar(self.widget, width=250, height=elements_height, border_width=2,
                                           determinate_speed=0.5)
        self.progress.pack(padx=(3, 0), pady=elements_pady, side='left', anchor='nw', fill='y', expand=False)
        self.progress.set(1)
        add_progress_observer(self.update_progress)

        btn_width = 42
        btn_height = elements_height
        btn_set = 0
        self.img_on = ImageTk.PhotoImage(Image.open(icons['on'][btn_set]).resize((btn_width, btn_height)))
        self.img_off = ImageTk.PhotoImage(Image.open(icons['off'][btn_set]).resize((btn_width, btn_height)))
        self.phy_connect_is_on = False
        self.phy_connect = tk.Button(self.widget, background=elements_fg_color, activebackground=elements_fg_color,
                                     bd=0, width=btn_width, height=btn_height, image=self.img_off,
                                     command=self._phy_connect_switch)
        self.phy_connect.pack(padx=2, pady=elements_pady, side='right', anchor='ne', fill='y')

        self.phy_bitrate_var = ctk.StringVar(value=phy.driver.default_bitrate_key)
        self.phy_bitrate = ctk.CTkComboBox(self.widget, width=90, height=elements_height, fg_color=elements_fg_color,
                                           values=list(phy.driver.bitrates.keys()), variable=self.phy_bitrate_var,
                                           state='readonly')
        self.phy_bitrate.pack(padx=2, pady=elements_pady, side='right', anchor='ne', fill='y')

        self.phy_channel_var = ctk.StringVar(value=phy.driver.channel)
        self.phy_channel = ctk.CTkComboBox(self.widget, width=90, height=elements_height, fg_color=elements_fg_color,
                                           values=list(phy.driver.channels.keys()), variable=self.phy_channel_var,
                                           state='readonly')
        self.phy_channel.pack(padx=2, pady=elements_pady, side='right', anchor='ne', fill='y')

        self.phy_interface_var = ctk.StringVar(value=phy.driver.interface)
        self.phy_interface = ctk.CTkComboBox(self.widget, width=90, height=elements_height, fg_color=elements_fg_color,
                                             values=list(phy.driver.interfaces.keys()), variable=self.phy_interface_var,
                                             state='readonly', command=self._phy_interface_selected)
        self.phy_interface.pack(padx=2, pady=elements_pady, side='right', anchor='ne', fill='y')
        self.phy_interface.bind('<Button-3>', lambda event: self._show_search_menu(event, self.dropdown))

        self.dropdown = CTkFloatingWindow(self.widget)
        dropdown_bt_scan = ctk.CTkButton(self.dropdown.frame, border_spacing=2, corner_radius=0,
                                         text="Search for Interfaces", command=self._phy_search_interfaces)
        dropdown_bt_scan.pack(expand=True, fill="x", padx=0, pady=0)

        self._update_available_bitrates(phy.driver.interface)

        if not phy.driver.interfaces:
            self.phy_connect.configure(state='disabled')
        # pylint: enable=line-too-long


    def _phy_channels_configure(self):
        """Update the channel combo box based on the selected interface."""
        self.phy_channel.configure(values=list(phy.driver.channels.keys()))
        self.phy_channel.set(phy.driver.channel)


    def _phy_interface_selected(self, value):
        """
        Callback when a PHY interface is selected.

        Args:
            value: The name of the selected interface.
        """
        phy.driver.find_interface_channels(phy.driver.interfaces[value])
        self._phy_channels_configure()
        self._update_available_bitrates(value)


    def _update_available_bitrates(self, interface_key):
        """
        Update the bitrate combo box values based on the selected interface.

        Filters out unsupported bitrates (e.g., 83.3 kbps for slcan).

        Args:
            interface_key: The key of the selected interface (e.g., 'slcan', 'PCAN').
        """
        # Interface might not be available if not detected/initialized yet.
        if interface_key not in phy.driver.interfaces:
            return

        interface_type = phy.driver.interfaces[interface_key]
        bitrates = list(phy.driver.bitrates.keys())

        # slcan firmware rarely supports 83.3 kbps standard CAN speed.
        if interface_type == 'slcan' and '83.3 kbps' in bitrates:
            bitrates.remove('83.3 kbps')

        self.phy_bitrate.configure(values=bitrates)

        # Reset to default or first available if current selection is invalid
        if self.phy_bitrate.get() not in bitrates:
            if phy.driver.default_bitrate_key in bitrates:
                self.phy_bitrate.set(phy.driver.default_bitrate_key)
            elif bitrates:
                self.phy_bitrate.set(bitrates[0])


    def _phy_search_interfaces(self):
        """Scan for available hardware interfaces and update UI accordingly."""
        phy.driver.find_interfaces()
        if phy.driver.interfaces:
            self.phy_interface.configure(values=list(phy.driver.interfaces.keys()))
            self.phy_interface.set(phy.driver.interface)
            self._phy_interface_selected(phy.driver.interface)
            self.phy_connect.configure(state='normal')


    def _phy_connect_switch(self):
        """
        Toggle the PHY driver connection state (Connect/Disconnect).

        Updates the UI elements and enables/disables scanning depending on state.
        """
        if self.phy_connect_is_on:
            phy.driver.shutdown()
            img = self.img_off
            state = 'enable'
            call_set_scan_widget_state('disabled')
        else:
            channel_data = phy.driver.channels[self.phy_channel.get()]
            phy.driver.configure(interface=phy.driver.interfaces[self.phy_interface.get()],
                                 channel=channel_data['channel'],
                                 bus=channel_data['bus'],
                                 address=channel_data['address'],
                                 bitrate=phy.driver.bitrates[self.phy_bitrate.get()])
            phy.driver.initialize([gui.app.message_dispatcher, vscp.message.feeder])
            img = self.img_on
            state = 'disabled'
            call_set_scan_widget_state('normal')

        self._phy_iface_state(state)
        self.phy_connect.configure(image=img)
        self.phy_connect_is_on = not self.phy_connect_is_on


    def _phy_iface_state(self, state: str):
        """
        Set the interactive state of interface selection widgets.

        Args:
            state: 'enable' or 'disabled'.
        """
        _state = 'readonly' if 'enable' == state.lower() else 'disabled'
        self.phy_bitrate.configure(state=_state)
        self.phy_channel.configure(state=_state)
        self.phy_interface.configure(state=_state)


    def _show_search_menu(self, event, menu):
        """
        Show the interface search context menu.

        Args:
            event: Mouse event triggering the menu.
            menu: The popup menu widget to show.
        """
        try:
            if 'disabled' != self.phy_interface.cget('state'):
                menu.popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()


    def update_progress(self, val):
        """
        Update the progress bar value.

        Args:
            val: Progress value (float between 0.0 and 1.0).
        """
        self.progress.set(val)
