"""
Decision Matrix Tab Module.

This module provides the `DMTab` class for the Node Configuration window.
It displays the VSCP Decision Matrix in its actually-detected variant and
nothing else (adaptive layout):

- Standard Level I rows (spec `vscp_decision_matrix.md`), grouped under
  "Standard rows". Each row is 8 bytes
  [oaddr|flags|classMask|classFilter|typeMask|typeFilter|action|actionPar].
- DM EXTENSION rows (BlueAndi-only, see `vscp_dm.h`), grouped under
  "Extension rows". Rendered only when at least one standard row carries
  action == 0xFF. EXT bytes live in a second persistent area exposed
  through the register window right after the standard block.
- DM NEXT GENERATION rules (BlueAndi-only, see `vscp_dm_ng.h`), grouped
  under "NG rules". Rendered only when the MDF declares <dm-ng page size/>
  and byte 0 of that page is > 0. Read and written as one blob; per-rule
  edits rewrite the whole rule set.
- Paged access (BlueAndi-only, registers 0x7E/0x7F on page 0) is
  detected from GET_MATRIX_INFO (page 0, offset 0x7E) and read/written
  through the index/value pair with a dedicated transfer (not the shared
  4-register chunking — every data byte costs one index write + one
  read/write cycle, per vscp_dm.c readRegisterPagedFeature).
- No DM (rows == 0 and no NG rules, e.g. our panel with DM DISABLED):
  a friendly single-row state instead of dead controls.

Detection is passive (GET_MATRIX_INFO Type 33 -> Type 34 plus register
reads, no writes). The Action column is inline-editable hex; the detail
panel edits every field of the focused row (flag checkboxes, byte
entries, MDF action-name ComboBox) and NG conditions get a small
add/remove wizard. Layout and behavior share the `tab_base.py` scaffold.

@file tab_dm.py
@copyright SPDX-FileCopyrightText: Copyright 2024-2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
# pylint: disable=too-many-lines


import customtkinter as ctk
import tk_async_execute as tae
import vscp
from gui.common import update_progress
from gui.dm_labels import (loc_text,
                          std_match_short, wrap_lines)
from gui.dm_write import (encode_ng_blob, is_hex_byte_text, is_modified,
                          pending_std_ext_keys, read_span_for, write_payload_for)
from vscp.dm_codec import (
    ACTION_EXTENDED_DM,
    NG_BASIC_NAMES,
    NG_PAR_NAMES,
    ROW_SIZE,
    decode_ext_row,
    decode_ng_ruleset,
    decode_std_row,
    describe_ext_row,
    describe_std_row,
    detect_variants,
    encode_ext_row,
    encode_std_row,
    ext_row_location,
    std_row_location,
)
from .tab_base import ConfigTabBase
from .ng_editor import NGEditor
from .row_editor import RowEditor
from .wrap_table import CTkWrapTable
from CTkMessagebox import CTkMessagebox

# Comparison choices shown as symbols: the narrow column keeps the full
# meaning ('>=' instead of 'GREATER_EQUAL'), the model keeps the names.
# MASK shows '~' (not '&', which reads as the AND logic operator).
NG_BASIC_SYMBOLS = {'UNDEFINED': '?', 'EQUAL': '=', 'LOWER': '<',
                    'GREATER': '>', 'LOWER_EQUAL': '<=',
                    'GREATER_EQUAL': '>=', 'MASK': '~'}
NG_SYMBOL_NAMES = {symbol: name for name, symbol in NG_BASIC_SYMBOLS.items()}
# Human explanation per symbol, shown as the combo tooltip.
NG_SYMBOL_TIPS = {
    '?': 'Undefined comparison: the condition never matches.',
    '=': 'Equal: the field must be exactly the value.',
    '<': 'Lower: the field must be less than the value.',
    '>': 'Greater: the field must be greater than the value.',
    '<=': 'Lower or equal: the field must be at most the value.',
    '>=': 'Greater or equal: the field must be at least the value.',
    '~': 'Bit mask: every bit set in the value must also be set in the field.',
}


def ng_basic_choices() -> list:
    """
    Selectable comparison symbols.

    UNDEFINED ('?') is excluded: the engine's compare returns FALSE for
    it, so such a condition never matches and silently disables the
    rule. It stays only as the displayed fallback for rules already
    carrying that byte.

    Returns:
        list: Symbol strings in code order.
    """
    return [NG_BASIC_SYMBOLS[NG_BASIC_NAMES[code]]
            for code in sorted(NG_BASIC_NAMES)
            if 'UNDEFINED' != NG_BASIC_NAMES[code]]


def ng_field_choices() -> list:
    """
    Selectable event fields, with DATA0..DATA7 instead of DATA[x].

    The engine maps DATA0..DATA6 to DATA[x] with index 0..6
    (dataIndex = eventParId - DATA0, then one shared bounds-checked
    branch), so DATA7 is exactly DATA[x] index 7. Listing the fixed names
    removes the separate index entry from the row; the generic id stays
    as the display fallback for stored indexes beyond the CAN payload.
    UNDEFINED is excluded: the engine reads no parameter for it (value
    stays 0), so the condition can never match meaningfully and would
    silently disable an AND chain. It stays as the display fallback.

    Returns:
        list: Field name strings.
    """
    names = [name for name in NG_PAR_NAMES.values()
             if not name.startswith('?') and 'UNDEFINED' != name]
    names.remove('DATA[x]')
    names.append('DATA7')
    return names


def ng_field_label(cond: dict) -> str:
    """
    Combo label for a condition's field.

    A generic DATA par shows its index as DATA<n> when 0 <= n <= 7
    (canonical form, matching the DATA0..DATA6 fixed ids); an index
    beyond the CAN payload keeps DATA[x] and is never rewritten.

    Args:
        cond: Condition dict ('par', optional 'index').

    Returns:
        str: Label shown in the field combo.
    """
    par = str(cond.get('par', 'UNDEFINED'))
    if 'DATA' == par:
        index = cond.get('index', 0)
        if index is not None and 0 <= int(index) <= 7:
            return f'DATA{int(index)}'
        return 'DATA[x]'
    return par


class DMTab(ConfigTabBase): # pylint: disable=too-many-instance-attributes, too-many-ancestors
    """
    Tab for viewing and editing the VSCP Decision Matrix.

    Renders only the detected variant blocks (standard / extension / NG /
    paged). Row bytes travel through the shared chunked transport (paged
    rows through the 0x7E/0x7F index/value protocol); NG is transferred
    as one blob and rewritten whole on write.

    The table is a wrapping canvas grid (variable per-row heights), not
    the shared ttk treeview: long rule descriptions size their own row
    instead of stretching the whole widget.
    """
    TABLE_WIDGET = CTkWrapTable
    INFO_FIT_CONTENT = True

    BTN_READ_ALL = 'Read decision matrix'
    BTN_READ_SELECTED = 'Read selected rows'
    BTN_WRITE_SELECTED = 'Write selected rows'
    BTN_WRITE_ALL = 'Write all rows'
    RESTART_QUESTION = ('Decision Matrix written. Restart the panel so it reloads '
                        'the new configuration?\n(nickname is kept, no rescan needed)')

    HEADER = [('address',   'Row',         90,  90,     'center', 'n'),
              ('match',     'Match',      120, 120,     'center', 'n'),
              ('access',    'Access',      60,  60,     'center', 'n'),
              ('value',     'Action',      70,  70,     'center', 'n'),
              ('toSync',    'To Sync',     55,  55,     'center', 'n'),
              ('name',      'Description', 390, 390,    'w',      'nw'),
             ]

    GROUP_STD = 'Standard rows'
    GROUP_EXT = 'Extension rows'
    GROUP_NG = 'NG rules'
    EMPTY_TEXT = 'No decision matrix on this node (rows == 0, no NG rules).'

    def __init__(self, parent, node_id: int):
        """
        Initializes the DMTab.

        Loads MDF action names and starts async detection + first read.

        Args:
            parent: The parent widget (tab).
            node_id: The ID of the node to read from.
        """
        super().__init__(parent, node_id, self.HEADER)
        self.info_container.grid_rowconfigure(0, weight=0)
        self.info_container.grid_rowconfigure(1, weight=1)
        # Tight paddings: the fit content already ends at the Location
        # text, so the shared 10/5 px pads would leave a dead band
        # above the editor.
        try:
            self.info_table.grid_configure(pady=(10, 2))
        except Exception:  # pylint: disable=broad-except
            pass
        dm_info = vscp.mdf.get_decision_matrix_info()
        self.dm_actions = dm_info.get('actions', []) if isinstance(dm_info, dict) else []
        # Toolbox DM extensions (NOT in the spec): NG is only probed when
        # the MDF declares <dm-ng page size/>; EXT is probed at the MDF
        # <dm-ext page offset/> when declared, else derived from the
        # standard block layout. Without MDF declarations the tab never
        # touches foreign pages (a blind read could misparse unrelated
        # registers as rules and overwrite them on write).
        self.dm_ext_loc = dm_info.get('ext', None) if isinstance(dm_info, dict) else None
        self.dm_ng_loc = dm_info.get('ng', None) if isinstance(dm_info, dict) else None
        self.matrix = None
        self.variant = {'std': False, 'ext': False, 'paged': False, 'ng': False,
                        'rows': 0, 'page': 1, 'offset': 0}
        self.std_rows: list = []
        self.ng_blob: bytes = b''
        self.ng_rules: list = []
        self.ng_count: int = 0
        self.ng_dirty: bool = False
        tae.async_execute(self._prepare_dm_data(), wait=False, visible=False, pop_up=False, callback=None, master=self)


    # ------------------------------------------------------------------
    # Detection + bulk model fill
    # ------------------------------------------------------------------

    async def _prepare_dm_data(self):
        """Detects the DM variant and reads all available blocks."""
        update_progress(0.0)
        vscp.set_async_work(True)
        update_progress(0.05)

        self.matrix = await vscp.get_matrix_info(self.node_id)
        if self.matrix is None:
            vscp.set_async_work(False)
            update_progress(1.0)
            self._insert_empty('Node offline (no GET_MATRIX_INFO response).')
            return

        rows = int(self.matrix.get('rows', 0))
        page = int(self.matrix.get('page', 1))
        offset = int(self.matrix.get('offset', 0))
        self.variant = dict(detect_variants(self.matrix, [], None))
        if 0 == page and 0x7E == offset:
            self.variant['paged'] = True

        # 1. Standard rows: plain register window (8 bytes each), or the
        # 0x7E/0x7F index/value protocol when the PAGED feature is on.
        self.std_rows = []
        for idx in range(rows):
            if True is self.variant.get('paged', False):
                collected = await self._read_paged_row(idx)
            else:
                loc_page, loc_off = std_row_location(idx, page, offset)
                collected = await self.read_span(loc_page, loc_off, ROW_SIZE)
            std = decode_std_row(bytes(collected)) if collected is not None and ROW_SIZE == len(collected) else None
            self.std_rows.append({'std': std or {'oaddr': 0, 'flags': 0, 'class_mask': 0,
                                                 'class_filter': 0, 'type_mask': 0,
                                                 'type_filter': 0, 'action': 0, 'action_par': 0},
                                  'ext': None, 'dirty_std': False, 'dirty_ext': False,
                                  'unread': collected is None})

        # 2. EXT rows only where the std row selects them (action == 0xFF).
        # Location: MDF <dm-ext page offset/> when declared; otherwise
        # derived from the standard block layout (page after the last
        # standard row page, offset 0), mirroring the PS layout. PAGED +
        # EXT share the index window: EXT row i continues the byte index
        # after rows*8 (mirrors VSCP_DM_ROWS doubling in vscp_dm.c).
        if any(True is self._row_selects_ext(idx) for idx in range(rows)):
            self.variant['ext'] = True
            for idx in range(rows):
                if True is self._row_selects_ext(idx):
                    if True is self.variant.get('paged', False):
                        collected = await self._read_paged_row(idx + rows)
                    elif isinstance(self.dm_ext_loc, dict):
                        loc_off = (int(self.dm_ext_loc.get('offset', 0)) + idx * ROW_SIZE) % 256
                        loc_page = int(self.dm_ext_loc.get('page', 1)) + \
                            (int(self.dm_ext_loc.get('offset', 0)) + idx * ROW_SIZE) // 256
                        collected = await self.read_span(loc_page, loc_off, ROW_SIZE)
                    else:
                        loc_page, loc_off = ext_row_location(idx, rows, page, offset)
                        collected = await self.read_span(loc_page, loc_off, ROW_SIZE)
                    ext = decode_ext_row(bytes(collected)) if collected is not None and ROW_SIZE == len(collected) else None
                    if ext is not None:
                        self.std_rows[idx]['ext'] = ext

        # 3. NG rule set: probed ONLY when the MDF declares <dm-ng>.
        # A blind read of the default page could misparse unrelated
        # registers as rules (and overwrite them on write).
        self.ng_count = 0
        self.ng_blob = b''
        self.ng_rules = []
        self.ng_dirty = False
        if isinstance(self.dm_ng_loc, dict):
            await self._read_ng_blob()

        self.variant = dict(detect_variants(
            self.matrix,
            [rec['std'] for rec in self.std_rows if rec.get('std') is not None],
            self.ng_count if 0 < self.ng_count else None))
        if 0 == page and 0x7E == offset:
            self.variant['paged'] = True

        self._insert_dm_data()
        vscp.set_async_work(False)
        update_progress(1.0)


    def _row_selects_ext(self, idx: int) -> bool:
        """
        Whether standard row idx selects the EXTENSION row.

        Args:
            idx: 0-based row number.

        Returns:
            bool: True when std action == 0xFF.
        """
        result = False
        if 0 <= idx < len(self.std_rows):
            std = self.std_rows[idx].get('std', None)
            if std is not None and ACTION_EXTENDED_DM == int(std.get('action', 0)):
                result = True
        return result


    async def _read_ng_blob(self) -> bool:
        """
        Reads the NG rule-set blob from the MDF-declared page and decodes rules.

        Probes ONLY when the MDF declares <dm-ng page size/> (self.dm_ng_loc
        is a dict). Without the declaration there is no probe: a blind read
        could misparse unrelated registers as rules (and overwrite them on
        write). A blob that fails decoding is NOT rendered as rules: misparsed
        foreign registers must never reach the write path.

        Returns:
            bool: True when a rule count byte was received.
        """
        result = False
        if not isinstance(self.dm_ng_loc, dict):
            return result
        ng_page = int(self.dm_ng_loc['page'])
        ng_size = int(self.dm_ng_loc['size'])
        count_bytes = await self.read_span(ng_page, 0, 1)
        if count_bytes is not None and 1 == len(count_bytes):
            result = True
            self.ng_count = int(count_bytes[0]) & 0xFF
            if 0 < self.ng_count:
                blob = await self.read_span(ng_page, 0, ng_size)
                self.ng_blob = bytes(blob) if blob is not None else bytes([self.ng_count])
                info = decode_ng_ruleset(self.ng_blob)
                if info.get('errors'):
                    self.ng_rules = []
                    self.ng_blob = b''
                    self.ng_count = 0
                else:
                    self.ng_rules = info.get('rules', [])
            else:
                self.ng_blob = b''
                self.ng_rules = []
            self.ng_dirty = False
        return result


    # ------------------------------------------------------------------
    # Tree layout (adaptive: only detected blocks)
    # ------------------------------------------------------------------

    def _insert_dm_data(self):
        """
        Renders detected blocks; empty state when nothing is available.

        Group rows carry no Description (one line, no wasted space):
        the 'N rows' count sits in the first column and the details
        live in the children. Only data rows wrap their description.
        The focused data row is restored after the rebuild: a full
        delete clears the table's focus and selection, and the
        resulting <<TreeviewSelect>> would tear the row editor down
        with no row to rebuild it from.
        """
        keep = ''
        try:
            keep = self._key_for_row(self.items.treeview.focus())
        except Exception:  # pylint: disable=broad-except
            keep = ''
        self.items.delete_all_items()
        if False is self.variant.get('std', False) and False is self.variant.get('ng', False):
            self._insert_empty(self.EMPTY_TEXT)
            return
        result = []
        if True is self.variant.get('std', False):
            child = []
            for idx in range(len(self.std_rows)):
                child.append(self._std_tree_row(idx))
            label = self.GROUP_STD
            if True is self.variant.get('paged', False):
                label += ' (paged 0x7E/0x7F)'
            result.append({'text': label, 'child': child, 'open': True,
                           'values': [f'{len(child):d} rows', '', '', '', '']})
            if True is self.variant.get('ext', False):
                ext_child = []
                for idx in range(len(self.std_rows)):
                    if True is self._row_selects_ext(idx):
                        ext_child.append(self._ext_tree_row(idx))
                if ext_child:
                    result.append({'text': self.GROUP_EXT, 'child': ext_child, 'open': True,
                                   'values': [f'{len(ext_child):d} rows', '', '', '', '']})
        if True is self.variant.get('ng', False):
            ng_child = []
            for pos in range(len(self.ng_rules)):
                ng_child.append(self._ng_tree_row(pos))
            result.append({'text': self.GROUP_NG, 'child': ng_child, 'open': True,
                           'values': [f'{len(ng_child):d} rules', '', '', '', '']})
        if result:
            self.items.insert_items(result, auto_scroll=False)
            self._fit_row_height(result)
        if keep:
            try:
                row_id = self._find_row_id(keep)
                if row_id is not None:
                    # Silent restore: the editor is rebuilt once by the
                    # caller that changed the model. Emitting
                    # <<TreeviewSelect>> would tear it down and rebuild it
                    # again (visible flicker on every edit).
                    self.items.treeview.focus(row_id)
                    self.items.treeview._selected = [row_id]  # pylint: disable=protected-access
                    # The rows were already rendered unselected by the
                    # rebuild above: redraw so the restored selection is
                    # visible, not only stored in the model.
                    self.items.treeview._rebuild()  # pylint: disable=protected-access
            except Exception:  # pylint: disable=broad-except
                pass


    def _fit_row_height(self, groups: list) -> None:
        """
        Reports the tallest wrapped description to the table.

        Legacy of the ttk.Treeview table, where the style rowheight is
        widget-wide and had to fit the longest description. The current
        CTkWrapTable sizes every row to its own content, so its
        set_wrapped_lines is a no-op shim; the scan stays because the DM
        tab may still fall back to a treeview-shaped widget.

        Args:
            groups: Row dicts passed to insert_items (with children).
        """
        tallest = 1
        stack = list(groups)
        while stack:
            row = stack.pop()
            if not isinstance(row, dict):
                continue
            values = row.get('values', [])
            if values:
                tallest = max(tallest, str(values[-1]).count('\n') + 1)
            stack.extend(row.get('child', []))
        self.items.set_wrapped_lines(tallest)


    def _insert_empty(self, text: str):
        """
        Renders a single non-editable state row.

        Args:
            text: State description.
        """
        self.items.delete_all_items()
        self.items.insert_items([{'text': text, 'values': ['', '--', '', '', '']}], auto_scroll=False)


    def _std_tree_row(self, idx: int) -> dict:
        """
        Tree row dict for one standard row.

        Args:
            idx: 0-based row number.

        Returns:
            dict: Row dict for insert_items.
        """
        rec = self.std_rows[idx]
        std = rec.get('std', {})
        action_hex = '0x%02X' % (int(std.get('action', 0)) & 0xFF)
        sync = vscp.mdf.sync_write if True is rec.get('dirty_std', False) else vscp.mdf.sync_read
        return {'text': f'Row {idx:d}',
                'values': [std_match_short(std), 'rw', action_hex, sync,
                           wrap_lines(describe_std_row(std), 60)]}


    def _ext_tree_row(self, idx: int) -> dict:
        """
        Tree row dict for one EXTENSION row.

        Args:
            idx: 0-based row number.

        Returns:
            dict: Row dict for insert_items.
        """
        rec = self.std_rows[idx]
        ext = rec.get('ext', None) or {'zone': 0, 'sub_zone': 0, 'par0': 0, 'par3': 0,
                                       'par4': 0, 'par5': 0, 'action': 0, 'action_par': 0}
        flags = int(rec.get('std', {}).get('action_par', 0)) & 0xFF
        action_hex = '0x%02X' % (int(ext.get('action', 0)) & 0xFF)
        sync = vscp.mdf.sync_write if True is rec.get('dirty_ext', False) else vscp.mdf.sync_read
        return {'text': f'Row {idx:d}',
                'values': [f"zone 0x{int(ext.get('zone', 0)) & 0xFF:02X}", 'rw', action_hex, sync,
                           wrap_lines(describe_ext_row(ext, flags), 60)]}




    def _key_for_row(self, row_id: str) -> str:
        """
        Resolve a treeview row to its model key (std:i / ext:i / ng:n).

        Args:
            row_id: Treeview row id.

        Returns:
            str: Model key or '' for group / state rows.
        """
        result = ''
        try:
            parent_id = self.items.treeview.parent(row_id)
            if not parent_id:
                return result
            group = str(self.items.treeview.item(parent_id, 'text'))
            text = str(self.items.treeview.item(row_id, 'text'))
            if self.GROUP_STD in group and text.startswith('Row '):
                result = f"std:{int(text[4:]):d}"
            elif self.GROUP_EXT in group and text.startswith('Row '):
                result = f"ext:{int(text[4:]):d}"
            elif self.GROUP_NG in group and text.startswith('Rule '):
                result = f"ng:{int(text[5:]):d}"
        except (ValueError, IndexError):
            pass
        return result


    def _all_keys(self) -> list:
        """
        All model keys in display order (std, ext, ng).

        Returns:
            list: Model keys.
        """
        result = []
        if True is self.variant.get('std', False):
            for idx in range(len(self.std_rows)):
                result.append(f'std:{idx:d}')
            if True is self.variant.get('ext', False):
                for idx in range(len(self.std_rows)):
                    if True is self._row_selects_ext(idx):
                        result.append(f'ext:{idx:d}')
        if True is self.variant.get('ng', False):
            for pos in range(len(self.ng_rules)):
                result.append(f'ng:{pos + 1:d}')
        return result


    def _parse_key(self, key: str) -> tuple | None:
        """Splits a model key; None when malformed.

        Args:
            key: Model key.

        Returns:
            tuple | None: ('std'|'ext'|'ng', int) or None when malformed.
        """
        from gui.model_key import split_kind_key
        return split_kind_key(key)


    def _can_edit_key(self, key: str) -> bool:
        """
        Whether the row action cell is editable (always rw when present).

        Args:
            key: Model key.

        Returns:
            bool: True when the key addresses a rendered row.
        """
        result = False
        parsed = self._parse_key(key)
        if parsed is not None:
            kind, num = parsed
            if 'std' == kind and 0 <= num < len(self.std_rows):
                result = True
            elif 'ext' == kind and 0 <= num < len(self.std_rows):
                result = True
            elif 'ng' == kind and 1 <= num <= len(self.ng_rules):
                result = True
        return result


    def _is_modified(self, key: str) -> bool:
        """
        Whether the row has unsynced edits.

        Args:
            key: Model key.

        Returns:
            bool: True when pending write.
        """
        parsed = self._parse_key(key)
        return bool(is_modified(self.std_rows, self.ng_dirty, parsed))


    # ------------------------------------------------------------------
    # ConfigTabBase hook: transport mapping (std/ext per-row, NG bulk)
    # ------------------------------------------------------------------

    def read_span_for(self, key: str) -> tuple | None:
        """
        Bus span for a standard / extension row (NG uses blob reads).

        Args:
            key: Model key.

        Returns:
            tuple | None: (page, offset, length) or None (NG / unknown).
        """
        return read_span_for(self.matrix, self._parse_key(key))


    def write_payload_for(self, key: str) -> tuple | None:
        """
        Bus payload for a modified standard / extension row.

        Paged rows return their normal (page, offset, bytes) payload here;
        the paged transfer happens in _execute_write_keys, which routes
        through _write_paged_row instead of the base chunked writer.

        Args:
            key: Model key.

        Returns:
            tuple | None: (page, offset, bytes) or None when clean/NG.
        """
        return write_payload_for(self.matrix, self.std_rows, self._parse_key(key))


    def apply_read(self, key: str, raw_bytes: bytes):
        """
        Store verified read bytes in the model and refresh the row.

        Args:
            key: Model key.
            raw_bytes: Bytes read from the device.
        """
        parsed = self._parse_key(key)
        if parsed is None or ROW_SIZE != len(bytes(raw_bytes)):
            return
        kind, num = parsed
        if 0 <= num < len(self.std_rows):
            if 'std' == kind:
                decoded = decode_std_row(bytes(raw_bytes))
                if decoded is not None:
                    self.std_rows[num]['std'] = decoded
                    self.std_rows[num]['dirty_std'] = False
                    self._refresh_std_row(num)
            elif 'ext' == kind:
                decoded = decode_ext_row(bytes(raw_bytes))
                if decoded is not None:
                    self.std_rows[num]['ext'] = decoded
                    self.std_rows[num]['dirty_ext'] = False
                    self._refresh_std_row(num)
        # A std action flip to/from 0xFF changes EXT membership -> rebuild.
        if 'std' == kind:
            self._rebuild_ext_visibility()


    def apply_write(self, key: str, returned_bytes: bytes):
        """
        Store write-verified bytes (same as read: bus is source of truth).

        Args:
            key: Model key.
            returned_bytes: Read-back bytes from the write call.
        """
        self.apply_read(key, returned_bytes)


    def decode_display(self, key: str, raw_bytes: bytes) -> str:
        """
        Decode hook (unused: rows refresh through apply_read).

        Args:
            key: Model key.
            raw_bytes: Bytes read from the device.

        Returns:
            str: Empty string.
        """
        _ = (key, raw_bytes)
        return ''


    def pending_keys(self, selected_only: bool) -> list:
        """
        Modified std/ext keys (NG is written as one blob, not per key).

        Args:
            selected_only: When True, only selected rows.

        Returns:
            list: ["std:i"/"ext:i", ...] keys ready to write.
        """
        pool = self._selection_keys() if True is selected_only else self._all_keys()
        parsed_of = {}
        for key in pool:
            parsed_of[key] = self._parse_key(key)
        return pending_std_ext_keys(pool, self.std_rows, self.ng_dirty, parsed_of)


    # ------------------------------------------------------------------
    # Paged transfer (0x7E/0x7F index/value protocol, one byte per cycle)
    # ------------------------------------------------------------------

    async def _read_paged_row(self, flat_index: int) -> list | None:
        """
        Reads 8 DM bytes through the paged index/value protocol.

        Mirrors vscp_dm.c readRegisterPagedFeature: set vscp_dm_index via
        page-0 register 0x7E, then read back via page-0 register 0x7F.
        One bus round-trip per byte (no chunking — each byte needs its
        own index write first).

        Args:
            flat_index: Flat row number (std i, or rows+i for EXT rows).

        Returns:
            list | None: 8 bytes or None on failure.
        """
        result = None
        try:
            collected = []
            for byte_pos in range(ROW_SIZE):
                index = (int(flat_index) * ROW_SIZE + byte_pos) & 0xFF
                wrote = await vscp.extended_page_write_register(self.node_id, 0, 0x7E, [index])
                if wrote is None:
                    return result
                value = await vscp.extended_page_read_register(self.node_id, 0, 0x7F, 1)
                if value is None or 1 != len(value):
                    return result
                collected.append(int(value[0]) & 0xFF)
            result = collected
        except (ValueError, TypeError):
            pass
        return result


    async def _write_paged_row(self, flat_index: int, payload: bytes | list) -> list | None:
        """
        Writes 8 DM bytes through the paged index/value protocol.

        Mirrors vscp_dm.c writeRegisterPagedFeature: per byte, set the
        index via 0x7E then store the value via 0x7F (both are plain
        extended-page writes, verified by their read-back).

        Args:
            flat_index: Flat row number (std i, or rows+i for EXT rows).
            payload: 8 bytes to store.

        Returns:
            list | None: Echo of payload on success, None on failure.
        """
        result = None
        try:
            raw = list(bytes(payload))
            if ROW_SIZE != len(raw):
                return result
            for byte_pos in range(ROW_SIZE):
                index = (int(flat_index) * ROW_SIZE + byte_pos) & 0xFF
                wrote = await vscp.extended_page_write_register(self.node_id, 0, 0x7E, [index])
                if wrote is None:
                    return result
                stored = await vscp.extended_page_write_register(self.node_id, 0, 0x7F, [raw[byte_pos]])
                if stored is None:
                    return result
            result = raw
        except (ValueError, TypeError):
            pass
        return result


    async def _execute_paged_writes(self, keys: list, offer_restart: bool = True) -> None:
        """
        Writes modified rows through the paged protocol with progress.

        Args:
            keys: Model keys to write (std/ext only).
            offer_restart: Whether to offer a device restart on success.
        """
        vscp.set_async_work(True)
        update_progress(0.0)
        if not keys:
            vscp.set_async_work(False)
            update_progress(1.0)
            return
        found_node = await vscp.probe_node(self.node_id)
        if found_node is None:
            vscp.set_async_work(False)
            update_progress(1.0)
            return
        rows = int(self.matrix.get('rows', 0)) if self.matrix else 0
        step = 0.9 / len(keys) if 0 < len(keys) else 0
        progress = 0.1
        update_progress(progress)
        total = 0
        for key in keys:
            try:
                parsed = self._parse_key(key)
                if parsed is not None and self.matrix is not None:
                    kind, num = parsed
                    if 'std' == kind and 0 <= num < len(self.std_rows):
                        rec = self.std_rows[num]
                        if True is rec.get('dirty_std', False):
                            encoded = encode_std_row(rec.get('std', {}))
                            if encoded is not None:
                                written = await self._write_paged_row(num, encoded)
                                if written is not None:
                                    total += 1
                                    self.apply_write(key, written)
                    elif 'ext' == kind and 0 <= num < len(self.std_rows):
                        rec = self.std_rows[num]
                        if True is rec.get('dirty_ext', False) and rec.get('ext') is not None:
                            encoded = encode_ext_row(rec.get('ext', {}))
                            if encoded is not None:
                                written = await self._write_paged_row(num + rows, encoded)
                                if written is not None:
                                    total += 1
                                    self.apply_write(key, written)
            except Exception: # pylint: disable=broad-except
                pass
            progress += step
            update_progress(progress)
        vscp.set_async_work(False)
        update_progress(1.0)
        if 0 < total and True is offer_restart:
            self._offer_device_restart()


    # ------------------------------------------------------------------
    # ConfigTabBase hook: read/write entry points (NG via blob paths)
    # ------------------------------------------------------------------

    async def _read_all(self) -> None:
        """Re-detects and re-reads every available block."""
        await self._prepare_dm_data()


    async def _read_selected(self):
        """
        Reads selected std/ext rows; any NG selection re-reads the blob.

        Paged rows go through _read_paged_row (index/value cycles);
        plain rows use the shared chunked reader.
        """
        if self.matrix is None:
            return
        keys = self._selection_keys()
        if any(str(key).startswith('ng:') for key in keys):
            await self._read_ng_blob()
            self.variant = dict(detect_variants(
                self.matrix,
                [rec['std'] for rec in self.std_rows if rec.get('std') is not None],
                self.ng_count if 0 < self.ng_count else None))
            self._insert_dm_data()
            # The row restore above is silent (no <<TreeviewSelect>>), so
            # the editor must be rebuilt explicitly from the re-read model
            # -- otherwise it keeps showing locally added conditions.
            focus_key = self._key_for_row(self.items.treeview.focus())
            parts = self._parse_key(focus_key) if focus_key else None
            if parts is not None and 'ng' == parts[0] \
                    and 1 <= parts[1] <= len(self.ng_rules):
                self._build_ng_editor(parts[1] - 1)
            keys = [key for key in keys if not str(key).startswith('ng:')]
        if keys:
            if True is self.variant.get('paged', False):
                await self._execute_paged_reads(keys)
            else:
                await self._execute_read_keys(keys, start_progress=0.0)


    async def _execute_paged_reads(self, keys: list) -> None:
        """
        Reads rows through the paged protocol with progress.

        Args:
            keys: Model keys to read (std/ext only).
        """
        vscp.set_async_work(True)
        update_progress(0.0)
        if not keys:
            vscp.set_async_work(False)
            update_progress(1.0)
            return
        found_node = await vscp.probe_node(self.node_id)
        if found_node is None:
            vscp.set_async_work(False)
            update_progress(1.0)
            return
        rows = int(self.matrix.get('rows', 0)) if self.matrix else 0
        step = 0.9 / len(keys) if 0 < len(keys) else 0
        progress = 0.1
        update_progress(progress)
        for key in keys:
            try:
                parsed = self._parse_key(key)
                if parsed is not None:
                    kind, num = parsed
                    if 'std' == kind and 0 <= num < len(self.std_rows):
                        collected = await self._read_paged_row(num)
                        if collected is not None and ROW_SIZE == len(collected):
                            self.apply_read(key, collected)
                    elif 'ext' == kind and 0 <= num < len(self.std_rows):
                        collected = await self._read_paged_row(num + rows)
                        if collected is not None and ROW_SIZE == len(collected):
                            self.apply_read(key, collected)
            except Exception: # pylint: disable=broad-except
                pass
            progress += step
            update_progress(progress)
        vscp.set_async_work(False)
        update_progress(1.0)


    async def _write_selected(self):
        """Writes selected modified rows (NG rule edits rewrite the blob)."""
        if True is self.ng_dirty and any(str(key).startswith('ng:') for key in self._selection_keys()):
            await self._write_ng_blob()
        if True is self.variant.get('paged', False):
            await self._execute_paged_writes(self.pending_keys(True))
        else:
            await self._execute_write_keys(self.pending_keys(True))


    async def _write_all(self):
        """Writes all modified rows (NG rule edits rewrite the blob)."""
        if True is self.ng_dirty:
            await self._write_ng_blob()
        if True is self.variant.get('paged', False):
            await self._execute_paged_writes(self.pending_keys(False))
        else:
            await self._execute_write_keys(self.pending_keys(False))


    async def _write_ng_blob(self) -> bool:
        """
        Re-encodes all NG rules and writes the whole blob.

        Writes ONLY when the MDF declares <dm-ng page size/>: without the
        declaration there is no known target page, so there is nothing to
        write (a blind write could clobber foreign registers).

        Returns:
            bool: True when the write verified.
        """
        result = False
        if self.matrix is not None and True is self.ng_dirty:
            if not isinstance(self.dm_ng_loc, dict):
                return result
            blob = self._encode_ng_blob()
            if blob is not None:
                vscp.set_async_work(True)
                update_progress(0.0)
                found_node = await vscp.probe_node(self.node_id)
                if found_node is not None:
                    returned = await self.write_span(int(self.dm_ng_loc['page']), 0, blob)
                    # The blob is written in 4-byte CAN chunks (the last
                    # one shorter when the size is not a multiple of 4)
                    # and every written byte is acked: the response is
                    # exactly as long as the blob.
                    if returned is not None and len(blob) == len(returned):
                        self.ng_blob = bytes(blob)
                        info = decode_ng_ruleset(self.ng_blob)
                        self.ng_rules = info.get('rules', [])
                        self.ng_count = int(self.ng_blob[0]) if self.ng_blob else 0
                        self.ng_dirty = False
                        self._insert_dm_data()
                        # The decoded rules are fresh dicts: an editor
                        # still holding the old ones would append to an
                        # orphan copy (the tree would show the change,
                        # the panel would not). Rebuild it from the model,
                        # as the read path does.
                        focus_key = self._key_for_row(self.items.treeview.focus())
                        parts = self._parse_key(focus_key) if focus_key else None
                        if parts is not None and 'ng' == parts[0] \
                                and 1 <= parts[1] <= len(self.ng_rules):
                            self._build_ng_editor(parts[1] - 1)
                        result = True
                vscp.set_async_work(False)
                update_progress(1.0)
        return result


    def _encode_ng_blob(self) -> bytes | None:
        """
        Encodes the current NG rule list to a rule-set blob.

        Sizes the blob from MDF <dm-ng size/>: without the declaration
        there is no known area size, so encoding refuses (None).

        Returns:
            bytes | None: Blob ([count][rules...]) or None when a rule
            fails to encode (an error box is shown).
        """
        result = None
        if not isinstance(self.dm_ng_loc, dict):
            return result
        blob, error = encode_ng_blob(self.ng_rules, int(self.dm_ng_loc['size']))
        if error is not None:
            kind = error[0]
            if 'encode' == kind:
                CTkMessagebox(title='Invalid NG rule',
                              message=f'Rule {int(error[1]) + 1:d} cannot be encoded; fix it before writing.',
                              icon='cancel')
            elif 'oversize' == kind:
                CTkMessagebox(title='NG rule set too large',
                              message=f'Encoded {int(error[1]):d} B exceeds the {int(error[2]):d} B rule-set area.',
                              icon='cancel')
            return result
        result = blob
        return result


    # ------------------------------------------------------------------
    # Row refresh helpers
    # ------------------------------------------------------------------

    def _refresh_std_row(self, idx: int):
        """
        Rebuilds both std and ext tree rows for one row index.

        Args:
            idx: 0-based row number.
        """
        row_id = self._find_row_id(f'std:{idx:d}')
        if row_id is not None:
            fresh = self._std_tree_row(idx)
            values = dict(zip(['match', 'access', 'value', 'toSync', 'name'],
                              fresh['values']))
            self.items.treeview.set_many(row_id, values)
        ext_id = self._find_row_id(f'ext:{idx:d}')
        if ext_id is not None:
            fresh = self._ext_tree_row(idx)
            values = dict(zip(['match', 'access', 'value', 'toSync', 'name'],
                              fresh['values']))
            self.items.treeview.set_many(ext_id, values)
        if row_id is not None and row_id == self.items.treeview.focus():
            self._update_info(None)


    def _rebuild_ext_visibility(self):
        """Rebuilds the tree when EXT membership changed (action <-> 0xFF)."""
        want_ext = any(True is self._row_selects_ext(idx) for idx in range(len(self.std_rows)))
        if want_ext != bool(self.variant.get('ext', False)):
            self.variant['ext'] = want_ext
            self._insert_dm_data()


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


    # ------------------------------------------------------------------
    # ConfigTabBase hook: editing (Action column, hex byte)
    # ------------------------------------------------------------------

    def validate_keystroke(self, key: str, input_str: str) -> bool:
        """
        Validate action-byte hex keystrokes (allows intermediate states).

        Args:
            key: Model key.
            input_str: Current entry text.

        Returns:
            bool: True when the keystroke is allowed.
        """
        _ = key
        text = str(input_str).lower()
        if not text.startswith('0x'):
            return False
        if 2 == len(text):
            return True
        # NG rules carry a 9-bit class value (0..0x1FF, 3 hex digits);
        # std/ext action bytes are one byte (2 digits).
        max_digits = 3 if str(key).startswith('ng:') and len(text) <= 5 else 2
        if 2 + max_digits < len(text):
            return False
        return all(char in '0123456789abcdef' for char in text[2:])


    def format_keystroke(self, text: str) -> str:
        """
        Uppercase hex digits on key release.

        Args:
            text: Current entry text.

        Returns:
            str: Formatted text.
        """
        if text.lower().startswith('0x'):
            return text[:2].lower() + text[2:].upper()
        return text


    def commit_edit(self, key: str, new_text: str, row_id: str):
        """
        Validate and commit an action-byte edit.

        Args:
            key: Model key.
            new_text: Entered text.
            row_id: Treeview row id being edited.

        Returns:
            str | bool: Formatted hex string on success, False to reject.
        """
        result = False
        try:
            parsed = self._parse_key(key)
            if parsed is None:
                return result
            kind, num = parsed
            val_int = int(str(new_text).strip(), 16)
            limit = 0x1FF if 'ng' == kind else 0xFF
            if not 0 <= val_int <= limit:
                return result
            formatted = f'0x{val_int:02X}' if 'ng' != kind \
                else f'0x{val_int:03X}' if 0xFF < val_int else f'0x{val_int:02X}'
            if 'std' == kind and 0 <= num < len(self.std_rows):
                rec = self.std_rows[num]
                old = int(rec.get('std', {}).get('action', 0)) & 0xFF
                if val_int != old:
                    rec['std']['action'] = val_int
                    rec['dirty_std'] = True
                    self._refresh_std_row(num)
                    self._rebuild_ext_visibility()
                result = formatted
            elif 'ext' == kind and 0 <= num < len(self.std_rows):
                rec = self.std_rows[num]
                if rec.get('ext') is not None:
                    old = int(rec['ext'].get('action', 0)) & 0xFF
                    if val_int != old:
                        rec['ext']['action'] = val_int
                        rec['dirty_ext'] = True
                        self._refresh_std_row(num)
                    result = formatted
            elif 'ng' == kind and 1 <= num <= len(self.ng_rules):
                rule = self.ng_rules[num - 1]
                old = int(rule.get('action', 0)) & 0xFF
                if val_int != old:
                    rule['action'] = val_int
                    self.ng_dirty = True
                    self._insert_dm_data()
                result = formatted
        except (ValueError, TypeError, AttributeError):
            pass
        return result


    # ------------------------------------------------------------------
    # ConfigTabBase hook: info panel
    # ------------------------------------------------------------------

    def info_header(self, key: str) -> str:
        """
        HTML header for a DM row / NG rule.

        Args:
            key: Model key.

        Returns:
            str: HTML header string.
        """
        parsed = self._parse_key(key)
        if parsed is None:
            return ''
        kind, num = parsed
        if 'std' == kind:
            return f'<b>Standard row {num:d}</b>'
        if 'ext' == kind:
            return f'<b>Extension row {num:d}</b>'
        return f'<b>NG rule {num:d}</b>'


    def info_rows(self, key: str) -> list:
        """
        Key/value rows for the info panel.

        Args:
            key: Model key.

        Returns:
            list: [(label_html, value_str), ...] rows.
        """
        result = []
        parsed = self._parse_key(key)
        if parsed is None:
            return result
        kind, num = parsed
        if 'std' == kind and 0 <= num < len(self.std_rows):
            result = [('<b>Location</b>:', loc_text(self.matrix, num, False))]
        elif 'ext' == kind and 0 <= num < len(self.std_rows):
            result = [('<b>Location</b>:', loc_text(self.matrix, num, True))]
        return result


    def info_footer(self, key: str) -> str:
        """
        Footer text (unused).

        The full description lives wrapped in the tree row itself, so the
        panel stays free for the editor.

        Args:
            key: Model key.

        Returns:
            str: Empty string.
        """
        _ = key
        return ''


    # ------------------------------------------------------------------
    # ConfigTabBase hook: dynamic widgets (row editors + NG wizard-lite)
    # ------------------------------------------------------------------

    def create_dynamic_widgets(self, key: str):
        """
        Build the row editor for the focused row / rule.

        Args:
            key: Model key.
        """
        parsed = self._parse_key(key)
        if parsed is None:
            return
        kind, num = parsed
        if 'std' == kind and 0 <= num < len(self.std_rows):
            self._build_std_editor(num)
        elif 'ext' == kind and 0 <= num < len(self.std_rows):
            self._build_ext_editor(num)
        elif 'ng' == kind and 1 <= num <= len(self.ng_rules):
            self._build_ng_editor(num - 1)


    def _build_ng_editor(self, pos: int) -> None:
        """
        Builds the NG rule editor (gui/ng_editor.py).

        The editor (action section, condition rows, picker, preview)
        lives in gui/ng_editor.py; this method only provides the tab
        functions it needs, so the NG code has no reference back to
        DMTab.

        Args:
            pos: 0-based position in the rule list.
        """
        editor = NGEditor(container_bg_color=self.container_bg_color)
        editor.build(self.ng_rules[pos], {
            'rules': lambda: self.ng_rules,
            'mark_dirty': self._ng_mark_dirty,
            'is_dirty': lambda: self.ng_dirty,
            'actions': lambda: getattr(self, 'dm_actions', []),
            'focused_row': lambda: self.items.treeview.focus(),
            'editor_parent': self._editor_parent,
            'show_editor': self._ng_show_editor,
            'popup': lambda: getattr(self, '_ng_menu', None),
            'set_popup': self._ng_set_popup,
            'close_popups': self._ng_close_popups,
            'editor_scroll': self._editor_scroll,
            'reset_frames': self._reset_editor_frames,
            'insert': self._insert_dm_data,
            'key_for_row': self._key_for_row,
            'parse_key': self._parse_key,
            'hex_byte_text': is_hex_byte_text,
            'hex_entry': self._hex_entry,
            'action_section': self._row_action_section,
            'form_probe': self._ng_form_probe,
            'live_value_entry': self._ng_live_value_entry,
            'ng_size': lambda: int((getattr(self, 'dm_ng_loc', None) or {})
                                   .get('size', 0) or 0),
        })
        self._ng_editor = editor


    def _ng_live_value_entry(self, cond: dict):
        """
        The value widget currently showing a condition.

        A picker callback closes over the NGEditor instance that created
        it; an editor rebuild replaces that instance, so only the tab
        knows which widgets are live now.

        Args:
            cond: Condition dict the widget edits.

        Returns:
            Widget | None: Live entry for the condition.
        """
        editor = getattr(self, '_ng_editor', None)
        if editor is None:
            return None
        groups = list(editor._rows)  # pylint: disable=protected-access
        add_widgets = editor._add_widgets  # pylint: disable=protected-access
        if add_widgets:
            groups.append(add_widgets)
        for widgets in groups:
            entry = widgets.get('value')
            if entry is not None and entry.winfo_exists() \
                    and getattr(entry, '_ng_cond', None) is cond:
                return entry
        return None


    def _ng_form_probe(self) -> dict:
        """
        The add form's probe condition, kept across editor rebuilds.

        Every rebuild creates a fresh NGEditor, so the form state cannot
        live there; the tab owns it instead.

        Returns:
            dict: Probe condition ('par', 'index', 'value').
        """
        probe = getattr(self, '_ng_add_probe', None)
        if probe is None:
            probe = {'par': 'TYPE', 'index': 0, 'value': 0}
            self._ng_add_probe = probe
        return probe


    def _row_host(self) -> dict:
        """
        Functions and accessors the row editor (gui/row_editor.py) needs.

        Returns:
            dict: Host mapping (callables, resolved lazily).
        """
        return {
            'tk_widget': self,
            'editor_parent': self._editor_parent,
            'editor_scroll': self._editor_scroll,
            'reset_frames': self._reset_editor_frames,
            'refresh_row': self._refresh_std_row,
            'rebuild_ext_visibility': self._rebuild_ext_visibility,
            'update_info': self._update_info,
            'is_hex_text': self._is_hex_text,
            'bg_color': lambda: self.container_bg_color,
            'actions': lambda: getattr(self, 'dm_actions', []),
            'ext_loc': lambda: getattr(self, 'dm_ext_loc', None),
            'std_rows': lambda: getattr(self, 'std_rows', []),
            'variant': lambda: getattr(self, 'variant', {}),
            'show_editor': self._row_show_editor,
            'dictionary': lambda: vscp.dictionary,
            'fixed_bias': lambda: int(getattr(self, 'dp_fixed_bias', 0) or 0),
        }

    @property
    def host(self) -> dict:
        """
        Host mapping for RowEditor methods invoked with the tab as self.

        RowEditor reaches the tab through a host dict; exposing the same
        mapping on the tab keeps a single contract for both entry points
        (the editor instance and the tab itself).

        Returns:
            dict: Host mapping (see _row_host).
        """
        return self._row_host()

    @property
    def _row_editor(self) -> RowEditor:
        """
        The active row editor (created on first use).

        Building a std/EXT row assigns a fresh instance; this fallback
        keeps the attribute readable before the first build (editor state
        starts empty).

        Returns:
            RowEditor: Active editor instance.
        """
        editor = self.__dict__.get('_active_row_editor')
        if editor is None:
            editor = RowEditor(self._row_host())
            self.__dict__['_active_row_editor'] = editor
        return editor

    @_row_editor.setter
    def _row_editor(self, editor: RowEditor) -> None:
        self.__dict__['_active_row_editor'] = editor

    def _row_show_editor(self) -> None:
        """
        Places the editor panel under the info table.

        The row body packs into frames inside dynamic_frame, so only
        dynamic_frame itself may be gridded. Gridding an inner frame would
        raise TclError (already managed by pack).
        """
        if self.dynamic_frame.winfo_children():
            self.dynamic_frame.grid(row=1, column=0, sticky="nsew", padx=5, pady=5)

    def _build_std_editor(self, idx: int) -> None:
        """
        Builds the standard-row editor (gui/row_editor.py).

        Args:
            idx: 0-based row number.
        """
        host = self._row_host()
        self._row_editor = RowEditor(host)
        self._row_editor.build('std', idx, host)

    def _build_ext_editor(self, idx: int) -> None:
        """
        Builds the EXTENSION-row editor (gui/row_editor.py).

        Args:
            idx: 0-based row number.
        """
        host = self._row_host()
        self._row_editor = RowEditor(host)
        self._row_editor.build('ext', idx, host)

    def _refit_match_lists(self) -> None:
        """Grows/shrinks the match lists with the panel height."""
        editor = getattr(self, '_row_editor', None)
        if editor is not None:
            editor._refit_match_lists()  # pylint: disable=protected-access

    def _hex_entry(self, parent, current: int, width: int, on_commit,
                   tip: str = '', name: str = 'Value', max_digits: int = 2,
                   notify: bool = True,
                   limit: int | None = None) -> ctk.CTkEntry:
        """
        Builds one validated hex entry, unplaced.

        Also used by the NG editor (passed through its host), so the same
        arming/formatting rules apply everywhere.

        Args:
            parent: Parent widget.
            current: Current value.
            width: Entry width in pixels.
            on_commit: Callback(int) on <Return> / focus loss.
            tip: Optional tooltip.
            name: Field name for messages.
            max_digits: Hex digits allowed (2 = byte, 3 = 9-bit class).
            notify: When False the commit skips _update_info.

        Returns:
            CTkEntry: The created entry.
        """
        host = self._row_host()
        editor = self._row_editor
        editor.host = host
        return editor._hex_entry(  # pylint: disable=protected-access
            parent, current, width, on_commit, tip, name, max_digits, notify,
            limit)

    def _row_action_section(self, std: dict, touch, is_std_row: bool = True,
                            is_ng: bool = False) -> None:
        """
        Builds the Action section (gui/row_editor.py).

        The NG editor shares this section (passed through its host), so
        the same captions, combo and param widget apply everywhere.

        Args:
            std: Writable decoded row (std row or NG rule dict).
            touch: Dirty-mark callback.
            is_std_row: True for standard rows, False for EXT rows.
            is_ng: True for NG rules.
        """
        host = self._row_host()
        editor = RowEditor(host)
        self._row_editor = editor
        editor._build_action_section(  # pylint: disable=protected-access
            std, touch, is_std_row=is_std_row, is_ng=is_ng)

    def _ng_mark_dirty(self) -> None:
        """Marks the NG rule set modified (host callback for NGEditor)."""
        self.ng_dirty = True


    def _ng_show_editor(self) -> None:
        """
        Places the editor panel under the info table.

        The NG body packs into a frame inside dynamic_frame, so only
        dynamic_frame itself may be gridded (the std/EXT editors do the
        same). Gridding the inner frame would raise TclError because it is
        already managed by pack.
        """
        self.dynamic_frame.grid(row=1, column=0, sticky='nsew', padx=5, pady=5)


    def _ng_set_popup(self, popup) -> None:
        """
        Records the NG context popup owned by the tab.

        Args:
            popup: CTkFloatingWindow or None.
        """
        self._ng_menu = popup


    def _ng_close_popups(self) -> None:
        """
        Destroys the NG context popup.

        The tab owns it because every editor rebuild creates a fresh
        NGEditor: a popup owned by the previous instance would stay on
        screen forever (an orphaned Toplevel of the main window).
        """
        popup = getattr(self, '_ng_menu', None)
        self._ng_menu = None
        if popup is not None:
            try:
                popup.destroy()
            except Exception:  # pylint: disable=broad-except
                pass


    def _ng_tree_row(self, pos: int) -> dict:
        """
        Tree row dict for one NG rule.

        Delegates to the NG editor (gui/ng_editor.py), which owns the NG
        rendering; this keeps _insert_dm_data uniform with std/ext rows.

        Args:
            pos: 0-based position in the decoded rule list.

        Returns:
            dict: Row dict for insert_items.
        """
        return NGEditor().tree_row(self.ng_rules[pos], pos,
                                   vscp.mdf.sync_write if True is self.ng_dirty
                                   else vscp.mdf.sync_read)


















    @staticmethod
    def _is_hex_byte_text(text: str) -> bool:
        """Keystroke validator for 0xHH byte entries (scan-fields style).

        Delegates to dm_write.is_hex_byte_text (pure, unit-tested);
        kept as a method so entry validatecommand registration reads
        naturally next to the widget code.

        Args:
            text: Proposed full entry content (%P).

        Returns:
            bool: True when the keystroke may land.
        """
        from gui.dm_write import is_hex_byte_text as _pure
        return bool(_pure(text))


    @staticmethod
    def _is_hex_text(text: str, max_digits: int,
                     limit: int | None = None) -> bool:
        """
        Keystroke validator for a 0x-prefixed hex field of N digits.

        Accepts every state that can still become a legal value: the
        in-progress '0x' prefix, up to max_digits hex digits, and (when
        the digits already exceed the field limit) the intermediate state
        before the formatter clamps it. Tk disables validation permanently
        after one rejection, so only impossible text is refused here; the
        key-release formatter clamps to limit and the commit handler
        checks the final value.

        Args:
            text: Proposed full entry content (%P).
            max_digits: Hex digits allowed (2 = byte, 3 = 9-bit class).
            limit: Highest legal value (None = max of max_digits).

        Returns:
            bool: True when the keystroke may land.
        """
        result = False
        if limit is None:
            limit = (1 << (4 * int(max_digits))) - 1
        try:
            low = str(text).lower()
            if low.startswith('0x'):
                # '0x' alone is a legitimate in-progress state; extra
                # digits are allowed too, the key-release formatter
                # clamps them to max_digits / limit.
                result = all(ch in '0123456789abcdef' for ch in low[2:])
            else:
                # In-progress value without the prefix yet (the user is
                # typing over a selection): digits only, at most
                # max_digits. The key-release formatter adds '0x'.
                result = int(max_digits) >= len(low) \
                    and all(ch in '0123456789abcdef' for ch in low)
        except (ValueError, TypeError, AttributeError):
            result = False
        return result
















    def _reset_editor_frames(self):
        """Clears the dynamic frame and drops the shared row frames."""
        if getattr(self, '_editor_host', None) is not None:
            self._editor_host = None
        for widget in self.dynamic_frame.winfo_children():
            widget.destroy()
        self.dynamic_frame.grid_remove()
        for attr in list(vars(self)):
            if attr.startswith('_hex_row_'):
                try:
                    delattr(self, attr)
                except AttributeError:
                    pass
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
        self._action_section_frame = None
        try:
            self.unbind('<Configure>')
        except Exception:  # pylint: disable=broad-except
            pass










    def _editor_scroll(self):
        """
        Host for editor widgets: a plain frame filling dynamic_frame.

        The outer scrollbar is gone for good: the Match lists absorb
        spare height dynamically (see _refit_match_lists), so the
        editor never needs scrolling — it grows and shrinks with the
        panel. Widgets pack into the body; _reset_editor_frames
        destroys it with one pass. The body also carries the
        <Configure> refit hook.

        Returns:
            CTkFrame: Pack target for this editor build.
        """
        host = getattr(self, '_editor_host', None)
        if host is None or not host.winfo_exists():
            body = ctk.CTkFrame(self.dynamic_frame,
                                fg_color='transparent')
            body.pack(side='top', fill='both', expand=True)
            self._editor_host = body
            host = body
            try:
                self.bind('<Configure>', lambda _e: self._refit_match_lists())
            except Exception:  # pylint: disable=broad-except
                pass
        return host


    def _editor_parent(self):
        """Pack parent for editor rows (scroll body when active)."""
        host = getattr(self, '_editor_host', None)
        if host is not None and host.winfo_exists():
            return host
        return self.dynamic_frame
































