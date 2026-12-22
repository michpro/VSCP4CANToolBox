"""Canvas grid table with variable row heights (no Tk, no ttk styling).

ttk.Treeview renders one fixed-height row for every item (global style
rowheight): a wrapped description either clips or stretches every row,
including unrelated tabs sharing the style. This widget renders the DM
table on a Canvas + grid of Labels instead: each grid row sizes itself
to its own content, so a 3-line description only stretches its own row.

Compatibility: exposes the treeview-shaped surface tab_base/tab_dm use
(insert_items/delete_all_items/enable_cell_editing/set/item/selection/
focus/exists/identify/get_children/parent/see + a .treeview self-alias
for binds and a <<TreeviewSelect>> virtual event on selection). Other
tabs keep CTkTreeview; only the DM tab switches to this widget.

@file wrap_table.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import tkinter as tk
import customtkinter as ctk


class CTkWrapTable(ctk.CTkFrame): # pylint: disable=too-many-instance-attributes, too-many-ancestors
    """
    Grid table with per-row heights, group rows and inline cell editing.

    Rows are grid rows of Labels inside a canvas-hosted frame (the user
    pattern for dynamic heights); the Description label wraps to its
    column width, so long rule texts stay fully visible without panel
    duplication or hover overlays.
    """

    def __init__(self, master, header=None, xscroll=False): # pylint: disable=too-many-arguments
        """
        Initializes the wrap table.

        Args:
            master: Parent widget.
            header: Column tuples (id, title, width, minwidth, anchor,
                cell_anchor) — same shape as CTkTreeview headers.
            xscroll: Kept for call compatibility (unused, no h-scroll).
        """
        _ = xscroll
        super().__init__(master)
        self.header = list(header) if header is not None else []
        self.col_ids = [col[0] for col in self.header[1:]]
        self.treeview = self
        self._rows: dict = {}
        self._order: list = []
        self._seq = 0
        self._focus_id = ''
        self._selected: list = []
        self._open: dict = {}
        self._wrap_col = len(self.header) - 1 if 1 < len(self.header) else -1
        self.editable_columns = None
        self.edit_callback = None
        self.permission_callback = None
        self.input_validation = None
        self.format_callback = None
        self._edit_popup = None
        self._right_handlers = []

        self.bg_color = self._apply_appearance_mode(ctk.ThemeManager.theme['CTkFrame']['fg_color'])
        self.text_color = self._apply_appearance_mode(ctk.ThemeManager.theme['CTkLabel']['text_color'])
        self.selected_color = self._apply_appearance_mode(ctk.ThemeManager.theme['CTkButton']['fg_color'])

        self.canvas = tk.Canvas(self, highlightthickness=0,
                                bg=self._apply_appearance_mode(self.bg_color))
        self.canvas.pack(side='left', fill='both', expand=True)
        self.scrollbar = ctk.CTkScrollbar(self, command=self.canvas.yview, width=16)
        self.scrollbar.pack(side='right', fill='y')
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.body = ctk.CTkFrame(self.canvas, fg_color='transparent')
        self._window = self.canvas.create_window((0, 0), window=self.body, anchor='nw')
        self.body.bind('<Configure>',
                      lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>',
                         lambda e: self.canvas.itemconfigure(self._window, width=e.width))
        self.canvas.bind_all('<MouseWheel>', self._on_wheel, add='+')
        self.canvas.bind('<Button-1>', lambda e: self._click_empty(e))

        for idx, col in enumerate(self.header):
            width = int(col[2]) if 2 < len(col) else 100
            head_anchor = {'center': 'center', 'w': 'w', 'e': 'e'}.get(
                str(col[4] if 4 < len(col) else 'center'), 'center')
            head = tk.Label(self.body, text=str(col[1]), anchor=head_anchor,
                            font=('TkDefaultFont', 10),
                            relief='raised', bd=1,
                            bg=self._heading_bg(),
                            padx=8 if 'name' == col[0] else 2)
            head.grid(row=0, column=idx, sticky='nsew', padx=0, pady=0)
            self.body.grid_columnconfigure(idx, weight=0, minsize=width)
        self._next_row = 1
        self._col_widths = [int(col[2]) if 2 < len(col) else 100 for col in self.header]


    def _heading_bg(self) -> str:
        """
        Heading background sampled from the ttk Treeview style.

        Registers/Remote Variables render ttk headings; sampling the
        live style keeps this table identical. System color names (not
        hex) so the heading follows the Windows theme like the rest.

        Returns:
            str: Tk color name (system color, never a hardcoded hex).
        """
        try:
            from tkinter import ttk as _ttk
            bg = _ttk.Style().lookup('Treeview.Heading', 'background')
            if bg:
                return str(bg)
        except Exception: # pylint: disable=broad-except
            pass
        return 'SystemButtonFace'


    def _on_wheel(self, event) -> None:
        """Scrolls the canvas on mouse wheel (Windows/macOS delta).

        Args:
            event: Tk wheel event carrying delta.
        """
        try:
            self.canvas.yview_scroll(-1 if 0 < event.delta else 1, 'units')
        except Exception: # pylint: disable=broad-except
            pass


    # ------------------------------------------------------------------
    # Row model (treeview-shaped ids)
    # ------------------------------------------------------------------

    def _new_id(self) -> str:
        """Monotonic row id (I001, I002, ... — like ttk)."""
        self._seq += 1
        return f'I{self._seq:03d}'


    def insert_items(self, items, parent='', auto_scroll=False, apply_filter=True) -> None:
        """
        Inserts row dicts ({text, values, open, child}) under a parent.

        Args:
            items: Row dicts; 'child' nests group children.
            parent: Parent row id ('' for top level).
            auto_scroll: Scrolls the last row into view when True.
            apply_filter: Kept for call compatibility (unused).
        """
        _ = apply_filter
        last = ''
        for item in items:
            if not isinstance(item, dict):
                continue
            row_id = self._new_id()
            self._rows[row_id] = {'text': str(item.get('text', '')),
                                  'values': list(item.get('values', [])),
                                  'parent': parent,
                                  'children': [],
                                  'open': bool(item.get('open', False))}
            self._order.append(row_id)
            if parent and parent in self._rows:
                self._rows[parent]['children'].append(row_id)
            if parent:
                self._open.setdefault(parent, self._rows[parent].get('open', False))
            last = row_id
            for child in item.get('child', []):
                self.insert_items([child], parent=row_id)
        self._rebuild()
        if auto_scroll and last:
            self.see(last)


    def delete_all_items(self) -> None:
        """Removes every row and clears selection/focus."""
        self._rows.clear()
        self._order.clear()
        self._selected = []
        self._focus_id = ''
        self._open.clear()
        self._rebuild()


    def _visible_rows(self) -> list:
        """Top-level rows plus children of open groups, in order."""
        result = []
        for row_id in self._order:
            info = self._rows.get(row_id, None)
            if info is None:
                continue
            if info['parent']:
                continue
            result.append(row_id)
            if self._open.get(row_id, True):
                result.extend(info['children'])
        return result


    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _cap_label_height(self, label, text, wraplength) -> None:
        r"""
        Caps a cell label height to its exact text lines (in place).

        CTkLabel pads one line to 28 px whatever the font; capping the
        height to lines * linespace keeps single-line rows tight and
        multi-line rows content-sized. Measured with the label's own
        font (the CTk default is wider than TkDefaultFont, so a foreign
        metric would clip wrapped text). A segment wider than wraplength
        re-wraps on word breaks — its line count is unpredictable, so
        such labels keep their natural height.

        Args:
            label: Freshly created cell label.
            text: Cell text (explicit \\n splits lines).
            wraplength: Wrap width in px, or None without wrapping.
        """
        try:
            import tkinter.font as tkfont
            fnt = tkfont.Font(font=label.cget('font'))
            linespace = int(fnt.metrics('linespace'))
            fits = True
            lines = 0
            for seg in str(text).split('\n'):
                if wraplength and int(wraplength) < int(fnt.measure(seg)):
                    fits = False
                else:
                    lines += 1
            if fits:
                label.configure(height=max(1, lines) * linespace)
        except Exception: # pylint: disable=broad-except
            pass


    def _rebuild(self) -> None:
        """Re-grids header + visible rows (per-row heights from content)."""
        for widget in self.body.grid_slaves():
            info = widget.grid_info()
            if 0 < int(info.get('row', 0)):
                widget.destroy()
        grid_row = 1
        for row_id in self._visible_rows():
            info = self._rows[row_id]
            is_group = not info['parent'] and bool(info['children'])
            marker = ''
            if is_group:
                marker = '▾ ' if self._open.get(row_id, True) else '▸ '
            selected = row_id in self._selected
            head_text = f'{marker}{info["text"]}'
            head_label = ctk.CTkLabel(self.body, text=head_text,
                                      anchor='nw',
                                      fg_color=self._row_bg(selected),
                                      text_color=self._row_fg(selected))
            self._cap_label_height(head_label, head_text, None)
            head_label.grid(row=grid_row, column=0, sticky='nsew', padx=1, pady=1)
            head_label._wrap_row_id = row_id  # noqa: SLF001 — edit hit-test
            head_label._wrap_col_key = '#0'  # noqa: SLF001 — edit hit-test
            head_label.bind('<Button-1>',
                            lambda e, row=row_id, col=0: self._on_cell_click(e, row, col))
            head_label.bind('<Button-3>',
                            lambda e, row=row_id: self._on_right_click(e, row))
            if is_group:
                head_label.bind('<Double-Button-1>',
                                lambda _e, row=row_id: self._on_group_toggle(row))
            for pos, key in enumerate(self.col_ids, start=1):
                text = str(info['values'][pos - 1]) \
                    if pos - 1 < len(info['values']) else ''
                cell_anchor = self.header[pos][5] \
                    if 5 < len(self.header[pos]) else 'w'
                cell_font = self._cell_font(key, text)
                if pos - 1 == self._wrap_col - 1 and text:
                    wraplength = max(self._col_widths[pos] - 12, 40)
                    label = ctk.CTkLabel(self.body, text=text, anchor='nw',
                                         justify='left', font=cell_font,
                                         fg_color=self._row_bg(selected),
                                         text_color=self._row_fg(selected),
                                         wraplength=wraplength)
                    self._cap_label_height(label, text, wraplength)
                else:
                    label = ctk.CTkLabel(self.body, text=text, anchor=cell_anchor,
                                         font=cell_font,
                                         fg_color=self._row_bg(selected),
                                         text_color=self._row_fg(selected))
                    self._cap_label_height(label, text, None)
                label.grid(row=grid_row, column=pos, sticky='nsew',
                           padx=1, pady=1)
                label._wrap_row_id = row_id  # noqa: SLF001 — edit hit-test
                label._wrap_col_key = key  # noqa: SLF001 — edit hit-test
                label.bind('<Button-1>',
                           lambda e, row=row_id, col=pos: self._on_cell_click(e, row, col))
                label.bind('<Button-3>',
                           lambda e, row=row_id: self._on_right_click(e, row))
                if is_group:
                    label.bind('<Double-Button-1>',
                               lambda _e, row=row_id: self._on_group_toggle(row),
                               add='+')
            grid_row += 1
        self.body.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))

    def _cell_font(self, key: str, text: str):
        """Cell font: default UI font, smaller for the sync dots.

        The sync glyphs (●/⬤) render oversized at the UI font size;
        the ttk treeview drew them at its smaller row font. A dedicated
        size keeps the dots subtle without shrinking the row text.

        Args:
            key: Column key.
            text: Cell text.

        Returns:
            tuple: Tk font description.
        """
        if 'toSync' == key and text.strip() in ('●', '⬤'):
            return ('TkDefaultFont', 10)
        return None

    def _row_bg(self, selected: bool):
        """Cell background (always transparent, like the ttk treeview).

        Args:
            selected: Row selection state (ignored on purpose).

        Returns:
            str: Always 'transparent'.
        """
        _ = selected
        return 'transparent'

    def _row_fg(self, selected: bool):
        """Cell text color: blue highlight when selected (ttk map).

        Args:
            selected: Row selection state.

        Returns:
            str: Selected or default text color.
        """
        if selected:
            return self.selected_color
        return self.text_color


    def _on_group_toggle(self, row_id: str) -> None:
        """Folds/unfolds a group row and refreshes selection info.

        Args:
            row_id: Group row id.
        """
        self._open[row_id] = not self._open.get(row_id, True)
        self._focus_id = row_id
        self._selected = [row_id]
        self._rebuild()
        self.event_generate('<<TreeviewSelect>>')


    def _on_cell_click(self, event, row_id: str, _col: int) -> None:
        """Selects a row (Ctrl toggles, Shift extends) and notifies listeners.

        Args:
            event: Click event (may carry Ctrl/Shift state).
            row_id: Clicked row id.
            _col: Clicked column (unused for selection).
        """
        state = int(getattr(event, 'state', 0) or 0) if event is not None else 0
        ctrl = bool(state & 0x0004)
        shift = bool(state & 0x0001)
        if ctrl:
            if row_id in self._selected:
                self._selected = [rid for rid in self._selected if rid != row_id]
            else:
                self._selected = [*self._selected, row_id]
            self._focus_id = row_id
        elif shift and self._focus_id in self._rows:
            visible = self._visible_rows()
            try:
                first = visible.index(self._focus_id)
                last = visible.index(row_id)
            except ValueError:
                first = last = -1
            if 0 <= first and 0 <= last:
                lo, hi = (first, last) if first <= last else (last, first)
                self._selected = visible[lo:hi + 1]
            else:
                self._selected = [row_id]
        else:
            self._focus_id = row_id
            self._selected = [row_id]
        self._rebuild()
        self.event_generate('<<TreeviewSelect>>')

    def _on_right_click(self, event, row_id: str) -> None:
        """Selects the row and forwards the menu event in canvas coords.

        Args:
            event: Right-click event on a cell label.
            row_id: Right-clicked row id.
        """
        if row_id not in self._selected:
            self._focus_id = row_id
            self._selected = [row_id]
            self._rebuild()
            self.event_generate('<<TreeviewSelect>>')
        try:
            x = int(event.x_root - self.canvas.winfo_rootx())
            y = int(event.y_root - self.canvas.winfo_rooty())
        except Exception: # pylint: disable=broad-except
            return
        fake = type('E', (), {'x': x, 'y': y, 'widget': self.canvas,
                              'x_root': event.x_root,
                              'y_root': event.y_root})()
        for handler in self._right_handlers:
            try:
                handler(fake)
            except Exception: # pylint: disable=broad-except
                pass


    def _click_empty(self, event) -> None:
        """Deselects when the click lands on canvas, not on a cell label.

        Args:
            event: Tk click event.
        """
        if event.widget is self.canvas:
            self._on_empty_click()


    def _on_empty_click(self, _event=None) -> None:
        """Clears selection when the canvas background is clicked.

        Args:
            _event: Tk click event (unused).
        """
        self._selected = []
        self.event_generate('<<TreeviewSelect>>')


    # ------------------------------------------------------------------
    # Treeview-shaped surface used by tab_base/tab_dm
    # ------------------------------------------------------------------

    def get_children(self, row_id: str = '') -> tuple:
        """
        Children ids (top level when row_id is '').

        Args:
            row_id: Parent row id or '' for roots.

        Returns:
            tuple: Child row ids in insertion order.
        """
        if not row_id:
            return tuple(rid for rid in self._order
                         if rid in self._rows and not self._rows[rid]['parent'])
        info = self._rows.get(row_id, None)
        return tuple(info['children']) if info else ()


    def parent(self, row_id: str) -> str:
        """
        Parent id ('' for top-level rows).

        Args:
            row_id: Row id.

        Returns:
            str: Parent id or ''.
        """
        info = self._rows.get(row_id, None)
        return str(info['parent']) if info else ''


    def item(self, row_id: str, option: str | None = None):
        """
        Row text/values (ttk.item shape).

        Args:
            row_id: Row id.
            option: 'text', 'values', or None for the full dict.

        Returns:
            Row text, values list, or {'text', 'values'}.
        """
        info = self._rows.get(row_id, {'text': '', 'values': []})
        if 'text' == option:
            return str(info['text'])
        if 'values' == option:
            return list(info['values'])
        return {'text': str(info['text']), 'values': list(info['values'])}


    def set(self, row_id: str, column=None, value=None):
        """
        Updates one cell value (column key or '#N' accepted).

        Args:
            row_id: Row id.
            column: Column key or '#N' id.
            value: New cell text.
        """
        info = self._rows.get(row_id, None)
        if info is None:
            return
        idx = -1
        if isinstance(column, str) and column.startswith('#'):
            try:
                idx = int(column[1:]) - 1
            except (ValueError, TypeError):
                idx = -1
        elif column in self.col_ids:
            idx = self.col_ids.index(column)
        if 0 <= idx:
            while len(info['values']) <= idx:
                info['values'].append('')
            new_text = str(value) if value is not None else ''
            if info['values'][idx] == new_text:
                return
            info['values'][idx] = new_text
            self._rebuild()


    def set_many(self, row_id: str, values: dict) -> None:
        """
        Updates several cells of one row with a single rebuild.

        Per-cell set() re-grids the whole table, so a row refresh with
        N columns costs N destroy/rebuild cycles (visible as a full
        table flicker on every checkbox click). This writes the model
        first and rebuilds once.

        Args:
            row_id: Row id.
            values: {column key: new cell text}.
        """
        info = self._rows.get(row_id, None)
        if info is None or not values:
            return
        changed = False
        for column, value in values.items():
            idx = -1
            if isinstance(column, str) and column.startswith('#'):
                try:
                    idx = int(column[1:]) - 1
                except (ValueError, TypeError):
                    idx = -1
            elif column in self.col_ids:
                idx = self.col_ids.index(column)
            if 0 <= idx:
                while len(info['values']) <= idx:
                    info['values'].append('')
                new_text = str(value) if value is not None else ''
                if info['values'][idx] != new_text:
                    info['values'][idx] = new_text
                    changed = True
        if changed:
            self._rebuild()


    def selection(self) -> tuple:
        """Selected row ids."""
        return tuple(self._selected)


    def select_row(self, row_id: str) -> None:
        """
        Selects one row: focus + selection + event, like a user click.

        Args:
            row_id: Row id to select.
        """
        if row_id not in self._rows:
            return
        self._focus_id = row_id
        self._selected = [row_id]
        self._rebuild()
        self.event_generate('<<TreeviewSelect>>')


    def selection_remove(self, _items) -> None:
        """Clears the selection.

        Args:
            _items: Items to remove (ignored; the whole selection clears,
                matching how the DM tab uses it).
        """
        self._selected = []


    def focus(self, row_id: str | None = None) -> str:
        """
        Focused row id (setter form focuses the row).

        Args:
            row_id: Optional row id to focus.

        Returns:
            str: Focused row id.
        """
        if row_id is not None:
            self._focus_id = row_id
        return self._focus_id


    def exists(self, row_id: str) -> bool:
        """
        Whether the row id is still present.

        Args:
            row_id: Row id.

        Returns:
            bool: True when present.
        """
        return row_id in self._rows


    def identify(self, what: str, x: int, y: int):
        """
        Hit-tests coordinates against cell labels (subset of ttk identify).

        Used by the tab context menu to resolve the right-clicked row:
        tab_base reads identify('row', x, y) into selected_row_id.

        Args:
            what: Only 'row' is supported.
            x: Canvas-relative x (screen coords also accepted).
            y: Canvas-relative y (screen coords also accepted).

        Returns:
            str: Row id under the cursor or ''.
        """
        if 'row' != what:
            return ''
        try:
            root_x = self.canvas.winfo_rootx() + int(x)
            root_y = self.canvas.winfo_rooty() + int(y)
        except (ValueError, TypeError):
            return ''
        for widget in self.body.grid_slaves():
            try:
                row_id = getattr(widget, '_wrap_row_id', None)
                if not row_id:
                    continue
                wx, wy = widget.winfo_rootx(), widget.winfo_rooty()
                if wx <= root_x <= wx + widget.winfo_width() \
                        and wy <= root_y <= wy + widget.winfo_height():
                    return str(row_id)
            except Exception: # pylint: disable=broad-except
                continue
        return ''


    def identify_row(self, _y: int) -> str:
        """
        Row under a y coordinate (unused: clicks bind per label).

        Args:
            _y: Y coordinate in widget space (ignored).

        Returns:
            str: Always '' (empty-space clicks clear via canvas bind).
        """
        return ''


    def see(self, _row_id: str) -> None:
        """
        Scrolls a row into view (best effort tail scroll).

        Args:
            _row_id: Row id (unused beyond tail positioning).
        """
        try:
            self.canvas.yview_moveto(1.0)
        except Exception: # pylint: disable=broad-except
            pass


    def bind(self, sequence: str, func=None, add=True):  # noqa: A003 — ttk.bind shape
        """
        Binds widget events (binds selection on the canvas).

        Args:
            sequence: Tk event pattern.
            func: Callback.
            add: Bind add flag.

        Returns:
            Bind handle from the underlying widget.
        """
        if '<<TreeviewSelect>>' == sequence:
            return tk.Widget.bind(self, sequence, func, add)
        if '<Button-3>' == sequence and callable(func):
            self._right_handlers.append(func)
            return None
        return self.canvas.bind(sequence, func, add)


    # ------------------------------------------------------------------
    # Inline editing (Action column)
    # ------------------------------------------------------------------

    def enable_cell_editing(self, columns=None, edit_callback=None, permission_callback=None,
                            input_validation=None, format_callback=None) -> None:
        """
        Arms double-click editing for listed value columns.

        Args:
            columns: Column keys allowed for editing.
            edit_callback: Commit callback (row, col, old, new, data).
            permission_callback: Gate callback before editing.
            input_validation: Keystroke validator.
            format_callback: Key-release formatter.
        """
        self.editable_columns = columns
        self.edit_callback = edit_callback
        self.permission_callback = permission_callback
        self.input_validation = input_validation
        self.format_callback = format_callback
        self.canvas.bind('<Double-Button-1>', self._on_double_click)


    def _on_double_click(self, event) -> None:
        """Opens an entry popup over the Action cell under the cursor.

        Args:
            event: Tk double-click event (root coordinates identify the cell).
        """
        try:
            widget = event.widget.winfo_containing(event.x_root, event.y_root)
        except Exception: # pylint: disable=broad-except
            return
        row_id = getattr(widget, '_wrap_row_id', None)
        col_key = getattr(widget, '_wrap_col_key', None)
        if row_id is None or self.editable_columns is not None \
                and col_key not in self.editable_columns:
            return
        data = {key: (self._rows[row_id]['values'][pos]
                      if pos < len(self._rows[row_id]['values']) else '')
                for pos, key in enumerate(self.col_ids)}
        data['#0'] = self._rows[row_id]['text']
        if self.permission_callback is not None:
            try:
                if not self.permission_callback(row_id, col_key,
                                                 data.get(col_key, ''), data):
                    return
            except Exception: # pylint: disable=broad-except
                return
        self._open_editor(widget, row_id, col_key, str(data.get(col_key, '')))


    def _open_editor(self, widget, row_id: str, col_key: str, current: str) -> None:
        """
        Entry popup with keystroke validation (mirrors CTkTreeview).

        Args:
            widget: Cell label being edited.
            row_id: Row id.
            col_key: Column key.
            current: Current cell text.
        """
        self._close_editor()
        var = tk.StringVar(value=current)
        entry = ctk.CTkEntry(widget, textvariable=var, width=widget.winfo_width())
        entry.place(relx=0, rely=0, relwidth=1, relheight=1)
        entry.focus_set()
        entry.select_range(0, 'end')
        self._edit_popup = (entry, var, widget, row_id, col_key, current)

        def commit(_event=None, entry=entry, var=var) -> None:
            self._commit_editor(entry, var)

        entry.bind('<Return>', commit)
        entry.bind('<FocusOut>', commit)
        entry.bind('<Escape>', lambda _e: self._close_editor())


    def _commit_editor(self, entry, var) -> None:
        """Validates and commits the popup value, then refreshes.

        Args:
            entry: Popup entry widget.
            var: StringVar holding the edited text.
        """
        popup = getattr(self, '_edit_popup', None)
        if popup is None:
            return
        _, _, _, row_id, col_key, old = popup
        new_text = var.get()
        if self.input_validation is not None:
            try:
                if not self.input_validation(new_text, row_id, col_key):
                    entry.configure(border_color='red')
                    return
            except Exception: # pylint: disable=broad-except
                pass
        self._close_editor()
        if self.edit_callback is not None:
            data = {key: (self._rows[row_id]['values'][pos]
                          if pos < len(self._rows[row_id]['values']) else '')
                    for pos, key in enumerate(self.col_ids)}
            try:
                outcome = self.edit_callback(row_id, col_key, old, new_text, data)
            except Exception: # pylint: disable=broad-except
                outcome = False
            if False is not outcome and True is not outcome:
                self.set(row_id, col_key, outcome)


    def _close_editor(self) -> None:
        """Destroys the entry popup without committing."""
        popup = getattr(self, '_edit_popup', None)
        self._edit_popup = None
        if popup is not None:
            try:
                popup[0].destroy()
            except Exception: # pylint: disable=broad-except
                pass


    def set_wrapped_lines(self, _lines: int) -> None:
        """
        No-op compatibility shim: rows size themselves to content.

        Args:
            _lines: Ignored (kept so tab_dm needs no branching).
        """
