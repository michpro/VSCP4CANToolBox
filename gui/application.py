"""
VSCP Toolbox Application Module.

This module defines the main GUI application class based on customtkinter.
It handles window initialization, layout configuration, loading resources
(icons, fonts), and dispatching incoming VSCP messages to the UI components.

@file application.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

import os
import ctypes
import datetime
import platform
import customtkinter as ctk
from .common import set_app_icon
from .menu import Menu
from .panels import AppFrame
from .status import StatusFrame


class Application(ctk.CTk): # pylint: disable=too-few-public-methods
    """
    Main application class for VSCP ToolBox.

    Inherits from customtkinter.CTk and sets up the main window, styling,
    and child components (Menu, AppFrame, StatusBar).
    """

    def __init__(self):
        """
        Initializes the Application.

        Sets up the window geometry, title, icons, fonts, and platform-specific
        identifiers. Initializes the main UI components.
        """
        super().__init__()
        self.width = 1552
        self.height = 700
        self.version = '0.94'

        current_path = os.path.dirname(os.path.realpath(__file__))
        icon_dir = os.path.join(current_path, 'icons')
        icon_path = os.path.join(icon_dir, 'vscp_logo.ico')
        font_dir = os.path.join(current_path, 'fonts')
        font_path = os.path.join(font_dir, 'UbuntuMono-R.ttf')
        ctk.FontManager.load_font(font_path)

        if platform.system() == 'Windows':
            appid = 'MProVSCPToolBox'
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(appid)

        self._set_appearance_mode('system')

        set_app_icon(self, icon_path)
        self.title('VSCP ToolBox v' + self.version)

        x = int((self.winfo_screenwidth() / 2) - (self.width / 2))
        y = int((0.95 * (self.winfo_screenheight() / 2)) - (self.height / 2))
        self.geometry(f'{self.width}x{self.height}+{x}+{y}')

        self.minsize(width=self.width, height=self.height)
        self.maxsize(width=self.width, height=self.winfo_screenheight() - 80)
        self.resizable(width=False, height=True)

        self.menu = Menu(self)
        self.app = AppFrame(self)
        self.status_bar = StatusFrame(self)

        # Quiet mode: buffer rows instead of touching Tk; RX timestamps
        # preserved, so the flush keeps true bus timing.
        self._quiet_rows: list | None = None
        self._quiet_suspended_observers: list = []


    def set_quiet_mode(self, quiet: bool) -> None:
        """Buffers incoming rows while True; flushes and resumes on False.

        Observers stay suspended during buffering: per-frame evaluation
        cannot trigger meaningfully on bootloader traffic.

        Args:
            quiet: True to start buffering, False to flush + resume.
        """
        if True is quiet:
            if self._quiet_rows is None:
                self._quiet_rows = []
                observers_holder = getattr(self.app.right, 'messages', None)
                if observers_holder is not None:
                    self._quiet_suspended_observers = list(
                        getattr(observers_holder, '_message_insert_observers', []))
                    observers_holder._message_insert_observers.clear()  # pylint: disable=protected-access
        else:
            if self._quiet_rows is not None:
                rows, self._quiet_rows = self._quiet_rows, None
                observers_holder = getattr(self.app.right, 'messages', None)
                if observers_holder is not None:
                    observers_holder._message_insert_observers.extend(  # pylint: disable=protected-access
                        self._quiet_suspended_observers)
                self._quiet_suspended_observers = []
                # Single relayout; skip per-row filter checks (all hidden).
                if rows:
                    self.app.right.messages.insert(rows, apply_filter=False)


    def message_dispatcher(self, msg: dict) -> None:
        """Formats a VSCP message; buffers it in quiet mode.

        Args:
            msg: The VSCP message dictionary.
        """
        rows = self._prepare_data_to_show(msg)
        if self._quiet_rows is not None:
            self._quiet_rows.extend(rows)
        else:
            self.app.right.messages.insert(rows)


    def _prepare_data_to_show(self, msg) -> list:
        """Formats a VSCP message as a treeview row dict.

        Columns: timestamp, dir, node ID (hardcoded in arrows),
        priority, class, type, hex data (or '' when dataLen is 0).

        Args:
            msg: VSCP message dict (timestamp, dir, nickName,
                isHardCoded, priority/class/type names, data, dataLen).

        Returns:
            list: Row dicts with 'values' columns for the UI component.
        """
        node_id = f"0x{msg['nickName']:02X}"
        if msg['isHardCoded'] is True:
            node_id = '►' + node_id + '◄'
        data = [{'values': [
                            str(datetime.datetime.fromtimestamp(msg['timestamp']).time()),
                            msg['dir'],
                            node_id,
                            msg['priority']['name'],
                            msg['class']['name'],
                            msg['type']['name'],
                            ' '.join(f'0x{val:02X}' for val in msg['data']) if 0 != msg['dataLen'] else '' # pylint: disable=line-too-long
                          ]
               }]
        return data


app = Application()
