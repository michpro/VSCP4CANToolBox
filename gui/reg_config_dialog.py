"""
Register configuration dialogs for the Registers tab.

Provides modal dialogs used by `gui/tab_registers.py`:
- SaveConfigDialog: select eligible registers for a configuration profile.
- LoadConfigDialog: preview a validated profile before restoring it.

@file reg_config_dialog.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""

import os
from typing import Callable

import customtkinter as ctk
from .common import set_app_icon


def _icon_path() -> str:
    """
    Returns the path of the application icon file.

    Returns:
        str: Absolute path to the VSCP logo icon.
    """
    current_path = os.path.dirname(os.path.realpath(__file__))
    return os.path.join(current_path, 'icons', 'vscp_logo.ico')


def _center_on_parent(window, parent, width: int, height: int) -> None:
    """
    Positions a dialog over its parent window and sets its size.

    Args:
        window: The Toplevel dialog to position.
        parent: The parent widget whose toplevel is the reference.
        width: Dialog width in pixels.
        height: Dialog height in pixels.
    """
    parent_top = parent.winfo_toplevel()
    try:
        parent_top.update_idletasks()
        x = parent_top.winfo_rootx() + max(0, (parent_top.winfo_width() - width) // 2)
        y = parent_top.winfo_rooty() + max(0, (parent_top.winfo_height() - height) // 2)
    except Exception: # pylint: disable=broad-except
        x = 100
        y = 100
    window.geometry(f'{width}x{height}+{x}+{y}')


def _make_modal(window, parent) -> None:
    """
    Makes a Toplevel dialog modal over its parent.

    Args:
        window: The dialog to make modal.
        parent: The parent widget.
    """
    window.transient(parent.winfo_toplevel())
    try:
        window.grab_set()
    except Exception: # pylint: disable=broad-except
        pass
    window.protocol("WM_DELETE_WINDOW", window._close) # pylint: disable=protected-access


class SaveConfigDialog(ctk.CTkToplevel): # pylint: disable=too-many-instance-attributes
    """
    Register selection dialog for saving a configuration profile.

    Shows all profile-eligible registers grouped by page, with a text
    filter, All/None actions and per-register checkboxes (all selected by
    default). Confirming calls the save callback with the selected
    (page, offset) pairs.
    """

    def __init__(self, parent, node_id: int, registers_data: dict,
                 candidates: list, identity: dict,
                 on_save: Callable[[list], bool], warning: str = ''):
        """
        Initializes the save dialog.

        Args:
            parent: The parent widget.
            node_id: VSCP node nickname shown in the title.
            registers_data: Register snapshot (page -> offset -> record).
            candidates: Sorted (page, offset) pairs eligible for a profile.
            identity: Device identity dict (name/model/mdf_version).
            on_save: Callback receiving selected (page, offset) pairs;
                returns True when the profile was saved and the dialog
                may close.
            warning: Optional warning shown below the header.
        """
        super().__init__(parent)
        self.registers_data = registers_data
        self.candidates = list(candidates)
        self.identity = identity if isinstance(identity, dict) else {}
        self.on_save = on_save
        self.warning = warning
        self._items = []       # (widget, row_widget, searchable, page, offset, kind)
        self._vars = {}        # (page, offset) -> BooleanVar
        self._filter_var = ctk.StringVar()
        self._label_var = ctk.StringVar()

        self.title(f'VSCP ToolBox - Save register configuration (node 0x{node_id:02X})')
        _center_on_parent(self, parent, 680, 640)
        self.minsize(520, 420)
        self.resizable(True, True)
        self.after(250, lambda: set_app_icon(self, _icon_path()))

        self._build_ui(node_id)
        _make_modal(self, parent)
        self._update_count()


    def _build_ui(self, node_id: int) -> None:
        """
        Builds the dialog widgets.

        Args:
            node_id: VSCP node nickname for the header.
        """
        main = ctk.CTkFrame(self, fg_color='transparent')
        main.pack(fill='both', expand=True, padx=12, pady=12)

        name = str(self.identity.get('name', '') or '')
        model = str(self.identity.get('model', '') or '')
        version = str(self.identity.get('mdf_version', '') or '')
        title = f'Node 0x{node_id:02X}' + (f' - {name}' if name else '')
        ctk.CTkLabel(main, text=title, font=ctk.CTkFont(size=14, weight='bold'),
                     anchor='w').pack(fill='x')
        info_parts = []
        if model:
            info_parts.append(f'Model: {model}')
        if version:
            info_parts.append(f'MDF: {version}')
        info_parts.append(f'{len(self.candidates)} eligible registers')
        ctk.CTkLabel(main, text=' | '.join(info_parts), anchor='w').pack(fill='x')
        if self.warning:
            ctk.CTkLabel(main, text=self.warning, text_color=('#B8860B', '#E0A030'),
                         justify='left', anchor='w', wraplength=620).pack(fill='x', pady=(4, 0))

        label_row = ctk.CTkFrame(main, fg_color='transparent')
        label_row.pack(fill='x', pady=(8, 0))
        ctk.CTkLabel(label_row, text='Profile name:', width=95,
                     anchor='w').pack(side='left')
        self.entry_label = ctk.CTkEntry(
            label_row, textvariable=self._label_var,
            placeholder_text='Optional label stored in the profile')
        self.entry_label.pack(side='left', fill='x', expand=True)

        filter_row = ctk.CTkFrame(main, fg_color='transparent')
        filter_row.pack(fill='x', pady=(8, 4))
        self.entry_filter = ctk.CTkEntry(
            filter_row, textvariable=self._filter_var,
            placeholder_text='Filter by name or 0xNN offset')
        self.entry_filter.pack(side='left', fill='x', expand=True, padx=(0, 6))
        self._filter_var.trace_add('write', self._on_filter_changed)

        btn_all = ctk.CTkButton(filter_row, text='All', width=64,
                                command=lambda: self._set_visible(True))
        btn_all.pack(side='left', padx=(0, 4))
        btn_none = ctk.CTkButton(filter_row, text='None', width=64,
                                 command=lambda: self._set_visible(False))
        btn_none.pack(side='left')

        self.scroll = ctk.CTkScrollableFrame(main)
        self.scroll.pack(fill='both', expand=True, padx=0, pady=(0, 6))
        self.scroll.grid_columnconfigure(0, weight=1)
        self._build_rows()

        bottom = ctk.CTkFrame(main, fg_color='transparent')
        bottom.pack(fill='x', pady=(4, 0))
        self.count_label = ctk.CTkLabel(bottom, text='', anchor='w')
        self.count_label.pack(side='left')
        ctk.CTkButton(bottom, text='Cancel', width=100, fg_color='transparent',
                      border_width=1, text_color=('gray10', '#DCE4EE'),
                      command=self._close).pack(side='right', padx=(6, 0))
        ctk.CTkButton(bottom, text='Save...', width=100,
                      command=self._on_save).pack(side='right')

        self.status_label = ctk.CTkLabel(main, text='', anchor='w',
                                         text_color=('#C0392B', '#E74C3C'))
        self.status_label.pack(fill='x')


    def _build_rows(self) -> None:
        """Creates page headers and register checkboxes inside the scroll frame."""
        pages = {}
        for page, offset in self.candidates:
            pages.setdefault(page, []).append(offset)
        row_index = 0
        for page in sorted(pages):
            header = ctk.CTkLabel(
                self.scroll, text=f'Page {page:d}',
                font=ctk.CTkFont(size=12, weight='bold'), anchor='w')
            header.grid(row=row_index, column=0, sticky='w', padx=6, pady=(8, 2))
            self._items.append({
                'widget': header, 'row': row_index, 'searchable': f'page {page:d}',
                'page': page, 'offset': None, 'kind': 'header'})
            row_index += 1
            page_regs = self.registers_data.get(page, {})
            for offset in sorted(pages[page]):
                info = page_regs.get(offset, {}) if isinstance(page_regs, dict) else {}
                name = str(info.get('name', '') or '')
                value = str(info.get('value', '') or '')
                text = f'0x{offset:02X}  {name}'
                if value:
                    text += f'   ({value})'
                var = ctk.BooleanVar(value=True)
                self._vars[(page, offset)] = var
                checkbox = ctk.CTkCheckBox(
                    self.scroll, text=text, variable=var, command=self._update_count,
                    checkbox_width=18, checkbox_height=18)
                checkbox.grid(row=row_index, column=0, sticky='w', padx=14, pady=1)
                self._items.append({
                    'widget': checkbox, 'row': row_index,
                    'searchable': f'0x{offset:02x} {name}'.lower(),
                    'page': page, 'offset': offset, 'kind': 'reg'})
                row_index += 1


    def _on_filter_changed(self, *_args) -> None:
        """Shows only rows matching the current filter text.

        Args:
            *_args: Variable trace callback arguments (unused).
        """
        needle = str(self._filter_var.get() or '').strip().lower()
        visible_pages = set()
        if not needle:
            for item in self._items:
                if 'page' in item and item['offset'] is None:
                    visible_pages.add(item['page'])
            visible_rows = {(it['page'], it['offset']) for it in self._items if it['kind'] == 'reg'}
        else:
            visible_rows = set()
            for item in self._items:
                if item['kind'] == 'reg' and needle in item['searchable']:
                    visible_rows.add((item['page'], item['offset']))
                    visible_pages.add(item['page'])
        for item in self._items:
            show = False
            if item['kind'] == 'header':
                show = not needle or item['page'] in visible_pages
            else:
                show = (item['page'], item['offset']) in visible_rows
            if show:
                item['widget'].grid()
            else:
                item['widget'].grid_remove()
        self._update_count()


    def _set_visible(self, value: bool) -> None:
        """Checks or unchecks all currently visible register rows.

        Args:
            value: True to select, False to clear visible rows.
        """
        for item in self._items:
            if item['kind'] != 'reg':
                continue
            widget = item['widget']
            if widget.winfo_manager():
                item_var = self._vars.get((item['page'], item['offset']))
                if item_var is not None:
                    item_var.set(value)
        self._update_count()


    def _selected_pairs(self) -> list:
        """
        Returns selected (page, offset) pairs in candidate order.

        Returns:
            list: Selected pairs.
        """
        result = []
        for page, offset in self.candidates:
            var = self._vars.get((page, offset))
            if var is not None and True is bool(var.get()):
                result.append((page, offset))
        return result


    def _update_count(self) -> None:
        """Updates the selected/total counter label."""
        selected = len(self._selected_pairs())
        total = len(self.candidates)
        self.count_label.configure(text=f'Selected: {selected} / {total}')
        if selected:
            self.status_label.configure(text='')


    def _on_save(self) -> None:
        """Validates selection and calls the save callback."""
        selected = self._selected_pairs()
        if not selected:
            self.status_label.configure(text='Select at least one register to save.')
            return
        self.status_label.configure(text='')
        label = str(self._label_var.get() or '').strip()
        if True is self.on_save(selected, label):
            self._close()


    def _close(self) -> None:
        """Releases the modal grab and destroys the dialog."""
        try:
            self.grab_release()
        except Exception: # pylint: disable=broad-except
            pass
        self.destroy()


def _device_summary(device: dict) -> str:
    """
    Formats a device identity block for display.

    Args:
        device: Device identity dict (name/model/manufacturer/mdf_version).

    Returns:
        str: Human-readable one-line summary.
    """
    parts = []
    if isinstance(device, dict):
        for key in ('name', 'model', 'manufacturer', 'mdf_version'):
            value = str(device.get(key, '') or '').strip()
            if value:
                parts.append(value)
    result = ' | '.join(parts) if parts else '(unknown)'
    return result


def entry_row_text(entry: dict) -> str:
    """
    Formats one validated profile entry for the preview list.

    Args:
        entry: Entry dict from reg_config.validate_profile()['entries'].

    Returns:
        str: Single-line preview text with address, name, change and status.
    """
    page = entry.get('page')
    offset = entry.get('offset')
    if isinstance(page, int) and isinstance(offset, int):
        address = f'{page}:0x{offset:02X}'
    elif isinstance(page, int):
        address = f'{page}:?'
    else:
        address = '?'
    name = str(entry.get('current_name') or entry.get('name') or '')
    if len(name) > 42:
        name = name[:39] + '...'
    current_value = entry.get('current_value')
    value = entry.get('value')
    cur_text = f'0x{current_value:02X}' if isinstance(current_value, int) else '--'
    new_text = f'0x{value:02X}' if isinstance(value, int) else '--'
    if True is bool(entry.get('valid')):
        status = 'no change' if True is bool(entry.get('same')) else 'write'
    else:
        status = 'INVALID: ' + str(entry.get('problem') or 'unknown error')
    result = f'{address:<8} {name:<42} {cur_text} -> {new_text}   {status}'
    return result


class LoadConfigDialog(ctk.CTkToplevel): # pylint: disable=too-many-instance-attributes
    """
    Preview and confirmation dialog for loading a configuration profile.

    Shows identity verdict (hard block or warnings), all profile entries
    with current -> new values and validity problems, and lets the user
    uncheck entries before applying. Invalid entries are checked by default
    and must be explicitly unchecked (hard per-entry block, no silent skip).
    """

    def __init__(self, parent, node_id: int, plan: dict, filename: str,
                 on_apply: Callable[[list], bool]):
        """
        Initializes the load dialog.

        Args:
            parent: The parent widget.
            node_id: VSCP node nickname shown in the title.
            plan: Validation plan from reg_config.validate_profile().
            filename: Path of the loaded profile file (shown in the header).
            on_apply: Callback receiving selected valid entry dicts; returns
                True when writing started and the dialog may close.
        """
        super().__init__(parent)
        self.plan = plan if isinstance(plan, dict) else {}
        self.filename = str(filename or '')
        self.on_apply = on_apply
        self._vars = []
        blocked = True is bool(self.plan.get('blocked'))
        width, height = (680, 420) if blocked else (900, 700)

        self.title(f'VSCP ToolBox - Load register configuration (node 0x{node_id:02X})')
        _center_on_parent(self, parent, width, height)
        self.minsize(560, 380)
        self.resizable(True, True)
        self.after(250, lambda: set_app_icon(self, _icon_path()))

        self._build_ui(node_id)
        _make_modal(self, parent)


    def _build_ui(self, node_id: int) -> None:
        """
        Builds the dialog widgets.

        Args:
            node_id: VSCP node nickname for the title.
        """
        main = ctk.CTkFrame(self, fg_color='transparent')
        main.pack(fill='both', expand=True, padx=12, pady=12)

        ctk.CTkLabel(main, text=f'Node 0x{node_id:02X}',
                     font=ctk.CTkFont(size=14, weight='bold'),
                     anchor='w').pack(fill='x')
        profile = str(self.plan.get('profile', '') or '')
        file_text = f'File: {os.path.basename(self.filename) or "(none)"}'
        if profile:
            file_text += f' | Profile: {profile}'
        ctk.CTkLabel(main, text=file_text, anchor='w',
                     justify='left', wraplength=840).pack(fill='x')

        device_text = (
            'Profile device: '
            + _device_summary(self.plan.get('device', {}))
            + '\nTarget device:  '
            + _device_summary(self.plan.get('current_device', {})))
        ctk.CTkLabel(main, text=device_text, justify='left', anchor='w',
                     wraplength=840).pack(fill='x', pady=(6, 0))

        if True is bool(self.plan.get('blocked')):
            reason = str(self.plan.get('block_reason', '') or 'unknown reason')
            ctk.CTkLabel(
                main, text=f'Cannot apply this profile: {reason}',
                text_color=('#C0392B', '#E74C3C'),
                fg_color=('#FADBD8', '#4A1F1F'), corner_radius=6,
                justify='left', anchor='w', wraplength=800,
                padx=10, pady=8).pack(fill='x', pady=(12, 6))
            bottom = ctk.CTkFrame(main, fg_color='transparent')
            bottom.pack(side='bottom', fill='x', pady=(8, 0))
            ctk.CTkButton(bottom, text='Close', width=100,
                          command=self._close).pack(side='right')
            return

        warnings = [str(w) for w in (self.plan.get('warnings') or []) if str(w)]
        if warnings:
            ctk.CTkLabel(main, text='\n'.join(warnings),
                         text_color=('#B8860B', '#E0A030'),
                         justify='left', anchor='w',
                         wraplength=840).pack(fill='x', pady=(6, 0))
        else:
            ctk.CTkLabel(main, text='Identity matches the target device.',
                         text_color=('#1E8449', '#58D68D'),
                         anchor='w').pack(fill='x', pady=(6, 0))

        entries = list(self.plan.get('entries') or [])
        valid_count = sum(1 for e in entries if True is bool(e.get('valid')))
        invalid_count = len(entries) - valid_count
        skipped_count = len(self.plan.get('skipped') or [])
        summary = (f'Entries: {len(entries)} (valid {valid_count}, '
                   f'invalid {invalid_count}) | Skipped registers '
                   f'(left untouched): {skipped_count}')
        ctk.CTkLabel(main, text=summary, anchor='w',
                     wraplength=840).pack(fill='x', pady=(8, 0))

        self.scroll = ctk.CTkScrollableFrame(main)
        self.scroll.pack(fill='both', expand=True, pady=(6, 6))
        self.scroll.grid_columnconfigure(0, weight=1)
        if entries:
            for idx, entry in enumerate(entries):
                var = ctk.BooleanVar(value=True)
                if True is not bool(entry.get('valid')):
                    color = ('#C0392B', '#E74C3C')
                elif True is bool(entry.get('same')):
                    color = ('gray35', 'gray65')
                else:
                    color = None
                checkbox = ctk.CTkCheckBox(
                    self.scroll, text=entry_row_text(entry), variable=var,
                    command=self._update_state, checkbox_width=18,
                    checkbox_height=18, text_color=color)
                checkbox.grid(row=idx, column=0, sticky='w', padx=8, pady=2)
                self._vars.append((var, entry))
        else:
            ctk.CTkLabel(self.scroll, text='Profile contains no registers.',
                         anchor='w').grid(row=0, column=0, sticky='w', padx=8, pady=8)

        bottom = ctk.CTkFrame(main, fg_color='transparent')
        bottom.pack(side='bottom', fill='x', pady=(8, 0))
        self.state_label = ctk.CTkLabel(bottom, text='', anchor='w',
                                        justify='left', wraplength=560)
        self.state_label.pack(side='left', fill='x', expand=True)
        ctk.CTkButton(bottom, text='Cancel', width=90, fg_color='transparent',
                      border_width=1, text_color=('gray10', '#DCE4EE'),
                      command=self._close).pack(side='right', padx=(6, 0))
        self.btn_apply = ctk.CTkButton(bottom, text='Apply', width=90,
                                       command=self._on_apply)
        self.btn_apply.pack(side='right')
        if invalid_count:
            ctk.CTkButton(bottom, text='Uncheck invalid', width=120,
                          command=self._uncheck_invalid).pack(side='right', padx=(6, 6))
        self._update_state()


    def _update_state(self) -> None:
        """Updates the selection counter and Apply button state."""
        valid_selected = 0
        invalid_selected = 0
        for var, entry in self._vars:
            if True is bool(var.get()):
                if True is bool(entry.get('valid')):
                    valid_selected += 1
                else:
                    invalid_selected += 1
        if invalid_selected:
            text = f'Uncheck {invalid_selected} invalid entry(ies) before applying.'
            color = ('#C0392B', '#E74C3C')
            state = 'disabled'
        elif 0 == valid_selected:
            text = 'Select at least one valid register to apply.'
            color = ('#B8860B', '#E0A030')
            state = 'disabled'
        else:
            text = f'Ready: {valid_selected} register(s) will be written.'
            color = ('#1E8449', '#58D68D')
            state = 'normal'
        self.state_label.configure(text=text, text_color=color)
        self.btn_apply.configure(state=state)


    def _uncheck_invalid(self) -> None:
        """Unchecks every entry flagged as invalid."""
        for var, entry in self._vars:
            if True is not bool(entry.get('valid')):
                var.set(False)
        self._update_state()


    def _selected_entries(self) -> list:
        """
        Returns selected valid entry dicts.

        Returns:
            list: Selected entry dicts in preview order.
        """
        result = []
        for var, entry in self._vars:
            if True is bool(var.get()) and True is bool(entry.get('valid')):
                result.append(entry)
        return result


    def _on_apply(self) -> None:
        """Calls the apply callback with selected valid entries."""
        selected = self._selected_entries()
        if not selected:
            return
        if True is self.on_apply(selected):
            self._close()


    def _close(self) -> None:
        """Releases the modal grab and destroys the dialog."""
        try:
            self.grab_release()
        except Exception: # pylint: disable=broad-except
            pass
        self.destroy()
