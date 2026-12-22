"""
Shared base class for Node Configuration tabs (Registers, Remote Variables).

This module provides the `ConfigTabBase` class that owns everything the
configuration tabs do identically: treeview + info panel + popup menu
skeleton, cell-editing plumbing, chunked (max 4 registers/message) bus
transport with progress, and the post-write device-restart offer.

Subclasses provide only their domain logic:
- row keys and tree layout (`_iter_child_ids`, `_key_for_row`),
- value decoding and edit validation (`decode_display`, `validate_edit`),
- write payload construction (`pending_payloads`),
- detail panel rows and dynamic widgets (`info_rows`, `create_dynamic_widgets`).

Bus access always goes through the shared helpers `read_span` /
`write_span` so chunking, probing and progress stay in one place.

@file tab_base.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
# pylint: disable=too-many-lines


import customtkinter as ctk
import tk_async_execute as tae
from CTkMessagebox import CTkMessagebox
import vscp
from gui.common import update_progress
from gui.valuelist import valuelist_items
from .info_widget import ScrollableInfoTable
from .treeview import CTkTreeview
from .tooltip import ToolTip
from .popup import CTkFloatingWindow


class ConfigTabBase(ctk.CTkFrame): # pylint: disable=too-many-instance-attributes, too-many-ancestors
    """
    Shared scaffold for a Node Configuration tab.

    Builds the treeview, context menu, info panel and dynamic-widget frame.
    Subclasses fill them via the hook methods below.
    """

    # Subclasses override these texts.
    TAB_TITLE = 'Items'
    BTN_READ_ALL = 'Read all'
    BTN_READ_SELECTED = 'Read selected'
    BTN_WRITE_SELECTED = 'Write selected'
    BTN_WRITE_ALL = 'Write all'
    RESTART_QUESTION = 'Items written. Restart the panel so it reloads the new configuration?\n(nickname is kept, no rescan needed)'
    # Table widget class (DM uses the wrapping canvas grid for variable
    # row heights; other tabs keep the shared ttk treeview).
    TABLE_WIDGET = None
    # When True the info panel shrinks to content height after each
    # update (DM shows 1-2 Location rows; a bare canvas would claim
    # ~265 px and leave an empty block above the editor).
    INFO_FIT_CONTENT = False

    def __init__(self, parent, node_id: int, header: list, col1_width: int = 110):
        """
        Initializes the shared tab scaffold.

        Args:
            parent: The parent widget (tab).
            node_id: The ID of the node to read from.
            header: CTkTreeview header definition.
            col1_width: Width of the info-table label column.
        """
        self.parent = parent
        self.node_id = node_id
        self.selected_row_id = ''
        super().__init__(self.parent)

        self.widget = ctk.CTkFrame(parent, fg_color='transparent')
        self.widget.pack(padx=0, pady=0, side='top', anchor='nw', fill='both', expand=True)

        table_cls = self.TABLE_WIDGET or CTkTreeview
        self.items = table_cls(self.widget, header, xscroll=False)
        self.items.pack(side='left', padx=0, pady=0, fill='both', expand=True)

        self.items.enable_cell_editing(columns=['value'],
                                       edit_callback=self._on_cell_edit,
                                       permission_callback=self._can_edit_cell,
                                       input_validation=self._validate_input,
                                       format_callback=self._format_input)

        self.items.treeview.bind('<<TreeviewSelect>>', self._update_info)
        self.items.treeview.bind('<Button-3>', lambda event: self._show_menu(event, self.dropdown))
        self.items.treeview.bind('<Button-1>', self._on_treeview_click)

        # --- Context Menu (Popup) ---
        # Using self.widget.winfo_toplevel() as master to ensure correct parenting on the Toplevel window
        self.dropdown = CTkFloatingWindow(self.widget.winfo_toplevel(), width=220)

        self.dropdown_bt_read_all = ctk.CTkButton(self.dropdown.frame, border_spacing=0, corner_radius=0,
                                                  text=self.BTN_READ_ALL, command=self._bt_read_all)
        self.dropdown_bt_read_all.pack(expand=True, fill="x", padx=0, pady=0)

        self.dropdown_bt_read_selected = ctk.CTkButton(self.dropdown.frame, border_spacing=0, corner_radius=0,
                                                       text=self.BTN_READ_SELECTED, command=self._bt_read_selected)
        self.dropdown_bt_read_selected.pack(expand=True, fill="x", padx=0, pady=0)

        self.dropdown_bt_write_selected = ctk.CTkButton(self.dropdown.frame, border_spacing=0, corner_radius=0,
                                                        text=self.BTN_WRITE_SELECTED, command=self._bt_write_selected)
        self.dropdown_bt_write_selected.pack(expand=True, fill="x", padx=0, pady=0)

        self.dropdown_bt_write_all = ctk.CTkButton(self.dropdown.frame, border_spacing=0, corner_radius=0,
                                                   text=self.BTN_WRITE_ALL, command=self._bt_write_all)
        self.dropdown_bt_write_all.pack(expand=True, fill="x", padx=0, pady=0)
        # ----------------------------

        # --- Info Panel ---
        temp_fg_color = tuple(self._fg_color) if isinstance(self._fg_color, list) else self._fg_color
        self.container_bg_color = temp_fg_color  # Store for dynamic widgets background inheritance

        self.info_container = ctk.CTkFrame(self.widget, width=350, fg_color=temp_fg_color)
        self.info_container.pack(padx=(5, 0), pady=0, side='right', anchor='ne', fill='y', expand=False)
        self.info_container.grid_propagate(False)

        # Use Grid layout for info_container to handle dynamic resizing properly
        self.info_container.grid_columnconfigure(0, weight=1)
        self.info_container.grid_rowconfigure(0, weight=1) # Row 0: Item Info (expands)
        self.info_container.grid_rowconfigure(1, weight=0) # Row 1: Dynamic Widgets (shrinks)

        self.info_table = ScrollableInfoTable(
            self.info_container,
            data={},
            col1_width=col1_width,
            font_size=11,
            fg_color=temp_fg_color
        )
        self.info_table.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)

        self.dynamic_frame = ctk.CTkFrame(self.info_container, fg_color="transparent")


    # ------------------------------------------------------------------
    # Hooks for subclasses (row model)
    # ------------------------------------------------------------------

    def _iter_child_ids(self):
        """
        Collect (row_id, key) for every data row (skips page-group nodes).

        Returns:
            list: (row_id, key) tuples for rows that have a parent.
        """
        result = []
        for page_item in self.items.treeview.get_children():
            for row_id in (page_item, *self.items.treeview.get_children(page_item)):
                if self.items.treeview.parent(row_id):
                    result.append((row_id, self._key_for_row(row_id)))
        return result


    def _key_for_row(self, row_id: str) -> str:
        """
        Resolve a treeview row to its model key.

        Args:
            row_id: Treeview row id.

        Returns:
            str: Model key or '' when the row cannot be resolved.
        """
        raise NotImplementedError


    def _find_row_id(self, key: str):
        """
        Find the treeview row id for a model key.

        Args:
            key: Model key.

        Returns:
            Row id or None when not found.
        """
        result = None
        for row_id, row_key in self._iter_child_ids():
            if row_key == key:
                result = row_id
                break
        return result


    def _can_edit_key(self, key: str) -> bool:
        """
        Whether the Value cell of the given model key is editable.

        Args:
            key: Model key.

        Returns:
            bool: True when the row allows editing.
        """
        raise NotImplementedError


    def _is_modified(self, key: str) -> bool:
        """
        Whether the given model key has unsynced edits.

        Args:
            key: Model key.

        Returns:
            bool: True when pending write.
        """
        raise NotImplementedError


    def _any_modified(self) -> bool:
        """
        Whether any row has unsynced edits.

        Returns:
            bool: True when at least one pending write exists.
        """
        raise NotImplementedError


    # ------------------------------------------------------------------
    # Hooks for subclasses (values and transport)
    # ------------------------------------------------------------------

    def decode_display(self, key: str, raw_bytes: bytes) -> str:
        """
        Decode raw bus bytes to the display string for a model key.

        Args:
            key: Model key.
            raw_bytes: Bytes read from the device (MSB first).

        Returns:
            str: Display string ('' when undecodable).
        """
        raise NotImplementedError


    def pending_keys(self, selected_only: bool) -> list:
        """
        Model keys to include in a write pass.

        Args:
            selected_only: When True, only selected rows.

        Returns:
            list: Model keys in write order.
        """
        raise NotImplementedError


    def read_span_for(self, key: str) -> tuple | None:
        """
        Bus span to read for a model key.

        Args:
            key: Model key.

        Returns:
            tuple | None: (page, offset, length) or None to skip.
        """
        raise NotImplementedError


    def write_payload_for(self, key: str) -> tuple | None:
        """
        Bus payload to write for a model key.

        Args:
            key: Model key.

        Returns:
            tuple | None: (page, offset, bytes) or None to skip.
        """
        raise NotImplementedError


    def apply_read(self, key: str, raw_bytes: bytes):
        """
        Store verified read bytes in the model and refresh the row.

        Args:
            key: Model key.
            raw_bytes: Bytes read from the device.
        """
        raise NotImplementedError


    def apply_write(self, key: str, returned_bytes: bytes):
        """
        Store write-verified bytes in the model and refresh the row.

        Args:
            key: Model key.
            returned_bytes: Read-back bytes from the write call.
        """
        raise NotImplementedError


    # ------------------------------------------------------------------
    # Hooks for subclasses (info panel and editing)
    # ------------------------------------------------------------------

    def info_header(self, key: str) -> str:
        """
        HTML header for the info panel of a model key.

        Args:
            key: Model key.

        Returns:
            str: HTML header string.
        """
        raise NotImplementedError


    def info_rows(self, key: str) -> list:
        """
        Key/value rows for the info panel of a model key.

        Args:
            key: Model key.

        Returns:
            list: [(label_html, value_str), ...] rows.
        """
        raise NotImplementedError


    def info_footer(self, key: str) -> str:
        """
        Footer text for the info panel of a model key.

        Args:
            key: Model key.

        Returns:
            str: Description/footer string.
        """
        raise NotImplementedError


    def create_dynamic_widgets(self, key: str):
        """
        Build dynamic widgets (ComboBox/CheckBoxes) for a model key.

        Args:
            key: Model key.
        """
        raise NotImplementedError


    def validate_keystroke(self, key: str, input_str: str) -> bool:
        """
        Keystroke validation for inline cell editing.

        Args:
            key: Model key.
            input_str: Current entry text.

        Returns:
            bool: True when the keystroke is allowed.
        """
        raise NotImplementedError


    def format_keystroke(self, text: str) -> str:
        """
        Dynamic entry formatting on key release.

        Args:
            text: Current entry text.

        Returns:
            str: Formatted text.
        """
        return text


    def commit_edit(self, key: str, new_text: str, row_id: str):
        """
        Validate and commit an inline edit.

        Args:
            key: Model key.
            new_text: Entered text.
            row_id: Treeview row id being edited.

        Returns:
            str | bool: Display string to store, or False to reject.
        """
        raise NotImplementedError


    # ------------------------------------------------------------------
    # Shared transport: chunked (max 4 registers/message) bus access
    # ------------------------------------------------------------------

    async def read_span(self, page: int, offset: int, length: int) -> list | None:
        """
        Read a consecutive register span from the bus.

        Args:
            page: Register page (negative = standard regs page 0).
            offset: Start register address.
            length: Number of registers to read.

        Returns:
            list | None: Bytes read, or None on failure.
        """
        vscp_page = 0 if 0 > page else page
        collected: list = []
        remaining = length
        cursor = offset
        while 0 < remaining:
            count = min(remaining, 4)
            values = await vscp.extended_page_read_register(self.node_id, vscp_page, cursor, count)
            if not values or len(values) < count:
                return None
            collected.extend(values[:count])
            cursor += count
            remaining -= count
        return collected


    async def write_span(self, page: int, offset: int, payload: bytes | list) -> list | None:
        """
        Write consecutive registers and return the verified read-back.

        Args:
            page: Register page (negative = standard regs page 0).
            offset: Start register address.
            payload: Bytes to write.

        Returns:
            list | None: Read-back bytes, or None on failure.
        """
        vscp_page = 0 if 0 > page else page
        raw = list(payload)
        returned_all: list = []
        cursor = offset
        for chunk_start in range(0, len(raw), 4):
            chunk = raw[chunk_start:chunk_start + 4]
            returned = await vscp.extended_page_write_register(self.node_id, vscp_page, cursor, chunk)
            if not returned or len(returned) < len(chunk):
                return None
            returned_all.extend(returned[:len(chunk)])
            cursor += len(chunk)
        return returned_all


    # ------------------------------------------------------------------
    # Shared read/write passes with progress
    # ------------------------------------------------------------------

    async def _execute_read_keys(self, keys: list, start_progress: float = 0.0,
                                 on_done=None) -> None: # pylint: disable=too-many-branches
        """
        Read a list of model keys from the bus with progress updates.

        Args:
            keys: Model keys to read in order.
            start_progress: Initial progress bar value (0.0 to 1.0).
            on_done: Optional callback (e.g. cross-tab refresh) after success.
        """
        vscp.set_async_work(True)
        update_progress(start_progress)

        if not keys:
            vscp.set_async_work(False)
            update_progress(1.0)
            return

        # 1. Check if node is online
        found_node = await vscp.probe_node(self.node_id)
        if found_node is None:
            vscp.set_async_work(False)
            update_progress(1.0)
            return

        # 2. Progress: one step per key
        step = (0.9 - start_progress) / len(keys) if 0 < len(keys) else 0
        progress = start_progress + (0.1 if 0 == start_progress else 0)
        update_progress(progress)

        # 3. Read key by key
        for key in keys:
            try:
                span = self.read_span_for(key)
                if span is not None:
                    page, offset, length = span
                    collected = await self.read_span(page, offset, length)
                    if collected is not None and length == len(collected):
                        self.apply_read(key, collected)
            except Exception: # pylint: disable=broad-except
                pass

            progress += step
            update_progress(progress)

        vscp.set_async_work(False)
        update_progress(1.0)

        if on_done is not None:
            try:
                on_done()
            except Exception: # pylint: disable=broad-except
                pass


    async def _execute_write_keys(self, keys: list, offer_restart: bool = True,
                                  on_done=None) -> None:
        """
        Write a list of model keys to the bus with progress updates.

        Args:
            keys: Model keys to write in order.
            offer_restart: Whether to offer a device restart on success.
            on_done: Optional callback (e.g. cross-tab refresh) after success.
        """
        vscp.set_async_work(True)
        update_progress(0.0)

        if not keys:
            vscp.set_async_work(False)
            update_progress(1.0)
            return

        # 1. Check if node is online
        found_node = await vscp.probe_node(self.node_id)
        if found_node is None:
            vscp.set_async_work(False)
            update_progress(1.0)
            return

        # 2. Progress: one step per key
        step = 0.9 / len(keys) if 0 < len(keys) else 0
        progress = 0.1
        update_progress(progress)

        total_chunks = 0
        # 3. Write key by key
        for key in keys:
            try:
                payload = self.write_payload_for(key)
                if payload is not None:
                    page, offset, raw = payload
                    returned = await self.write_span(page, offset, raw)
                    if returned is not None and len(raw) == len(returned):
                        total_chunks += 1
                        self.apply_write(key, returned)
            except Exception: # pylint: disable=broad-except
                pass

            progress += step
            update_progress(progress)

        vscp.set_async_work(False)
        update_progress(1.0)

        if on_done is not None:
            try:
                on_done()
            except Exception: # pylint: disable=broad-except
                pass

        if 0 < total_chunks and True is offer_restart:
            self._offer_device_restart()


    def _offer_device_restart(self):
        """
        Offers a device restart (Type 8 + bit 5, nickname kept).

        The panel then reloads the freshly written configuration from EEPROM.
        Without it the panel keeps running on pre-write settings until
        the next power cycle. Bit 5 preserves the nickname, so no rescan
        is needed - the node reappears under the same ID.
        """
        msg = CTkMessagebox(
            title="Restart device?",
            message=self.RESTART_QUESTION,
            icon="question", option_1="No", option_2="Yes")
        if "Yes" == str(msg.get()):
            tae.async_execute(
                vscp.drop_nickname_reset_device(
                    self.node_id, True, None, None, 0),
                wait=False, visible=False, pop_up=False,
                callback=None, master=self)


    # ------------------------------------------------------------------
    # Shared UI behavior: tree clicks, cell editing, menus
    # ------------------------------------------------------------------

    def _on_treeview_click(self, event):
        """
        Handles clicks on the treeview to deselect items if clicked on empty space.

        Args:
            event: Tk click event (y coordinate identifies the row).
        """
        if not self.items.treeview.identify_row(event.y):
            self.items.treeview.selection_remove(self.items.treeview.selection())
            self._update_info(None)


    def _can_edit_cell(self, _row_id, col_key, _current_value, row_data):
        """
        Callback to determine if a cell is editable.

        A cell is editable if it is in the 'value' column AND the 'access' column
        contains the character 'w'.

        Args:
            _row_id: The ID of the row in the treeview.
            col_key: The key of the column being clicked.
            _current_value: The current value in the cell.
            row_data: Dictionary of all values in the row (keyed by column names).

        Returns:
            bool: True if editing is allowed, False otherwise.
        """
        result = False
        if col_key == 'value':
            access_rights = str(row_data.get('access', '')).lower()
            if 'w' in access_rights:
                result = True
        return result


    def _format_input(self, text):
        """
        Dynamic entry formatting (delegates to subclass hook).

        Args:
            text: Current entry text.

        Returns:
            str: Formatted text.
        """
        return self.format_keystroke(text)


    def _validate_input(self, input_str, row_id=None, _col_key=None):
        """
        Validate keystrokes during editing (delegates to subclass hook).

        Allows intermediate states; rejects only input that can never
        become valid.

        Args:
            input_str: Current entry text.
            row_id: Treeview row being edited.
            _col_key: Column key (unused).

        Returns:
            bool: True when the keystroke is allowed.
        """
        if row_id is not None and self.items.treeview.exists(row_id):
            try:
                key = self._key_for_row(row_id)
                if key:
                    return self.validate_keystroke(key, input_str)
            except Exception: # pylint: disable=broad-except
                pass
        return True


    def _on_cell_edit(self, row_id, _col_key, _old_val, _new_val, _row_data):
        """
        Callback executed after a cell has been edited.

        Delegates validation and commit to the subclass.

        Args:
            row_id: The ID of the edited row.
            _col_key: The key of the edited column.
            _old_val: The previous value.
            _new_val: The new value set in the cell.
            _row_data: Dictionary of all values in the row.

        Returns:
            str | bool: Display string to store on success, False to reject.
        """
        result = False
        try:
            key = self._key_for_row(row_id)
            if key:
                result = self.commit_edit(key, str(_new_val), row_id)
                if result is not False and row_id == self.items.treeview.focus():
                    self._update_info(None)
        except Exception: # pylint: disable=broad-except
            pass
        return result


    def _selection_keys(self) -> list:
        """
        Model keys of the selected data rows (page-group nodes skipped).

        Returns:
            list: Selected model keys.
        """
        result = []
        for item_id in self.items.treeview.selection():
            if not self.items.treeview.parent(item_id):
                continue
            key = self._key_for_row(item_id)
            if key:
                result.append(key)
        return result


    def _update_info(self, _):
        """
        Updates the information widget for the focused row.

        Args:
            _: The event object (unused).
        """
        self.info_table.update_data({})
        for widget in self.dynamic_frame.winfo_children():
            widget.destroy()
        self.dynamic_frame.grid_remove()

        try:
            item = self.items.treeview.focus()
            key = self._key_for_row(item)
            if not key:
                return
            table_data = {
                "header": self.info_header(key),
                "rows": self.info_rows(key),
                "footer": self.info_footer(key)
            }
            self.info_table.update_data(table_data)
            if True is self.INFO_FIT_CONTENT:
                self.info_table.fit_to_content()
            self.create_dynamic_widgets(key)
        except (ValueError, KeyError, IndexError):
            pass


    def _show_menu(self, event, menu):
        """
        Display the context menu on right-click.

        Enables or disables menu items based on whether there are items
        in the list or items selected.

        Args:
            event: The mouse event.
            menu: The menu widget to display.
        """
        self.selected_row_id = self.items.treeview.identify('row', event.x, event.y)

        # Cleanup any existing menu state
        self._close_popup()

        selection = self._selection_keys()
        has_items = 0 < len(self._all_keys())
        has_selection = 0 < len(selection)

        # 1. Read all - always active when any item exists
        state = 'normal' if has_items else 'disabled'
        self.dropdown_bt_read_all.configure(state=state)

        # 2. Read selected - active only when something is selected
        state_read_sel = 'normal' if has_selection else 'disabled'
        self.dropdown_bt_read_selected.configure(state=state_read_sel)

        # --- Check Modification Status ---
        any_modified = any(self._is_modified(key) for key in self._all_keys())

        selected_modified = False
        for key in selection:
            if True is self._is_modified(key):
                selected_modified = True
                break

        # 3. Write all - active only if any item is modified
        state_write_all = 'normal' if any_modified else 'disabled'
        self.dropdown_bt_write_all.configure(state=state_write_all)

        # 4. Write selected - active only if any selected item is modified
        state_write_sel = 'normal' if selected_modified else 'disabled'
        self.dropdown_bt_write_selected.configure(state=state_write_sel)

        if '' != self.selected_row_id:
            menu.popup(event.x_root, event.y_root)
            # Bind click event to parent window to handle "click outside"
            self._click_bind_id = self.widget.winfo_toplevel().bind("<Button-1>", self._close_popup, "+") # pylint: disable=line-too-long


    def _close_popup(self, event=None):
        """
        Close the popup menu and unbind click event.

        Checks if click was inside the popup before closing.

        Args:
            event: Tk click event, or None for a forced close.
        """
        if event:
            # If click occurred inside the dropdown frame, do not close
            try:
                if str(event.widget).startswith(str(self.dropdown.frame)):
                    return
            except AttributeError:
                pass

        try:
            self.dropdown.withdraw()
        except AttributeError:
            pass

        try:
            self.dropdown.grab_release()
        except AttributeError:
            pass

        if hasattr(self, '_click_bind_id'):
            try:
                self.widget.winfo_toplevel().unbind("<Button-1>", self._click_bind_id)
            except Exception: # pylint: disable=broad-exception-caught
                pass
            del self._click_bind_id


    def _bt_read_all(self):
        """Callback for 'Read all'."""
        self._close_popup()
        tae.async_execute(self._read_all(), wait=False, visible=False, pop_up=False, callback=None, master=self) # pylint: disable=line-too-long


    def _bt_read_selected(self):
        """Callback for 'Read selected'."""
        self._close_popup()
        tae.async_execute(self._read_selected(), wait=False, visible=False, pop_up=False, callback=None, master=self) # pylint: disable=line-too-long


    def _bt_write_selected(self):
        """Callback for 'Write selected'."""
        self._close_popup()
        tae.async_execute(self._write_selected(), wait=False, visible=False, pop_up=False, callback=None, master=self) # pylint: disable=line-too-long


    def _bt_write_all(self):
        """Callback for 'Write all'."""
        self._close_popup()
        tae.async_execute(self._write_all(), wait=False, visible=False, pop_up=False, callback=None, master=self) # pylint: disable=line-too-long


    # ------------------------------------------------------------------
    # Read/write entry points (subclasses bind transport + refresh)
    # ------------------------------------------------------------------

    async def _read_all(self) -> None:
        """Read all model keys (subclass defines key order and refresh)."""
        raise NotImplementedError


    async def _read_selected(self):
        """Read selected model keys (subclass defines refresh)."""
        raise NotImplementedError


    async def _write_selected(self):
        """Write selected modified model keys (subclass defines refresh)."""
        raise NotImplementedError


    async def _write_all(self):
        """Write all modified model keys (subclass defines refresh)."""
        raise NotImplementedError


    def _all_keys(self) -> list:
        """
        All model keys in display order.

        Returns:
            list: Model keys.
        """
        raise NotImplementedError


    # ------------------------------------------------------------------
    # Shared dynamic widgets: valuelist ComboBox
    # ------------------------------------------------------------------

    def _valuelist_items(self, valuelist) -> list:
        """Normalizes an MDF valuelist to combo entries (pure helper).

        Args:
            valuelist: MDF valuelist (dict or list form).

        Returns:
            list: [(value_int, label, description), ...].
        """
        return valuelist_items(valuelist)


    def _build_valuelist_combo(self, key: str, entries: list, current_display: str,
                               on_pick) -> bool:
        """
        Build a ComboBox for a valuelist in the dynamic frame.

        Args:
            key: Model key (unused, for symmetry with checkbox builder).
            entries: [(value_int, label, desc), ...] from _valuelist_items.
            current_display: Current display string for preselection.
            on_pick: Callback(value_int) on user selection.

        Returns:
            bool: True when a widget was built.
        """
        if not entries:
            return False

        values_map = {} # Label -> Value
        name_desc_map = {} # Label -> Description
        combo_values = []
        current_selection = ""

        for val_int, label, desc in entries:
            values_map[label] = val_int
            name_desc_map[label] = desc
            combo_values.append(label)
            if str(val_int) == current_display or label == current_display:
                current_selection = label

        def on_combo_change(choice, values_map=values_map):
            if choice in values_map:
                on_pick(values_map[choice])

        combobox = ctk.CTkComboBox(self.dynamic_frame,
                                   values=combo_values,
                                   command=on_combo_change,
                                   state="readonly",
                                   bg_color=self.container_bg_color,
                                   fg_color=self.container_bg_color)
        combobox.pack(side='top', fill='x', padx=5, pady=5)

        if current_selection:
            combobox.set(current_selection)
            if current_selection in name_desc_map and name_desc_map[current_selection]:
                ToolTip(combobox, name_desc_map[current_selection])
        elif combo_values:
            combobox.set(combo_values[0]) # Default first if no match

        self.dynamic_frame.grid(row=1, column=0, sticky="ew", padx=5, pady=5)
        return True
