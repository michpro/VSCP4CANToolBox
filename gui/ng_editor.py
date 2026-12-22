"""
DM Next Generation rule editor.

The NG editor (action section, condition rows, dictionary picker, live
preview) lives here instead of inside DMTab, which had grown into a
monolith. It reaches the rest of the tab only through the host functions
passed to build() -- never through a DMTab reference -- so it can be
built and tested on its own.

@file ng_editor.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import customtkinter as ctk
import vscp
from CTkMessagebox import CTkMessagebox

from gui.dm_labels import action_name, action_param_items, ng_match_short, wrap_lines
from gui.dm_write import ng_move_condition, ng_remove_condition
from gui.popup import CTkFloatingWindow
from gui.tooltip import ToolTip
from vscp.dm_codec import NG_BASIC_NAMES, NG_PAR_NAMES, encode_ng_rule

# Comparison choices shown as symbols: the narrow column keeps the full
# meaning (">=" instead of "GREATER_EQUAL"), the model keeps the names.
# MASK shows "~" (not "&", which reads as the AND logic operator).
NG_BASIC_SYMBOLS = {"UNDEFINED": "?", "EQUAL": "=", "LOWER": "<",
                    "GREATER": ">", "LOWER_EQUAL": "<=",
                    "GREATER_EQUAL": ">=", "MASK": "~"}
NG_SYMBOL_NAMES = {symbol: name for name, symbol in NG_BASIC_SYMBOLS.items()}
# Human explanation per symbol, shown as the combo tooltip.
NG_SYMBOL_TIPS = {
    "?": "Undefined comparison: the condition never matches.",
    "=": "Equal: the field must be exactly the value.",
    "<": "Lower: the field must be less than the value.",
    ">": "Greater: the field must be greater than the value.",
    "<=": "Lower or equal: the field must be at most the value.",
    ">=": "Greater or equal: the field must be at least the value.",
    "~": "Bit mask: every bit set in the value must also be set in the field.",
}


def ng_basic_choices() -> list:
    """
    Selectable comparison symbols.

    UNDEFINED ("?") is excluded: the engine compare returns FALSE for
    it, so such a condition never matches and silently disables the rule.
    It stays only as the displayed fallback for rules already carrying
    that byte.

    Returns:
        list: Symbol strings in code order.
    """
    return [NG_BASIC_SYMBOLS[NG_BASIC_NAMES[code]]
            for code in sorted(NG_BASIC_NAMES)
            if "UNDEFINED" != NG_BASIC_NAMES[code]]


def ng_field_choices() -> list:
    """
    Selectable event fields, with DATA0..DATA7 instead of DATA[x].

    The engine maps DATA0..DATA6 to DATA[x] with index 0..6
    (dataIndex = eventParId - DATA0, then one shared bounds-checked
    branch), so DATA7 is exactly DATA[x] index 7. Listing the fixed names
    removes the separate index entry from the row; the generic id stays
    as the display fallback for stored indexes beyond the CAN payload.

    Returns:
        list: Field name strings.
    """
    names = [name for name in NG_PAR_NAMES.values()
             if not name.startswith("?") and "UNDEFINED" != name]
    names.remove("DATA[x]")
    names.append("DATA7")
    return names


def ng_field_label(cond: dict) -> str:
    """
    Combo label for a condition field.

    A generic DATA par shows its index as DATA<n> when 0 <= n <= 7
    (canonical form, matching the fixed DATA0..DATA6 ids); an index
    beyond the CAN payload keeps DATA[x] and is never rewritten.

    Args:
        cond: Condition dict ("par", optional "index").

    Returns:
        str: Label shown in the field combo.
    """
    par = str(cond.get("par", "UNDEFINED"))
    if "DATA" == par:
        index = cond.get("index", 0)
        if index is not None and 0 <= int(index) <= 7:
            return f"DATA{int(index)}"
        return "DATA[x]"
    return par


class NGEditor:
    """
    Builds and maintains one NG rule editor.

    All widgets live in the parent frame handed to build(); the tab keeps
    only the entry point and the model (ng_rules, ng_dirty).
    """

    def __init__(self, container_bg_color=None):
        """Creates the editor skeleton; host hooks are wired by build().

        Args:
            container_bg_color: Background color of the hosting panel
                (used for the row widgets).
        """
        self.container_bg_color = container_bg_color
        self.host = {}
        self.rule = None
        self._rows = []
        self._menu = None
        self._grid = None
        self._add_widgets = {}
        self._preview = None
        self._status = None
        self._picker = None

    def build(self, rule: dict, host: dict) -> None:
        """
        Entry point: builds the editor for one rule.

        The rule position is not passed: the few operations that need it
        ask the tab through host['focused_row'] / host['rules'].

        Args:
            rule: Writable rule dict (conditions, action, action_par).
            host: Injected tab functions: action_section(rule, touch,
                is_ng), editor_parent(), editor_scroll(), hex_entry(...),
                insert(), key_for_row(id), parse_key(key), reset_frames(),
                rules(), mark_dirty(), is_dirty(), actions(),
                focused_row(), form_probe(), live_value_entry(cond),
                ng_size(), popup(), set_popup(menu), close_popups(),
                show_editor().
        """
        self.host = dict(host)
        self.rule = rule
        self._build()

    def tree_row(self, rule: dict, pos: int, sync: str) -> dict:
        """
        Tree row dict for one NG rule.

        Args:
            rule: Decoded NG rule.
            pos: 0-based position in the decoded rule list.
            sync: Sync state text for the To Sync column, resolved by the
                tab (it owns the dirty flag and the MDF sync labels).

        Returns:
            dict: Row dict for insert_items.
        """
        action_hex = '0x%02X' % (int(rule.get('action', 0)) & 0xFF)
        # Short summary only: the full condition chain made multi-line
        # cells. The editor preview (with its tooltip) holds the detail.
        summary = '%s -> action %s' % (ng_match_short(rule), action_hex)
        return {'text': f'Rule {pos + 1:d}',
                'values': [ng_match_short(rule), 'rw', action_hex, sync,
                           wrap_lines(summary, 60)]}


    def _preview_text(self, rule: dict) -> str:
        """
        Rule summary with symbols, then the action and its parameter.

        Conditions read as in the row combos ('CLASS <= 20 AND TYPE = 0'),
        so the preview and the editor columns share one vocabulary. The
        suffix names the action and the picked parameter value from the
        MDF (the same names the Action combos show) with the raw bytes
        kept as the exact reference.

        Args:
            rule: Rule dict being edited.

        Returns:
            str: Full summary (not yet wrapped).
        """
        parts = []
        for index, cond in enumerate(rule.get('conditions', [])):
            text = ng_field_label(cond)
            symbol = NG_BASIC_SYMBOLS.get(str(cond.get('basic', '')), '?')
            text += ' %s %d' % (symbol, int(cond.get('value', 0)))
            if 0 < index:
                prev = str(rule['conditions'][index - 1].get('logic', 'LAST'))
                if prev in ('AND', 'OR'):
                    text = '%s %s' % (prev, text)
            parts.append(text)
        prefix = 'WHEN ' + ' '.join(parts) if parts else 'WHEN <no conditions>'
        action = int(rule.get('action', 0)) & 0xFF
        action_par = int(rule.get('action_par', 0)) & 0xFF
        name = action_name(self.host["actions"](), action)
        param = next((str(item[1]) for item in action_param_items(self.host["actions"](), action)
                      if int(item[0]) & 0xFF == action_par), '')
        suffix = '-> action 0x%02X %s' % (action, name)
        suffix += ' par 0x%02X %s' % (action_par, param) if param \
            else ' par 0x%02X' % action_par
        return '%s %s.' % (prefix, suffix)


    def _wrap(self, text: str, per_line: int) -> list:
        """
        Wraps text on word boundaries to a character budget.

        Args:
            text: Text to wrap.
            per_line: Maximum characters per line.

        Returns:
            list: Line strings.
        """
        lines = []
        current = ''
        for word in ' '.join(str(text).split()).split(' '):
            candidate = word if not current else current + ' ' + word
            if len(candidate) <= per_line:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines


    def _clip_preview(self, text: str, lines: int = 3,
                         per_line: int = 48) -> str:
        """
        Wraps the preview to at most the given number of lines.

        The editor panel leaves room for three preview lines before the
        add form starts moving. When the rule does not fit, the
        condition description is what gets clipped ('...'): the
        '-> action ... par ...' suffix is always kept on the last line,
        because that is the summary's conclusion and the part the user
        checks most often.

        Args:
            text: Full summary (conditions + suffix).
            lines: Maximum number of lines.
            per_line: Characters per line (~330 px at the default font).

        Returns:
            str: Wrapped text, with '...' only inside the condition part.
        """
        clean = ' '.join(str(text).split())
        wrapped = self._wrap(clean, per_line)
        if len(wrapped) <= lines:
            return '\n'.join(wrapped)
        head, sep, tail = clean.partition(' -> ')
        tail = '-> ' + tail if sep else ''
        tail_lines = self._wrap(tail, per_line) if tail else []
        if lines <= len(tail_lines):
            kept = '\n'.join(tail_lines[:lines])
            return kept[:lines * (per_line + 1) - 3].rstrip() + '...'
        budget = lines - len(tail_lines)
        head_lines = self._wrap(head, per_line)
        kept = head_lines[:budget]
        if len(head_lines) > budget:
            # Mark the cut on the LAST kept line (an earlier line may
            # already end with a clipped word boundary).
            kept[-1] = kept[-1][:per_line - 3].rstrip() + '...'
        return '\n'.join(kept + tail_lines)


    def _value_entry(self, row, cond: dict, rule: dict, index: int, touch,
                        column: int = 0, grid_row: int = 0, refresh=None,
                        row_widgets: dict | None = None):
        """
        Builds the value entry of one NG condition.

        Width follows the value range: CLASS is a 9-bit field (0..0x1FF,
        max 3 hex digits) so it gets a narrow entry; every other field is
        a byte (0..0xFF, max 2 digits). CLASS values keep the 0x1FF clamp
        the codec enforces (encode_ng_rule rejects larger). PRIORITY is a
        choice: eight named levels from the dictionary, stored numeric.

        Args:
            row: Parent frame.
            cond: Condition dict.
            rule: Writable rule dict.
            index: 0-based condition position.
            touch: Dirty-mark callback.
            column: Grid column inside the row.
            grid_row: Grid row inside the row.
            refresh: Readout refresh callback (defaults to refreshing this
                rule's preview); the add form passes a no-op because its
                probe condition is not part of the rule.

        Returns:
            CTkEntry | CTkComboBox: The value widget.
        """
        if refresh is None:
            refresh = lambda: self._refresh_readouts(rule)
        if 'PRIORITY' == str(cond.get('par', '')):
            # Eight named levels (0 Highest .. 7 Lowest) from the
            # dictionary; the stored value stays numeric. Falls back to
            # the spec names when the dictionary is unavailable.
            fallback = {0: 'Highest', 1: 'Even higher', 2: 'Higher',
                        3: 'Normal high', 4: 'Normal low', 5: 'Lower',
                        6: 'Even lower', 7: 'Lowest'}
            names = {}
            for code in range(8):
                try:
                    names[code] = str(vscp.dictionary.priority_name(code))
                except Exception:  # pylint: disable=broad-except
                    names[code] = fallback[code]
            labels = [f'{code:d} {names[code]}' for code in range(8)]
            by_label = {label: code for label, code in zip(labels, range(8))}
            combo = ctk.CTkComboBox(row, values=labels, state='readonly', width=46,
                                   bg_color=self.container_bg_color,
                                   fg_color=self.container_bg_color)
            current = int(cond.get('value', 0)) & 0xFF
            combo.set(next((label for label, code in by_label.items()
                            if code == current), labels[0]))
            combo.configure(
                command=lambda choice, rule=rule, index=index, by_label=by_label: (
                    rule['conditions'][index].update({'value': by_label[choice]}),
                    touch(), refresh()))
            combo.grid(row=grid_row, column=column, sticky='w', padx=(0, 4), pady=1)
            ToolTip(combo, 'Event priority (0 highest .. 7 lowest).')
            return combo
        wide = 'CLASS' == str(cond.get('par', ''))
        limit = 0x1FF if wide else 0xFF
        entry = self.host["hex_entry"](
            row, int(cond.get('value', 0)), 54,
            lambda val, cond=cond, limit=limit: (
                cond.update({'value': min(val, limit)}),
                touch(), refresh()),
            'Class id (0..0x1FF).' if wide else 'Value compared against the field (0x00..0xFF).',
            name='Value', max_digits=3 if wide else 2,
            notify=False if row_widgets is not None else True,
            limit=limit)
        entry.grid(row=grid_row, column=column, sticky='ew',
                   padx=(0, 0),
                   pady=1)
        entry._ng_cond = cond  # pylint: disable=protected-access
        if str(cond.get('par', '')) in ('CLASS', 'TYPE'):
            # The value column cannot hold a dictionary name, so a small
            # button opens the class/type picker; the entry stays for
            # direct numeric input.
            def show_value(val, cond=cond):
                # Resolve the live entry at pick time: a rebuild between
                # popup open and pick replaces it, and writing into the
                # captured (destroyed) widget would lose the value. The
                # condition dict is the stable identity (rows are rebuilt,
                # the model dicts are not).
                limit_now = 0x1FF if 'CLASS' == str(cond.get('par', '')) else 0xFF
                text = '0x%0*X' % (3 if 0xFF < int(val) else 2,
                                   int(val) & limit_now)
                try:
                    entry = self.host["live_value_entry"](cond)
                    if entry is not None and entry.winfo_exists():
                        # validate='key' rejects the intermediate
                        # states of a programmatic rewrite (empty
                        # text, then concatenation), dropping the
                        # whole write. Suspend it, as the key
                        # formatter does.
                        saved_vcmd = entry.cget('validatecommand')
                        try:
                            entry.configure(validate='none')
                        except Exception:  # pylint: disable=broad-except
                            pass
                        entry.delete(0, 'end')
                        entry.insert(0, text)
                        try:
                            # Restore the validator that was suspended
                            # above instead of rebuilding it from a
                            # helper this module does not import.
                            entry.configure(validate='key',
                                            validatecommand=saved_vcmd)
                        except Exception:  # pylint: disable=broad-except
                            pass
                except Exception:  # pylint: disable=broad-except
                    pass

            pick = ctk.CTkButton(row, text='…', width=20, height=24,
                                command=lambda index=index, cond=cond, cb=show_value:
                                self._open_picker(pick, index, target=cond,
                                                     on_pick=cb))
            pick.grid(row=grid_row, column=column + 1, sticky='w', pady=1)
            if row_widgets is not None:
                row_widgets['value_pick'] = pick
            ToolTip(pick, 'Pick from the VSCP dictionary (id and name).')
        return entry


    def _close_picker(self) -> None:
        """Destroys the open dictionary picker popup, if any.

        The picker belongs to the CLASS/TYPE value widget that opened
        it: rebuilding that widget (field change, editor rebuild) must
        take the popup with it, otherwise it stays on screen and
        pickable into a field that no longer has a picker. Destroy
        (not hide) so the popup's master Button-1 binding goes too.
        """
        picker = getattr(self, '_picker', None)
        self._picker = None
        if picker is not None:
            try:
                picker.destroy()
            except Exception:  # pylint: disable=broad-except
                pass

    def _open_picker(self, anchor, index: int,
                          target: dict | None = None, on_pick=None):
        """
        Opens the dictionary picker for one NG condition's value.

        CLASS lists every class ('id: name'); TYPE lists the types of the
        class already in the row (the dictionary hierarchy is class ->
        type) and says so when no class is set. Picking writes the id into
        the condition and refreshes the row.

        Args:
            anchor: Widget the popup belongs to (row button).
            index: 0-based condition position.

        Returns:
            CTkFloatingWindow | None: The popup, or None when unavailable.
        """
        pos = self._pos()
        if pos is None:
            return None
        self._close_picker()
        rule = self.rule
        cond = target if target is not None else rule['conditions'][index]
        add_widgets = getattr(self, '_add_widgets', None)
        is_form_probe = (add_widgets is not None
                         and cond is add_widgets.get('probe'))
        par = str(cond.get('par', ''))
        entries = []
        try:
            if 'CLASS' == par:
                for item in vscp.dictionary.get():
                    cid = int(item.get('id', -1))
                    if 0 <= cid <= 511:
                        entries.append((cid, str(item.get('class', '')).strip()
                                        or f'class {cid:d}'))
            elif 'TYPE' == par:
                cid = next((int(c['value']) for c in rule['conditions']
                            if 'CLASS' == str(c.get('par', ''))), None)
                classes = [cid] if cid is not None else [
                    int(item.get('id', -1)) for item in vscp.dictionary.get()]
                for class_id in classes:
                    if not 0 <= class_id <= 511:
                        continue
                    for item in vscp.dictionary.class_types(class_id):
                        tid = int(item.get('id', -1))
                        if tid < 0:
                            continue
                        descr = item.get('descr', {})
                        human = str(descr.get('str', '')).strip() \
                            if isinstance(descr, dict) else ''
                        entries.append((tid, human or str(item.get('type', ''))))
        except (ValueError, TypeError, AttributeError):
            entries = []
        popup = CTkFloatingWindow(self.host["editor_parent"]().winfo_toplevel(),
                                  width=260, close_on_release=False)
        scroll = ctk.CTkScrollableFrame(popup.frame, height=220,
                                       fg_color='transparent')
        scroll.pack(fill='both', expand=True)

        def choose(code):
            # CLASS is 9-bit in NG; masking to a byte would turn 510
            # into 254. Other fields are one byte.
            limit = 0x1FF if 'CLASS' == par else 0xFF
            cond.update({'value': int(code) & limit})
            popup.hide()
            if on_pick is not None:
                on_pick(int(code) & limit)
            if target is not None and is_form_probe:
                # Form probe, not a rule row: keep its widgets alive.
                return
            # Rule row: mark it unsaved (the row marker and the write
            # actions depend on it) and rebuild from the model
            # (authoritative), like any other edit.
            self.host["mark_dirty"]()
            self._build()
            self.host["insert"]()

        if not entries:
            ctk.CTkLabel(scroll, text='No dictionary entry available.',
                         anchor='w').pack(fill='x', padx=4)
        seen = set()
        for code, name in sorted(entries):
            label = f'{code:d}: {name}'
            if label in seen:
                continue
            seen.add(label)
            item = ctk.CTkButton(scroll, text=label, anchor='w', corner_radius=0,
                                 border_spacing=0,
                                 command=lambda code=code: choose(code))
            item.pack(fill='x')
            # CTkButton._on_release runs the command only when the widget
            # believes the pointer is inside; a popup that just appeared
            # under the cursor can carry a stale flag and swallow the
            # click. The extra press binding makes the pick reliable.
            item.bind('<Button-1>',
                      lambda _e, code=code: choose(code), add='+')
        popup.popup(anchor.winfo_rootx(), anchor.winfo_rooty() + 26)
        self._picker = popup
        return popup


    def _bind_row_menu(self, index: int,
                          widgets: dict | None = None) -> None:
        """
        Binds a right-click context menu to one condition row.

        The row's move/remove actions live in a popup instead of a
        button strip: the strip needed ~68 px, which pushed the field
        combo below its readable width in the ~330 px editor panel.
        One shared popup per editor (not one per row) built from the
        same CTkFloatingWindow the DM table dropdown uses.

        Args:
            index: 0-based condition position.
            widgets: Optional row widgets to bind the menu to.
        """
        def ensure_menu(menu=None):
            # Created on first use: a CTkFloatingWindow schedules after()
            # callbacks (focus/titlebar) that raise once the window is
            # destroyed, so an editor rebuild must not leave one behind
            # for every rule it ever showed.
            menu = self.host["popup"]() or menu
            if menu is not None:
                return menu
            menu = CTkFloatingWindow(self.host["editor_parent"]().winfo_toplevel(),
                                     width=160)
            menu.bt_up = ctk.CTkButton(menu.frame, text='Move up',
                                      border_spacing=0, corner_radius=0)
            menu.bt_up.pack(expand=True, fill='x')
            menu.bt_down = ctk.CTkButton(menu.frame, text='Move down',
                                        border_spacing=0, corner_radius=0)
            menu.bt_down.pack(expand=True, fill='x')
            menu.bt_remove = ctk.CTkButton(menu.frame, text='Remove',
                                          border_spacing=0, corner_radius=0)
            menu.bt_remove.pack(expand=True, fill='x')
            self.host["set_popup"](menu)
            return menu

        def on_right_click(event, index=index):
            count = len(self.host["rules"]()[self._pos() or 0].get('conditions', []))
            menu = ensure_menu()
            menu.bt_up.configure(command=lambda: (menu.hide(), self._move(index, -1)),
                                 state='normal' if 0 < index else 'disabled')
            menu.bt_down.configure(command=lambda: (menu.hide(), self._move(index, +1)),
                                   state='normal' if index < count - 1 else 'disabled')
            menu.bt_remove.configure(command=lambda: (menu.hide(), self._remove(index)),
                                    state='normal' if 1 < count else 'disabled')
            # The popup Toplevel holds focus, so clicks elsewhere are
            # delivered to the main window, not to the popup's master.
            # Bind the dismissing handler on the APP window while open
            # (same approach as the DM table dropdown) -- never on the
            # popup itself: a click inside it would hide it on press and
            # its button would never run.
            app_window = self.host["editor_parent"]().winfo_toplevel()
            bind_id = app_window.bind('<Button-1>', lambda _e: menu.hide(), '+')

            def unbind(_e=None, app_window=app_window, bind_id=bind_id):
                try:
                    app_window.unbind('<Button-1>', bind_id)
                except Exception:  # pylint: disable=broad-except
                    pass

            menu.bind('<Destroy>', unbind, add='+')
            menu.popup(event.x_root, event.y_root)

        def bind_all(widget):
            widget.bind('<Button-3>', on_right_click)
            try:
                children = widget.winfo_children()
            except Exception:  # pylint: disable=broad-except
                children = []
            for child in children:
                bind_all(child)

        # Row widgets share one grid frame: binding that frame would
        # recurse into every other row and the last registered index
        # would win. Bind only this row's own widgets (and descendants)
        # with this row's index captured.
        for name, widget in (widgets or {}).items():
            if widget is not None and 'frame' != name:
                bind_all(widget)


    def _add(self, par: str, basic: str, value_text: str,
                logic: str) -> None:
        """
        Appends a condition to the focused rule.

        The chaining operator belongs to the previous row (it connects
        to the new one), so it is written there; the new last row gets
        LAST.

        Args:
            par: Field name (NG_PAR_NAMES value).
            basic: Comparison name (NG_BASIC_NAMES value).
            value_text: Value as text (decimal or 0x hex).
            logic: 'AND' or 'OR' chaining from the previous row.
        """
        try:
            value = int(str(value_text).strip(), 0)
        except (ValueError, TypeError):
            # Choice widgets return their label ('5 Lower'): resolve the
            # priority level instead of failing on a non-numeric text.
            value = None
            text = str(value_text).strip()
            if text[:1].isdigit():
                value = int(text.split(' ', 1)[0]) & 0xFF
            if value is None:
                CTkMessagebox(title='Invalid value',
                              message='Condition value: expected integer.',
                              icon='cancel')
                return
        pos = self._pos()
        if pos is None:
            return
        conditions = self.host["rules"]()[pos].get('conditions', [])
        if conditions:
            conditions[-1]['logic'] = str(logic)
        entry = {'logic': 'LAST', 'basic': basic, 'par': par,
                 'value': value, 'first': not conditions}
        if str(par).startswith('DATA') and str(par)[4:].isdigit():
            entry['par'] = 'DATA'
            entry['index'] = int(str(par)[4:]) & 0x07
        conditions.append(entry)
        self.host["rules"]()[pos]['conditions'] = conditions
        self.host["mark_dirty"]()
        self._build()
        self.host["insert"]()


    def _pos(self):
        """Focused rule position, or None when no NG row is focused."""
        try:
            focus = self.host["focused_row"]()
            key = self.host["key_for_row"](focus)
            parts = self.host["parse_key"](key) if key else None
        except Exception:  # pylint: disable=broad-except
            parts = None
        if parts and 'ng' == parts[0] and 1 <= parts[1] <= len(self.host["rules"]()):
            return parts[1] - 1
        return None


    def _remove(self, index: int) -> None:
        """Removes one condition, preserving the chain semantics.

        The last condition of a rule cannot be removed: the NG format has
        no empty rule (NG_SIZE_MIN covers one condition), so the editor
        would hold a state the node can never store.

        Args:
            index: 0-based condition position.
        """
        pos = self._pos()
        if pos is None:
            return
        rule = self.rule
        if 1 >= len(rule.get('conditions', [])):
            return
        rule['conditions'] = ng_remove_condition(rule.get('conditions', []), index)
        self.host["mark_dirty"]()
        self._build()
        self.host["insert"]()


    def _move(self, index: int, delta: int) -> None:
        """Moves one condition up/down, operators staying at positions.

        Args:
            index: Condition position to move.
            delta: -1 up, +1 down.
        """
        pos = self._pos()
        if pos is None:
            return
        rule = self.rule
        rule['conditions'] = ng_move_condition(rule.get('conditions', []),
                                               index, delta)
        self.host["mark_dirty"]()
        self._build()
        self.host["insert"]()

    def _build(self):
        """
        Builds the NG rule editor: action section + condition rows.

        Follows the std/EXT editors: bold section captions, the shared
        two-column Action section (combo + MDF param widget) and one
        editable row per condition. In the NG rule format a condition
        carries the logic operator that combines it with the NEXT one,
        so the operator widget belongs to the row it chains from, a
        removal hands it over (ng_remove_condition) and a move keeps
        operators at their positions (ng_move_condition).

        Conditions: a column-caption row, then one grid row per
        condition sharing those columns (logic, field, comparison,
        value), then a live rule preview and a save-readiness line,
        then the add-condition form. Row actions live in a right-click
        popup (no button strip), so the fields own the full width.
        """
        rule = self.rule
        self._close_picker()
        self.host["reset_frames"]()
        self._rows = []
        self.host["close_popups"]()
        self.host["editor_scroll"]()

        def touch():
            self.host["mark_dirty"]()
            self.host["insert"]()

        ctk.CTkLabel(self.host["editor_parent"](), text='Action',
                     font=('TkDefaultFont', 11, 'bold'), height=18
                    ).pack(side='top', anchor='w', padx=5, pady=(3, 0))
        self.host["action_section"](rule, touch, is_ng=True)

        ctk.CTkLabel(self.host["editor_parent"](), text='Conditions',
                     font=('TkDefaultFont', 11, 'bold'), height=18
                    ).pack(side='top', anchor='w', padx=5, pady=(6, 0))
        # The list scrolls inside a bounded frame: with many conditions
        # the add form below would otherwise be pushed out of the panel.
        # Action and Add condition stay always visible.
        scroll = ctk.CTkScrollableFrame(self.host["editor_parent"](), height=200,
                                       fg_color='transparent')
        scroll.pack(side='top', fill='x', padx=0, pady=(0, 0))
        grid = ctk.CTkFrame(scroll, fg_color='transparent')
        grid.pack(side='top', fill='x')
        self._grid = grid
        for column, caption in enumerate(('Logic', 'Field', 'Compare')):
            ctk.CTkLabel(grid, text=caption, font=('TkDefaultFont', 10),
                         height=13, anchor='w'
                        ).grid(row=0, column=column,
                               columnspan=2 if 2 == column else 1,
                               sticky='w', padx=(0, 4))
        # Fixed widths from the measured text lengths (CTk inner area is
        # width - 12 for entries, width - height - padding for combos):
        # logic 66 ('AND' = 26), field 122 ('HARD_CODED' = 82), compare
        # 54 ('>=' = 14), value 46 ('0x1FF' = 34), index 22 (digit).
        # The value column absorbs the leftover so the row has no dead
        # space right of it.
        grid.grid_columnconfigure(0, weight=0, minsize=63)
        grid.grid_columnconfigure(1, weight=0, minsize=119)
        grid.grid_columnconfigure(2, weight=0, minsize=54)
        grid.grid_columnconfigure(3, weight=1, minsize=49)
        # No minsize on the index column: it exists only for DATA[x], and
        # a fixed minimum would leave dead space right of the value.
        grid.grid_columnconfigure(4, weight=0)
        for index, _cond in enumerate(rule.get('conditions', [])):
            self._build_condition_row(rule, index, touch)
        # Three fixed lines: the panel has room for that before the add
        # form moves, and long rules are clipped there (full text in the
        # tooltip).
        self._preview = ctk.CTkLabel(
            self.host["editor_parent"](), text='', font=('TkDefaultFont', 10),
            justify='left', anchor='w', height=16 * 3)
        self._preview.pack(side='top', fill='x', padx=5, pady=(3, 0))
        # Offset below the three lines: a tip at cursor height would sit
        # under the pointer on lines 2-3 and the Leave/Enter loop would
        # make it flicker. The tooltip carries the full, unclipped text.
        self._preview._ng_tooltip = ToolTip(  # pylint: disable=protected-access
            self._preview, '', offset_y=16 * 3 + 4)
        self._refresh_readouts(rule)

        # --- Add-condition row: field + comparison + value + chaining ---
        add_frame = ctk.CTkFrame(self.host["editor_parent"](), fg_color='transparent')
        add_frame.pack(side='top', fill='x', padx=5, pady=(4, 1))
        try:
            import tkinter.font as _tkfont
            _cap_h = int(_tkfont.nametofont('TkDefaultFont').metrics('linespace'))
        except Exception:  # pylint: disable=broad-except
            _cap_h = 0
        _cap_kw = {} if 1 > _cap_h else {'height': _cap_h}
        ctk.CTkLabel(add_frame, text='Add condition',
                     font=('TkDefaultFont', 10),
                     **_cap_kw).pack(side='top', anchor='w')
        par_names = ng_field_choices()
        basic_names = ng_basic_choices()
        fields = ctk.CTkFrame(add_frame, fg_color='transparent')
        fields.pack(side='top', fill='x')
        # Same grid columns as the condition rows above (logic first),
        # so the form reads as one more row of the same table.
        for column, weight in ((0, 0), (1, 0), (2, 0), (3, 0), (4, 1)):
            fields.grid_columnconfigure(column, weight=weight,
                                       minsize=(63, 119, 54, 46, 0)[column])
        # The form's state lives in the probe (kept on the instance across
        # editor rebuilds): rebuilding the editor must not reset the field
        # the user already picked.
        probe = self.host["form_probe"]()
        if probe is None:
            probe = {'par': 'TYPE', 'index': 0, 'value': 0}
        logic_combo = ctk.CTkComboBox(fields, values=['AND', 'OR'],
                                     state='readonly', width=63)
        logic_combo.grid(row=0, column=0, sticky='w', padx=(0, 3), pady=1)
        logic_combo.set('AND')
        ToolTip(logic_combo, 'How this condition combines with the previous one.')
        field_combo = ctk.CTkComboBox(fields, values=par_names,
                                     state='readonly', width=119)
        field_combo.grid(row=0, column=1, sticky='w', padx=(0, 3), pady=1)
        field_combo.set(str(probe.get('par', 'TYPE')))
        ToolTip(field_combo, 'Which event field the condition tests (class, type, data byte...).')
        basic_combo = ctk.CTkComboBox(fields, values=basic_names,
                                     state='readonly', width=54)
        basic_combo.grid(row=0, column=2, sticky='w', padx=(0, 3), pady=1)
        basic_combo.set('=')
        ToolTip(basic_combo, 'How the field is compared to the value.')
        self._add_widgets = {'logic': logic_combo, 'par': field_combo,
                                'basic': basic_combo, 'value': None}

        def build_add_value(par_name: str):
            # The value widget depends on the field (byte entry, 9-bit
            # class entry, priority combo). The probe dict lives on the
            # instance and is mutated in place: it must survive editor
            # rebuilds, because the open popup holds a reference to it.
            self._close_picker()
            old = self._add_widgets.get('value')
            if old is not None:
                old.destroy()
            old_pick = self._add_widgets.get('value_pick')
            if old_pick is not None:
                old_pick.destroy()
                self._add_widgets['value_pick'] = None
            probe = self.host["form_probe"]()
            probe['par'] = par_name
            self._add_widgets['probe'] = probe
            widget = self._value_entry(
                fields, probe, {'conditions': [probe]}, 0, lambda: None,
                column=3, grid_row=0, refresh=lambda: None,
                row_widgets=self._add_widgets)
            self._add_widgets['value'] = widget
            return widget

        # One value widget for the form's whole lifetime: it edits the
        # probe condition, and the picker reads the field from it. The
        # field pick only updates the probe, so the widget identity
        # stays stable.
        build_add_value(str(probe.get('par', 'TYPE')))

        def on_field_pick(choice):
            self._add_widgets['probe'].update({'par': choice})
            # Rebuild the value widget (and its picker) for every field:
            # the picker belongs to CLASS/TYPE only, a stale one would
            # remain next to ZONE or HARD_CODED.
            build_add_value(choice)

        field_combo.configure(command=on_field_pick)

        def on_add(field_combo=field_combo, basic_combo=basic_combo,
                   logic_combo=logic_combo):
            self._add(field_combo.get(),
                         NG_SYMBOL_NAMES.get(basic_combo.get(), 'EQUAL'),
                         self._add_widgets['value'].get(), logic_combo.get())

        # Button and save-readiness share one line: the status needs no
        # own row and the button keeps its full height.
        button_row = ctk.CTkFrame(add_frame, fg_color='transparent')
        button_row.pack(side='top', fill='x', pady=(2, 0))
        ctk.CTkButton(button_row, text='Add condition', width=110,
                      command=on_add).pack(side='left')
        self._status = ctk.CTkLabel(
            button_row, text='', font=('TkDefaultFont', 11, 'bold'),
            justify='left', anchor='e')
        self._status.pack(side='right', padx=(6, 0))
        self._refresh_readouts(rule)

        if self.host["editor_parent"]().winfo_children():
            self.host["show_editor"]()

    def _build_condition_row(self, rule: dict, index: int, touch) -> None:
        """
        Builds one editable condition row in the shared grid.

        One line per condition: logic (the AND/OR joining it to the
        previous condition, shown as the row prefix, absent on the first
        row), field, comparison, value and the DATA[x] index (generic
        DATA only). Column captions sit above the first row. Row actions
        live in the right-click popup. The chain semantics are preserved
        by ng_move_condition / ng_remove_condition.

        Args:
            rule: Writable rule dict.
            index: 0-based condition position.
            touch: Dirty-mark callback.
        """
        cond = rule['conditions'][index]
        row = getattr(self, '_grid', None)
        if row is None:
            row = ctk.CTkFrame(self.host["editor_parent"](), fg_color='transparent')
            row.pack(side='top', fill='x', padx=5, pady=1)
        widgets = {'frame': row, 'logic': None, 'par': None,
                   'basic': None, 'value': None, 'index': None,
                   'value_pick': None}
        grid_row = index + 1
        if 0 < index:
            # The logic byte belongs to the row it chains FROM: this
            # combo shows the AND/OR joining the previous condition to
            # this one (the engine reads logicOpPrev), so it edits
            # conditions[index - 1].
            logic_combo = ctk.CTkComboBox(row, values=['AND', 'OR'],
                                         state='readonly', width=63)
            logic_combo.grid(row=grid_row, column=0, sticky='w', padx=(0, 3), pady=1)
            prev_logic = str(rule['conditions'][index - 1].get('logic', 'LAST'))
            logic_combo.set(prev_logic if prev_logic in ('AND', 'OR') else 'AND')
            logic_combo.configure(
                command=lambda choice, rule=rule, index=index: (
                    rule['conditions'][index - 1].update({'logic': choice}),
                    touch(), self._refresh_readouts(rule)))
            widgets['logic'] = logic_combo
        par_combo = ctk.CTkComboBox(row, values=ng_field_choices(),
                                   state='readonly', width=119)
        par_combo.grid(row=grid_row, column=1, sticky='w', padx=(0, 3), pady=1)
        par_combo.set(ng_field_label(cond))

        def on_par_pick(choice, rule=rule, index=index):
            # DATA<n> is the fixed-name view of DATA[x] index n: the
            # stored par stays the generic id with a hidden index.
            target = rule['conditions'][index]
            if str(choice).startswith('DATA') and str(choice)[4:].isdigit():
                target.update({'par': 'DATA', 'index': int(str(choice)[4:]) & 0xFF})
            else:
                target.update({'par': choice})
                if 'DATA' != str(choice):
                    target.pop('index', None)
            # The value widget depends on the field (byte entry, 9-bit
            # class entry, priority combo): swap it in place, a full
            # editor rebuild would drop the focus. The dictionary
            # picker belongs to the value widget, so it is replaced too.
            self._close_picker()
            old_value = widgets['value']
            if old_value is not None:
                old_value.destroy()
            old_pick = widgets['value_pick']
            if old_pick is not None:
                old_pick.destroy()
                widgets['value_pick'] = None
            widgets['value'] = self._value_entry(
                row, target, rule, index, touch,
                column=3, grid_row=grid_row, row_widgets=widgets)
            touch()
            self._refresh_readouts(rule)

        par_combo.configure(command=on_par_pick)
        widgets['par'] = par_combo
        symbol_values = ng_basic_choices()
        basic_combo = ctk.CTkComboBox(row, values=symbol_values,
                                     state='readonly', width=54)
        basic_combo.grid(row=grid_row, column=2, sticky='w', padx=(0, 3), pady=1)
        basic_combo.set(NG_BASIC_SYMBOLS.get(str(cond.get('basic', 'EQUAL')), '='))
        basic_tip = ToolTip(basic_combo, NG_SYMBOL_TIPS.get(basic_combo.get(), ''))
        basic_combo._ng_tooltip = basic_tip  # pylint: disable=protected-access
        basic_combo.configure(
            command=lambda symbol, rule=rule, index=index, tip=basic_tip: (
                rule['conditions'][index].update(
                    {'basic': NG_SYMBOL_NAMES.get(symbol, 'EQUAL')}),
                tip.text_update(NG_SYMBOL_TIPS.get(symbol, '')),
                touch(), self._refresh_readouts(rule)))
        widgets['basic'] = basic_combo
        value_entry = self._value_entry(row, cond, rule, index, touch,
                                           column=3, grid_row=grid_row,
                                           row_widgets=widgets)
        widgets['value'] = value_entry
        self._bind_row_menu(index, widgets)
        self._rows.append(widgets)

    def _refresh_readouts(self, rule: dict) -> None:
        """
        Refreshes the rule preview and the save-readiness line.

        The preview is one line: long rules are clipped with '...' so the
        add form below is never pushed out of the panel, and the full
        text lives in its tooltip. The chain operators are shown as the
        user sees them (condition i's AND/OR joins it to i+1, LAST never
        appears between conditions). The status line reports what blocks
        an encode: too many conditions for the rule-set size,
        out-of-range values, or the chain ending with an AND/OR. Both are
        display-only: nothing is rebuilt, so a live edit never races the
        layout.

        Args:
            rule: Rule dict being edited.
        """
        full = ''
        try:
            full = self._preview_text(rule)
            if getattr(self, '_preview', None) is not None \
                    and self._preview.winfo_exists():
                self._preview.configure(text=self._clip_preview(full))
                tip = getattr(self._preview, '_ng_tooltip', None)
                if tip is not None:
                    tip.text_update(full)
        except Exception:  # pylint: disable=broad-except
            pass
        problems = []
        try:
            limit = int(self.host.get('ng_size', lambda: 0)() or 0)
            encoded = encode_ng_rule(int(rule.get('action', 0)),
                                     int(rule.get('action_par', 0)),
                                     rule.get('conditions', []))
            if encoded is None:
                problems.append('rule cannot be encoded (check values)')
            elif 0 < limit and len(encoded) > limit:
                problems.append(f'rule needs {len(encoded):d} B, limit {limit:d} B')
        except Exception:  # pylint: disable=broad-except
            problems.append('rule cannot be encoded (check values)')
        try:
            if getattr(self, '_status', None) is not None \
                    and self._status.winfo_exists():
                self._status.configure(
                    text='ready to save' if not problems
                    else 'NOT saveable: ' + '; '.join(problems),
                    text_color='#2E7D32' if not problems else '#C0392B')
        except Exception:  # pylint: disable=broad-except
            pass
