"""
DM standard and EXTENSION row editor.

Builds the std/EXT row editors (flags, Match section with class/type
pickers and hex fallback, Action section, EXT match grid, elastic refit).
It reaches the rest of the tab only through the host functions passed to
build(), so it can be built and tested without a DMTab instance.

@file row_editor.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
from __future__ import annotations

import customtkinter as ctk
from CTkMessagebox import CTkMessagebox

from gui.dm_labels import (action_rec)
from gui.dm_write import (coverage_of, exclude_from_mask, is_hex_byte_text,
                          split_class9, synthesize_mask, toggle_ext_flag)
from gui.tooltip import ToolTip
from vscp.dm_codec import (FLAG_CHECK_OADDR, FLAG_ENABLE, FLAG_HARDCODED,
                           FLAG_MATCH_SUBZONE, FLAG_MATCH_ZONE, class_match)


class RowEditor:
    """
    Builds and maintains one std/EXT row editor.

    All widgets live in the parent frame handed out by the host; the tab
    keeps the model (std_rows, variant, dm_actions) and the entry points.

    Args:
        host: Tab functions and accessors; Tk helpers come from its
            'tk_widget' entry because this class is not a widget.
    """

    def __init__(self, host: dict | None = None):
        """Creates the editor bound to the tab's host functions.

        Args:
            host: Tab functions and accessors (see build()); 'tk_widget' must
                be the tab's Tk widget since RowEditor is not a widget itself.
        """
        self.host = dict(host or {})
        # Tk helpers come from the tab's widget: RowEditor is not a widget.
        self._tk = self.host.get('tk_widget')
        self._flag_frame = None
        self._flag_count = 0
        self._origin_cell = None
        self._origin_cell_pos = None
        self._match_pick_frames = None
        self._match_mask_host = None
        self._match_slot = None
        self._match_row_h = 0
        self._match_row_unit = 0
        self._match_fixed_h = -1
        self._match_lists = ()
        self._match_class_outer = None
        self._match_type_outer = None
        self._toggle_masks = None

    def build(self, keys: str, idx: int, host: dict) -> None:
        """
        Entry point: builds one row editor.

        Args:
            keys: 'std' or 'ext'.
            idx: 0-based row number.
            host: Tab functions and accessors (see DMTab._row_host).
        """
        self.host = dict(host)
        if 'ext' == keys:
            self._build_ext_editor(idx)
        else:
            self._build_std_editor(idx)

    def _build_std_editor(self, idx: int):
        """
        Builds the full standard-row editor (flags + bytes + action).

        Match section first (class ComboBox + type checkboxes, like the
        main-window filters): picking names synthesizes mask/filter, the
        hex entries below stay as the Advanced fallback for partial
        masks. Labels use plain language; tooltips carry the one-line
        spec meaning. Hex entries wrap into rows of four so the panel
        never needs horizontal scrolling.

        Args:
            idx: 0-based row number.
        """
        rec = self.host["std_rows"]()[idx]
        std = rec.get('std', {})
        self.host["reset_frames"]()
        self.host["editor_scroll"]()

        def touch():
            rec['dirty_std'] = True
            self.host["refresh_row"](idx)
            self.host["rebuild_ext_visibility"]()
            self._sync_origin_row(std)

        flags = int(std.get('flags', 0)) & 0xFF
        # Order matters: _flag_checkbox fills a 2-column grid row-major,
        # so calls are interleaved left/right to group sender flags left
        # (Enabled/Check/Hardcoded) and zone flags right (zone/sub-zone).
        self._flag_checkbox('Enabled', 0 != flags & FLAG_ENABLE,
                            lambda on: (std.update({'flags': (int(std.get("flags", 0)) & ~FLAG_ENABLE) | (FLAG_ENABLE if True is on else 0)}), touch()),
                            'Row takes part in matching. Clear to disable the row without deleting it.')
        self._flag_checkbox('Match zone', 0 != flags & FLAG_MATCH_ZONE,
                            lambda on: (std.update({'flags': (int(std.get("flags", 0)) & ~FLAG_MATCH_ZONE) | (FLAG_MATCH_ZONE if True is on else 0)}), touch()),
                            'Event zone byte must equal this node zone.')
        self._flag_checkbox('Check sender', 0 != flags & FLAG_CHECK_OADDR,
                            lambda on: (std.update({'flags': (int(std.get("flags", 0)) & ~FLAG_CHECK_OADDR) | (FLAG_CHECK_OADDR if True is on else 0)}), touch()),
                            'Event must come from the node in Origin (below).')
        self._flag_checkbox('Match sub-zone', 0 != flags & FLAG_MATCH_SUBZONE,
                            lambda on: (std.update({'flags': (int(std.get("flags", 0)) & ~FLAG_MATCH_SUBZONE) | (FLAG_MATCH_SUBZONE if True is on else 0)}), touch()),
                            'Event sub-zone byte must equal this node sub-zone.')
        self._flag_checkbox('Hardcoded sender', 0 != flags & FLAG_HARDCODED,
                            lambda on: (std.update({'flags': (int(std.get("flags", 0)) & ~FLAG_HARDCODED) | (FLAG_HARDCODED if True is on else 0)}), touch()),
                            'Sender must be a hardcoded node (fixed nickname).')

        # Origin belongs to the sender flags above (firmware checks oaddr
        # only with Check sender on): it takes the grid cell right of
        # Hardcoded sender and hides when the flag is off.
        self._flag_origin_cell(int(std.get('oaddr', 0)),
                               lambda val: (std.update({'oaddr': val}), touch()),
                               'Sender nickname to match when "Check sender" is on.')
        self._sync_origin_row(std)

        mask9_now, _ = class_match(std)
        partial = 0 != mask9_now and mask9_now not in (0xFF, 0x1FF)
        if 'advanced_masks' not in rec:
            rec['advanced_masks'] = bool(partial)
        self._build_match_section(idx, std, touch, rec)

        # Action section owns both bytes (action + action par.) in one
        # two-column row: action left, parameter right. It rebuilds
        # itself on every action pick (param widget follows the MDF).
        self._action_section_frame = None
        self._build_action_section(std, touch)
        self.host["show_editor"]()


    def _build_ext_editor(self, idx: int):
        """
        Builds the full EXTENSION-row editor, mirroring the std editor.

        Each payload-match flag shares its grid row with the compare
        value it checks (one shared column caption) under a bold
        section header like the std 'Match event' block; Zone and
        Sub-zone share one line; the action takes the shared
        two-column Action section (combo + MDF param widget). Labels
        use plain language; all values stay reachable without
        horizontal scrolling.

        Args:
            idx: 0-based row number.
        """
        rec = self.host["std_rows"]()[idx]
        if rec.get('ext') is None:
            return
        ext = rec.get('ext', {})
        self.host["reset_frames"]()
        self.host["editor_scroll"]()

        def touch():
            rec['dirty_ext'] = True
            self.host["refresh_row"](idx)

        ext_flags = int(rec.get('std', {}).get('action_par', 0)) & 0xFF

        # Matched values sit under a bold section header, mirroring the
        # std 'Match event' section title.
        ctk.CTkLabel(self.host["editor_parent"](), text='Match values',
                     font=('TkDefaultFont', 11, 'bold'),
                     height=18
                    ).pack(side='top', anchor='w', padx=5, pady=(3, 0))
        self._hex_entry_row('Zone', int(ext.get('zone', 0)), 70,
                            lambda val: (ext.update({'zone': val}), touch()),
                            'Zone this row matches (used when the std flags say so).')
        self._hex_entry_row('Sub-zone', int(ext.get('sub_zone', 0)), 70,
                            lambda val: (ext.update({'sub_zone': val}), touch()),
                            'Sub-zone this row matches.')

        # Each Match payload byte shares its grid row with the Compare
        # value it checks; one caption heads the value column. The
        # extFlags bits live in the std row's action_par — this is
        # their editing surface.
        self._build_ext_match_grid(self.host["editor_parent"](), idx, ext,
                                   ext_flags, touch)
        # Action section owns both bytes (action + action par.) in one
        # two-column row: action left, parameter right. The EXT row's
        # action_par is a plain parameter byte, so the Ext-flags special
        # case stays off (is_std_row=False).
        self._action_section_frame = None
        self._build_action_section(ext, touch, is_std_row=False)
        self.host["show_editor"]()


    def _build_match_section(self, idx: int, std: dict, touch,
                             rec: dict) -> None:
        """
        Builds the Match section: class + type checkbox multi-select.

        Picking names synthesizes mask/filter (9-bit class split into
        low byte + flag bit, 8-bit type); the hex entries below stay as
        the Advanced fallback. Empty class set means any class (mask 0);
        the type list merges types of all picked classes (sorted,
        GENERAL deduped by id); toggling one entry co-selects entries
        sharing its type id. The Catches line shows the live coverage,
        including overreach warnings. The Advanced checkbox lives in
        the header row (right-aligned); it hides the two picker lists
        and shows the hex mask/filter entries, persisting in
        rec['advanced_masks'].

        Args:
            idx: 0-based row number (unused, keeps editor signature flat).
            std: Writable decoded std row.
            touch: Dirty-mark callback.
            rec: Row record holding the 'advanced_masks' flag.
        """
        _ = idx
        section = ctk.CTkFrame(self.host["editor_parent"](), fg_color='transparent')
        section.pack(side='top', fill='both', expand=True, padx=5, pady=0)
        header_row = ctk.CTkFrame(section, fg_color='transparent')
        header_row.pack(side='top', fill='x')
        ctk.CTkLabel(header_row, text='Match event',
                     font=('TkDefaultFont', 11, 'bold'),
                     height=18
                    ).pack(side='left', anchor='w', pady=(3, 0))
        # Reversed layout like the main window's Auto-discovery toggle:
        # caption on the left, the box itself on the right. A stock
        # CTkCheckBox draws text+box as one left-to-right unit, so the
        # caption is a separate label (clickable, hand cursor) and the
        # box carries no text.
        adv_var = ctk.IntVar(value=1 if True is rec.get('advanced_masks', False) else 0)
        adv_box = ctk.CTkCheckBox(header_row, text='', width=24,
                                  variable=adv_var,
                                  command=lambda: _toggle_masks(
                                      True is bool(adv_var.get())),
                                  bg_color=self.host["bg_color"]())
        adv_box.pack(side='right', anchor='e', pady=(3, 0))
        adv_label = ctk.CTkLabel(header_row, text='Advanced: mask bytes',
                                 anchor='e', cursor='hand2')
        adv_label.pack(side='right', padx=(0, 5), pady=(3, 0))
        adv_label.bind('<Button-1>', lambda _e: adv_box.toggle())

        # Grid slot: rows are positional, so show/hide can never
        # reorder siblings. Row 0 = class list, row 1 = type list,
        # row 2 = hex bytes, row 3 = Catches readout. The toggle only
        # grids/forgets rows 0-2; the readout sits in row 3 forever.
        # Rows 0-1 stretch with the panel (weight 1 each + nsew
        # stickies down to the outer frames): when the tab grows the
        # canvases grow with their rows and show more checkbox rows
        # instead of leaving a dead band below the Action section.
        slot_frame = ctk.CTkFrame(section, fg_color='transparent')
        slot_frame.pack(side='top', fill='both', expand=True, padx=5, pady=0)
        slot_frame.grid_columnconfigure(0, weight=1)
        slot_frame.grid_rowconfigure(0, weight=1)
        slot_frame.grid_rowconfigure(1, weight=1)
        self._match_slot = slot_frame

        # Hex fallback body lives inside this section, directly under
        # the header: Advanced shows it, simple mode hides it.
        labels, code_map = self._match_class_choices()
        mask9, filt9 = class_match(std)
        if 0 == mask9:
            current_ids: list = []
        else:
            current_ids = coverage_of(mask9, filt9, 9)
        known_ids = set(code_map.values())
        checked_now = set(current_ids) & known_ids

        rows_visible = 3
        try:
            probe = ctk.CTkCheckBox(section, text='Mq')
            probe.pack(side='top', anchor='w')
            section.update_idletasks()
            row_h = int(probe.winfo_reqheight())
            probe.destroy()
            # Canvas shows exactly rows_visible rows: the frame label
            # sits in its own grid row, so no +30 fudge here (it pushed
            # the canvas tall). The scrollbar default (200 px desired)
            # would stretch the row back open — clamp it to list_h too.
            # row_h is stored: refit rounds every resize to whole rows
            # so a fractional last row never renders as a clipped stump.
            list_h = rows_visible * max(row_h, 10)
            self._match_row_unit = int(max(row_h, 10))
        except Exception: # pylint: disable=broad-except
            list_h = rows_visible * 24
            self._match_row_unit = 24

        class_frame = ctk.CTkScrollableFrame(slot_frame, height=list_h,
                                             label_text='Classes (empty = any)')
        class_frame.grid(row=0, column=0, sticky='nsew', padx=5, pady=1)
        self._match_class_outer = getattr(class_frame, '_parent_frame', None)
        class_frame._label.configure(height=20)
        class_frame._label.grid_configure(pady=(1, 0))
        try:
            class_frame._scrollbar.configure(height=list_h)
        except Exception:  # pylint: disable=broad-except
            pass
        class_vars: dict = {}
        for label in labels:
            cid = code_map[label]
            var = ctk.IntVar(value=1 if cid in checked_now else 0)
            class_vars[cid] = var
            ctk.CTkCheckBox(class_frame, text=label, variable=var,
                            command=lambda cid=cid, var=var: on_class_toggle(
                                None if 1 == var.get() else cid),
                            bg_color=self.host["bg_color"]()).pack(anchor='w', padx=0, pady=(0, 1))

        type_frame = ctk.CTkScrollableFrame(slot_frame, height=list_h,
                                            label_text='Types (picked classes)')
        type_frame.grid(row=1, column=0, sticky='nsew', padx=5, pady=1)
        self._match_type_outer = getattr(type_frame, '_parent_frame', None)
        type_frame._label.configure(height=20)
        type_frame._label.grid_configure(pady=(1, 0))
        try:
            type_frame._scrollbar.configure(height=list_h)
        except Exception:  # pylint: disable=broad-except
            pass
        type_vars: dict = {}

        # Hex bytes + Catches readout: grid rows 2 and 3 of the slot.
        # Row positions are fixed, so the readout cannot jump above the
        # lists no matter how the toggle cycles.
        mask_host = ctk.CTkFrame(slot_frame, fg_color='transparent')
        mask_host.grid(row=2, column=0, sticky='ew', padx=0, pady=1)
        self._match_mask_host = mask_host
        cover_label = ctk.CTkLabel(slot_frame, text='', font=('TkDefaultFont', 10),
                                   anchor='w', justify='left', wraplength=320)
        cover_label.grid(row=3, column=0, sticky='w', padx=5, pady=(1, 0))
        cover_tip = ToolTip(cover_label, '')
        cover_tip.leave()
        self._match_row_h = int(list_h)
        self._match_lists = (class_frame, type_frame)
        try:
            self._tk.update_idletasks()
        except Exception:  # pylint: disable=broad-except
            pass
        # Cached once at build: fixed rows at requested height, lists
        # at base. Later refits only read avail — never re-measure.
        self._match_fixed_h = self._measure_match_fixed()

        # Plain pack dicts (no before=) for the scrollable show path —
        # grid rows already pin the visual order.
        class_pack = {'side': 'top', 'fill': 'x', 'padx': 5, 'pady': 1}
        type_pack = {'side': 'top', 'fill': 'x', 'padx': 5, 'pady': (1, 0)}

        def _toggle_masks(show: bool) -> None:
            rec['advanced_masks'] = bool(show)
            try:
                # Grid rows pin the order: rows 0-1 lists, row 2 hex,
                # row 3 readout. Only visibility changes.
                if True is show:
                    mask_host.grid(row=2, column=0, sticky='ew',
                                    padx=0, pady=1)
                else:
                    mask_host.grid_forget()
            except Exception:  # pylint: disable=broad-except
                pass
            self._sync_match_pick_frames(show)
            # NOTE: no tree/info refresh here on purpose. _refresh_std_row
            # re-enters _update_info for the focused row, which rebuilds
            # this editor while it is being built or clicked (freeze +
            # blank panel + lost checkbox state). Toggling Advanced only
            # changes widget visibility; the model is untouched, so the
            # tree row and Catches line stay valid as-is.
        self._toggle_masks = _toggle_masks

        self._match_pick_frames = (slot_frame, class_frame, class_pack,
                                    type_frame, type_pack, cover_label)

        def picked_classes() -> list:
            return sorted(cid for cid, var in class_vars.items() if 1 == var.get())

        def refresh_cover() -> None:
            mask_now, filt_now = class_match(std)
            caught = coverage_of(mask_now, filt_now, 9)
            shown = ', '.join(f'C{cid:d}' for cid in caught[:8])
            if 8 < len(caught):
                shown += f', … ({len(caught):d})'
            picked = picked_classes()
            out = synthesize_mask(picked, 9)
            warn = ''
            if 0 != mask_now and False is out['exact']:
                extra = ', '.join(f'C{cid:d}' for cid in out['extra'][:6])
                if 6 < len(out['extra']):
                    extra += f', … ({len(out["extra"]):d})'
                warn = f' — also catches {extra}'
            cover_label.configure(text=f'Catches: {shown}{warn}')
            full = ', '.join(f'C{cid:d}' for cid in caught)
            cover_tip.text = f'Catches ({len(caught):d}): {full}' if caught else ''

        def apply_classes(class_ids: list, type_ids: list) -> None:
            if class_ids is not None:
                if not class_ids:
                    std['class_mask'] = 0
                    std['class_filter'] = 0
                    std['flags'] = int(std.get('flags', 0)) & ~0x03
                else:
                    out = synthesize_mask(class_ids, 9)
                    parts = split_class9(out['mask'], out['filter'])
                    std['class_mask'] = parts['mask_lo']
                    std['class_filter'] = parts['filter_lo']
                    flags = int(std.get('flags', 0)) & ~0x03
                    if True is parts['flag_mask_bit']:
                        flags |= 0x02
                    if True is parts['flag_filter_bit']:
                        flags |= 0x01
                    std['flags'] = flags
            if type_ids is not None:
                if not type_ids:
                    std['type_mask'] = 0
                    std['type_filter'] = 0
                else:
                    tout = synthesize_mask(type_ids, 8)
                    std['type_mask'] = tout['mask'] & 0xFF
                    std['type_filter'] = tout['filter'] & 0xFF
            current_ids.clear()
            current_ids.extend(coverage_of(*class_match(std), 9)
                               if 0 != class_match(std)[0] else [])
            # NOTE: no _update_info here — it rebuilds the whole editor
            # (flags + Match + Action) and the running <Configure> refit
            # measures a half-built layout: rows collapse, Action falls
            # off. touch() refreshes the tree row; refresh_cover updates
            # the readout in place. Full rebuild happens on row select.
            touch()
            refresh_cover()

        def rebuild_types() -> None:
            picked = picked_classes()
            for widget in type_frame.winfo_children():
                widget.destroy()
            type_vars.clear()
            if not picked:
                ctk.CTkLabel(type_frame,
                             text='(pick a class to filter types)').pack(anchor='w')
                return
            merged = self._match_merged_types(picked)
            if not merged:
                ctk.CTkLabel(type_frame,
                             text='(no types in picked classes)').pack(anchor='w')
                return
            mask_t = int(std.get('type_mask', 0)) & 0xFF
            filt_t = int(std.get('type_filter', 0)) & 0xFF
            caught_t = set(coverage_of(mask_t, filt_t, 8)) if 0 != mask_t else set()
            for display, tid in merged:
                var = ctk.IntVar(value=1 if tid in caught_t else 0)
                type_vars[display] = (var, tid)
                ctk.CTkCheckBox(type_frame, text=display, variable=var,
                                    command=lambda name=display: on_types(name),
                                    bg_color=self.host["bg_color"]()).pack(anchor='w', padx=0, pady=(0, 1))

        def on_types(changed: str | None = None) -> None:
            if changed is not None and changed in type_vars:
                # Co-select entries sharing one type id: the firmware
                # matches by id, so SEGCTRL_HEARTBEAT (C0:1) and
                # WARNING (C1:1) are the same type choice.
                var, tid = type_vars[changed]
                state = 1 == var.get()
                for other, (ovar, otid) in type_vars.items():
                    if otid == tid and other != changed:
                        try:
                            ovar.set(1 if state else 0)
                        except Exception:  # noqa: BLE001 — probe best effort
                            pass
            tids = [tid for _, (var, tid) in type_vars.items()
                    if 1 == var.get() and 0 <= tid]
            # None = leave the class mask alone: the type list only sets
            # type bytes, and re-synthesizing the class mask here would
            # undo a best-effort exclusion from on_class_toggle.
            apply_classes(None, tids)

        def on_class_toggle(dropped: int | None = None) -> None:
            picked = picked_classes()
            if dropped is not None:
                # Unchecking asks for exclusion, but one mask/filter pair
                # cannot express every set (keeping 0,2,3,13,20 still
                # catches 1). Best effort: narrow until the dropped id is
                # out, sacrificing the fewest other classes.
                out = exclude_from_mask(picked, dropped, 9)
                if True is out['possible']:
                    parts = split_class9(out['mask'], out['filter'])
                    std['class_mask'] = parts['mask_lo']
                    std['class_filter'] = parts['filter_lo']
                    flags = int(std.get('flags', 0)) & ~0x03
                    if True is parts['flag_mask_bit']:
                        flags |= 0x02
                    if True is parts['flag_filter_bit']:
                        flags |= 0x01
                    std['flags'] = flags
                    kept = set(out['kept'])
                    for cid, var in class_vars.items():
                        try:
                            var.set(1 if cid in kept else 0)
                        except Exception:  # noqa: BLE001 — probe best effort
                            pass
                    # NOTE: no on_types() here — it would re-synthesize the
                    # class mask from the boxes and undo the exclusion.
                    touch()
                    refresh_cover()
                    rebuild_types()
                    return
            rebuild_types()
            tids = [tid for _, (var, tid) in type_vars.items()
                    if 1 == var.get() and 0 <= tid]
            # Checking ON expands the match: re-synthesize class + type from
            # the picked boxes (on_types passes None for the class mask to
            # protect the exclusion path, so it cannot do this here).
            apply_classes(picked, tids)

        def rebuild_types_idle() -> None:
            try:
                if type_frame.winfo_exists():
                    rebuild_types()
            except Exception: # pylint: disable=broad-except
                pass

        ctk.CTkLabel(type_frame, text='(loading types…)').pack(anchor='w')
        try:
            self._tk.after(30, rebuild_types_idle)
        except Exception: # pylint: disable=broad-except
            rebuild_types()
        refresh_cover()

        self._hex_entry_row('Class mask', int(std.get('class_mask', 0)), 70,
                            lambda val: (std.update({'class_mask': val}), touch()),
                            'Which class bits matter: 0xFF = exact class, 0x00 = any class.',
                            new_row=True, host=mask_host, row_padx=0)
        self._hex_entry_row('Class filter', int(std.get('class_filter', 0)), 70,
                            lambda val: (std.update({'class_filter': val}), touch()),
                            'VSCP class to match (masked). 9th bit lives in flags.',
                            host=mask_host, row_padx=0)
        self._hex_entry_row('Type mask', int(std.get('type_mask', 0)), 70,
                            lambda val: (std.update({'type_mask': val}), touch()),
                            'Which type bits matter: 0xFF = exact type, 0x00 = any type.',
                            host=mask_host, row_padx=0)
        self._hex_entry_row('Type filter', int(std.get('type_filter', 0)), 70,
                            lambda val: (std.update({'type_filter': val}), touch()),
                            'VSCP type to match (masked).',
                            host=mask_host, row_padx=0)
        # Initial visibility: Advanced shows hex + hides pickers,
        # simple mode does the opposite (same path as the checkbox,
        # no info refresh: the editor is still being built).
        _toggle_masks(True is rec.get('advanced_masks', False))


    def _build_action_section(self, std: dict, touch,
                              is_std_row: bool = True,
                              is_ng: bool = False) -> None:
        """
        Builds the Action section: action + parameter, one row.

        Two fixed half-width columns, each with its own caption on top:
        'Action' (combo, left) and the MDF param name (right, fallback
        'Action parameter'). Fixed 50/50 split — the action combo never
        steals the parameter's half when the param is a narrow hex
        entry. The parameter widget follows the MDF <param> of the
        chosen action: a valuelist becomes a readonly ComboBox filling
        its half, otherwise a fixed-width hex entry (0x00-0xFF only).
        Rebuilt on every action pick (see on_action_pick). is_std_row
        gates the action 0xFF special case: only a std row's action_par
        carries the Ext-flags byte. is_ng suppresses the EXT redirect
        entry (NG rules execute their action directly).

        Args:
            std: Writable decoded std row.
            touch: Dirty-mark callback.
            is_std_row: True for standard rows, False for EXT rows.
            is_ng: True for NG rules.
        """
        for widget in self._action_section_host().winfo_children():
            widget.destroy()
        section = self._action_section_host()
        row = ctk.CTkFrame(section, fg_color='transparent')
        row.pack(side='top', fill='x', pady=(3, 0))
        row.grid_columnconfigure(0, weight=1, uniform='action')
        row.grid_columnconfigure(1, weight=1, uniform='action')
        left = ctk.CTkFrame(row, fg_color='transparent')
        left.grid(row=0, column=0, sticky='ew', padx=(0, 4))
        right = ctk.CTkFrame(row, fg_color='transparent')
        right.grid(row=0, column=1, sticky='ew')
        try:
            import tkinter.font as _tkfont
            _cap_h = int(_tkfont.nametofont('TkDefaultFont').metrics('linespace'))
        except Exception:  # pylint: disable=broad-except
            _cap_h = 0
        _cap_kw = {} if 1 > _cap_h else {'height': _cap_h}
        ctk.CTkLabel(left, text='Action', font=('TkDefaultFont', 10),
                     **_cap_kw).pack(side='top', anchor='w', padx=0, pady=0)

        def on_action_pick(code, std=std):
            std['action'] = int(code) & 0xFF
            if 0 == int(code) & 0xFF:
                # NOP takes no parameter: the stale byte would suggest
                # a meaning the firmware ignores. Zero it so an erased
                # row reads 0x00/0x00 (see describe_std_row).
                std['action_par'] = 0
            touch()
            self._build_action_section(std, touch, is_std_row=is_std_row,
                                       is_ng=is_ng)
            self.host["update_info"](None)

        self._build_action_combo(int(std.get('action', 0)), on_action_pick,
                                 host=left, side='top', fill='x',
                                 padx=0, pady=1, is_std_row=is_std_row,
                                 is_ng=is_ng)
        if False is self._build_action_param(int(std.get('action', 0)),
                                             int(std.get('action_par', 0)),
                                             lambda val: (std.update({'action_par': val}), touch()),
                                             host=right, is_std_row=is_std_row):
            # Empty parameter column (action 0xFF std rows): an empty
            # frame requests its default 200px, which would stretch the
            # section past the panel edge and hide the action combo —
            # the only way back from 0xFF. Drop the column; the uniform
            # grid split keeps the combo at its half width.
            right.destroy()


    def _build_action_combo(self, current_code: int, on_pick,
                            host=None, side: str = 'top',
                            fill: str = 'x', padx=5,
                            pady=5, is_std_row: bool = True,
                            is_ng: bool = False) -> bool:
        """
        Builds the MDF action-name ComboBox (shared by all editors).

        Args:
            current_code: Current action byte.
            on_pick: Callback(code_int) on user selection.
            host: Parent frame (defaults to the editor parent).
            side: Pack side inside the host.
            fill: Pack fill inside the host.
            padx: Horizontal padding.
            pady: Vertical padding.
            is_std_row: True for standard rows, False for EXT rows.
            is_ng: True for NG rules (no EXT redirect entry).

        Returns:
            bool: True when a widget was built (MDF has actions).
        """
        labels, code_map = self._action_combo_values(is_std_row=is_std_row,
                                                     is_ng=is_ng)
        if not labels:
            return False

        def on_combo_change(choice, code_map=code_map):
            if choice in code_map:
                on_pick(code_map[choice])

        parent = host if host is not None else self.host["editor_parent"]()
        combo = ctk.CTkComboBox(parent,
                                values=labels,
                                command=on_combo_change,
                                state='readonly',
                                height=28,
                                bg_color=self.host["bg_color"](),
                                fg_color=self.host["bg_color"]())
        combo.pack(side=side, fill=fill, padx=padx, pady=pady)
        # Match the label by code, not by composed text: action_name may
        # disagree with the synthetic entry ('0xFF: custom' vs
        # '0xFF: EXTENSION row') and the preselect would fall back to
        # NOP even though the row really carries 0xFF.
        code_now = int(current_code) & 0xFF
        current_label = next((label for label, code in code_map.items()
                              if code == code_now), labels[0])
        combo.set(current_label)
        action = action_rec(self.host["actions"](), int(current_code))
        desc = str(action.get('description', '')).strip() if isinstance(action, dict) else ''
        if desc:
            ToolTip(combo, desc)
        return True


    def _build_action_param(self, action_code: int, current: int,
                            on_commit, host=None,
                            is_std_row: bool = True) -> bool:
        """
        Builds the action-parameter widget for the chosen action.

        Follows the MDF <param> of the action code: a valuelist becomes
        a readonly ComboBox ('0xNN — name' entries + MDF descriptions as
        tooltips), otherwise a fixed-width validated hex byte entry
        (0x00-0xFF, no stretch). The caption row is shared with the
        action column (see _build_action_section), so both widgets sit
        on one baseline. A param-less action still gets the hex
        fallback — the byte always exists in the row. is_std_row gates
        the action 0xFF special case: a std row's action_par carries
        extFlags edited in the EXT row editor, so this column stays
        empty; an EXT row's byte is a plain parameter.

        Args:
            action_code: Current action code byte.
            current: Current action_par byte value.
            on_commit: Callback(int) on pick/commit.
            host: Parent frame (defaults to the editor parent).
            is_std_row: True for standard rows, False for EXT rows.

        Returns:
            bool: True when a widget was built, False when the column
            is intentionally empty (the caller must drop it — an empty
            frame reserves 200px of layout).
        """
        from gui.dm_labels import action_param_items as _items
        from gui.dm_labels import action_param_label as _label
        from gui.dm_labels import action_param_desc as _desc
        caption = _label(self.host["actions"](), int(action_code))
        entries = _items(self.host["actions"](), int(action_code))
        parent = host if host is not None else self.host["editor_parent"]()
        try:
            import tkinter.font as _tkfont
            _cap_h = int(_tkfont.nametofont('TkDefaultFont').metrics('linespace'))
        except Exception:  # pylint: disable=broad-except
            _cap_h = 0
        _cap_kw = {} if 1 > _cap_h else {'height': _cap_h}
        if True is is_std_row and 0xFF == int(action_code) & 0xFF:
            # The extFlags byte (which payload bytes the EXT row
            # compares) is edited only in the EXT row editor, beside the
            # compare values it feeds; this column stays empty so the
            # byte has one editing surface.
            return False
        caption_label = ctk.CTkLabel(parent, text=caption, font=('TkDefaultFont', 10),
                     **_cap_kw)
        caption_label.pack(side='top', anchor='w', padx=0, pady=0)
        if entries:
            labels = [f'0x{val & 0xFF:02X}: {name}' for val, name, _ in entries]
            code_map = {f'0x{val & 0xFF:02X}: {name}': val for val, name, _ in entries}
            descs = {f'0x{val & 0xFF:02X}: {name}': desc for val, name, desc in entries}

            def on_combo_change(choice, code_map=code_map):
                if choice in code_map:
                    on_commit(int(code_map[choice]) & 0xFF)
                    try:
                        if descs.get(choice, '').strip():
                            ToolTip(combo, descs[choice].strip())
                    except Exception:  # pylint: disable=broad-except
                        pass

            combo = ctk.CTkComboBox(parent,
                                    values=labels,
                                    command=on_combo_change,
                                    state='readonly',
                                    height=28,
                                    bg_color=self.host["bg_color"](),
                                    fg_color=self.host["bg_color"]())
            combo.pack(side='top', fill='x', padx=0, pady=0,
                       after=caption_label)
            # NOTE: anchored below the caption (after=), never above.
            # pack(after=) pins the order; without it a rebuild can
            # misplace the combo when children recycle.
            current_label = f'0x{int(current) & 0xFF:02X}: ' + next(
                (name for val, name, _ in entries if int(val) & 0xFF == int(current) & 0xFF),
                '')
            combo.set(current_label if current_label in code_map else labels[0])
            for label in labels:
                if descs.get(label, '').strip():
                    ToolTip(combo, descs[label].strip())
                    break
            return True
        entry = ctk.CTkEntry(parent, width=70, height=28)
        entry.insert(0, f'0x{int(current) & 0xFF:02X}')
        entry.pack(side='top', anchor='w', padx=0, pady=0,
                   after=caption_label)
        try:
            entry.configure(height=28)
        except Exception:  # pylint: disable=broad-except
            pass
        self._arm_hex_entry(entry)
        param_desc = _desc(self.host["actions"](), int(action_code))
        if param_desc.strip():
            ToolTip(entry, param_desc.strip())

        def commit(_=None, entry=entry):
            try:
                value = int(entry.get().strip(), 16)
            except (ValueError, TypeError):
                from CTkMessagebox import CTkMessagebox as _Box
                _Box(title='Invalid value',
                      message=f'{caption}: expected hex byte (0x00..0xFF).',
                      icon='cancel')
                entry.delete(0, 'end')
                entry.insert(0, f'0x{int(current) & 0xFF:02X}')
                return
            if 0 <= value <= 0xFF:
                on_commit(value)
            self.host["update_info"](None)

        entry.bind('<Return>', commit)
        entry.bind('<FocusOut>', commit)
        return True


    def _action_combo_values(self, is_std_row: bool = True,
                              is_ng: bool = False) -> tuple[list, dict]:
        """
        Combo labels + code map from MDF dmatrix actions + spec NOP.

        The spec reserves action 0x00 as NOP (no operation) whether or
        not the MDF lists it (abstractions.mdf: 'NOOP / No operation';
        vdm.mdf omits it entirely). The entry is prepended
        synthetically so an erased row (action 0x00) shows truthfully
        and stays selectable. An MDF 0x00 entry, when present, wins the
        name/description.

        Action 0xFF (EXTENSION row) is offered only when the device can
        hold EXT rows: the MDF declares <dm-ext>, or a read row already
        uses it (the block exists, hiding the choice would make those
        rows uneditable). A plain node never sees the option, and
        neither does the EXT row editor (is_std_row=False): only a std
        row can hand matching to an EXT row — inside one there is
        nothing further to extend. An MDF-defined 0xFF entry is a real
        device action and stays everywhere. NG rules (is_ng=True) never
        see the synthetic entry either: the engine executes their action
        directly (vscp_dm_ng.c), there is no EXT redirect.

        Args:
            is_std_row: True for standard rows, False for EXT rows.
            is_ng: True for NG rules (no EXT redirect exists there).

        Returns:
            tuple: ([labels], {label: code}). Labels are '0xNN: name'.
        """
        labels = ['0x00: NOP']
        code_map = {'0x00: NOP': 0}
        ext_declared = self.host["ext_loc"]() is not None
        try:
            rows = self.host["std_rows"]() or []
            ext_in_use = any(0xFF == int(rec.get('std', {}).get('action', 0))
                             for rec in rows if isinstance(rec, dict))
        except (ValueError, TypeError):
            ext_in_use = False
        ext_available = True if ext_declared or ext_in_use else False
        ext_seen = False
        for action in self.host["actions"]():
            try:
                code = int(str(action.get('code', '0')), 0) & 0xFF
            except (ValueError, TypeError):
                continue
            if 0 == code:
                name = str(action.get('name', '')).strip() or 'NOP'
                label = f'0x00: {name}'
                labels[0] = label
                del code_map['0x00: NOP']
                code_map[label] = 0
                continue
            if 0xFF == code:
                ext_seen = True
            name = str(action.get('name', '')).strip() or 'custom'
            label = f'0x{code:02X}: {name}'
            if label not in code_map:
                labels.append(label)
                code_map[label] = code
        if True is is_std_row and False is is_ng \
                and True is ext_available and False is ext_seen:
            label = '0xFF: EXTENSION row'
            labels.append(label)
            code_map[label] = 0xFF
        return labels, code_map


    def _action_section_host(self):
        """Pack parent for the Action section (tracks rebuilds)."""
        host = getattr(self, '_action_section_frame', None)
        if host is not None:
            try:
                if host.winfo_exists():
                    return host
            except Exception:  # pylint: disable=broad-except
                pass
        frame = ctk.CTkFrame(self.host["editor_parent"](), fg_color='transparent')
        frame.pack(side='top', fill='x', padx=5, pady=0)
        self._action_section_frame = frame
        return frame


    def _match_class_choices(self) -> tuple[list, dict]:
        """
        Class checkbox labels + id map from the VSCP dictionary.

        Labels are 'id: name' with a fixed-width right-aligned id
        ('  0: CLASS1.PROTOCOL' / '255: ...' / '511: ...' occupy the
        same width), matching the type list format.

        Returns:
            tuple: ([labels], {label: class id}).
        """
        labels = []
        code_map = {}
        try:
            for entry in self.host["dictionary"]().get():
                try:
                    cid = int(entry.get('id', -1))
                except (ValueError, TypeError):
                    continue
                name = str(entry.get('class', '')).strip() or f'class {cid:d}'
                label = f'{cid:3d}: {name}'
                if label not in code_map and 0 <= cid <= 511:
                    labels.append(label)
                    code_map[label] = cid
        except (ValueError, TypeError, AttributeError):
            pass
        return labels, code_map


    def _match_merged_types(self, class_ids: list) -> list:
        """
        Merged (display, type id) pairs across the picked classes.

        Display is 'id: human name' with a fixed-width right-aligned
        id ('  1: Warning' / '255: ...' occupy the same width), where
        the human name is the dictionary descr.str — the readable form
        of the internal type name — falling back to the type name when
        the entry has no description (e.g. GENERAL). Same-id types
        from different classes keep separate entries (SEGCTRL_HEARTBEAT
        C0:1 and WARNING C1:1 both select type 1) while identical
        (id, name) pairs dedup to one (GENERAL id 0).

        Sorted by type id first, then class id: same-id types sit next
        to each other, so the co-selection is visible at a glance.

        Args:
            class_ids: Picked VSCP class ids.

        Returns:
            list: [(display, tid)] sorted by (type id, class id, name).
        """
        entries = []
        try:
            seen = set()
            for cid in class_ids:
                try:
                    cid_int = int(cid)
                    items = self.host["dictionary"]().class_types(cid_int)
                except (ValueError, TypeError, AttributeError):
                    continue
                for item in items:
                    try:
                        name = str(item.get('type', '')).strip()
                        tid = int(item.get('id', -1))
                    except (ValueError, TypeError, AttributeError):
                        continue
                    if not name or 0 > tid:
                        continue
                    human = ''
                    descr = item.get('descr', {})
                    if isinstance(descr, dict):
                        human = str(descr.get('str', '')).strip()
                    if not human:
                        human = name
                    key = (tid, human)
                    if key in seen:
                        continue
                    seen.add(key)
                    entries.append((tid, cid_int, human))
        except (ValueError, TypeError, AttributeError):
            pass
        entries.sort()
        result = [(f'{tid:3d}: {human}', tid) for tid, _cid, human in entries]
        return result


    def _arm_hex_entry(self, entry, max_digits: int = 2,
                       limit: int = 0xFF) -> None:
        """Arms live 0xHH validation + formatting on a hex entry.

        Same pattern as the Start/Stop ID scan fields: invalid
        keystrokes never land, KeyRelease reformats to lowercase 0x +
        uppercase digits. max_digits is 3 for the 9-bit NG class value.

        Args:
            entry: CTkEntry holding a hex byte.
            max_digits: Hex digits allowed (2 = byte, 3 = 9-bit class).
            limit: Numeric cap enforced for the multi-digit validator.
        """
        try:
            # The shared byte validator caps content at 0xHH; a 9-bit
            # entry (NG class) needs three digits, so its own limit is
            # enforced here instead of silently rejecting 0x1FE.
            if 2 == max_digits:
                vcmd = (self._tk.register(is_hex_byte_text), '%P')
            else:
                vcmd = (self._tk.register(
                    lambda text: self.host["is_hex_text"](text, max_digits, limit)), '%P')
            entry.configure(validate='key', validatecommand=vcmd)

            def _format(_event=None, entry=entry, vcmd=vcmd):
                # Programmatic delete/insert trips validate='key' too
                # (empty string fails), so suspend it around the edit —
                # same effect as the scan fields' StringVar.set path.
                try:
                    entry.configure(validate='none')
                    caret = int(entry.index('insert'))
                    text = entry.get()
                    if not text.lower().startswith('0x'):
                        digits = ''.join(ch for ch in text
                                        if ch in '0123456789abcdefABCDEF')[:max_digits]
                        entry.delete(0, 'end')
                        entry.insert(0, f'0x{digits}')
                        # Two chars added in front: keep the caret on the
                        # digit the user was editing.
                        caret = min(len(entry.get()), caret + 2)
                    else:
                        # Normalize: at most max_digits (a byte entry
                        # typed as 0x000a becomes 0x0A) and never above
                        # the field limit (CLASS is 9-bit: 0x2FF would
                        # be a 10th bit the codec rejects).
                        digits = text[2:].upper()
                        try:
                            value = int(digits or '0', 16)
                            if value > limit:
                                # Clamp the VALUE, not the text: 0x14FF
                                # must become 0x1FF, not 0x14F.
                                digits = '%X' % limit
                            else:
                                digits = digits[:max_digits]
                        except ValueError:
                            digits = digits[:max_digits]
                        entry.delete(0, 'end')
                        entry.insert(0, text[:2].lower() + digits)
                        caret = min(len(entry.get()), caret)
                    entry.icursor(caret)
                except Exception:  # pylint: disable=broad-except
                    pass
                finally:
                    try:
                        entry.configure(validate='key', validatecommand=vcmd)
                    except Exception:  # pylint: disable=broad-except
                        pass

            entry.bind('<KeyRelease>', _format, add='+')
            # The '0x' prefix is part of the field format: refuse
            # BackSpace/Delete inside it, like the start/stop ID fields.
            # Otherwise deleting 'x' leaves '0', which the formatter
            # rebuilds into '0x0' (flicker, prefix effectively editable).
            def _guard_prefix(event, entry=entry):
                try:
                    if 'BackSpace' == event.keysym and 2 >= int(entry.index('insert')):
                        return 'break'
                    if 'Delete' == event.keysym and 2 > int(entry.index('insert')):
                        return 'break'
                except Exception:  # pylint: disable=broad-except
                    pass
                return None

            entry.bind('<KeyPress>', _guard_prefix, add='+')
            # Replacing the selection on a keystroke: Tk inserts BEFORE a
            # selection, so typing into the pre-selected text produced
            # '0x140x1FF' (rejected). Delete the selection first, then
            # let the key through. Bound on the inner Tk entry: the
            # CTkEntry wrapper does not forward selection operations.
            inner = entry._entry  # pylint: disable=protected-access

            def _replace_selection(event, inner=inner):
                # Tk inserts BEFORE an active selection and validates that
                # state ('0x12' + selected '1' + key '3' -> '30x2', which
                # is rejected), so the key vanished while the selection
                # was cleared. Replace the selection here and stop Tk from
                # inserting again.
                try:
                    char = str(getattr(event, 'char', ''))
                    if inner.selection_present():
                        if 1 != len(char) or not char.isprintable():
                            return None
                        vcmd = inner.cget('validatecommand')
                        inner.configure(validate='none')
                        inner.delete('sel.first', 'sel.last')
                        inner.insert('insert', char)
                        inner.configure(validate='key', validatecommand=vcmd)
                        inner.after(0, lambda e=inner: e.event_generate('<KeyRelease>'))
                        return 'break'
                except Exception:  # pylint: disable=broad-except
                    pass
                return None

            inner.bind('<KeyPress>', _replace_selection, add='+')
        except Exception:  # pylint: disable=broad-except
            pass


    def _hex_entry(self, parent, current: int, width: int,
                   on_commit, tip: str = '',
                   name: str = 'Value', max_digits: int = 2,
                   notify: bool = True, limit: int | None = None) -> ctk.CTkEntry:
        """
        Builds one validated hex entry, unplaced.

        Arming, formatting and commit wiring shared by every hex byte
        field; callers pack or grid the returned entry.

        Args:
            parent: Parent widget.
            current: Current byte value.
            width: Entry width in pixels.
            on_commit: Callback(int) on <Return> / focus loss.
            tip: Optional tooltip explaining the byte in plain language.
            name: Field name for the invalid-value message.
            max_digits: Hex digits allowed (2 = byte, 3 = 9-bit class).
            notify: When False the commit does not call _update_info; the
                add form uses this so a focus loss (picker popup) never
                rebuilds the editor around the widgets being edited.
            limit: Highest legal value (defaults to the max of
                max_digits: 0xFF for a byte, 0x1FF for a 9-bit class).

        Returns:
            CTkEntry: The created entry.
        """
        if limit is None:
            limit = (1 << (4 * max_digits)) - 1
        entry = ctk.CTkEntry(parent, width=width)
        value = int(current) & ((1 << (4 * max_digits)) - 1)
        entry.insert(0, '0x%0*X' % (max_digits if 0xFF < value else 2, value))
        self._arm_hex_entry(entry, max_digits=max_digits, limit=limit)
        if tip:
            ToolTip(entry, tip)

        def commit(_=None, entry=entry):
            try:
                value = int(entry.get().strip(), 16)
            except (ValueError, TypeError):
                # An unfinished text ('', '0x', '0x1F') is not an error
                # the user should be scolded for: restore the previous
                # value silently.
                saved = entry.cget('validatecommand')
                entry.configure(validate='none')
                entry.delete(0, 'end')
                entry.insert(0, '0x%0*X' % (2, int(current) & 0xFF))
                entry.configure(validate='key', validatecommand=saved)
                return
            if 0 <= value <= limit:
                on_commit(value)
            if True is notify:
                self.host["update_info"](None)

        entry.bind('<Return>', commit)
        entry.bind('<FocusOut>', commit)
        return entry


    def _hex_cell(self, parent, label_text: str, current: int, width: int,
                  on_commit, tip: str = ''):
        """
        Builds a caption + validated hex entry, unplaced.

        The caption carries the form-baseline height so a column of
        cells lines up with any neighbouring caption column. Callers
        pack or grid the returned pair.

        Args:
            parent: Parent widget.
            label_text: Short label shown above the entry.
            current: Current byte value.
            width: Entry width in pixels.
            on_commit: Callback(int) on <Return> / focus loss.
            tip: Optional tooltip explaining the byte in plain language.

        Returns:
            tuple: (caption CTkLabel, entry CTkEntry).
        """
        try:
            import tkinter.font as _tkfont
            _cap_h = int(_tkfont.nametofont('TkDefaultFont').metrics('linespace'))
        except Exception:  # pylint: disable=broad-except
            _cap_h = 0
        _cap_kw = {} if 1 > _cap_h else {'height': _cap_h}
        caption = ctk.CTkLabel(parent, text=label_text,
                               font=('TkDefaultFont', 10), **_cap_kw)
        entry = self._hex_entry(parent, current, width, on_commit, tip,
                                name=label_text)
        return caption, entry


    def _hex_entry_row(self, label_text: str, current: int, width: int,
                       on_commit, tip: str = '', new_row: bool = False,
                       host=None, pady: tuple = (1, 1),
                       row_padx: int = 5) -> ctk.CTkEntry:
        """
        Builds one labeled hex entry (packed left in a shared frame).

        Entries wrap into rows of at most four per frame: the shared frame
        fills left-to-right, so the fifth entry starts a new visual row
        instead of running past the fixed-width editor panel. Label and
        entry pack flush (no inner padding) so the caption sits tight
        above its box.

        Args:
            label_text: Short label shown above the entry.
            current: Current byte value.
            width: Entry width in pixels.
            on_commit: Callback(int) on <Return> / focus loss.
            tip: Optional tooltip explaining the byte in plain language.
            new_row: When True, starts a fresh visual row (section break).
            host: Parent frame (defaults to the dynamic frame). Wrap
                rows are tracked per host so sections stay independent.
            pady: Vertical padding of a fresh row frame (default 1/1;
                tight sections pass (0, 0)).
            row_padx: Horizontal padding of a fresh row frame (default 5;
                nested hosts inside an already-padded section pass 0 so
                the entries share the section's left edge).

        Returns:
            CTkEntry: The created entry.
        """
        parent = host if host is not None else self.host["editor_parent"]()
        key = f'_hex_row_{id(parent):d}'
        frame = getattr(self, key + '_frame', None)
        count = getattr(self, key + '_count', 0)
        if frame is None or 4 <= count or True is new_row:
            frame = ctk.CTkFrame(parent, fg_color='transparent')
            frame.pack(side='top', fill='x', padx=row_padx, pady=pady)
            setattr(self, key + '_frame', frame)
            setattr(self, key + '_count', 0)
            count = 0
        box = ctk.CTkFrame(frame, fg_color='transparent')
        box.pack(side='left', padx=(0, 4))
        caption, entry = self._hex_cell(box, label_text, current, width,
                                        on_commit, tip)
        caption.pack(side='top', anchor='w', padx=0, pady=0)
        entry.pack(side='top', padx=0, pady=0)
        setattr(self, key + '_count', count + 1)
        return entry


    def _flag_checkbox(self, text: str, checked: bool, on_toggle, desc: str = ''):
        """
        Builds one flag CheckBox in the shared checkbox frame.

        Boxes fill two columns left-to-right so five flags take three
        visual rows instead of five (same pattern as the hex entries).

        Args:
            text: CheckBox label.
            checked: Initial state.
            on_toggle: Callback(bool) on click.
            desc: Optional tooltip text.
        """
        frame = getattr(self, '_flag_frame', None)
        count = getattr(self, '_flag_count', 0)
        if frame is None:
            frame = ctk.CTkFrame(self.host["editor_parent"](), fg_color='transparent')
            frame.pack(side='top', fill='x', padx=5, pady=(0, 2))
            frame.grid_columnconfigure(0, weight=1)
            frame.grid_columnconfigure(1, weight=1)
            self._flag_frame = frame
            self._flag_count = 0
            count = 0
        var = ctk.IntVar(value=1 if True is checked else 0)

        def on_cmd(var=var):
            on_toggle(True is bool(var.get()))
            self.host["update_info"](None)

        chk = ctk.CTkCheckBox(frame, text=text, variable=var, command=on_cmd,
                              onvalue=1, offvalue=0, bg_color=self.host["bg_color"]())
        chk.grid(row=count // 2, column=count % 2, sticky='w', padx=5, pady=1)
        self._flag_count = count + 1
        if desc:
            ToolTip(chk, desc)


    def _build_ext_match_grid(self, parent, idx: int, ext: dict,
                              ext_flags: int, touch) -> ctk.CTkFrame:
        """
        Builds the EXT match grid: one flag per row, values in a column.

        A single 'Compare value' caption heads the value column; each
        pair row is just the checkbox and its entry, so a flag and the
        value it checks read as one line. The extFlags bits (which
        payload bytes are compared) live in the std row's action_par;
        the compare values are the EXT row's par0/par3/par4/par5.

        Args:
            parent: Pack target.
            idx: 0-based row number.
            ext: Writable decoded EXT row.
            ext_flags: extFlags byte from the std row action_par.
            touch: Dirty-mark callback.

        Returns:
            CTkFrame: The grid frame.
        """
        grid = ctk.CTkFrame(parent, fg_color='transparent')
        grid.pack(side='top', fill='x', padx=5, pady=(3, 1))
        try:
            import tkinter.font as _tkfont
            _cap_h = int(_tkfont.nametofont('TkDefaultFont').metrics('linespace'))
        except Exception:  # pylint: disable=broad-except
            _cap_h = 0
        _cap_kw = {} if 1 > _cap_h else {'height': _cap_h}
        ctk.CTkLabel(grid, text='Compare value',
                     font=('TkDefaultFont', 10),
                     **_cap_kw).grid(row=0, column=1, sticky='w', padx=5)
        for row_no, (bit, key, n) in enumerate(
                ((0x01, 'par0', 0), (0x02, 'par3', 3),
                 (0x04, 'par4', 4), (0x08, 'par5', 5)), start=1):
            var = ctk.IntVar(value=1 if 0 != ext_flags & bit else 0)

            def on_cmd(var=var, bit=bit):
                self._toggle_ext_flag(idx, bit, True is bool(var.get()))
                self.host["update_info"](None)

            chk = ctk.CTkCheckBox(grid, text=f'Match payload byte {n}',
                                  variable=var, command=on_cmd,
                                  onvalue=1, offvalue=0,
                                  bg_color=self.host["bg_color"]())
            chk.grid(row=row_no, column=0, sticky='w', padx=5, pady=1)
            ToolTip(chk, f'Compare event payload byte {n} '
                         f'with Compare value {n}.')
            entry = self._hex_entry(
                grid, int(ext.get(key, 0)), 70,
                lambda val, key=key: (ext.update({key: val}), touch()),
                f'Expected payload byte {n} (checked when its Match box is on).',
                name=f'Compare value {n}')
            entry.grid(row=row_no, column=1, sticky='w', padx=5, pady=1)
        return grid


    def _flag_origin_cell(self, current: int, on_commit, tip: str = '') -> None:
        """Builds the Origin hex entry inside the flag grid, right of Hardcoded.

        Takes the next free grid cell (row 2, col 1 with the current five
        flags), so the nickname sits where the sender flags are instead
        of pushing the Match section down. Visibility is driven by
        _sync_origin_row (Check sender only); the cell keeps its grid
        position, show/hide never moves the other flags.

        Args:
            current: Current oaddr byte value.
            on_commit: Callback(int) on <Return> / focus loss.
            tip: Optional tooltip text.
        """
        frame = getattr(self, '_flag_frame', None)
        if frame is None:
            return
        count = getattr(self, '_flag_count', 0)
        pos = {'row': count // 2, 'column': count % 2}
        cell = ctk.CTkFrame(frame, fg_color='transparent')
        entry = ctk.CTkEntry(cell, width=44, height=26)
        entry.insert(0, f'0x{int(current) & 0xFF:02X}')
        entry.pack(side='left', padx=0, pady=0)
        self._arm_hex_entry(entry)
        ctk.CTkLabel(cell, text='Origin', anchor='w', height=26).pack(
            side='left', anchor='s', padx=(4, 0), pady=0)
        if tip:
            ToolTip(entry, tip)

        def commit(_=None, entry=entry):
            try:
                value = int(entry.get().strip(), 16)
            except (ValueError, TypeError):
                CTkMessagebox(title='Invalid value',
                              message='Origin: expected hex byte (0x00..0xFF).',
                              icon='cancel')
                entry.delete(0, 'end')
                entry.insert(0, f'0x{int(current) & 0xFF:02X}')
                return
            if 0 <= value <= 0xFF:
                on_commit(value)
            self.host["update_info"](None)

        entry.bind('<Return>', commit)
        entry.bind('<FocusOut>', commit)
        cell.grid(row=pos['row'], column=pos['column'], sticky='w', padx=5, pady=1)
        self._flag_count = count + 1
        self._origin_cell = cell
        self._origin_cell_pos = pos


    def _measure_match_fixed(self) -> int:
        """Requested height of every fixed editor row (no lists).

        Sums flags, Match header, hex bytes, Catches readout and the
        Action section at requested height, plus the test-only bias.
        The two picker lists contribute their 3-row base each (their
        current allocation may already be stretched — never measure
        that). Called once per editor build; refits reuse the cache.

        Returns:
            int: Fixed pixel budget (bias included, never negative).
        """
        try:
            bias = int(self.host.get("fixed_bias", lambda: 0)() or 0)
        except Exception:  # pylint: disable=broad-except
            bias = 0
        fixed = bias
        try:
            base = int(getattr(self, '_match_row_h', 0) or 0)
            slot = getattr(self, '_match_slot', None)
            if slot is None or not slot.winfo_exists():
                return max(0, fixed)
            section = slot.nametowidget(slot.winfo_parent())
            for widget in section.pack_slaves():
                try:
                    if not widget.winfo_exists() or widget is slot:
                        continue
                except Exception:  # pylint: disable=broad-except
                    continue
                try:
                    fixed += int(widget.winfo_reqheight()) + 4
                except Exception:  # pylint: disable=broad-except
                    pass
            for row in (2, 3):
                try:
                    slaves = slot.grid_slaves(row=row, column=0)
                except Exception:  # pylint: disable=broad-except
                    slaves = []
                for widget in slaves:
                    try:
                        if widget.winfo_exists():
                            fixed += int(widget.winfo_reqheight()) + 2
                    except Exception:  # pylint: disable=broad-except
                        pass
            fixed += 2 * base
        except Exception:  # pylint: disable=broad-except
            pass
        return max(0, fixed)


    def _refit_match_lists(self) -> None:
        """Grows/shrinks the class/type lists with the panel height.

        Called on every <Configure> of the editor panel. First the
        fixed part is measured: every editor row except the two picker
        lists (flags, header, hex, Catches, Action section) at its
        requested height. Only what is left over (panel minus fixed)
        is split evenly between the lists — so the lists can never
        push Action off, and at build size (no leftover) they stay at
        the 3-row minimum. Whole checkbox rows only: a fractional
        tail renders as a clipped stump.

        CTkScrollableFrame plumbing (measured): the visible window is
        the canvas widget height — NOT frame.configure(height=), which
        only retargets _desired_height. So: canvas first, then let the
        grid row grow to it. grid_propagate(False) on the outer would
        freeze it at build size; leaving propagation on lets the row
        follow the canvas.
        """
        try:
            slot = getattr(self, '_match_slot', None)
            lists = getattr(self, '_match_lists', ())
            base = int(getattr(self, '_match_row_h', 0) or 0)
            if slot is None or not slot.winfo_exists() or not lists:
                return
            if 0 >= slot.winfo_width():
                return
            try:
                self._tk.update_idletasks()
            except Exception:  # pylint: disable=broad-except
                pass
            try:
                editor = self.host["editor_parent"]()
                avail = int(editor.winfo_height()) if editor is not None \
                    and editor.winfo_exists() else 0
            except Exception:  # pylint: disable=broad-except
                avail = 0
            # Cached at build (_measure_match_fixed): fixed rows at
            # requested height. Only the test knob shifts it.
            try:
                fixed = int(getattr(self, '_match_fixed_h', 0) or 0)
            except Exception:  # pylint: disable=broad-except
                fixed = 0
            try:
                fixed += int(self.host.get("fixed_bias", lambda: 0)() or 0)
            except Exception:  # pylint: disable=broad-except
                pass
            spare = avail - fixed - 2 * base
            if 32 > spare:
                # No real leftover: release any earlier stretch and
                # stay at the 3-row build height.
                for frame in lists:
                    outer = getattr(frame, '_parent_frame', None)
                    target = outer if outer is not None else frame
                    try:
                        target.grid_configure(ipady=0)
                    except Exception:  # pylint: disable=broad-except
                        pass
                    try:
                        frame.configure(height=base)
                    except Exception:  # pylint: disable=broad-except
                        pass
                    try:
                        frame._scrollbar.configure(height=base)
                    except Exception:  # pylint: disable=broad-except
                        pass
                    try:
                        frame._parent_canvas.configure(height=base)
                    except Exception:  # pylint: disable=broad-except
                        pass
                return
            share = max(0, spare // 2)
            unit = 0
            try:
                unit = max(1, int(getattr(self, '_match_row_unit', 0) or 0))
                share = (share // unit) * unit
            except Exception:  # pylint: disable=broad-except
                unit = 0
                pass
            for frame in lists:
                outer = getattr(frame, '_parent_frame', None)
                target = outer if outer is not None else frame
                try:
                    if not target.winfo_exists():
                        continue
                except Exception:  # pylint: disable=broad-except
                    continue
                want = max(base, base + share)
                # Canvas first: this is the actual visible window;
                # share is already whole rows (rounded above), so no
                # fractional tail renders as a clipped stump.
                # CTk canvas chrome: the widget reports a few px above
                # the configured height, so tests pin cget (set),
                # not winfo (drawn).
                try:
                    frame._parent_canvas.configure(height=want)
                except Exception:  # pylint: disable=broad-except
                    pass
                try:
                    frame.configure(height=want)
                except Exception:  # pylint: disable=broad-except
                    pass
                try:
                    frame._scrollbar.configure(height=want)
                except Exception:  # pylint: disable=broad-except
                    pass
                # Then release the outer row to the same size; without
                # ipady the grid row clamps back to the build height.
                try:
                    target.grid_configure(ipady=max(0, want - base))
                except Exception:  # pylint: disable=broad-except
                    pass
        except Exception:  # pylint: disable=broad-except
            pass


    def _sync_match_pick_frames(self, advanced: bool) -> None:
        """Shows or hides the graphical class/type pickers.

        Advanced mode edits the same mask/filter bytes numerically, so
        the two checkbox lists only eat panel space. The lists live in
        fixed grid rows 0-1 of the slot; hide/show flips the outer
        frame's grid presence without touching row order, so Catches
        (row 3) never moves.

        Args:
            advanced: True hides the pickers, False restores them.
        """
        try:
            saved = getattr(self, '_match_pick_frames', None)
            if not saved:
                return
            slot, class_frame, _cp, type_frame, _tp, _cover = saved
            for row, frame in ((0, class_frame), (1, type_frame)):
                if frame is None:
                    continue
                try:
                    if False is frame.winfo_exists():
                        continue
                except Exception:  # pylint: disable=broad-except
                    continue
                # CTkScrollableFrame overrides pack_forget to hide its
                # outer _parent_frame (the widget itself lives on a
                # canvas window). All visibility flips target the outer
                # frame directly; grid rows pin the order. Sticky nsew
                # (not ew): the outer must stretch vertically or the
                # canvas keeps its build height inside a tall row.
                parent = getattr(frame, '_parent_frame', None)
                target = parent if parent is not None else frame
                try:
                    if False is target.winfo_exists():
                        continue
                except Exception:  # pylint: disable=broad-except
                    continue
                try:
                    if True is advanced:
                        target.grid_forget()
                    else:
                        target.grid(row=row, column=0, sticky='nsew',
                                    padx=5, pady=1)
                except Exception:  # pylint: disable=broad-except
                    pass
        except Exception:  # pylint: disable=broad-except
            pass


    def _sync_origin_row(self, std: dict) -> None:
        """Shows the Origin cell only when Check sender is on.

        The firmware ignores oaddr unless FLAG_CHECK_OADDR is set, so an
        always-visible Origin suggests a match that never happens. The
        cell keeps its grid position (row 2, col 1); hiding frees the
        space without moving the other flags.

        Args:
            std: Writable decoded std row.
        """
        try:
            cell = getattr(self, '_origin_cell', None)
            pos = getattr(self, '_origin_cell_pos', None)
            if cell is None or pos is None or not cell.winfo_exists():
                return
            if 0 != int(std.get('flags', 0)) & 0x40:
                cell.grid(row=pos['row'], column=pos['column'],
                           sticky='w', padx=5, pady=1)
            else:
                cell.grid_forget()
        except Exception:  # pylint: disable=broad-except
            pass


    def _toggle_ext_flag(self, idx: int, bit: int, enabled: bool):
        """
        Toggles one EXT match flag (stored in the std row actionPar).

        Args:
            idx: 0-based row number.
            bit: Flag bit to set/clear.
            enabled: New flag state.
        """
        if 0 <= idx < len(self.host["std_rows"]()):
            rec = self.host["std_rows"]()[idx]
            outcome = toggle_ext_flag(rec, bit, enabled)
            rec['std']['action_par'] = outcome['std_action_par']
            rec['dirty_std'] = outcome['dirty_std']
            rec['dirty_ext'] = outcome['dirty_ext']
            self.host["refresh_row"](idx)
