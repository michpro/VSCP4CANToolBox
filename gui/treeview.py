"""
Custom Treeview module.

Provides a wrapper around the Tkinter Treeview widget with custom styling and
CustomTkinter integration (scrollbars).

@file treeview.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""


import os
import string
import random
from typing import Any
from tkinter import ttk
import inspect
import customtkinter as ctk

import tkinter as tk
from PIL import Image, ImageTk


def _arrow_images(master):
    """Process-wide arrow images loaded from the icons directory.

    ttk image elements reference images by name; registering the same
    names per CTkTreeview instance corrupts later widgets in one Tk
    process (Pillow 13.x raises ImportError: _imagingtk on the Nth
    registration). The artwork stays user-replaceable: icons/arrow.png
    is loaded like before, only the registration is shared. The module
    dict keeps the Python wrappers alive (without a live reference Tk
    deletes the image out from under the style).

    Args:
        master: Widget of the target Tcl interpreter.

    Returns:
        tuple: (open_name, close_name, empty_name) Tk image names.
    """
    store = _arrow_images.__dict__.setdefault('cache', {})
    if 'open' in store:
        return ('ctk_arrow_open', 'ctk_arrow_close', 'ctk_arrow_empty')
    transparent = (0, 0, 0, 0)
    try:
        opened = Image.open(ICON_PATH)
    except (FileNotFoundError, OSError):
        opened = Image.new('RGBA', (15, 15), transparent)
    try:
        store['im_open'] = opened
        store['im_close'] = opened.rotate(90)
        store['im_empty'] = Image.new('RGBA', (15, 15), transparent)
        store['open'] = ImageTk.PhotoImage(store['im_open'], name='ctk_arrow_open',
                                           master=master, size=(15, 15))
        store['close'] = ImageTk.PhotoImage(store['im_close'], name='ctk_arrow_close',
                                            master=master, size=(15, 15))
        store['empty'] = ImageTk.PhotoImage(store['im_empty'], name='ctk_arrow_empty',
                                            master=master, size=(15, 15))
    except Exception: # pylint: disable=broad-except
        pass
    return ('ctk_arrow_open', 'ctk_arrow_close', 'ctk_arrow_empty')

CURRENT_PATH = os.path.dirname(os.path.realpath(__file__))
ICON_DIR = os.path.join(CURRENT_PATH, 'icons')
ICON_PATH = os.path.join(ICON_DIR, 'arrow.png')
# pylint: disable=line-too-long
# {
#     # 'close': (os.path.join(ICON_DIR, 'close_black.png'), os.path.join(ICON_DIR, 'close_white.png')),
#     # 'images': list(os.path.join(ICON_DIR, f'image{i}.jpg') for i in range(1, 4)),
#     # 'eye1': (os.path.join(ICON_DIR, 'eye1_black.png'), os.path.join(ICON_DIR, 'eye1_white.png')),
#     # 'eye2': (os.path.join(ICON_DIR, 'eye2_black.png'), os.path.join(ICON_DIR, 'eye2_white.png')),
#     # 'info': os.path.join(ICON_DIR, 'info.png'),
#     # 'warning': os.path.join(ICON_DIR, 'warning.png'),
#     # 'error': os.path.join(ICON_DIR, 'error.png'),
#     # 'left': os.path.join(ICON_DIR, 'left.png'),
#     # 'right': os.path.join(ICON_DIR, 'right.png'),
#     # 'warning2': os.path.join(ICON_DIR, 'warning2.png'),
#     # 'loader': os.path.join(ICON_DIR, 'loader.gif'),
#     # 'icon': os.path.join(ICON_DIR, 'icon.png'),
#     'arrow': os.path.join(ICON_DIR, 'arrow.png'),
#     # 'image': os.path.join(ICON_DIR, 'image.png'),
# }
# pylint: enable=line-too-long

class CTkTreeview(ctk.CTkFrame): # pylint: disable=too-many-ancestors, too-many-instance-attributes
    """
    Custom Treeview widget with integrated scrollbars and custom styles.

    Optional windowing mode (window_size): keeps every inserted row in a
    Python-side store (full fidelity for save/export/filter), while the
    underlying ttk.Treeview only renders a trailing window of at most
    window_size rows. Scroll position follows the tail (live log behavior);
    consumers that need random access use store_rows()/store_len() instead
    of get_children(). window_size=None (default) preserves the legacy
    behavior: every row is a widget row.
    """

    def __init__(self, master: Any, header=None, items=[], xscroll=True, yscroll=True, window_size=None): # pylint: disable=dangerous-default-value, too-many-arguments, too-many-statements
        # pylint: disable=line-too-long
        """
        Initialize the CTkTreeview.

        Args:
            master: The parent widget.
            header: List of tuples defining columns (id, text, width, minwidth, anchor, cell_anchor).
            items: Initial list of items to insert.
            xscroll: Boolean to enable horizontal scrollbar.
            yscroll: Boolean to enable vertical scrollbar.
            window_size: Optional cap on rendered rows (int > 0). None
                (default) renders everything; an int enables windowing:
                only the newest window_size rows stay widgetized, older
                rows live in the Python store only.
        """
        self.parent = master
        self.header = header if header is not None else []
        self.items = items
        self.xscroll = xscroll
        self.yscroll = yscroll
        self.window_size = window_size if isinstance(window_size, int) and 0 < window_size else None
        self._store: list[dict] = []
        self._store_seq = 0
        self.entry_popup = None
        self.entry_popup_var = None
        self.editable_columns = None
        self.edit_callback = None
        self.permission_callback = None
        self.input_validation = None
        self.format_callback = None
        self._hidden_items = []
        self._modified_cells = set()
        self._filter_condition = None

        super().__init__(self.parent)

        self._current_edit_row = None
        self._current_edit_col = None
        self._vcmd = (self.register(self._internal_validate), '%P')

        self.bg_color = self.parent._apply_appearance_mode(ctk.ThemeManager.theme['CTkFrame']['fg_color'])
        self.text_color = self.parent._apply_appearance_mode(ctk.ThemeManager.theme['CTkLabel']['text_color'])
        self.selected_color = self.parent._apply_appearance_mode(ctk.ThemeManager.theme['CTkButton']['fg_color'])

        self.tree_style = ttk.Style(self)
        self.tree_style.theme_use('default')

        open_name, close_name, _empty_name = _arrow_images(self)

        self.style_name = 'CTkTreeview' + ''.join(
            random.SystemRandom().choice(string.ascii_uppercase + string.digits)
            for _ in range(6))

        try:
            base_layout = self.tree_style.layout('Treeview')
        except Exception: # pylint: disable=broad-except
            base_layout = None
        if base_layout:
            try:
                self.tree_style.layout(self.style_name, base_layout)
            except Exception: # pylint: disable=broad-except
                pass

        # NOTE: no custom indicator element — disclosure arrows ride on the
        # row item image (Treeitem.image), swapped on <<TreeviewOpen>> /
        # <<TreeviewClose>>. A statespec element cannot see TTK_STATE_OPEN
        # on Tk 8.6 (probe-proven), so an element here would never switch.
        _row_layout = [('Treeitem.padding',
                        {'sticky': 'nsew',
                         'children': [('Treeitem.image', {'side': 'left', 'sticky': 'w'}),
                                      ('Treeitem.focus',
                                       {'side': 'left',
                                        'sticky': 'nsew',
                                        'children': [
                                            ('Treeitem.text', {'side': 'left', 'sticky': 'nsew'})]})]})]
        try:
            self.tree_style.layout('Treeview.Item', _row_layout)
        except Exception: # pylint: disable=broad-except
            pass
        try:
            self.tree_style.layout(self.style_name + '.Item', _row_layout)
        except Exception: # pylint: disable=broad-except
            pass

        self.tree_style.configure(self.style_name, background=self.bg_color, foreground=self.text_color,
                                  fieldbackground=self.bg_color,
                                  borderwidth=0, font=('', 10),
                                  highlightthickness=0, focuswidth=0)
        self.tree_style.map(self.style_name, background=[('selected', self.bg_color)],
                            foreground=[('selected', self.selected_color)])

        self.treeview = ttk.Treeview(self, style=self.style_name)
        self.treeview.pack(padx=5, pady=5, fill='both', expand=True)

        # Disclosure arrows are driven per-row (item image), not by statespec:
        # Tk 8.6 does not propagate TTK_STATE_OPEN to custom image elements
        # (statespec with user1 never fires; proven by probe). The widget
        # emits <<TreeviewOpen>>/<<TreeviewClose>> on every toggle, so
        # handlers resync the affected row image from the row open flag.
        self._arrow_open_name = open_name
        self._arrow_close_name = close_name
        self.treeview.bind('<<TreeviewOpen>>', self._on_row_opened, add='+')
        self.treeview.bind('<<TreeviewClose>>', self._on_row_closed, add='+')

        if self.yscroll is True:
            self.treeview_yscroll = ctk.CTkScrollbar(self.treeview, command=self.treeview.yview, width=16, bg_color=self.bg_color)
            self.treeview_yscroll.pack(side='right', fill='y')
            self.treeview.configure(yscrollcommand=self.treeview_yscroll.set)

        if self.xscroll is True:
            self.treeview_xscroll = ctk.CTkScrollbar(self.treeview, command=self.treeview.xview, height=16, bg_color=self.bg_color)
            self.treeview_xscroll.pack(side='bottom', fill='x')
            self.treeview.configure(xscrollcommand=self.treeview_xscroll.set)

        self.col_keys = self._get_header_keys(self.header)
        if self.col_keys is not None:
            self.treeview['columns'] = self.col_keys
            for idx, item in enumerate(self.treeview['columns']):
                anchor = self.header[idx + 1][4]
                self.treeview.heading(column=f'{item}', text=f'{self.header[idx + 1][1]}', anchor=anchor)
                w = self.header[idx + 1][2]
                mw = self.header[idx + 1][3]
                anchor = self.header[idx + 1][5]
                self.treeview.column(column=f'{item}', width=w, minwidth=mw, stretch=False, anchor=anchor)
            self.treeview.heading(column='#0', text=f'{self.header[0][1]}', anchor=self.header[0][4])
            self.treeview.column(column='#0', width=self.header[0][2], minwidth=self.header[0][3], stretch=False, anchor=self.header[0][5])
        self.insert_items(self.items)
        # pylint: enable=line-too-long


    def set_wrapped_lines(self, lines: int) -> None:
        """
        Sizes every row for a wrapped multi-line cell (optional mode).

        ttk.Treeview renders embedded newlines as separate visual lines
        only when the style rowheight fits them. DM descriptions wrap to
        several lines, so the tab raises the rowheight to the tallest
        row instead of clipping text or duplicating it in the side panel.

        Args:
            lines: Visible text lines per row (>= 1; 1 keeps default).
        """
        try:
            count = max(int(lines), 1)
            if 1 >= count:
                return
            import tkinter.font as _tkfont
            try:
                spacing = int(_tkfont.nametofont('TkDefaultFont').metrics('linespace'))
            except Exception: # pylint: disable=broad-except
                spacing = 15
            self.tree_style.configure(self.style_name, rowheight=spacing * count + 6)
        except (ValueError, TypeError):
            pass


    def _store_append(self, item: dict) -> int:
        """
        Appends a row dict to the Python-side store (windowing mode).

        Args:
            item: Row dict (same shape as insert_items input).

        Returns:
            int: Monotonic store sequence number of the stored row.
        """
        self._store_seq += 1
        self._store.append({'_seq': self._store_seq,
                            'text': item.get('text', '') if isinstance(item, dict) else '',
                            'values': list(item.get('values', [])) if isinstance(item, dict) else [],
                            'open': bool(item.get('open', False)) if isinstance(item, dict) else False})
        return self._store_seq

    def store_rows(self) -> list:
        """
        Returns the full row history (windowing mode) or widget rows.

        In windowing mode this is the complete Python-side store (every
        row ever inserted, oldest first) -- the source of truth for
        save/export/filter over data that scrolled out of the widget.
        Without windowing it mirrors get_children() content as row dicts.

        Returns:
            list: Row dicts with 'values' (and 'text' when present).
        """
        if self.window_size is None:
            return [{'text': self.treeview.item(r, 'text'),
                     'values': list(self.treeview.item(r, 'values'))}
                    for r in self.treeview.get_children()]
        return [{'text': row['text'], 'values': list(row['values'])}
                for row in self._store]

    def store_len(self) -> int:
        """
        Returns the total row count (store in windowing mode, widget otherwise).

        Returns:
            int: Number of rows.
        """
        if self.window_size is None:
            return len(self.treeview.get_children())
        return len(self._store)

    def _get_header_keys(self, items):
        """
        Extract column keys from the header definition.

        Args:
            items: Header definition list.

        Returns:
            list: List of column keys or None.
        """
        result = None
        if isinstance(items, list) and len(items) > 1:
            result = []
            for idx, item in enumerate(items):
                if isinstance(item, (tuple, list)):
                    if idx > 0:
                        result.append(item[0])
        return result


    def _internal_validate(self, new_text):
        """Internal wrapper for keystroke validation to prevent Tcl memory leaks.

        Args:
            new_text: Proposed entry content (%P).

        Returns:
            bool: True when the keystroke may land.
        """
        if self.input_validation:
            try:
                sig = inspect.signature(self.input_validation)
                if len(sig.parameters) == 1:
                    return self.input_validation(new_text)
            except ValueError:
                pass
            return self.input_validation(new_text, self._current_edit_row, self._current_edit_col)
        return True


    def _on_key_release(self, _):
        """Execute external format callback on key release if provided.

        Args:
            _: Tk KeyRelease event (unused).
        """
        if not hasattr(self, 'entry_popup_var') or self.entry_popup_var is None:
            return

        if self.format_callback:
            current_str = self.entry_popup_var.get()
            formatted_str = self.format_callback(current_str)

            if formatted_str is not None and formatted_str != current_str:
                cursor_pos = self.entry_popup.index('insert') if self.entry_popup else 'end'
                self.entry_popup_var.set(formatted_str)
                if self.entry_popup:
                    self.entry_popup.icursor(cursor_pos)


    def insert_items(self, items, parent='', auto_scroll=True, apply_filter=True):
        """Inserts rows; hides non-matching ones when a filter is active.

        Bulk inserts suspend layout updates for the duration; windowing
        mode appends every row to the Python store but widgetizes only
        the trailing window (store entries keep data for save/filter).
        Child inserts always render fully (trees are small by construction).

        Args:
            items: List of dicts with text/values/open keys, optional
                'child' list for nested rows.
            parent: The parent item ID (default is root).
            auto_scroll: If True (default), scrolls to the last inserted
                item once after the batch.
            apply_filter: If True (default), evaluates the active filter
                per row. If False, rows land detached with sequential
                indices (caller guarantees they are all hidden, e.g.
                block_all); skips per-row filter round-trips.
        """
        windowing = self.window_size is not None and '' == parent
        bulk = (len(items) > 50 or windowing) and '' == parent
        if True is bulk:
            # One relayout for the whole batch (same trick as restores).
            # NOTE: self IS the frame here (CTkTreeview extends CTkFrame).
            frame = self
            try:
                frame.pack_forget()
            except Exception:  # pylint: disable=broad-exception-caught
                frame = None
        else:
            frame = None
        last_row = None
        try:
            # No-filter fast path: insertion order gives the index base.
            hidden_base = len(self._hidden_items) if not apply_filter else 0
            for pos, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                text = item['text'] if 'text' in item else ''
                values = item['values'] if 'values' in item else []
                is_open = item.get('open', False)

                if True is windowing:
                    self._store_append(item)
                row = self.treeview.insert(parent, 'end', text=text, values=values, open=is_open)

                if 'child' in item:
                    self.insert_items(item['child'], row, auto_scroll=False,
                                      apply_filter=apply_filter)
                    # Parent rows carry the disclosure arrow as item image
                    # (statespec cannot see TTK_STATE_OPEN on Tk 8.6).
                    self._sync_arrow(row)

                # Check active filter for the new item
                if self._filter_condition is not None:
                    if True is apply_filter:
                        if not self._filter_condition(text, values):
                            idx = self.treeview.index(row)
                            self.treeview.detach(row)
                            self._hidden_items.append((row, parent, idx))
                    else:
                        # Caller hides everything: detach without evaluating
                        # the condition or querying the index per row.
                        self.treeview.detach(row)
                        self._hidden_items.append((row, parent, hidden_base + pos))

                # Freshly inserted (and not detached) rows exist; no
                # exists() round-trip needed. Detached rows scroll at the end.
                last_row = row
            if True is windowing:
                self._evict_to_window()
            if auto_scroll and last_row is not None and self.treeview.exists(last_row):
                self.treeview.see(last_row)
        finally:
            if frame is not None:
                try:
                    frame.pack(padx=2, pady=2, fill='both', expand=True)
                except Exception:  # pylint: disable=broad-exception-caught
                    pass


    def _sync_arrow(self, row: str) -> None:
        """Sets the row arrow image from its open flag (parents only).

        Single source of truth at INSERT time, when the flag is already
        set on the widget. Event handlers cannot use this (OpenItem
        generates <<TreeviewOpen>> before flipping the flag), so they
        set the image directly from the event meaning.

        Args:
            row: Treeview item id.
        """
        try:
            if self.treeview.get_children(row):
                arrow = (self._arrow_open_name
                         if self.treeview.item(row, 'open')
                         else self._arrow_close_name)
                self.treeview.item(row, image=arrow)
        except Exception:  # pylint: disable=broad-except
            pass

    def _on_row_opened(self, *_args) -> None:
        """Sets the toggled row arrow to open (down) on <<TreeviewOpen>>.

        OpenItem generates the event BEFORE flipping the -open flag, so
        the flag cannot be read here — the event itself means "opening".
        focus() already points at the toggled row at generate time.

        Args:
            _args: Tk virtual-event arguments (unused).
        """
        try:
            row = self.treeview.focus()
            if row and self.treeview.get_children(row):
                self.treeview.item(row, image=self._arrow_open_name)
        except Exception:  # pylint: disable=broad-except
            pass

    def _on_row_closed(self, *_args) -> None:
        """Sets the toggled row arrow to closed (sideways) on <<TreeviewClose>>.

        CloseItem flips the flag BEFORE generating, but resync would work
        either way — the event itself means "closing".

        Args:
            _args: Tk virtual-event arguments (unused).
        """
        try:
            row = self.treeview.focus()
            if row and self.treeview.get_children(row):
                self.treeview.item(row, image=self._arrow_close_name)
        except Exception:  # pylint: disable=broad-except
            pass


    def _evict_to_window(self) -> None:
        """Keeps only the trailing window_size rows widgetized."""
        if self.window_size is None:
            return
        children = self.treeview.get_children()
        overflow = len(children) - self.window_size
        if 0 < overflow:
            self.treeview.delete(*children[:overflow])


    def delete_all_items(self):
        """Removes all rows from the widget and the store."""
        self.treeview.delete(*self.treeview.get_children())
        self._hidden_items.clear()
        self._modified_cells.clear()
        self._store.clear()


    def delete_selected_items(self):
        """Remove currently selected items from the treeview."""
        selected_rows = self.treeview.selection()
        for row in selected_rows:
            self.treeview.delete(row)
            self._modified_cells = {cell for cell in self._modified_cells if cell[0] != row}


    def set_item_style(self, item_id, bg_color=None, fg_color=None, font=None):
        """Applies a per-row tag style.

        Args:
            item_id: The ID of the item to style.
            bg_color: Background color (hex string or color name).
            fg_color: Text/Foreground color.
            font: Font tuple (name, size, weight).
        """
        tag_name = f"style_{item_id}"
        kw = {}
        if bg_color:
            kw['background'] = bg_color
        if fg_color:
            kw['foreground'] = fg_color
        if font:
            kw['font'] = font

        if kw:
            self.treeview.tag_configure(tag_name, **kw)
            current_tags = list(self.treeview.item(item_id, "tags"))
            if tag_name not in current_tags:
                current_tags.append(tag_name)
                self.treeview.item(item_id, tags=current_tags)


    def enable_cell_editing(self, columns=None, edit_callback=None, permission_callback=None, input_validation=None, format_callback=None): # pylint: disable=line-too-long
        """Enables double-click cell editing.

        Args:
            columns: Column keys allowed for editing, or None for all.
                '#0' is the main tree column.
            edit_callback: Called on confirm as
                callback(row_id, col_key, old, new, row_data); True
                accepts, False rejects, a string accepts and replaces.
            permission_callback: Called before editing as
                callback(row_id, col_key, current, row_data); False
                blocks the edit.
            input_validation: Called per keystroke as
                callback(new_text, row_id, col_key) -> bool.
            format_callback: Called on key release as
                callback(current_text) -> str.
        """
        self.editable_columns = columns
        self.edit_callback = edit_callback
        self.permission_callback = permission_callback
        self.input_validation = input_validation
        self.format_callback = format_callback
        self.treeview.bind("<Double-Button-1>", self._on_double_click)


    def _get_row_data(self, row_id):
        """Helper to retrieve all data for a specific row ID as a dictionary.

        Args:
            row_id: Treeview item id.

        Returns:
            dict: Column key -> cell value ('#0' is the tree text).
        """
        row_values = self.treeview.item(row_id, "values")
        row_text = self.treeview.item(row_id, "text")
        row_data = {'#0': row_text}
        if self.col_keys:
            for i, key in enumerate(self.col_keys):
                if i < len(row_values):
                    row_data[key] = row_values[i]
                else:
                    row_data[key] = ""
        return row_data


    def _on_double_click(self, event): # pylint: disable=too-many-return-statements, too-many-branches, inconsistent-return-statements
        """Handle double-click to spawn entry widget.

        Args:
            event: Tk double-click event (coordinates identify region/row).
        """
        region = self.treeview.identify("region", event.x, event.y)
        # Allow editing only in cells or the text part of the tree hierarchy
        if region not in ("cell", "tree"):
            return

        # If in 'tree' region (column #0), ensure we clicked the text, not the icon/arrow
        if region == "tree":
            elem = self.treeview.identify_element(event.x, event.y)
            if elem != "text":
                return

        column = self.treeview.identify_column(event.x)
        row_id = self.treeview.identify_row(event.y)

        if not row_id:
            return

        if column == '#0':
            col_idx = -1
            current_key = '#0'
        else:
            col_idx = int(column[1:]) - 1
            if self.col_keys and col_idx < len(self.col_keys):
                current_key = self.col_keys[col_idx]
            else:
                current_key = None

        if self.editable_columns is not None:
            if current_key not in self.editable_columns:
                return

        bbox = self.treeview.bbox(row_id, column)
        if not bbox:
            return

        if col_idx == -1:
            current_value = self.treeview.item(row_id, "text")
        else:
            values = self.treeview.item(row_id, "values")
            current_value = values[col_idx] if values else ""

        if self.permission_callback:
            row_data = self._get_row_data(row_id)
            if not self.permission_callback(row_id, current_key, str(current_value), row_data):
                return

        self._current_edit_row = row_id
        self._current_edit_col = current_key

        validate_kw = {}
        if self.input_validation:
            validate_kw = {'validate': 'key', 'validatecommand': self._vcmd}

        self.entry_popup_var = ctk.StringVar(value=str(current_value))

        self.entry_popup = ctk.CTkEntry(
            self.treeview,
            width=bbox[2],
            height=bbox[3],
            fg_color=self.bg_color,
            bg_color=self.bg_color,
            text_color=self.text_color,
            corner_radius=5,
            textvariable=self.entry_popup_var,
            **validate_kw
        )
        self.entry_popup.place(x=bbox[0], y=bbox[1])
        self.entry_popup.focus()
        self.entry_popup.icursor('end')
        self.entry_popup.bind("<KeyRelease>", self._on_key_release)
        self.entry_popup.bind("<Return>", lambda e: self._on_edit_confirm(row_id, col_idx))
        self.entry_popup.bind("<FocusOut>", lambda e: self._on_edit_cancel())
        self.entry_popup.bind("<Escape>", lambda e: self._on_edit_cancel())

        return "break" # Prevent default double-click behavior (like expansion)


    def _on_edit_confirm(self, row_id, col_idx): # pylint: disable=too-many-branches
        """Save edited value back to treeview with optional validation.

        Args:
            row_id: Edited treeview item id.
            col_idx: Column index (-1 = the '#0' tree column).
        """
        new_value = self.entry_popup.get() if self.entry_popup is not None else None

        if col_idx == -1:
            col_key = '#0'
            old_value = self.treeview.item(row_id, "text")
        else:
            if self.col_keys and col_idx < len(self.col_keys):
                col_key = self.col_keys[col_idx]
            else:
                col_key = f'#{col_idx + 1}'
            values = list(self.treeview.item(row_id, "values"))
            while len(values) <= col_idx:
                values.append("")
            old_value = values[col_idx]

        row_data = self._get_row_data(row_id)

        if self.edit_callback:
            result = self.edit_callback(row_id, col_key, old_value, new_value, row_data)
            if result is False:
                self._on_edit_cancel()
                return
            if isinstance(result, str):
                new_value = result
            # else: True -> accept as is

        if col_idx == -1:
            self.treeview.item(row_id, text=str(new_value) if new_value is not None else "")
        else:
            values = list(self.treeview.item(row_id, "values"))
            while len(values) <= col_idx:
                values.append("")
            values[col_idx] = new_value if new_value is not None else ""
            self.treeview.item(row_id, values=values)

        if str(new_value) != str(old_value):
            if col_key:
                self._modified_cells.add((row_id, col_key))

        self._on_edit_cancel()


    def _on_edit_cancel(self):
        """Destroy entry widget."""
        if self.entry_popup:
            self.entry_popup.destroy()
            self.entry_popup = None
            self.entry_popup_var = None


    def filter_view(self, condition_func):
        """
        Apply a filter to the treeview items.

        Rows that do not satisfy the condition_func will be hidden (detached).
        This method first restores all previously hidden items to ensure
        the filter is applied to the full dataset. It also saves the condition
        for future insertions.

        In windowing mode the filter runs against the full Python store
        (including rows that scrolled out of the widget), and matches are
        rendered as a fresh window: widget rows are replaced by the filtered
        result (oldest first, capped at window_size), evicted rows stay in
        the store. Clearing the filter re-renders the trailing window.

        Args:
            condition_func: A function that takes (text, values) and returns bool.
                            True = Show row, False = Hide row.
        """
        if self.window_size is not None:
            self.filter_store(condition_func)
            return
        self.clear_filters()
        self._filter_condition = condition_func

        def get_all_items(parent=""):
            items = []
            children = self.treeview.get_children(parent)
            for child in children:
                items.append(child)
                items.extend(get_all_items(child))
            return items

        all_items = get_all_items()
        items_to_hide = []

        for item_id in all_items:
            values = self.treeview.item(item_id, "values")
            text = self.treeview.item(item_id, "text")

            if not condition_func(text, values):
                parent = self.treeview.parent(item_id)
                index = self.treeview.index(item_id)
                items_to_hide.append((item_id, parent, index))
        for item_data in items_to_hide:
            item_id = item_data[0]
            if self.treeview.exists(item_id):
                self.treeview.detach(item_id)
                self._hidden_items.append(item_data)


    def filter_store(self, condition_func) -> int:
        """
        Filter the full Python store and render matches (windowing mode).

        Scans every stored row (including rows that scrolled out of the
        widget), replaces the widget content with the matches (oldest
        first, capped at window_size), and arms condition_func for future
        live inserts. Hidden-item bookkeeping is reset: in store-filtered
        state there is nothing hidden, only not-rendered.

        Args:
            condition_func: A function that takes (text, values) and returns
                bool. True = show row.

        Returns:
            int: Number of matching rows (not the rendered count).
        """
        self._filter_condition = condition_func
        self._hidden_items.clear()
        self.treeview.delete(*self.treeview.get_children())
        matched = [row for row in self._store
                   if condition_func(row.get('text', ''), row.get('values', []))]
        for row in matched[-self.window_size:] if self.window_size else matched:
            self.treeview.insert('', 'end', text=row.get('text', ''),
                                 values=list(row.get('values', [])),
                                 open=bool(row.get('open', False)))
        return len(matched)

    def clear_filters(self):
        """
        Clear active filters and restore all hidden items.

        In windowing mode restores the trailing window from the store
        (newest window_size rows) and drops the live-insert condition.
        """
        self._filter_condition = None

        if self.window_size is not None:
            self._hidden_items.clear()
            self.treeview.delete(*self.treeview.get_children())
            for row in self._store[-self.window_size:]:
                self.treeview.insert('', 'end', text=row.get('text', ''),
                                     values=list(row.get('values', [])),
                                     open=bool(row.get('open', False)))
            return

        if not self._hidden_items:
            return

        # Reverse hidden items list before sorting.
        # This ensures that for items with the same index (e.g. appended while filtered),
        # they are restored in LIFO order (Last In, First Out relative to the hidden stack),
        # which effectively puts them back in FIFO order (First In, First Out) into the tree
        # because inserting at index X pushes previous items at X down.
        self._hidden_items.reverse()

        # Sort hidden items by index to attempt maintaining relative order upon restoration
        self._hidden_items.sort(key=lambda x: x[2])

        for item_id, parent, index in self._hidden_items:
            if self.treeview.exists(item_id):
                try:
                    if not self.treeview.exists(parent) and parent != '':
                        pass
                    self.treeview.move(item_id, parent, index)
                except: # pylint: disable=bare-except
                    pass

        self._hidden_items.clear()


    def load_rows(self, rows: list) -> None:
        """
        Replaces the store content with externally loaded rows (CSV log).

        Used for offline analysis: load a saved log file, then filter it
        with the same rules UI. Ongoing live traffic appends on top via
        the normal insert path (append mode for the session).

        Args:
            rows: Row dicts with 'values' (and optional 'text'), oldest
                first -- e.g. parsed from a previously saved CSV export.
                Replaces the current store; the widget shows the trailing
                window of the loaded data.
        """
        self._store.clear()
        self._store_seq = 0
        for item in rows:
            if isinstance(item, dict):
                self._store_append(item)
        self._hidden_items.clear()
        self._filter_condition = None
        self.treeview.delete(*self.treeview.get_children())
        window = self._store[-self.window_size:] if self.window_size else self._store
        for row in window:
            self.treeview.insert('', 'end', text=row.get('text', ''),
                                 values=list(row.get('values', [])),
                                 open=bool(row.get('open', False)))

    def get_modified_cells(self):
        """
        Get a list of cells modified by the user.

        Returns:
            list: A list of tuples (row_id, column_key) indicating modified cells.
        """
        return list(self._modified_cells)


    def clear_modified_cells(self):
        """
        Clear the list of modified cells.

        Typically called after synchronizing data with an external source.
        """
        self._modified_cells.clear()


    def is_cell_modified(self, row_id, col_key):
        """
        Check if a specific cell has been modified.

        Args:
            row_id: The ID of the row.
            col_key: The key of the column.

        Returns:
            bool: True if modified, False otherwise.
        """
        return (row_id, col_key) in self._modified_cells
