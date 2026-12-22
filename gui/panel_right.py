"""
Right panel module for the VSCP application.

This module handles the right-side panel of the GUI, which primarily consists
of the VSCP message logger (treeview) and the detailed event information display.

@file panel_right.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""


import os
import csv
from typing import Any, cast
import customtkinter as ctk
import tk_async_execute as tae
from CTkMessagebox import CTkMessagebox
import vscp
from vscp import dictionary
from .treeview import CTkTreeview
from .common import add_event_info_handle, event_info_handle, neighbours_handle,    \
                    add_filter_blocking_observer, is_auto_discovery_enabled
from .popup import CTkFloatingWindow
from .message_filters import MessageFilters
from .message_actions import MessageActions
from gui.discovery import classify_rows
from gui.stale_sweep import sweep_step


class Messages(ctk.CTkFrame): # pylint: disable=too-many-ancestors
    """
    Widget displaying VSCP messages in a treeview.

    Provides a log view of incoming/outgoing messages with columns for timestamp,
    direction, node ID, priority, class, type, and data. Includes a context menu
    for clearing items or saving the log to a CSV file.
    """

    def __init__(self, parent):
        # pylint: disable=line-too-long
        """
        Initialize the Messages widget.

        Args:
            parent: The parent widget associated with this frame.
        """
        super().__init__(parent)

        # Set to track nodes that are currently being discovered to prevent redundant async calls
        self._discovery_pending = set()

        # Observers for newly inserted message rows
        self._message_insert_observers = []

        # Header structure: (id, text, width, minwidth, anchor, cell_anchor)
        header = [('', '', 0, 0, 'center', 'w'),
                  ('timestamp', 'Time', 105, 105, 'center', 'w'),
                  ('dir', 'DIR', 25, 25, 'center', 'center'),
                  ('id', 'NodeID', 65, 65, 'center', 'center'),
                  ('priority', 'Priority', 80, 80, 'center', 'center'),
                  ('class', 'VSCP Class', 205, 205, 'center', 'w'),
                  ('type', 'VSCP Type', 290, 290, 'center', 'w'),
                  ('data', 'Data', 280, 280, 'center', 'w')
                 ]
        self.widget = ctk.CTkFrame(parent, fg_color='transparent')
        self.widget.pack(padx=(0, 4), pady=4, fill='both', expand=True)
        # Trailing window: the widget renders recent rows, the Python
        # store keeps everything for save/filter.
        self.messages = CTkTreeview(self.widget, header, xscroll=False, window_size=5000)
        self.messages.pack(padx=2, pady=2, fill='both', expand=True)
        self.messages.treeview.bind('<Double-Button-1>', self.item_deselect)
        self.messages.treeview.bind('<Button-3>', lambda event: self._show_menu(event, self.dropdown))
        self.messages.treeview.bind('<<TreeviewSelect>>', self._parse_msg_data)
        self.dropdown = CTkFloatingWindow(self.widget)
        self.dropdown_bt_clear_all = ctk.CTkButton(self.dropdown.frame, border_spacing=0, corner_radius=0,
                                                   text="Clear all items", command=self._clear_all_items)
        self.dropdown_bt_clear_all.pack(expand=True, fill="x", padx=0, pady=0)
        self.dropdown_bt_clear_selected = ctk.CTkButton(self.dropdown.frame, border_spacing=0, corner_radius=0,
                                                        text="Clear selected items", command=self._clear_selected_items)
        self.dropdown_bt_clear_selected.pack(expand=True, fill="x", padx=0, pady=0)
        self.dropdown_bt_save_log = ctk.CTkButton(self.dropdown.frame, border_spacing=0, corner_radius=0,
                                                  text="Save log to file", command=self._save_log)
        self.dropdown_bt_save_log.pack(expand=True, fill="x", padx=0, pady=0)
        self.dropdown_bt_load_log = ctk.CTkButton(self.dropdown.frame, border_spacing=0, corner_radius=0,
                                                  text="Load log from file", command=self._load_log)
        self.dropdown_bt_load_log.pack(expand=True, fill="x", padx=0, pady=0)
        vscp.add_node_id_observer(self.update_node_id)
        # First sweep starts after one interval; each cycle re-arms itself.
        from gui import app_settings as _settings
        self.after(int(_settings.get_sweep_interval_s() * 1000),
                   self._sweep_stale_nodes)
        # pylint: enable=line-too-long


    def add_message_insert_observer(self, callback):
        """Add callback to be executed when a new message is inserted.

        Args:
            callback: Callable receiving no arguments; ignored if not callable.
        """
        if callable(callback):
            self._message_insert_observers.append(callback)


    def _parse_msg_data(self, _):
        """
        Callback triggered when a treeview row is selected.

        Extracts data from the selected row and sends it to the event info
        handler for decoding and display.

        Args:
            _: Tk selection event (unused; reads the current selection).
        """
        values = []
        selected_rows = self.messages.treeview.selection()
        if 1 == len(selected_rows):
            values = self.messages.treeview.item(selected_rows[0])['values']
        handle = event_info_handle()
        if hasattr(handle, 'display'):
            cast(Any, handle).display(values)


    def insert(self, row_data, apply_filter=True):
        """
        Insert new message rows into the treeview.

        Args:
            row_data: A list of values representing the message data to display.
                      Each item in row_data is a dict with 'values' key containing:
                      [timestamp, dir, id, priority, class, type, data]
            apply_filter: Forwarded to insert_items; False skips per-row
                      filter evaluation (bulk flush paths that hide
                      everything anyway). Default True (unchanged behavior).
        """
        self.messages.insert_items(row_data, apply_filter=apply_filter)

        # Notify observers about new messages (e.g. Action triggers)
        for item in row_data:
            values = item.get('values', [])
            for observer in self._message_insert_observers:
                observer(values)

        # Auto-discovery logic
        if is_auto_discovery_enabled(): # pylint: disable=too-many-nested-blocks
            controller_id = vscp.get_this_node_nickname()
            known = {node.get('id') for node in vscp.get_nodes()}
            actions = classify_rows(row_data, controller_id, known,
                                    self._discovery_pending)
            for action in actions:
                if 'touch' == action.kind:
                    try:
                        vscp.touch_node(action.node_id)
                    except AttributeError:
                        pass  # package without sweep API (mixed versions)
                elif 'discover' == action.kind:
                    # Delayed 200 ms so the feeder flushes pending
                    # responses before discovery takes the bus.
                    self.after(200, self._start_async_discovery,
                               action.node_id)


    def _start_async_discovery(self, node_id):
        """
        Helper to start the async discovery task.

        Called by self.after() to break the synchronous execution chain.

        Args:
            node_id: Nickname of the node that just appeared on the bus.
        """
        tae.async_execute(self._auto_discover_node(node_id), visible=False)


    async def _auto_discover_node(self, node_id: int):
        """
        Asynchronously fetches info for a new node and updates the list.

        Only adds the node if valid GUID and MDF are retrieved.

        Args:
            node_id: The ID of the node to discover.
        """
        try:
            # Attempt to fetch full node info
            try:
                info = await vscp.get_node_info(node_id)
            except Exception: # pylint: disable=broad-exception-caught
                info = None

            # Verify that info was retrieved AND contains required fields.
            if info is not None and 'guid' in info and 'mdf' in info:
                # Sanitize structure fields
                if 'id' not in info:
                    info['id'] = node_id
                if 'isHardCoded' not in info:
                    info['isHardCoded'] = False

                # Format GUID as hex string if necessary
                if isinstance(info['guid'], list):
                    guid_str = ":".join(f"{x:02X}" for x in info['guid'])
                    info['guid'] = {'str': guid_str, 'raw': info['guid']}

                # Ensure GUID format is strictly correct
                if not isinstance(info['guid'], dict) or 'str' not in info['guid']:
                    return

                # Update the node list
                if not vscp.is_node_on_list(node_id):
                    # Use the specific function to add the node to the internal list in tools.py
                    vscp.append_node(info)

                    # Sort the list to ensure order
                    nodes_list = vscp.get_nodes()
                    if isinstance(nodes_list, list):
                        nodes_list.sort(key=lambda x: x['id'])

                    # Trigger GUI update on main thread
                    self.after(0, self._trigger_neighbours_reload)
            else:
                # Incomplete data or failure; do not add to list.
                # Node will be retried on next heartbeat.
                pass

        except Exception as e: # pylint: disable=broad-exception-caught
            print(f"Auto-discovery error: {e}")
        finally:
            if node_id in self._discovery_pending:
                self._discovery_pending.remove(node_id)


    def _trigger_neighbours_reload(self):
        """Helper to call reload_data on the main GUI thread."""
        handle = neighbours_handle()
        if hasattr(handle, 'reload_data'):
            cast(Any, handle).reload_data()


    def _sweep_stale_nodes(self):
        """Marks silent nodes suspect, removes them on the next sweep.

        A heartbeat between sweeps clears the flag. Disabled when the
        timeout is 0 or auto-discovery is off.
        """
        from gui import app_settings as _settings
        interval = _settings.get_sweep_interval_s()
        try:
            import time as _time
            timeout = _settings.get_stale_timeout_s()
            if 0.0 < timeout and is_auto_discovery_enabled():
                now = _time.monotonic()
                handle = neighbours_handle()
                if handle is not None:
                    suspect = getattr(handle, '_suspect_ids', None)
                    if suspect is None:
                        suspect = set()
                        handle._suspect_ids = suspect  # pylint: disable=protected-access
                    remove, new_suspect, changed = sweep_step(
                        list(vscp.get_nodes()), suspect, now, timeout)
                    for nid in remove:
                        vscp.remove_node(nid)
                    handle._suspect_ids = new_suspect  # pylint: disable=protected-access
                    if changed:
                        self._trigger_neighbours_reload()
        except Exception:  # noqa: BLE001 — sweeper must never break the UI
            pass
        self.after(int(interval * 1000), self._sweep_stale_nodes)


    def update_node_id(self, old_id: int, new_id: int):
        """
        Update the displayed NodeID in the message list.

        Updates both the rendered window and the backing store (windowing
        mode), so a later save/export or filter query sees the new ID on
        rows that already scrolled out of the widget.

        Args:
            old_id: The old Node ID.
            new_id: The new Node ID.
        """
        old_id_str = f"0x{old_id:02X}"
        new_id_str = f"0x{new_id:02X}"
        for item in self.messages.treeview.get_children():
            values = list(self.messages.treeview.item(item, 'values'))
            if len(values) > 2 and values[2] == old_id_str:
                values[2] = new_id_str
                self.messages.treeview.item(item, values=values)
        store = getattr(self.messages, '_store', None)
        if store:
            for row in store:
                values = row.get('values', [])
                if len(values) > 2 and values[2] == old_id_str:
                    values[2] = new_id_str


    def item_deselect(self, event):
        """
        Handle double-click events to deselect a row.

        Args:
            event: The mouse event triggering the action.
        """
        selected_rows = self.messages.treeview.selection()
        row_clicked = self.messages.treeview.identify('row', event.x, event.y)
        index = selected_rows.index(row_clicked) if row_clicked in selected_rows else -1
        if -1 < index:
            self.messages.treeview.selection_remove(selected_rows[index])


    def _clear_all_items(self):
        """Clear all messages from the log (widget and store)."""
        self.dropdown.hide()
        self.messages.delete_all_items()


    def _clear_selected_items(self):
        """Deletes only the selected messages."""
        self.dropdown.hide()
        selected_rows = self.messages.treeview.selection()
        for row in selected_rows:
            self.messages.treeview.delete(row)


    def _save_log(self):
        """Exports the full row store (not just the rendered window) to CSV.

        Column layout matches the treeview so the file reloads via _load_log.
        """
        self.dropdown.hide()
        filetypes = [('CSV Log File', '*.csv')]
        fname = ctk.filedialog.asksaveasfilename(confirmoverwrite=True, initialfile='vscp_log',
                                                 filetypes=filetypes, defaultextension='.csv')
        if fname:
            with open(fname, "w", newline='', encoding='UTF-8') as log_file:
                csvwriter = csv.writer(log_file, delimiter=',')
                for row in self.messages.store_rows():
                    csvwriter.writerow(row['values'])
        else:
            CTkMessagebox(title='Error', message='No Log file name !!!', icon='cancel')

    def _load_log(self):
        """Loads a saved CSV, replacing the store; live rows append on top."""
        self.dropdown.hide()
        filetypes = [('CSV Log File', '*.csv')]
        fname = ctk.filedialog.askopenfilename(title='Load message log',
                                               filetypes=filetypes)
        if not fname:
            return
        try:
            with open(fname, newline='', encoding='utf-8') as log_file:
                rows = [{'values': list(row)} for row in csv.reader(log_file, delimiter=',')
                        if row]
        except OSError:
            CTkMessagebox(title='Error', message='Cannot read log file !!!', icon='cancel')
            return
        self.messages.load_rows(rows)


    def _show_menu(self, event, menu):
        """
        Display the context menu (Clear/Save) at the mouse position.

        Enables or disables menu items based on whether there are items
        in the list or items selected.

        Args:
            event: The mouse event.
            menu: The menu widget to display.
        """
        try:
            state = 'normal' if 0 != len(self.messages.treeview.get_children()) else 'disabled'
            self.dropdown_bt_clear_all.configure(state=state)
            self.dropdown_bt_save_log.configure(state=state)
            state = 'normal' if 0 != len(self.messages.treeview.selection()) else 'disabled'
            self.dropdown_bt_clear_selected.configure(state=state)
            menu.popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()


class EventInfo(ctk.CTkFrame): # pylint: disable=too-few-public-methods, too-many-ancestors
    """
    Widget for displaying detailed information about a selected VSCP event.

    It parses raw event data using the VSCP dictionary and displays it in a
    text box.
    """

    def __init__(self, parent):
        # pylint: disable=line-too-long
        """
        Initialize the EventInfo widget.

        Args:
            parent: The parent widget associated with this frame.
        """
        self.parent = parent
        super().__init__(self.parent)

        font = ctk.CTkFont(family='Ubuntu Mono', size=16)
        temp_fg_color = tuple(self._fg_color) if isinstance(self._fg_color, list) else self._fg_color
        # Overlay: no layout space, blends with the textbox background.
        self._unit_bar = ctk.CTkFrame(self.parent, fg_color=temp_fg_color)
        self._unit_label = ctk.CTkLabel(self._unit_bar, text='Unit:')
        self._unit_label.pack(side='left', padx=(0, 5))
        self._unit_combo = ctk.CTkComboBox(self._unit_bar, values=[], width=110,
                                          state='readonly',
                                          fg_color=temp_fg_color,
                                          bg_color=temp_fg_color,
                                          command=self._on_unit_selected)
        self._unit_combo.pack(side='left')
        self._last_data = []
        self._unit_ids = []
        self.event_info_box = ctk.CTkTextbox(self.parent, font=font, border_spacing=1, width=480, fg_color=temp_fg_color)
        self.event_info_box.pack(padx=(5, 5), pady=(5, 5), side='top', anchor='nw', fill='both', expand=True)
        self.event_info_box.bind("<Button-1>", lambda e: 'break')
        self.event_info_box.configure(state='disabled')
        # pylint: enable=line-too-long


    def _unit_options(self, class_id: int, type_id: int) -> list:
        """Return [(unit_id, symbol)] of convertible units for (class, type).

        Args:
            class_id: VSCP class id (class 65 is mapped to class 10 keys).
            type_id: VSCP type id.

        Returns:
            list: Sorted (unit_id, symbol) pairs; [] when the table is missing.
        """
        try:
            from vscp import units as units_mod
        except ImportError:  # pragma: no cover - missing generated table
            return []
        # Class 65 mirrors class-10 numbering; the table has class-10 keys.
        lookup = (10, type_id) if 65 == class_id else (class_id, type_id)
        out = []
        for (c, t, u), info in units_mod.UNITS.items():
            if (c, t) == lookup and info.get('convertible'):
                symbol = info.get('symbol') or info.get('name')
                out.append((u, '%s' % symbol))
        return sorted(out, key=lambda item: item[0])


    def _on_unit_selected(self, _choice) -> None:
        """Re-renders the last event in the combo-box unit.

        Args:
            _choice: Selected combo text (unused; read back from the widget).
        """
        if not self._last_data or not self._unit_ids:
            return
        label = self._unit_combo.get()
        match = [u for (u, text) in self._unit_ids if text == label]
        display_unit = match[0] if match else None
        self._render(self._last_data, display_unit)


    def _render(self, data: list, display_unit: int = None) -> None:
        """Decodes raw fields; converts measurements to display_unit.

        Args:
            data: Row values [timestamp, dir, id, prio, class, type, data_str].
            display_unit: Target unit id for measurements (None = native).
        """
        self.event_info_box.configure(state='normal')
        self.event_info_box.delete('1.0', 'end')
        if 0 != len(data):
            descr_len = 18
            class_id = dictionary.class_id(data[4])
            type_id = dictionary.type_id(class_id, data[5])
            dlc = [int(val, 0) for val in data[6].split()]
            info = dictionary.parse_data(class_id, type_id, dlc,
                                         display_unit=display_unit)
            val = ''
            for idx, item in enumerate(info):
                if 0 == idx:
                    val += item[0] + (os.linesep * 2)
                else:
                    # No padding: the floating unit combo sits over the
                    # blank line / first data row's empty right side
                    # (values are short and left-aligned), so nothing
                    # needs shifting.
                    val += item[0].ljust(descr_len)[:descr_len]
                    val += item[1] + os.linesep
            self.event_info_box.insert('end', val)
        self.event_info_box.configure(state='disabled')


    def display(self, data: list) -> None:
        # pylint: disable=line-too-long
        """Decodes the event; overlays a unit selector for measurements.

        Args:
            data: Raw message fields (timestamp, dir, id, priority, class, type, data).
        """
        # pylint: enable=line-too-long
        self._last_data = list(data) if data else []
        self._unit_ids = []
        display_unit = None
        if 0 != len(data):
            try:
                class_id = dictionary.class_id(data[4])
                type_id = dictionary.type_id(class_id, data[5])
                self._unit_ids = self._unit_options(class_id, type_id)
            except (ValueError, KeyError, IndexError):
                self._unit_ids = []
        if self._unit_ids:
            # Below the header line, clear of the scrollbar.
            self._unit_combo.configure(values=[text for (_, text) in self._unit_ids])
            self._unit_combo.set(self._unit_ids[0][1])
            display_unit = self._unit_ids[0][0]
            self._unit_bar.place(relx=1.0, rely=0.055, anchor='ne',
                                 x=-24, y=2)
            self._unit_bar.lift()
        else:
            self._unit_bar.place_forget()
        self._render(self._last_data, display_unit)


class RightPanel(ctk.CTkFrame): # pylint: disable=too-few-public-methods, too-many-ancestors, too-many-instance-attributes
    """
    Main container for the right panel of the application.

    Holds the Messages widget (the log list), the EventInfo widget (the detail view),
    the MessageFilters widget, and the MessageActions widget.
    """

    def __init__(self, parent):
        """
        Initialize the RightPanel.

        Args:
            parent: The parent widget associated with this frame.
        """
        self.parent = parent
        super().__init__(self.parent)

        self.widget = ctk.CTkFrame(self.parent, corner_radius=0)
        self.widget.pack(fill='both', expand=True)

        self.messages = Messages(self.widget)

        self.bottom_container = ctk.CTkFrame(self.widget, height=150, fg_color="transparent")
        self.bottom_container.pack_propagate(False)
        self.bottom_container.pack(side='top', fill='x', expand=False, padx=(2, 5), pady=(0, 10))

        self.info_panel = ctk.CTkFrame(self.bottom_container)
        self.info_panel.pack(side='left', fill='both', expand=True, padx=0)

        self.tools_panel = ctk.CTkFrame(self.bottom_container)
        self.tools_panel.pack(side='left', fill='both', expand=True, padx=(5, 0))

        self.info = EventInfo(self.info_panel)
        add_event_info_handle(self.info)

        # Filter window: built once, shown on demand (starts hidden).
        self.filters_window = MessageFilters(self, self.messages.messages)
        self._filters_active = False

        # Actions window: also owns the reactive engine, so it must exist
        # before incoming rows are dispatched to it.
        self.actions_window = MessageActions(self)

        # Register actions engine to process incoming messages for reactive triggers
        self.messages.add_message_insert_observer(self.actions_window.process_incoming_message)

        # Register callback to handle filter blocking requests from other modules
        add_filter_blocking_observer(self._handle_filter_blocking)

        # pylint: disable=line-too-long
        # --- Filters Row ---
        filter_frame = ctk.CTkFrame(self.tools_panel, fg_color="transparent")
        filter_frame.pack(side="top", fill="x", pady=(5, 0))

        ctk.CTkLabel(filter_frame, text="Filters:", anchor="w", width=55).pack(side="left", padx=(15, 5))
        ctk.CTkButton(filter_frame, text="Configure", width=120, command=self.filters_window.deiconify).pack(side="left", padx=0)
        ctk.CTkButton(filter_frame, text="Apply", width=120, command=self._apply_filters, fg_color="green").pack(side="left", padx=(3, 0))
        ctk.CTkButton(filter_frame, text="Clear", width=120, command=self._clear_filters, fg_color="gray").pack(side="left", padx=(3, 0))
        ctk.CTkButton(filter_frame, text="Hide All", width=120, command=self.filters_window.block_all, fg_color="#C0392B").pack(side="left", padx=(3, 0))

        # --- Actions Row ---
        action_frame = ctk.CTkFrame(self.tools_panel, fg_color="transparent")
        action_frame.pack(side="top", fill="x", pady=(8, 0))

        ctk.CTkLabel(action_frame, text="Actions:", anchor="w", width=55).pack(side="left", padx=(15, 5))
        ctk.CTkButton(action_frame, text="Configure & Run", width=243, command=self.actions_window.deiconify).pack(side="left", padx=0)
        # pylint: enable=line-too-long


    def _apply_filters(self):
        """Apply filters and update state tracking."""
        self._filters_active = True
        self.filters_window.apply_filter()


    def _clear_filters(self):
        """Clear filters and update state tracking."""
        self._filters_active = False
        self.filters_window.clear_filter()


    def _handle_filter_blocking(self, block: bool):
        """
        Callback to handle filter blocking requests from external modules.

        Args:
            block: True to block all messages (Hide All), False to restore filters.
        """
        if block:
            self.filters_window.block_all()
        else:
            # Suspend geometry management (pack_forget) to prevent row-by-row rendering
            # which causes visual lag ("slow unfolding") when restoring many items.
            self.messages.widget.pack_forget()

            try:
                # Only re-apply filters if they were active before blocking
                if self._filters_active:
                    self.filters_window.apply_filter()
                else:
                    self.filters_window.clear_filter()
            finally:
                # Restore geometry
                # IMPORTANT: Use 'before' to ensure it's placed above the bottom container,
                # otherwise it will be appended to the bottom of the parent frame.
                self.messages.widget.pack(padx=(0, 4), pady=4, fill='both',
                                          expand=True, before=self.bottom_container)
