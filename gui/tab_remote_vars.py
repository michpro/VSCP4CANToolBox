"""
Remote Variables Tab Module.

This module provides the `RemoteVarsTab` class for the Node Configuration
window. It displays VSCP remote variables (typed abstractions over raw
8-bit registers, big-endian / MSB first) in a Treeview with inline cell
editing, a context menu for bulk read/write, and a detail panel with
dynamic widgets (ComboBox for valuelists, CheckBox for booleans).

Layout and behavior share the `tab_base.py` scaffold: treeview +
right-click popup (CTkFloatingWindow) + ScrollableInfoTable + dynamic
widgets + chunked transport + progress bar + post-write restart offer.

@file tab_remote_vars.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
# pylint: disable=too-many-lines


import tk_async_execute as tae
import vscp
from gui.common import update_progress
from gui.var_keystroke import keystroke_allowed
from vscp.remote_vars import decode_value, encode_value, normalize_type, type_size, validate_value
from .tab_base import ConfigTabBase
from .tooltip import ToolTip
from CTkMessagebox import CTkMessagebox


class RemoteVarsTab(ConfigTabBase): # pylint: disable=too-many-instance-attributes, too-many-ancestors
    """
    Tab for viewing and editing VSCP remote variables.

    Each variable maps to 1..N consecutive registers (page + offset, MSB
    first). Reads fetch the register span and decode it; writes encode the
    display value and send the span in one extended-page write.
    """

    BTN_READ_ALL = 'Read all variables'
    BTN_READ_SELECTED = 'Read selected variables'
    BTN_WRITE_SELECTED = 'Write selected variables'
    BTN_WRITE_ALL = 'Write all variables'
    RESTART_QUESTION = ('Variables written. Restart the panel so it reloads '
                        'the new configuration?\n(nickname is kept, no rescan needed)')

    HEADER = [('address',   'Offset',  105, 105, 'center', 'center'),
              ('type',      'Type',    90,  90,  'center', 'center'),
              ('access',    'Access',  45,  45,  'center', 'center'),
              ('value',     'Value',   120, 120, 'center', 'w'),
              ('toSync',    'To Sync', 45,  45,  'center', 'center'),
              ('name',      '  Name',  430, 430, 'w',      'w'),
             ]

    def __init__(self, parent, node_id: int, registers_tab=None):
        """
        Initializes the RemoteVarsTab.

        Builds variable rows from the VSCP MDF. When a registers tab is
        attached, rows render from its shared snapshot (no extra reads).

        Args:
            parent: The parent widget (tab).
            node_id: The ID of the node to read variables from.
            registers_tab: RegistersTab instance sharing one register
                snapshot with this tab (single source of live values).
        """
        super().__init__(parent, node_id, self.HEADER)
        self.registers_tab = registers_tab
        self.variables_data = {}

        # Start async read of real variable values
        if self.registers_tab is None:
            tae.async_execute(self._prepare_variables_data(), wait=False, visible=False, pop_up=False, callback=None, master=self)
        else:
            # Registers tab owns the bus snapshot; this tab renders from it.
            self._prepare_variables_data_sync()


    def _prepare_variables_data_sync(self):
        """
        Initialize variable rows from the MDF, then render from the snapshot.

        The register snapshot is owned by the attached registers tab and is
        reused here, so no extra bus reads happen.
        """
        self.variables_data = {}
        for item in vscp.mdf.get_remote_variables_info():
            name = str(item.get('name', 'rv_undefined'))
            self.variables_data[name] = {
                'type': normalize_type(item.get('type', 'uint8_t')),
                'page': int(item.get('page', 0)),
                'offset': int(item.get('offset', 0)),
                'bitpos': int(item.get('bitpos', 0)),
                'size': int(item.get('size', 0)),
                'access': str(item.get('access', '--')),
                'default': str(item.get('default', '')),
                'min': item.get('min', None),
                'max': item.get('max', None),
                'description': str(item.get('description', '')),
                'display': '',
                'to_sync': vscp.mdf.sync_read,
            }
            if 'valuelist' in item and item['valuelist']:
                self.variables_data[name]['valuelist'] = item['valuelist']
            if 'bits' in item and item['bits']:
                self.variables_data[name]['bits'] = item['bits']
            if 'colors' in item and item['colors']:
                self.variables_data[name]['colors'] = item['colors']
            if 'infourl' in item and item['infourl']:
                self.variables_data[name]['infourl'] = item['infourl']

        self._insert_variables_data()
        self.refresh_from_registers()


    def refresh_from_registers(self):
        """
        Re-decode every variable from the shared register snapshot.

        Called after the registers tab finishes a read (or write), so the
        remote-variable presentation always matches the same bus data.
        Safe to call when no snapshot exists yet (rows keep defaults).
        """
        if self.registers_tab is None:
            return
        snapshot = getattr(self.registers_tab, 'registers_data', None)
        if not snapshot:
            return
        for name, var in self.variables_data.items():
            page = int(var.get('page', 0))
            offset = int(var.get('offset', 0))
            span = self._variable_span(var)
            page_regs = snapshot.get(page, None)
            if not page_regs:
                continue
            collected = []
            complete = True
            for addr in range(offset, offset + span):
                reg = page_regs.get(addr, None)
                if reg is None:
                    complete = False
                    break
                try:
                    collected.append(int(str(reg.get('value', '0x00')), 0) & 0xFF)
                except (ValueError, TypeError):
                    complete = False
                    break
            if True is complete and span == len(collected):
                display = decode_value(var.get('type', 'unknown'), bytes(collected), var.get('bitpos', 0))
                if display:
                    var['display'] = display
                    var['to_sync'] = vscp.mdf.sync_read
                    self._update_treeview_value(name, display, set_sync=vscp.mdf.sync_read)


    # ------------------------------------------------------------------
    # Data model helpers
    # ------------------------------------------------------------------

    def _variable_span(self, var: dict) -> int:
        """
        Return register span (byte count) for a variable record.

        Args:
            var: Variable record from variables_data.

        Returns:
            int: Number of consecutive registers (page + offset .. offset+span-1).
        """
        result = type_size(var.get('type', 'unknown'), var.get('size', 0))
        if 1 > result:
            result = 1
        return result


    def _variable_display(self, var: dict) -> str:
        """
        Return the cached display value for a variable record.

        Args:
            var: Variable record from variables_data.

        Returns:
            str: Display string ('' when not yet read).
        """
        result = str(var.get('display', ''))
        return result


    def _insert_variables_data(self):
        """
        Populates the treeview with remote variable rows.

        Rows are grouped by page (same layout as the registers tab):
        the parent node carries the page, the child row shows the start
        offset in the tree column. Rows are sorted by (page, offset) so
        the display order never depends on MDF file order.
        """
        pages: dict = {}
        for name in self.variables_data.keys():
            var = self.variables_data[name]
            pages.setdefault(int(var.get('page', 0)), []).append(name)

        result = []
        for page in sorted(pages.keys()):
            child = []
            names = sorted(pages[page],
                           key=lambda item: (self.variables_data[item].get('offset', 0),
                                             item.lower()))
            for name in names:
                var = self.variables_data[name]
                row = {'text': f'0x{var.get("offset", 0):02X}',
                       'values': [var.get('type', 'unknown'),
                                  var.get('access', '--'),
                                  self._variable_display(var),
                                  var.get('to_sync', vscp.mdf.sync_read),
                                  name]}
                child.append(row)
            text = f'Page {page:d}' if 0 <= page else 'Standard regs'
            entry = {'text': text, 'child': child, 'open': True}
            result.append(entry)
        if result:
            self.items.insert_items(result, auto_scroll=False)


    # ------------------------------------------------------------------
    # ConfigTabBase hook: row identity
    # ------------------------------------------------------------------

    def _key_for_row(self, row_id: str) -> str:
        """
        Resolve a treeview row to its variable name.

        The name lives in the 'name' value column (tree text carries
        the offset, like the registers tab).

        Args:
            row_id: Treeview row id.

        Returns:
            str: Variable name or '' for group nodes / unknown rows.
        """
        result = ''
        try:
            if not self.items.treeview.parent(row_id):
                return result
            values = self.items.treeview.item(row_id, 'values')
            if 4 < len(values):
                result = str(values[4])
        except Exception: # pylint: disable=broad-except
            pass
        return result


    def _find_row_id(self, name: str):
        """
        Find the treeview row id for a variable name.

        Args:
            name: Variable name (stored in the 'name' value column).

        Returns:
            Row id or None when not found (base helper is group-aware,
            but this override keeps the old direct search as fallback).
        """
        result = ConfigTabBase._find_row_id(self, name)
        if result is None:
            for page_item in self.items.treeview.get_children():
                for item in (page_item, *self.items.treeview.get_children(page_item)):
                    if self._key_for_row(item) == name:
                        result = item
                        break
                if result is not None:
                    break
        return result


    def _all_keys(self) -> list:
        """
        All variable names in display order (page, offset).

        Returns:
            list: Variable names.
        """
        result = []
        pages: dict = {}
        for name, var in self.variables_data.items():
            pages.setdefault(int(var.get('page', 0)), []).append(name)
        for page in sorted(pages.keys()):
            names = sorted(pages[page],
                           key=lambda item: (self.variables_data[item].get('offset', 0),
                                             item.lower()))
            result.extend(names)
        return result


    def _can_edit_key(self, key: str) -> bool:
        """
        Whether the variable is writable per its MDF access flags.

        Args:
            key: Variable name.

        Returns:
            bool: True when writable.
        """
        var = self.variables_data.get(key, None)
        return var is not None and 'w' in str(var.get('access', '')).lower()


    def _is_modified(self, key: str) -> bool:
        """
        Whether the variable has unsynced edits.

        Args:
            key: Variable name.

        Returns:
            bool: True when pending write.
        """
        var = self.variables_data.get(key, None)
        return (var is not None and True is self._can_edit_key(key)
                and var.get('to_sync') == vscp.mdf.sync_write)


    # ------------------------------------------------------------------
    # ConfigTabBase hook: transport mapping
    # ------------------------------------------------------------------

    def read_span_for(self, key: str) -> tuple | None:
        """
        Bus span for a variable (page, offset, byte count).

        Args:
            key: Variable name.

        Returns:
            tuple | None: (page, offset, length) or None when unknown.
        """
        result = None
        var = self.variables_data.get(key, None)
        if var is not None:
            result = (int(var.get('page', 0)), int(var.get('offset', 0)),
                      self._variable_span(var))
        return result


    def write_payload_for(self, key: str) -> tuple | None:
        """
        Bus payload for a modified variable (encoded display value).

        Args:
            key: Variable name.

        Returns:
            tuple | None: (page, offset, bytes) or None when clean/invalid.
        """
        result = None
        var = self.variables_data.get(key, None)
        if var is not None and True is self._is_modified(key):
            encoded = encode_value(var.get('type', 'unknown'), str(var.get('display', '')),
                                   var.get('size', 0), var.get('bitpos', 0))
            if encoded is not None and 0 < len(encoded):
                result = (int(var.get('page', 0)), int(var.get('offset', 0)), encoded)
        return result


    def apply_read(self, key: str, raw_bytes: bytes):
        """
        Store verified read bytes (decoded) and refresh the row.

        Args:
            key: Variable name.
            raw_bytes: Bytes read from the device.
        """
        var = self.variables_data.get(key, None)
        if var is not None:
            display = decode_value(var.get('type', 'unknown'), bytes(raw_bytes),
                                   var.get('bitpos', 0))
            if display:
                var['display'] = display
                var['to_sync'] = vscp.mdf.sync_read
                self._update_treeview_value(key, display, set_sync=vscp.mdf.sync_read)
        # Push the same bus bytes into the shared register snapshot so the
        # Registers tab shows identical values (both tabs, same bus data).
        if self.registers_tab is not None:
            try:
                var = self.variables_data.get(key, None)
                if var is not None:
                    self.registers_tab._apply_remote_read(int(var.get('page', 0)),
                                                          int(var.get('offset', 0)),
                                                          list(bytes(raw_bytes)))
            except Exception: # pylint: disable=broad-except
                pass


    async def _prepare_variables_data(self):
        """Initializes variable data from MDF and triggers the first read from device."""
        update_progress(0.0)
        vscp.set_async_work(True)
        update_progress(0.05)

        self.variables_data = {}
        for item in vscp.mdf.get_remote_variables_info():
            name = str(item.get('name', 'rv_undefined'))
            self.variables_data[name] = {
                'type': normalize_type(item.get('type', 'uint8_t')),
                'page': int(item.get('page', 0)),
                'offset': int(item.get('offset', 0)),
                'bitpos': int(item.get('bitpos', 0)),
                'size': int(item.get('size', 0)),
                'access': str(item.get('access', '--')),
                'default': str(item.get('default', '')),
                'min': item.get('min', None),
                'max': item.get('max', None),
                'description': str(item.get('description', '')),
                'display': '',
                'to_sync': vscp.mdf.sync_read,
            }
            if 'valuelist' in item and item['valuelist']:
                self.variables_data[name]['valuelist'] = item['valuelist']
            if 'bits' in item and item['bits']:
                self.variables_data[name]['bits'] = item['bits']
            if 'colors' in item and item['colors']:
                self.variables_data[name]['colors'] = item['colors']
            if 'infourl' in item and item['infourl']:
                self.variables_data[name]['infourl'] = item['infourl']

        self._insert_variables_data()

        progress = 0.1
        update_progress(progress)

        # Async work flag will be managed inside _read_all,
        # but we keep it True above to prevent user interaction during MDF load
        await self._read_all()


    # ------------------------------------------------------------------
    # ConfigTabBase hook: editing delegates (access flag gates edits)
    # ------------------------------------------------------------------

    def validate_keystroke(self, key: str, input_str: str) -> bool:
        """
        Validate typed-variable keystrokes (allows intermediate states).

        Args:
            key: Variable name.
            input_str: Current entry text.

        Returns:
            bool: True when the keystroke is allowed.
        """
        return self._validate_variable_text(key, input_str)


    def format_keystroke(self, text: str) -> str:
        """
        No auto-formatting for typed values (bool/date/time use widgets).

        Args:
            text: Current entry text.

        Returns:
            str: Unchanged text.
        """
        return text


    def commit_edit(self, key: str, new_text: str, row_id: str):
        """
        Validate and commit a variable edit via the codec.

        Args:
            key: Variable name.
            new_text: Entered text.
            row_id: Treeview row id being edited.

        Returns:
            str | bool: Display string on success, False to reject.
        """
        return self._commit_variable_edit(key, new_text, row_id)


    def info_header(self, key: str) -> str:
        """
        HTML header for a variable (its MDF name).

        Args:
            key: Variable name.

        Returns:
            str: HTML header string.
        """
        return '<b>' + str(key) + '</b>'


    def info_footer(self, key: str) -> str:
        """
        Footer text for a variable (its MDF description).

        Args:
            key: Variable name.

        Returns:
            str: Description string.
        """
        var = self.variables_data.get(key, {})
        return str(var.get('description', ''))


    def info_rows(self, key: str) -> list:
        """
        Key/value rows for the variable info panel.

        Args:
            key: Variable name.

        Returns:
            list: [(label_html, value_str), ...] rows.
        """
        return self._variable_info_rows(key)


    def create_dynamic_widgets(self, key: str):
        """
        Build valuelist ComboBox or bool CheckBox for a variable.

        Args:
            key: Variable name.
        """
        var = self.variables_data.get(key, None)
        if var is not None:
            self._create_dynamic_widgets(var, key)


    # ------------------------------------------------------------------
    # Legacy aliases (kept for internal call sites)
    # ------------------------------------------------------------------

    def _name_for_row(self, row_id: str) -> str:
        """
        Legacy alias for the shared base row lookup.

        Args:
            row_id: Treeview row id.

        Returns:
            str: Variable name or '' for group nodes.
        """
        return self._key_for_row(row_id)


    def _row_id(self, name: str):
        """
        Legacy alias for the shared base row lookup.

        Args:
            name: Variable name.

        Returns:
            Row id or None when not found.
        """
        return self._find_row_id(name)


    def _update_treeview_value(self, name: str, display: str, set_sync: str | None = None):
        """
        Updates a variable value in the Treeview.

        Refreshes the detail panel when the row holds focus, so the
        side panel never shows a stale value after a re-read.

        Args:
            name: Variable name.
            display: New display string.
            set_sync: If not None, sets the 'toSync' column to this value.
        """
        row_id = self._find_row_id(name)
        if row_id is not None:
            self.items.treeview.set(row_id, column='value', value=display)
            if set_sync is not None:
                self.items.treeview.set(row_id, column='toSync', value=set_sync)
            if row_id == self.items.treeview.focus():
                self._update_info(None)


    # ------------------------------------------------------------------
    # ConfigTabBase hook: editing delegates (access flag gates edits)
    # ------------------------------------------------------------------

    def _validate_variable_text(self, key: str, input_str: str) -> bool:
        """Allows intermediate states; rejects only hopeless input.

        Args:
            key: Variable key (looks up type and size).
            input_str: Proposed entry content.

        Returns:
            bool: True when the keystroke may land.
        """
        var = self.variables_data.get(key, None)
        if var is None:
            return True
        return keystroke_allowed(var.get('type', 'unknown'), input_str,
                                 var.get('size', 0))


    def _commit_variable_edit(self, key: str, new_text: str, row_id: str):
        """
        Validate and commit a variable edit via the codec.

        Args:
            key: Variable name.
            new_text: Entered text.
            row_id: Treeview row id being edited.

        Returns:
            str | bool: Display string on success, False to reject.
        """
        result = False
        try:
            var = self.variables_data.get(key, None)
            if var is not None:
                rv_type = var.get('type', 'unknown')
                error = validate_value(rv_type, str(new_text), var.get('size', 0),
                                       var.get('min', None), var.get('max', None))
                if error is None:
                    if 'bool' == rv_type:
                        encoded = encode_value(rv_type, str(new_text), var.get('size', 0),
                                               var.get('bitpos', 0), b'\x00')
                        display = decode_value(rv_type, encoded, var.get('bitpos', 0)) if encoded else str(new_text).strip().lower()
                    else:
                        display = str(new_text).strip()
                    changed = display != var.get('display', '')
                    if changed:
                        var['display'] = display
                        var['to_sync'] = vscp.mdf.sync_write
                        if row_id == self.items.treeview.focus():
                            self._update_info(None)
                    result = display
                else:
                    CTkMessagebox(title='Invalid value', message=error, icon='cancel')
        except Exception: # pylint: disable=broad-except
            pass
        return result


    def _variable_info_rows(self, key: str) -> list:
        """
        Build key/value rows for the variable info panel.

        Args:
            key: Variable name.

        Returns:
            list: [(label_html, value_str), ...] rows.
        """
        var = self.variables_data.get(key, {})
        rows = [
            ("<b>Type</b>:", str(var.get('type', 'unknown'))),
            ("<b>Location</b>:", f"Page {var.get('page', 0):d}, Offset 0x{var.get('offset', 0):02X}"),
            ("<b>Size</b>:", f"{self._variable_span(var):d} byte(s)"),
        ]
        if var.get('access'):
            rows.append(("<b>Access</b>:", str(var.get('access'))))
        if var.get('min') is not None:
            rows.append(("<b>Min value</b>:", str(var.get('min'))))
        if var.get('max') is not None:
            rows.append(("<b>Max value</b>:", str(var.get('max'))))
        if var.get('default'):
            rows.append(("<b>Default value</b>:", str(var.get('default'))))
        if var.get('display'):
            rows.append(("<b>Value</b>:", str(var.get('display'))))
        return rows


    # ------------------------------------------------------------------
    # ConfigTabBase hook: read/write entry points (base runs transport)
    # ------------------------------------------------------------------

    async def _read_all(self) -> None:
        """Read all variables (base pushes bytes into Registers per key)."""
        await self._execute_read_keys(self._all_keys(), start_progress=0.0)


    async def _read_selected(self):
        """Read selected variables (base pushes bytes into Registers per key)."""
        await self._execute_read_keys(self._selection_keys(), start_progress=0.0)


    async def _write_selected(self):
        """Write selected modified variables (base pushes bytes per key)."""
        await self._execute_write_keys(self.pending_keys(True))


    async def _write_all(self):
        """Write all modified variables (base pushes bytes per key)."""
        await self._execute_write_keys(self.pending_keys(False))


    def apply_write(self, key: str, returned_bytes: bytes):
        """
        Store write-verified bytes and refresh both tabs' snapshots.

        Args:
            key: Variable name.
            returned_bytes: Read-back bytes from the write call.
        """
        self.apply_read(key, returned_bytes)


    # ------------------------------------------------------------------
    # Info panel (legacy entry point kept for internal call sites)
    # ------------------------------------------------------------------

    def _update_variables_info(self, _):
        """
        Legacy entry point kept for internal call sites.

        Delegates to the shared base info refresh.

        Args:
            _: The event object (unused).
        """
        self._update_info(_)


    def _create_dynamic_widgets(self, var: dict, name: str): # pylint: disable=too-many-locals, too-many-branches, too-many-statements
        """
        Creates dynamic widgets for a variable.

        Valuelists use the shared base ComboBox builder; booleans keep
        their local CheckBox (bitpos-aware read-modify-write).

        Args:
            var: The variable record from variables_data.
            name: The variable name.
        """
        for widget in self.dynamic_frame.winfo_children():
            widget.destroy()

        self.dynamic_frame.grid_remove()

        current_display = str(var.get('display', ''))
        has_dynamic_content = False

        # 1. Valuelist (ComboBox, shared builder)
        if 'valuelist' in var and var['valuelist']:
            entries = self._valuelist_items(var['valuelist'])

            def on_pick(value_int, var=var, name=name):
                self._update_variable_from_widget(var, name, str(value_int))

            if True is self._build_valuelist_combo(name, entries, current_display, on_pick):
                has_dynamic_content = True

        # 2. Bool (CheckBox, honors bitpos)
        elif 'bool' == var.get('type', ''):
            is_checked = 1 if current_display.strip().lower() in ('true', '1') else 0

            chk_var = ctk.IntVar(value=is_checked)

            def on_chk_cmd(var=chk_var, var_rec=var, var_name=name):
                new_val = 'true' if 1 == var.get() else 'false'
                self._update_variable_from_widget(var_rec, var_name, new_val)

            desc = var.get('description', '')
            chk = ctk.CTkCheckBox(self.dynamic_frame, text=name,
                                  variable=chk_var,
                                  command=on_chk_cmd,
                                  onvalue=1, offvalue=0,
                                  bg_color=self.container_bg_color)
            chk.pack(side='top', anchor='w', padx=5, pady=5)

            if desc:
                ToolTip(chk, desc)

            has_dynamic_content = True

        # Only pack the frame if there is content
        if has_dynamic_content:
            self.dynamic_frame.grid(row=1, column=0, sticky="ew", padx=5, pady=5)


    def _update_variable_from_widget(self, var, name, new_display):
        """
        Updates the variable value from a dynamic widget interaction.

        Validates via codec, updates internal data, treeview, and info panel.

        Args:
            var: Variable record from variables_data.
            name: Variable name.
            new_display: New display string entered by the user.
        """
        error = validate_value(var.get('type', 'unknown'), new_display,
                               var.get('size', 0), var.get('min', None), var.get('max', None))
        if error is not None:
            CTkMessagebox(title='Invalid value', message=error, icon='cancel')
            self._update_info(None) # restore widget state
            return

        if 'bool' == var.get('type', ''):
            encoded = encode_value(var.get('type', ''), new_display, var.get('size', 0),
                                   var.get('bitpos', 0), b'\x00')
            display = decode_value(var.get('type', ''), encoded, var.get('bitpos', 0)) if encoded else new_display
        else:
            display = new_display.strip()

        # 1. Update internal data
        var['display'] = display
        var['to_sync'] = vscp.mdf.sync_write

        # 2. Update Treeview
        self._update_treeview_value(name, display, set_sync=vscp.mdf.sync_write)

        # 3. Refresh Info Panel
        self._update_info(None)


    # ------------------------------------------------------------------