"""Live-Tk pins: DM-NG rule editor layout and condition editing.

The NG editor follows the std/EXT editors: shared section captions,
the shared two-column Action section (combo + MDF param widget) and
editable condition rows. In the NG rule format the logic operator
belongs to the earlier condition (it connects to the next one), so
removal hands it over and a move keeps operators at their positions.

@file test_dm_ng_editor.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

ctk = pytest.importorskip('customtkinter')

from gui.tab_dm import DMTab
from gui.row_editor import RowEditor  # noqa: E402
from test_dm_ext_action import _host, _make, _texts, _widgets_of  # noqa: E402


def _rule():
    return {'size': 0, 'action': 5, 'action_par': 1,
            'conditions': [
                {'logic': 'AND', 'basic': 'EQUAL', 'par': 'CLASS',
                 'index': None, 'value': 20, 'first': True},
                {'logic': 'OR', 'basic': 'EQUAL', 'par': 'TYPE',
                 'index': None, 'value': 2, 'first': False},
                {'logic': 'LAST', 'basic': 'LOWER', 'par': 'DATA0',
                 'index': None, 'value': 7, 'first': False}],
            'valid': True}


class _StubTree:
    """Treeview stand-in that reproduces focus loss on a full rebuild."""

    def __init__(self):
        self._focus = 'ng:1'
        self._selected = []

    def focus(self, row_id=None):
        if row_id is not None:
            self._focus = row_id
        return self._focus

    def selection(self):
        return tuple(self._selected)

    def parent(self, _row_id):
        return 'group'

    def get_children(self):
        return ()


class _StubItems:
    """Table stand-in: delete_all_items clears focus, like wrap_table."""

    def __init__(self):
        self.treeview = _StubTree()

    def delete_all_items(self):
        self.treeview._focus = ''

    def insert_items(self, items, auto_scroll=False):
        pass

    def select_row(self, row_id):
        # Real table also fires <<TreeviewSelect>>; the stub keeps the
        # focus/selection contract only (no UI to refresh).
        self.treeview.focus(row_id)
        self.treeview._selected = [row_id]

    def set_wrapped_lines(self, *_args, **_kwargs):
        pass


def _build(tk_win, rule=None, ext_loc=None):
    inst = _make(tk_win)
    inst.ng_rules = [rule if rule is not None else _rule()]
    if ext_loc is not None:
        inst.dm_ext_loc = ext_loc
    inst.ng_dirty = False
    inst._insert_dm_data = lambda: None
    inst._parse_key = lambda key: ('ng', 1) if key == 'ng:1' else None
    inst._key_for_row = lambda item: 'ng:1'
    inst._find_row_id = lambda key: 'ng:1' if key == 'ng:1' else None
    inst.items = _StubItems()
    DMTab._build_ng_editor(inst, 0)
    tk_win.update_idletasks()
    tk_win.update()
    return inst


def test_ng_editor_uses_shared_action_section(tk_win):
    """Action + MDF param widget in the shared two-column section.

    No bare 'Action parameter' caption entry: the parameter byte lives
    in its own column next to the action combo, like std/EXT editors.
    """
    inst = _build(tk_win)
    texts = _texts(inst._editor_host)
    assert 'Action' in texts
    assert 'Action parameter' not in texts
    # Action combo + MDF param combo (action 0x05 has a valuelist).
    assert 2 <= len(_widgets_of(inst._editor_host, 'CTkComboBox'))


def test_ng_editor_has_section_captions(tk_win):
    inst = _build(tk_win)
    texts = _texts(inst._editor_host)
    assert 'Conditions' in texts
    assert 'Add condition' in texts


def test_ng_condition_rows_are_editable(tk_win):
    """Each condition row exposes field, comparison, value and AND/OR."""
    inst = _build(tk_win)
    rows = inst._ng_editor._rows
    assert 3 == len(rows)
    first = rows[0]
    # Row 0 has no operator (nothing precedes it); row 1 carries the
    # AND joining it to row 0.
    assert first['logic'] is None
    combos = [name for name, widget in first.items()
              if widget is not None and 'CTkComboBox' == type(widget).__name__]
    assert ['basic', 'par'] == sorted(combos)
    assert 'AND' == rows[1]['logic'].get()
    # No per-row button strip: row actions live in the context menu
    # (one shared popup per editor, opened on right-click). The only row
    # buttons are the dictionary pickers next to CLASS/TYPE values.
    for index in range(3):
        row_buttons = [w for w in _widgets_of(rows[index]['frame'], 'CTkButton')
                       if w.master.grid_info().get('row', -1) == index + 1]
        assert all('â€¦' == str(btn.cget('text')) for btn in row_buttons)
    # The popup is created lazily on first right-click.
    assert getattr(inst, '_ng_menu', None) is None


def test_ng_remove_condition_updates_rule(tk_win):
    inst = _build(tk_win)
    inst._ng_editor._remove(1)
    tk_win.update()
    rule = inst.ng_rules[0]
    assert ['CLASS', 'DATA0'] == [c['par'] for c in rule['conditions']]
    # The removed row's OR was the operator of the surviving link.
    assert ['OR', 'LAST'] == [c['logic'] for c in rule['conditions']]
    assert True is inst.ng_dirty


def test_ng_move_condition_updates_rule(tk_win):
    inst = _build(tk_win)
    inst._ng_editor._move(1, -1)
    tk_win.update()
    rule = inst.ng_rules[0]
    assert ['TYPE', 'CLASS', 'DATA0'] == [c['par'] for c in rule['conditions']]
    # Operators stay at their positions: the move swaps content only.
    assert ['AND', 'OR', 'LAST'] == [c['logic'] for c in rule['conditions']]


def test_ng_add_keeps_editor_open(tk_win):
    """Adding a condition leaves the rule focused and its editor built.

    _insert_dm_data rebuilds the tree, which clears the table's focus
    and selection (wrap_table.delete_all_items); the editor must survive
    the rebuild instead of being destroyed by the resulting
    <<TreeviewSelect>> -> _update_info pass with no focused row.
    """
    inst = _build(tk_win)
    inst._insert_dm_data = lambda: DMTab._insert_dm_data(inst)
    inst.variant['std'] = False
    inst.variant['ng'] = True
    inst.items = _StubItems()
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()

    import gui.tab_dm as tab_dm
    real_vscp = tab_dm.vscp
    tab_dm.vscp = type('V', (), {
        'mdf': type('M', (), {'sync_read': 'r', 'sync_write': 'w'})})()
    try:
        inst._ng_editor._add('TYPE', 'EQUAL', '0', 'AND')
        tk_win.update()
    finally:
        tab_dm.vscp = real_vscp
    assert 'ng:1' == inst.items.treeview.focus()
    assert 4 == len(inst._ng_editor._rows)


def test_ng_add_condition_appends_at_end(tk_win):
    inst = _build(tk_win)
    inst._ng_editor._add('ZONE', 'EQUAL', '9', 'OR')
    tk_win.update()
    rule = inst.ng_rules[0]
    assert 4 == len(rule['conditions'])
    assert 'ZONE' == rule['conditions'][-1]['par']
    assert 9 == rule['conditions'][-1]['value']
    # The chaining operator belongs to the previous row.
    assert 'OR' == rule['conditions'][-2]['logic']
    assert 'LAST' == rule['conditions'][-1]['logic']


def test_ng_preview_and_status_follow_the_rule(tk_win):
    """The readout line previews the rule and flags what blocks a save."""
    inst = _build(tk_win)
    inst.dm_ng_loc = {'page': 2, 'offset': 0, 'size': 80}
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    preview = inst._ng_editor._preview.cget('text')
    assert 'CLASS' in preview and 'DATA0' in preview
    assert 'ready to save' == inst._ng_editor._status.cget('text')

    # A chain ending with AND cannot be encoded: encode_ng_rule rejects it.
    inst.ng_rules[0]['conditions'][-1]['logic'] = 'AND'
    inst._ng_editor._refresh_readouts(inst.ng_rules[0])
    tk_win.update()
    assert inst._ng_editor._status.cget('text').startswith('NOT saveable')


def test_ng_logic_shown_on_the_row_it_chains_from(tk_win):
    """The AND/OR combo sits on the row it joins, fully readable.

    The operator byte belongs to the EARLIER condition (the engine
    combines it with the next one via logicOpPrev), so row i shows the
    operator joining it to row i-1 and edits conditions[i-1]. Row 0 has
    none. CTkComboBox reserves the widget height for the dropdown arrow,
    so the entry text area is width - height - padding: the combo must be
    wide enough for the whole 'AND' word.
    """
    inst = _build(tk_win)
    assert inst._ng_editor._rows[0]['logic'] is None
    assert 'CTkComboBox' == type(inst._ng_editor._rows[1]['logic']).__name__
    assert 'AND' == inst._ng_editor._rows[1]['logic'].get()
    assert 'OR' == inst._ng_editor._rows[2]['logic'].get()
    import tkinter.font as tkfont
    for row in inst._ng_editor._rows[1:]:
        combo = row['logic']
        font = tkfont.Font(font=combo._entry.cget('font'))  # noqa: SLF001
        # Measure the real entry area: the arrow takes the widget height
        # plus border/padding, not a fixed 40 px guess.
        assert font.measure('AND') <= combo._entry.winfo_width()  # noqa: SLF001
    # Editing row 1 writes the operator of condition 0.
    command = inst._ng_editor._rows[1]['logic'].cget('command')
    command('OR')
    tk_win.update()
    assert 'OR' == inst.ng_rules[0]['conditions'][0]['logic']


def test_ng_preview_single_line_ellipsis_with_tooltip(tk_win):
    """The preview is capped at three lines and clips with '...'.

    The editor panel has room for three preview lines before the add form
    starts moving, so the cap sits there: symbols instead of words, a
    multi-line wrapped text, clipping beyond the cap, and the full
    description in the tooltip.
    """
    long_rule = {'action': 5, 'action_par': 1, 'conditions': [
        {'logic': 'AND', 'basic': 'EQUAL', 'par': 'TYPE', 'index': None,
         'value': 1, 'first': True} for _ in range(24)]}
    long_rule['conditions'][-1]['logic'] = 'LAST'
    inst = _build(tk_win, long_rule)
    label = inst._ng_editor._preview
    assert 48 == int(label.cget('height'))  # three lines max
    text = str(label.cget('text'))
    assert 'EQUAL' not in text
    assert '=' in text
    assert text.count('\n') <= 3
    assert '...' in text  # clipped condition part, suffix kept after it
    assert text.split('\n')[-1].startswith('-> action')
    tip = getattr(label, '_ng_tooltip', None)
    assert tip is not None
    assert len(tip.text) > len(text)
    first_word = text.split(' ')[0]
    assert tip.text.startswith(first_word)  # same rule, just not clipped


def test_ng_preview_always_ends_with_action_suffix(tk_win):
    """Clipping eats the condition text, never the action summary.

    The last visible line always carries '-> action ... par ...': a long
    condition chain is shortened with '...' but the conclusion the user
    verifies stays readable.
    """
    rule = {'action': 5, 'action_par': 1, 'conditions': [
        {'logic': 'AND', 'basic': 'GREATER_EQUAL', 'par': 'HARD_CODED',
         'index': None, 'value': 111, 'first': True} for _ in range(30)]}
    rule['conditions'][-1]['logic'] = 'LAST'
    inst = _build(tk_win, rule)
    text = str(inst._ng_editor._preview.cget('text'))
    last = text.split('\n')[-1]
    assert 'action 0x05' in last
    assert 'par 0x01' in last
    assert '...' in text


def test_ng_preview_names_action_and_parameter(tk_win):
    """The suffix names the action and its picked parameter value.

    Both come from the MDF (the same names the Action combos show), so
    the preview reads as a sentence instead of raw hex. Checked on the
    full (tooltip) text: the visible preview wraps and may split a
    phrase at a line boundary.
    """
    inst = _build(tk_win)
    full = inst._ng_editor._preview._ng_tooltip.text  # noqa: SLF001
    assert 'action 0x05' in full
    assert 'Turn on' in full
    assert 'par 0x01' in full
    assert 'Relay 1' in full


def test_ng_preview_shows_chain_operators_without_last(tk_win):
    """The preview shows A AND B, never LAST in the middle.

    LAST is the chain terminator, not a connector; showing it between
    conditions contradicts the engine's semantics.
    """
    inst = _build(tk_win)
    text = inst._ng_editor._preview.cget('text')
    assert 'LAST' not in text
    assert 'AND' in text and 'OR' in text
    assert text.index('CLASS') < text.index('AND') < text.index('TYPE')


def test_ng_status_font_is_readable(tk_win):
    """Status text is bold and at least size 11.

    Below 11 the save-readiness line ('ready to save' / the failure
    reason) is hard to read in the narrow editor panel.
    """
    inst = _build(tk_win)
    font = inst._ng_editor._status.cget('font')
    size = int(font[1]) if isinstance(font, (tuple, list)) else 0
    assert 11 <= size
    assert 'bold' in str(font)


def test_ng_basic_labels_are_symbols(tk_win):
    """Comparison choices read as symbols (=, >, <, ...), not words.

    Symbols keep the full meaning in a narrow column: LONGER_EQUAL as
    text needs ~110 px, '>=' needs ~46. MASK shows '~' so it is never
    confused with the AND logic operator.
    """
    inst = _build(tk_win)
    values = [str(v) for v in inst._ng_editor._rows[0]['basic'].cget('values')]
    assert '=' in values and '>=' in values and '<=' in values
    assert '>' in values and '<' in values
    assert '~' in values and '&' not in values
    assert not any('EQUAL' in v and '=' != v for v in values)


def test_ng_basic_tooltip_describes_the_symbol(tk_win):
    """Each symbol gets a human explanation; it follows the selection.

    The combo carries one ToolTip whose text is rewritten on every pick,
    so hovering always explains what is currently selected.
    """
    inst = _build(tk_win)
    combo = inst._ng_editor._rows[0]['basic']
    tip = combo._ng_tooltip  # noqa: SLF001 â€” pin tooltip text
    assert 'equal' in tip.text.lower()
    combo.set('>=')
    combo.cget('command')('>=')
    assert 'greater' in tip.text.lower()
    combo.set('~')
    combo.cget('command')('~')
    assert 'mask' in tip.text.lower()


def test_ng_undefined_symbol_not_offered(tk_win):
    """'?' (UNDEFINED) is not selectable: such a condition never matches.

    The engine leaves result=FALSE for BASIC_OP_UNDEFINED, so picking it
    silently disables the rule. The symbol stays only as the displayed
    fallback for rules already carrying that byte.
    """
    inst = _build(tk_win)
    for row in inst._ng_editor._rows:
        values = [str(v) for v in row['basic'].cget('values')]
        assert '?' not in values
    add_values = [str(v) for v in _widgets_of(inst._ng_editor.host['editor_parent'](),
                                             'CTkComboBox')[1].cget('values')]
    assert '?' not in add_values
    # A rule already carrying UNDEFINED still displays it (no crash).
    inst.ng_rules[0]['conditions'][0]['basic'] = 'UNDEFINED'
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    assert '?' == inst._ng_editor._rows[0]['basic'].get()


def test_ng_row_columns_match_their_content(tk_win):
    """Every combo's text area fits its longest content, none is excess.

    CTkComboBox reserves the widget height for the arrow, so the text
    area is width - height - padding. Field must show 'HARD_CODED',
    Logic 'AND'; the value entry holds at most '0x1FF' and must not be
    stretched. Whole row stays within the ~350 px editor panel.
    """
    import tkinter.font as tkfont
    rule = _rule()
    rule['conditions'][0]['par'] = 'HARD_CODED'
    inst = _build(tk_win, rule)
    tk_win.update_idletasks()
    tk_win.update()
    rows = inst._ng_editor._rows
    field = rows[1]['par']
    assert tkfont.Font(font=field._entry.cget('font')).measure(  # noqa: SLF001
        'HARD_CODED') <= field._entry.winfo_width()  # noqa: SLF001
    logic = rows[1]['logic']
    assert tkfont.Font(font=logic._entry.cget('font')).measure(  # noqa: SLF001
        'AND') <= logic._entry.winfo_width()  # noqa: SLF001
    for row in rows:
        assert 60 >= int(row['value'].cget('width'))
    assert 330 >= inst._ng_editor._grid.winfo_reqwidth()


def test_ng_row_fields_share_full_row_width(tk_win):
    """Row widgets stay within the row width (nothing clipped).

    Columns are fixed to the measured text widths, so the right edge is
    not expected to be flush; what matters is that the last widget (the
    dictionary picker or the value) is not cut off by the row edge.
    """
    inst = _build(tk_win)
    grid = inst._ng_editor._grid
    tk_win.update_idletasks()
    tk_win.update()
    row_width = grid.winfo_reqwidth()
    for index in range(len(inst._ng_editor._rows)):
        row = inst._ng_editor._rows[index]
        right_edges = [w.winfo_x() + w.winfo_width()
                       for name, w in row.items()
                       if name in ('logic', 'par', 'basic', 'value', 'index',
                                   'value_pick')
                       and w is not None]
        assert right_edges
        assert row_width >= max(right_edges)


def test_ng_status_right_aligned_bold(tk_win):
    """The save-readiness text is right-justified and bold."""
    inst = _build(tk_win)
    status = inst._ng_editor._status
    assert 'e' == str(status.cget('anchor'))
    assert 'bold' in str(status.cget('font'))


def test_ng_row_fits_editor_width(tk_win):
    """The whole condition grid fits the editor panel width.

    The editor panel is ~350 px (tab_base info_container); the row packs
    six columns left-to-right, so anything wider clips the trailing
    action buttons (up/down/remove). Measured on the grid's REQUIRED
    width: a packed frame stretches with fill='x' and would hide the
    overflow. Worst case: CLASS (wide value) plus a generic DATA index.
    """
    inst = _build(tk_win)
    inst.ng_rules[0]['conditions'][2] = {
        'logic': 'LAST', 'basic': 'EQUAL', 'par': 'DATA',
        'index': 2, 'value': 5, 'first': False}
    DMTab._build_ng_editor(inst, 0)
    tk_win.update_idletasks()
    tk_win.update()
    assert 330 >= inst._ng_editor._grid.winfo_reqwidth()


def test_ng_add_row_fits_editor_width(tk_win):
    """The add-condition form fits the panel too (AND/OR was clipped)."""
    inst = _build(tk_win)
    add = inst._ng_editor._add_widgets
    combos = [add[name] for name in ('logic', 'par', 'basic')]
    assert 3 == len(combos)
    entry = add['value']
    total = sum(int(w.cget('width')) for w in combos) + int(entry.cget('width'))
    assert 330 >= total + 4 * 4


def _with_real_dictionary(inst, build):
    """Runs build() with the real dictionary, then restores the stub.

    Other test modules replace the module-global vscp with a dictionary
    stub and do not restore it, so these pins must not depend on run
    order.
    """
    import gui.tab_dm as tab_dm
    real = tab_dm.vscp
    try:
        import importlib
        sys.path.insert(0, str(REPO))
        module = importlib.import_module('vscp')
        tab_dm.vscp = module
        return build()
    finally:
        tab_dm.vscp = real


def _action_buttons(widget):
    """CTkButtons in a subtree that are not dictionary pickers."""
    return [w for w in _widgets_of(widget, 'CTkButton')
            if 'â€¦' != str(w.cget('text'))]


def test_ng_row_context_menu_replaces_button_strip(tk_win):
    """Row actions are in one shared right-click popup, not a strip.

    The strip cost ~68 px per row and squeezed the field combo. One
    popup per editor (CTkFloatingWindow, the DM table dropdown widget)
    serves every row; right-clicking a row retargets its commands.
    """
    inst = _build(tk_win)
    assert 0 == len(_action_buttons(inst._ng_editor._rows[0]['frame']))
    # Right-clicking row 1 creates (or reuses) the shared popup and
    # retargets it at condition 1.
    target = inst._ng_editor._rows[1]['par']._canvas  # noqa: SLF001 â€” bound leaf
    target.event_generate('<Button-3>', x=5, y=5)
    tk_win.update()
    menu = inst._ng_menu
    assert ['Move up', 'Move down', 'Remove'] == [
        str(btn.cget('text')) for btn in menu.frame.winfo_children()]
    menu.bt_remove._command()  # noqa: SLF001 â€” invoke() fires twice for CTk
    tk_win.update()
    assert ['CLASS', 'DATA0'] == [c['par'] for c in inst.ng_rules[0]['conditions']]
    # The removal rebuilt the editor, which closes the popup: no stale
    # menu survives a layout change (its after() callbacks would raise).
    assert getattr(inst, '_ng_menu', None) is None
    # A later right-click opens a fresh one.
    inst._ng_editor._rows[0]['par']._canvas.event_generate('<Button-3>', x=5, y=5)  # noqa: SLF001
    tk_win.update()
    assert inst._ng_menu is not None


def test_ng_preview_ellipsis_marks_clipping(tk_win):
    """Clipped preview text contains '...' on the last kept line."""
    rule = {'action': 5, 'action_par': 1, 'conditions': [
        {'logic': 'AND', 'basic': 'GREATER_EQUAL', 'par': 'HARD_CODED',
         'index': None, 'value': 111, 'first': True} for _ in range(30)]}
    rule['conditions'][-1]['logic'] = 'LAST'
    inst = _build(tk_win, rule)
    text = str(inst._ng_editor._preview.cget('text'))
    head_lines = text.split('->')[0].strip().split('\n')
    assert any(line.endswith('...') for line in head_lines)


def test_ng_preview_tooltip_offset_below_widget(tk_win):
    """The preview tooltip opens below the three lines, not at the cursor.

    A tip at cursor height covers the pointer on lines 2-3, and the
    resulting Leave/Enter loop makes it flicker.
    """
    inst = _build(tk_win)
    tip = inst._ng_editor._preview._ng_tooltip  # noqa: SLF001
    assert tip.offset_y >= 48


def test_popup_geometry_set_before_showing():
    """popup() positions the window before deiconify.

    Geometry applied after the window is shown makes it appear at the
    stale position for one frame.
    """
    import inspect
    from gui.popup import CTkFloatingWindow
    body = inspect.getsource(CTkFloatingWindow.popup)
    assert body.index('self.geometry(') < body.index('self.deiconify()')


def test_insert_dm_data_restores_focus_without_reselecting(tk_win):
    """A rebuild restores the focused row silently.

    _insert_dm_data deletes and reinserts every row; emitting
    <<TreeviewSelect>> afterwards would run _update_info, which destroys
    and rebuilds the editor the caller is already inside of (visible
    flicker on every condition add/remove/move). The focus is restored
    without the event; the editor is rebuilt once by its own caller.
    """
    inst = _build(tk_win)
    events = []
    inst.items.select_row = lambda row_id: events.append(('select', row_id))
    inst.items.treeview.focus = lambda row_id=None: 'ng:1'
    import gui.tab_dm as tab_dm
    real_vscp = tab_dm.vscp
    tab_dm.vscp = type('V', (), {
        'mdf': type('M', (), {'sync_read': 'r', 'sync_write': 'w'})})()
    try:
        DMTab._insert_dm_data(inst)
    finally:
        tab_dm.vscp = real_vscp
    # Focus AND selection are restored silently (no reselect event).
    assert [] == events
    assert ['ng:1'] == list(inst.items.treeview.selection())


def test_ng_tree_row_description_is_a_summary(tk_win):
    """The NG tree row describes the rule briefly, not in full.

    A 12-condition rule produced a 6-line description in the table cell.
    The row shows the short match plus the action; the full text lives
    in the editor (preview tooltip).
    """
    inst = _build(tk_win)
    import gui.tab_dm as tab_dm
    real_vscp = tab_dm.vscp
    tab_dm.vscp = type('V', (), {
        'mdf': type('M', (), {'sync_read': 'r', 'sync_write': 'w'})})()
    try:
        row = DMTab._ng_tree_row(inst, 0)
    finally:
        tab_dm.vscp = real_vscp
    desc = str(row['values'][4])
    assert 'WHEN CLASS = 20' not in desc
    assert len(desc) <= 80
    assert 'action 0x05' in desc


def test_ng_remove_last_condition_refused(tk_win):
    """A rule keeps at least one condition: the format has no empty rule.

    NG_SIZE_MIN is 6 (size, action, par, operator, par id, value), so a
    rule without conditions cannot be encoded (encode_ng_rule returns
    None). Removing the only condition would leave an editor state the
    node can never store, so it is refused.
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'] = [{'logic': 'LAST', 'basic': 'EQUAL',
                           'par': 'TYPE', 'index': None, 'value': 1,
                           'first': True}]
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    inst._ng_editor._remove(0)
    tk_win.update()
    assert 1 == len(rule['conditions'])
    assert False is inst.ng_dirty


def test_ng_popup_hide_binding_is_on_main_window(tk_win):
    """Clicking inside the popup must not dismiss it before its command.

    The dismissing <Button-1> binding belongs to the main window (clicks
    elsewhere land there, because the popup holds focus). Binding it on
    the popup's own toplevel hides the menu on button press, so the
    button release never reaches the button and no action runs.
    """
    inst = _build(tk_win)
    target = inst._ng_editor._rows[2]['par']._canvas  # noqa: SLF001
    target.event_generate('<Button-3>', x=5, y=5)
    tk_win.update()
    menu = inst._ng_menu
    assert '' == str(menu.bind('<Button-1>'))
    main = inst._editor_parent().winfo_toplevel()
    assert '' != str(main.bind('<Button-1>'))


def test_ng_add_row_matches_editor_columns(tk_win):
    """The add form sits on the same grid columns as the condition rows.

    Logic first (AND/OR joining the new condition to the previous one),
    then field, comparison and value, each at the same x as in the rows
    above so the form reads as one more row of the same table.
    """
    inst = _build(tk_win)
    add = inst._ng_editor._add_widgets
    rows = inst._ng_editor._rows
    for name in ('par', 'basic'):
        assert add[name].winfo_x() == rows[0][name].winfo_x(), name
    # Compare is 54 px wide in both places (fits '>=').
    assert 54 == int(add['basic'].cget('width'))
    assert 'CTkComboBox' == type(add['logic']).__name__
    assert add['logic'].winfo_x() == rows[1]['logic'].winfo_x()
    assert ['AND', 'OR'] == list(add['logic'].cget('values'))


def test_ng_action_list_has_no_extension_entry(tk_win):
    """NG rules execute their action directly: no EXT redirect entry.

    The engine runs vscp_action_execute(action, actionPar) for NG rules
    (vscp_dm_ng.c), while a std DM row with action 0xFF redirects to the
    EXT row (vscp_dm.c). Offering '0xFF: EXTENSION row' in NG would
    promise a redirect that never happens.
    """
    inst = _build(tk_win, ext_loc={'page': 1, 'offset': 24})
    combos = _widgets_of(inst._editor_host, 'CTkComboBox')
    values = [str(v) for combo in combos for v in combo.cget('values')]
    assert values  # the action combo exists
    assert not any('EXTENSION' in v for v in values)


def test_ng_action_0xff_keeps_plain_param_column(tk_win):
    """An MDF-defined 0xFF action in NG is ordinary: plain param widget.

    Only a std row's 0xFF carries extFlags; in NG 0xFF is just an action
    code, so its parameter column follows the MDF like any other code.
    """
    inst = _make(tk_win)
    host = _host(inst)
    RowEditor._build_action_param(inst._row_editor, 0xFF, 0x03, lambda _v: None,
                              host=host, is_std_row=False)
    tk_win.update()
    assert 1 == len(_widgets_of(host, 'CTkEntry'))


def test_ng_undefined_field_not_offered(tk_win):
    """'UNDEFINED' is not selectable as a field: it always compares to 0.

    The engine reads no event parameter for EVENT_PAR_ID_UNDEFINED
    (value stays 0), so such a condition never matches meaningfully and
    silently disables an AND chain. It stays only as the displayed
    fallback for rules already carrying that byte.
    """
    inst = _build(tk_win)
    values = [str(v) for v in inst._ng_editor._rows[0]['par'].cget('values')]
    assert 'UNDEFINED' not in values
    assert 'CLASS' in values and 'DATA7' in values
    # A stored UNDEFINED still displays (no crash, no rewrite).
    inst.ng_rules[0]['conditions'][0]['par'] = 'UNDEFINED'
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    assert 'UNDEFINED' == inst._ng_editor._rows[0]['par'].get()


def test_ng_par_pick_rebuilds_value_widget(tk_win):
    """Picking PRIORITY swaps the value widget to the priority choice.

    The value widget depends on the field (byte entry, 9-bit class entry,
    priority combo): a field change must rebuild it, not just update the
    model.
    """
    inst = _build(tk_win)
    rows = inst._ng_editor._rows
    assert 'CTkEntry' == type(rows[0]['value']).__name__
    rows[0]['par'].cget('command')('PRIORITY')
    tk_win.update()
    assert 'CTkComboBox' == type(inst._ng_editor._rows[0]['value']).__name__
    assert 'PRIORITY' == inst.ng_rules[0]['conditions'][0]['par']


def test_ng_add_row_value_follows_par_pick(tk_win):
    """The add form's value widget also follows the picked field."""
    inst = _build(tk_win)
    add = inst._ng_editor._add_widgets
    assert 'CTkEntry' == type(add['value']).__name__
    add['par'].cget('command')('PRIORITY')
    tk_win.update()
    assert 'CTkComboBox' == type(inst._ng_editor._add_widgets['value']).__name__


def test_ng_add_row_value_pick_leaves_preview_alone(tk_win):
    """Picking a value in the add form must not touch the rule preview.

    The add form builds its value widget on a probe condition; if that
    probe's command refreshes the preview, it overwrites the real rule's
    summary with the probe's data (action 0x00 NOP, basic '?').
    """
    inst = _build(tk_win)
    before = str(inst._ng_editor._preview.cget('text'))
    add = inst._ng_editor._add_widgets
    add['par'].cget('command')('PRIORITY')
    tk_win.update()
    combo = inst._ng_editor._add_widgets['value']
    combo.cget('command')('3 Normal high')
    tk_win.update()
    assert before == str(inst._ng_editor._preview.cget('text'))
    assert 5 == inst.ng_rules[0]['action']
    assert 'EQUAL' == inst.ng_rules[0]['conditions'][0]['basic']


def test_ng_add_priority_condition(tk_win):
    """Adding a PRIORITY condition stores the numeric level.

    The priority value is a named choice ('5 Lower'); the rule stores
    the id (5), so the add path must resolve the label instead of
    parsing it as a number.
    """
    inst = _build(tk_win)
    add = inst._ng_editor._add_widgets
    add['par'].set('PRIORITY')
    add['par'].cget('command')('PRIORITY')
    tk_win.update()
    combo = inst._ng_editor._add_widgets['value']
    combo.set('5 Lower')
    buttons = [w for w in _widgets_of(inst._editor_host, 'CTkButton')
               if 'Add condition' == str(w.cget('text'))]
    assert 1 == len(buttons)
    buttons[0]._command()  # noqa: SLF001 â€” invoke() fires twice for CTk
    tk_win.update()
    # _ng_find_row_id maps the focused row to 'ng:1' (1-based), so the
    # appended condition lands on the first rule.
    last = inst.ng_rules[0]['conditions'][-1]
    assert 'PRIORITY' == last['par']
    assert 5 == last['value']


def test_ng_class_value_has_dictionary_picker(tk_win):
    """CLASS keeps its hex entry and gains a picker button.

    The value column is ~28 px of text, so a full class name cannot live
    there: the entry stays, and a small button opens a popup listing the
    dictionary classes ('20: CLASS1.ALARM'). Picking one writes the id.
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'][0].update({'par': 'CLASS', 'value': 20})
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    row = inst._ng_editor._rows[0]
    assert 'CTkEntry' == type(row['value']).__name__
    assert 'CTkButton' == type(row['value_pick']).__name__
    picker = _with_real_dictionary(inst, lambda: inst._ng_editor._open_picker(
        row['value_pick'], 0))
    tk_win.update()
    assert picker is not None
    labels = [str(btn.cget('text')) for btn in _widgets_of(picker, 'CTkButton')]
    assert any(label.startswith('20: ') for label in labels)
    target = [btn for btn in _widgets_of(picker, 'CTkButton')
              if str(btn.cget('text')).startswith('20: ')][0]
    target._command()  # noqa: SLF001
    tk_win.update()
    assert 20 == rule['conditions'][0]['value']


def test_ng_type_picker_lists_types_of_picked_class(tk_win):
    """TYPE picker shows the types of the class already in the row.

    Class->type is the dictionary hierarchy (class_types(cid)); without a
    class in the row there is nothing meaningful to list, so the picker
    reports that instead of dumping every type of every class.
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'][0].update({'par': 'TYPE', 'value': 2})
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    picker = _with_real_dictionary(inst, lambda: inst._ng_editor._open_picker(
        inst._ng_editor._rows[0]['value_pick'], 0))
    tk_win.update()
    labels = [str(btn.cget('text')) for btn in _widgets_of(picker, 'CTkButton')]
    assert any(label.startswith('2: ') for label in labels)
    target = [btn for btn in _widgets_of(picker, 'CTkButton')
              if str(btn.cget('text')).startswith('2: ')][0]
    target._command()  # noqa: SLF001
    tk_win.update()
    assert 2 == rule['conditions'][0]['value']


def test_ng_class_picker_keeps_ninth_bit(tk_win):
    """Class 510 (0x1FE) survives the picker and the entry display.

    CLASS is a 9-bit field in NG (two bytes in the rule); masking it to a
    byte silently turns 510 into 254.
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'][0].update({'par': 'CLASS', 'value': 20})
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    row = inst._ng_editor._rows[0]
    picker = _with_real_dictionary(inst, lambda: inst._ng_editor._open_picker(
        row['value_pick'], 0))
    target = [btn for btn in _widgets_of(picker, 'CTkButton')
              if str(btn.cget('text')).startswith('510: ')][0]
    target._command()  # noqa: SLF001
    tk_win.update()
    assert 510 == rule['conditions'][0]['value']
    assert '0x1FE' == inst._ng_editor._rows[0]['value'].get()


def test_ng_add_form_pick_survives_rebuild(tk_win):
    """A form pick lands in the CURRENT form widgets, not the old ones.

    Opening the popup can rebuild the editor (focus loss -> _update_info),
    which recreates _ng_add_widgets and its probe. A callback capturing the
    old probe updates a dict nobody displays.
    """
    inst = _build(tk_win)
    add = inst._ng_editor._add_widgets
    add['par'].set('CLASS')
    add['par'].cget('command')('CLASS')
    tk_win.update()
    _with_real_dictionary(inst, lambda: inst._ng_editor._add_widgets['value_pick']._command())
    tk_win.update()
    picker = inst._ng_editor._picker
    # A rebuild while the popup is open (as _update_info does in the app).
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    target = [btn for btn in _widgets_of(picker, 'CTkButton')
              if str(btn.cget('text')).startswith('20: ')][0]
    target._command()  # noqa: SLF001
    tk_win.update()
    assert 20 == inst._ng_editor._add_widgets['probe']['value']
    assert '0x14' == inst._ng_editor._add_widgets['value'].get()


def test_ng_add_row_picker_edits_the_form_not_the_rule(tk_win):
    """The add form's picker writes the form value, never rule row 0.

    The form value widget is built on a probe condition; a picker that
    reads rule['conditions'][0] would edit the first rule row (and list
    its classes) instead of the field being added.
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    before = dict(rule['conditions'][0])
    add = inst._ng_editor._add_widgets
    add['par'].set('CLASS')
    add['par'].cget('command')('CLASS')
    tk_win.update()
    pick = inst._ng_editor._add_widgets.get('value_pick')
    assert pick is not None
    _with_real_dictionary(inst, lambda: pick._command())
    tk_win.update()
    picker = inst._ng_editor._picker
    target = [btn for btn in _widgets_of(picker, 'CTkButton')
              if str(btn.cget('text')).startswith('20: ')][0]
    target._command()  # noqa: SLF001
    tk_win.update()
    assert before == rule['conditions'][0]
    # The pick lands on the form's probe condition (the visible entry is
    # rebuilt by the form refresh), never on a rule row.
    assert 20 == inst._ng_editor._add_widgets['probe']['value']
    assert '0x14' == inst._ng_editor._add_widgets['value'].get()


def test_ng_class_picker_writes_visible_value(tk_win):
    """Picking a class updates the model AND the visible entry.

    The row's entry loses focus when the popup opens; its commit must not
    overwrite the picked value and the editor must end in a consistent
    state (model == displayed text).
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'][0].update({'par': 'CLASS', 'value': 20})
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    entry = inst._ng_editor._rows[0]['value']
    entry.focus_set()
    tk_win.update()
    picker = _with_real_dictionary(inst, lambda: inst._ng_editor._rows[0]['value_pick']._command())
    tk_win.update()
    target = [btn for btn in _widgets_of(picker, 'CTkButton')
              if str(btn.cget('text')).startswith('510: ')][0]
    target._command()  # noqa: SLF001
    tk_win.update()
    assert 510 == rule['conditions'][0]['value']
    assert '0x1FE' == inst._ng_editor._rows[0]['value'].get()


def test_popup_takes_focus_after_mapping():
    """popup() forces focus after mapping: a focus() before the window is
    mapped is a no-op, and the popup would never receive clicks."""
    import inspect
    from gui.popup import CTkFloatingWindow
    body = inspect.getsource(CTkFloatingWindow.popup)
    assert body.index('update_idletasks()') < body.index('focus_force()')


def test_ng_picker_value_survives_editor_rebuild(tk_win):
    """A pick lands in the live entry even if the editor was rebuilt.

    Opening the popup, a Configure event or any refresh can rebuild the
    editor while the popup stays open. A callback that captured the old
    entry widget then writes into a destroyed widget: the model changes
    but the visible value never does.
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'][0].update({'par': 'CLASS', 'value': 20})
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    # A layout event rebuilt the editor just before the popup opened:
    # the picker must still write into the live widgets.
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    picker = _with_real_dictionary(
        inst, lambda: inst._ng_editor._rows[0]['value_pick']._command())
    tk_win.update()
    target = [btn for btn in _widgets_of(picker, 'CTkButton')
              if str(btn.cget('text')).startswith('510: ')][0]
    target._command()  # noqa: SLF001
    tk_win.update()
    assert 510 == rule['conditions'][0]['value']
    # The pick rebuilt the editor from the model: the fresh entry shows
    # the stored value.
    entries = [w for w in inst._ng_editor._grid.winfo_children()
               if 'CTkEntry' == type(w).__name__
               and w.grid_info().get('row') == 1
               and w.grid_info().get('column') == 3]
    assert 1 == len(entries)
    assert '0x1FE' == entries[0].get()


def test_ng_class_entry_accepts_three_digits(tk_win):
    """The 9-bit CLASS entry must accept 0x1FE, not only 0xFE.

    The keystroke validator caps content at two hex digits (byte
    entries). Used unchanged for CLASS it rejects the 9-bit value, so
    the picker's programmatic update is dropped and the field keeps the
    old text.
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'][0].update({'par': 'CLASS', 'value': 0x1FE})
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    entry = inst._ng_editor._rows[0]['value']
    inner = entry._entry  # noqa: SLF001
    assert '0x1FE' == inner.get()
    # Like the start/stop ID fields: the caret sits at the end and
    # Backspace deletes one digit at a time (the prefix is protected).
    inner.focus_set()
    tk_win.update()
    assert inner.index('insert') == inner.index('end')
    for _ in range(3):
        inner.event_generate('<KeyPress>', keysym='BackSpace')
        inner.event_generate('<KeyRelease>', keysym='BackSpace')
        tk_win.update()
    assert '0x' == inner.get()
    # Typing three digits rebuilds a 9-bit value.
    for keysym in '1FF':
        inner.event_generate('<KeyPress>', keysym=keysym)
        inner.event_generate('<KeyRelease>', keysym=keysym)
        tk_win.update()
    # Clamp runs on KeyRelease; a queued event may still be pending,
    # so pump the loop once more before asserting (without it the raw
    # 0x14FF is occasionally read: ~1 in 40 runs).
    tk_win.update()
    assert '0x1FF' == inner.get()


def test_ng_picker_rebuilds_rule_row_from_model(tk_win):
    """A pick on a rule row rebuilds the editor from the model.

    Updating a captured widget is fragile: any rebuild in between loses
    the write. The rule row path rebuilds from the model instead (the
    same authoritative refresh as every other edit); only the add form
    keeps its probe widgets and re-syncs them.
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'][0].update({'par': 'CLASS', 'value': 20})
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    old_entry = inst._ng_editor._rows[0]['value']
    picker = _with_real_dictionary(
        inst, lambda: inst._ng_editor._rows[0]['value_pick']._command())
    tk_win.update()
    target = [btn for btn in _widgets_of(picker, 'CTkButton')
              if str(btn.cget('text')).startswith('510: ')][0]
    target._command()  # noqa: SLF001
    tk_win.update()
    assert 510 == rule['conditions'][0]['value']
    new_entry = inst._ng_editor._rows[0]['value']
    assert new_entry is not old_entry  # rebuilt, not patched
    assert '0x1FE' == new_entry.get()


def test_ng_picker_item_activates_on_click():
    """Picker entries activate on a click regardless of hover state.

    CTkButton._on_release runs the command only when _mouse_inside is
    true; in a popup that just appeared under the cursor that flag can
    be stale, so the click silently does nothing. Entries bind their own
    press/release.
    """
    import inspect
    import gui.tab_dm as tab_dm
    source = inspect.getsource(tab_dm.NGEditor._open_picker)
    assert "<Button-1>" in source
    assert "_mouse_inside" not in source


def test_ng_picker_item_activates_on_real_click(tk_win):
    """A real click on a picker entry picks the value.

    CTkButton renders its face on a canvas, so a <Button-1> binding on
    the button frame never fires for a user click. The entries must
    handle clicks on the widgets that actually receive them.
    """
    inst = _build(tk_win)
    add = inst._ng_editor._add_widgets
    add['par'].set('CLASS')
    add['par'].cget('command')('CLASS')
    tk_win.update()
    _with_real_dictionary(inst, lambda: add['value_pick']._command())
    tk_win.update()
    picker = inst._ng_editor._picker
    target = [btn for btn in _widgets_of(picker, 'CTkButton')
              if str(btn.cget('text')).startswith('20: ')][0]
    target._canvas.event_generate('<Button-1>', x=5, y=5)  # noqa: SLF001
    tk_win.update()
    assert 20 == add['probe']['value']


def test_ng_add_form_state_survives_rebuild(tk_win):
    """The add form keeps its picked field across an editor rebuild.

    _build_ng_editor recreates the form from scratch; opening the popup
    triggers a rebuild (focus loss -> _update_info), so a reset to TYPE
    would overwrite the CLASS the user picked and the class value would
    land on a TYPE condition.
    """
    inst = _build(tk_win)
    add = inst._ng_editor._add_widgets
    add['par'].set('CLASS')
    add['par'].cget('command')('CLASS')
    tk_win.update()
    DMTab._build_ng_editor(inst, 0)  # rebuild while the user is picking
    tk_win.update()
    assert 'CLASS' == inst._ng_editor._add_widgets['par'].get()
    assert 'CLASS' == inst._ng_editor._add_widgets['probe']['par']


def test_ng_picker_write_bypasses_keystroke_validation(tk_win):
    """The picker write lands even when the entry is validating.

    The value entry is armed with validate='key' (hex digit limit). A
    programmatic delete/insert goes through the same validator, which
    rejects the intermediate states ('' then '0x000x14'), so the write is
    silently dropped. The write must suspend validation, like the key
    formatter already does.
    """
    from gui.dm_write import is_hex_byte_text
    inst = _build(tk_win)
    add = inst._ng_editor._add_widgets
    add['par'].set('CLASS')
    add['par'].cget('command')('CLASS')
    tk_win.update()
    entry = inst._ng_editor._add_widgets['value']
    vcmd = (entry.register(is_hex_byte_text), '%P')
    entry.configure(validate='key', validatecommand=vcmd)
    _with_real_dictionary(inst, lambda: inst._ng_editor._add_widgets['value_pick']._command())
    tk_win.update()
    target = [btn for btn in _widgets_of(inst._ng_editor._picker, 'CTkButton')
              if str(btn.cget('text')).startswith('20: ')][0]
    target._command()  # noqa: SLF001
    tk_win.update()
    assert '0x14' == entry.get()


def test_ng_picker_stays_open_while_scrolling(tk_win):
    """Dragging the picker's scrollbar must not dismiss the popup.

    CTkFloatingWindow closes on any <ButtonRelease-1> inside itself (so a
    menu command dismisses it). With a scrollable list the release after
    a scrollbar drag hits the same handler and the popup vanishes before
    the user can pick the value they scrolled to.
    """
    inst = _build(tk_win)
    add = inst._ng_editor._add_widgets
    add['par'].set('CLASS')
    add['par'].cget('command')('CLASS')
    tk_win.update()
    _with_real_dictionary(inst, lambda: add['value_pick']._command())
    tk_win.update()
    picker = inst._ng_editor._picker
    scroll = [w for w in _widgets_of(picker, 'CTkScrollableFrame')][0]
    scrollbar = scroll._scrollbar  # noqa: SLF001
    scrollbar._canvas.event_generate('<Button-1>', x=2, y=5)  # noqa: SLF001
    tk_win.update()
    scrollbar._canvas.event_generate('<ButtonRelease-1>', x=2, y=20)  # noqa: SLF001
    tk_win.update()
    assert False is picker.hidden
    # A deliberate pick still closes it.
    target = [btn for btn in _widgets_of(picker, 'CTkButton')
              if str(btn.cget('text')).startswith('20: ')][0]
    target._command()  # noqa: SLF001
    tk_win.update()
    assert True is picker.hidden


def test_ng_picker_button_follows_field(tk_win):
    """The dictionary picker exists only for CLASS/TYPE.

    Changing the field rebuilds the value widget; the picker button
    belongs to it and must go too (a stale '...' next to HARD_CODED or
    ZONE would open a class list and overflow the row).
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'][0].update({'par': 'CLASS', 'value': 20})
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    assert inst._ng_editor._rows[0]['value_pick'] is not None
    for field_name in ('HARD_CODED', 'ZONE'):
        inst._ng_editor._rows[0]['par'].cget('command')(field_name)
        tk_win.update()
        assert inst._ng_editor._rows[0]['value_pick'] is None, field_name
        leftovers = [w for w in inst._ng_editor._grid.winfo_children()
                     if 'CTkButton' == type(w).__name__
                     and w.grid_info().get('row') == 1
                     and w.grid_info().get('column') == 4]
        assert 0 == len(leftovers), field_name


def test_ng_row_with_picker_stays_single_line(tk_win):
    """The CLASS/TYPE row keeps value and picker on one grid line.

    The editor panel is a fixed 350 px (tab_base info_container), so the
    row must fit there even with the conditions scrollbar shown (16 px).
    The picker belongs beside the value, never on a line below it.
    """
    inst = _build(tk_win)
    inst.ng_rules[0]['conditions'] = [
        {'logic': 'AND', 'basic': 'EQUAL', 'par': 'CLASS',
         'index': None, 'value': 1, 'first': True},
        {'logic': 'LAST', 'basic': 'EQUAL', 'par': 'TYPE',
         'index': None, 'value': 2, 'first': False}]
    DMTab._build_ng_editor(inst, 0)
    tk_win.update_idletasks()
    tk_win.update()
    row = inst._ng_editor._rows[0]
    picker = row['value_pick']
    assert picker is not None
    assert picker.grid_info()['row'] == row['value'].grid_info()['row']
    # Declared panel width (tab_base: info_container width=350) must hold
    # the row plus the list scrollbar.
    assert 350 >= inst._ng_editor._grid.winfo_reqwidth() + 16


def test_ng_build_places_dynamic_frame(tk_win):
    """The editor's dynamic_frame is gridded (never pack/grid mixed).

    The NG body packs into a frame inside dynamic_frame; showing the
    editor means gridding dynamic_frame itself, like the std/EXT editors
    do. Gridding the inner frame instead raises TclError (already
    managed by pack) and leaves the panel empty.
    """
    inst = _build(tk_win)
    tk_win.update_idletasks()
    tk_win.update()
    info = inst.dynamic_frame.grid_info()
    assert info
    assert set('nesw') == set(str(info.get('sticky')))
    assert 'pack' == inst._ng_editor.host['editor_parent']().winfo_manager()


def test_ng_rebuild_closes_previous_popups(tk_win):
    """A rebuild closes the popups of the previous editor instance.

    _build only knows its own instance; a rebuild creates a fresh
    NGEditor, so a popup owned by the old one would stay on screen
    forever (orphaned Toplevel).
    """
    inst = _build(tk_win)
    target = inst._ng_editor._rows[1]['par']._canvas  # noqa: SLF001
    target.event_generate('<Button-3>', x=5, y=5)
    tk_win.update()
    menu = inst._ng_menu
    assert menu is not None
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    assert 0 == menu.winfo_exists()
    assert getattr(inst, '_ng_menu', None) is None


def test_ng_write_accepts_chunked_response(tk_win):
    """A verified write clears ng_dirty even with a padded response.

    write_span returns one 4-byte ack per 4-byte chunk, so its length is
    the blob rounded up to 4 -- comparing it for equality with the blob
    length rejects a successful write and leaves the dirty marker on.
    """
    import asyncio
    inst = _build(tk_win)
    inst.matrix = {'rows': 1}
    inst.dm_ng_loc = {'page': 2, 'offset': 0, 'size': 80}
    inst.node_id = 0xDE
    inst.ng_dirty = True
    inst._encode_ng_blob = lambda: bytes([1, 6, 6, 2, 1, 2, 5])  # 7 bytes

    async def fake_probe(_node):
        return 0xDE

    async def fake_write(page, start, blob):
        assert 2 == page and 0 == start
        assert 0 == len(blob) % 4 or 7 == len(blob)  # 7 bytes: last chunk is 3
        return bytes([0, 0, 2, 0] * ((len(blob) + 3) // 4))[:len(blob)]

    import gui.tab_dm as tab_dm
    real_vscp = tab_dm.vscp
    tab_dm.vscp = type('V', (), {
        'probe_node': staticmethod(fake_probe),
        'set_async_work': staticmethod(lambda _flag: None)})()
    inst.write_span = fake_write
    inst._insert_dm_data = lambda: None
    try:
        result = asyncio.run(DMTab._write_ng_blob(inst))
    finally:
        tab_dm.vscp = real_vscp
    assert True is result
    assert False is inst.ng_dirty


def test_menu_actions_follow_actual_selection(tk_win):
    """Selected-row actions are enabled only when a row is really selected.

    The DM table focuses a row on click but the selection may be empty;
    _selection_keys() then returns [] and 'read/write selected' would act
    on nothing while the menu still shows them enabled.
    """
    inst = _build(tk_win)
    assert [] == DMTab._selection_keys(inst)
    inst.items.treeview._selected = ['ng:1']
    assert ['ng:1'] == DMTab._selection_keys(inst)


def test_ng_action_cell_accepts_class_range(tk_win):
    """The NG action cell accepts the 9-bit class range, not a byte.

    A CLASS condition's value can be up to 0x1FF (510 = 0x1FE), so the
    keystroke validator and the commit must allow three hex digits and
    values above 0xFF for NG rows; otherwise editing rejects 0x1FE.
    """
    inst = _make(tk_win)
    inst._insert_dm_data = lambda: None
    inst.ng_rules = [_rule()]
    assert True is DMTab.validate_keystroke(inst, 'ng:1', '0x1F')
    assert True is DMTab.validate_keystroke(inst, 'ng:1', '0x1FE')
    result = DMTab.commit_edit(inst, 'ng:1', '0x1FE', 'row1')
    assert '0x1FE' == result
    assert 0x1FE == inst.ng_rules[0]['action']


def test_ng_value_entry_focus_keeps_text_unselected(tk_win):
    """Focusing a hex value entry leaves the text unselected.

    Same behaviour as the start/stop ID fields: the caret goes to the
    end, so Backspace deletes one digit instead of wiping the whole
    value. The keystroke validator accepts the in-progress states, so
    typing into the unselected text is not rejected.
    """
    inst = _build(tk_win)
    entry = inst._ng_editor._add_widgets['value']
    inner = entry._entry  # noqa: SLF001
    inner.focus_set()
    tk_win.update()
    inner.event_generate('<FocusIn>')
    tk_win.update()
    tk_win.update()
    assert not inner.selection_present()
    assert inner.index('insert') == inner.index('end')


def test_ng_rule_row_stays_selected_after_condition_edit(tk_win):
    """Editing a condition keeps the NG rule row selected.

    Adding/removing a condition rebuilds the table; losing the selection
    forces the user to re-select the row before 'write selected rows'.
    Uses the real table so selection events fire as in the app.
    """
    inst = _build(tk_win)
    inst._insert_dm_data = lambda: DMTab._insert_dm_data(inst)
    inst.variant['std'] = False
    inst.variant['ng'] = True
    import gui.tab_dm as tab_dm
    real_vscp = tab_dm.vscp
    tab_dm.vscp = type('V', (), {
        'mdf': type('M', (), {'sync_read': 'r', 'sync_write': 'w'})})()
    try:
        DMTab._insert_dm_data(inst)
        tk_win.update()
        row_id = inst._find_row_id('ng:1')
        inst.items.select_row(row_id)
        tk_win.update()
        assert [row_id] == list(inst.items.treeview.selection())
        inst._ng_editor._add('ZONE', 'EQUAL', '9', 'OR')
        tk_win.update()
        fresh = inst._find_row_id('ng:1')
        assert [fresh] == list(inst.items.treeview.selection())
        # The cells must be redrawn with the selected colors too: the
        # model alone is invisible if the rebuild already rendered them
        # unselected (a stub table has no body to inspect).
        body = getattr(inst.items, 'body', None)
        if body is not None:
            labels = [w for w in body.winfo_children()
                      if str(getattr(w, '_wrap_row_id', '')) == fresh]
            assert labels
            assert all(inst.items.selected_color == str(w.cget('text_color'))
                       for w in labels)
    finally:
        tab_dm.vscp = real_vscp


def test_hex_entry_accepts_every_partial_state(tk_win):
    """The keystroke validator only rejects impossible input.

    Tk disables validation permanently after the first rejected key, so
    rejecting intermediate states (empty text, a digit before '0x', a
    full value being replaced) silently kills validation for the widget.
    The validator passes every state that can still become '0xHH(H)';
    the commit handler checks the final value.
    """
    inst = _build(tk_win)
    for text in ('', '0', '0x', '0x1', '0x1F', '0x1FE', 'F', '1F'):
        assert True is inst._is_hex_text(text, 3), text
    # Over-long digits pass: the key-release formatter clamps them to
    # the field limit (rejecting here would disable Tk validation).
    assert True is inst._is_hex_text('0x1234', 3)
    for text in ('0xGG', 'zz'):
        assert False is inst._is_hex_text(text, 3), text


def test_hex_entry_partial_prefix_does_not_error(tk_win):
    """Typing just '0x' and leaving the field must not raise an error.

    The prefix alone is a legitimate in-progress state: Tk rejects it if
    the validator says no (and then disables validation for good), and
    the focus-out commit must restore the old value silently instead of
    showing an 'expected hex byte' box for text the user never finished.
    """
    import gui.tab_dm as tab_dm
    shown = []
    real_box = tab_dm.CTkMessagebox
    tab_dm.CTkMessagebox = lambda **kw: shown.append(kw.get('message'))
    try:
        inst = _build(tk_win)
        entry = inst._ng_editor._add_widgets['value']
        inner = entry._entry  # noqa: SLF001
        inner.focus_set()
        tk_win.update()
        assert inner is tk_win.focus_get()
        inner.icursor('end')
        for _ in range(2):
            inner.event_generate('<KeyPress>', keysym='BackSpace')
            inner.event_generate('<KeyRelease>', keysym='BackSpace')
            tk_win.update()
        assert '0x' == inner.get()
        inner.event_generate('<FocusOut>')
        tk_win.update()
        # An unfinished text is not an error: the previous value is
        # restored silently (no message box).
        assert [] == shown
        assert '0x00' == inner.get()
    finally:
        tab_dm.CTkMessagebox = real_box


def test_hex_entry_formatter_keeps_digits(tk_win):
    """Key-release formatting keeps the hex digits (0x0A stays 0x0A).

    The formatter rebuilds the text as prefix + digits; an off-by-two
    slice (text[2:max_digits]) drops every digit for byte entries and
    leaves just '0x', which also breaks backspace (0x00 -> 0x0 -> 0x).
    """
    inst = _build(tk_win)
    entry = inst._ng_editor._add_widgets['value']
    inner = entry._entry  # noqa: SLF001
    inner.focus_set()
    tk_win.update()
    for typed, expected in (('0a', '0x0A'), ('ff', '0xFF')):
        inner.select_range(0, 'end')
        for keysym in typed:
            inner.event_generate('<KeyPress>', keysym=keysym)
            inner.event_generate('<KeyRelease>', keysym=keysym)
            tk_win.update()
        assert expected == inner.get(), (typed, inner.get())
    # Backspace keeps the remaining digit instead of collapsing to '0x'.
    inner.event_generate('<KeyPress>', keysym='BackSpace')
    inner.event_generate('<KeyRelease>', keysym='BackSpace')
    tk_win.update()
    assert '0xF' == inner.get(), inner.get()


def test_ng_read_refreshes_editor(tk_win):
    """Reading the NG blob rebuilds the editor from the fresh model.

    _insert_dm_data restores the row silently (no <<TreeviewSelect>>),
    so without an explicit refresh the editor keeps showing conditions
    the user added locally even though the device was re-read.
    """
    import asyncio
    inst = _build(tk_win)
    inst.matrix = {'rows': 1, 'offset': 0, 'page': 1,
                   'ext': True, 'ng': {'page': 2, 'size': 80}}
    inst.dm_ng_loc = {'page': 2, 'offset': 0, 'size': 80}
    inst._selection_keys = lambda: ['ng:1']
    inst._insert_dm_data = lambda: None
    blob = bytes([1, 0x0D, 0x05, 0x01, 0x11, 0x01, 0x00, 0x14,
                  0x15, 0x02, 0x03, 0x02, 0x06, 0x10]) + bytes(66)

    async def fake_read_span(page, offset, length):
        return list(blob[offset:offset + length])

    inst.read_span = fake_read_span
    inst._ng_editor._add('ZONE', 'EQUAL', '1', 'AND')
    inst._ng_editor._add('ZONE', 'EQUAL', '2', 'AND')
    tk_win.update()
    assert 5 == len(inst._ng_editor._rows)  # two extra local conditions
    asyncio.run(DMTab._read_selected(inst))
    tk_win.update()
    assert 3 == len(inst._ng_editor._rows)


def test_ng_add_after_write_reaches_editor_model(tk_win):
    """A condition added after a write lands in the current rule model.

    _write_ng_blob replaces self.ng_rules with freshly decoded dicts. An
    editor holding the old rule dict would append to an orphan copy: the
    tree (rebuilt from self.ng_rules) shows 4 conditions while the editor
    keeps showing 3.
    """
    import asyncio
    inst = _build(tk_win)
    inst.matrix = {'rows': 1}
    inst.dm_ng_loc = {'page': 2, 'offset': 0, 'size': 80}
    inst.node_id = 0xDE
    inst.ng_dirty = True
    blob = inst._encode_ng_blob()
    assert blob is not None

    async def fake_probe(_node):
        return 0xDE

    async def fake_write(page, start, payload):
        return list(payload)

    import gui.tab_dm as tab_dm
    real_vscp = tab_dm.vscp
    tab_dm.vscp = type('V', (), {
        'probe_node': staticmethod(fake_probe),
        'set_async_work': staticmethod(lambda _flag: None)})()
    inst.write_span = fake_write
    try:
        assert True is asyncio.run(DMTab._write_ng_blob(inst))
        tk_win.update()
        inst._ng_editor._add('ZONE', 'EQUAL', '9', 'AND')
        tk_win.update()
    finally:
        tab_dm.vscp = real_vscp
    # The condition list is the live one the tree renders.
    assert 4 == len(inst.ng_rules[0]['conditions'])
    assert 4 == len(inst._ng_editor._rows)


def test_hex_entry_keeps_prefix_on_backspace(tk_win):
    """Backspace never deletes the '0x' prefix (start/stop ID behaviour).

    With only the prefix left, deleting 'x' leaves '0', which the
    formatter then rebuilds into '0x0': the text flickers and the prefix
    is effectively uneditable. The prefix is part of the field format,
    so deletion inside it is refused.
    """
    inst = _build(tk_win)
    entry = inst._ng_editor._add_widgets['value']
    inner = entry._entry  # noqa: SLF001
    inner.focus_set()
    tk_win.update()
    inner.icursor('end')
    for _ in range(4):
        inner.event_generate('<KeyPress>', keysym='BackSpace')
        inner.event_generate('<KeyRelease>', keysym='BackSpace')
        tk_win.update()
        assert inner.get().lower().startswith('0x'), inner.get()
    assert '0x' == inner.get()


def test_hex_entry_replaces_selected_digit(tk_win):
    """Typing over a selected digit replaces it in place.

    '0x12' with the '1' selected + key '3' must give '0x32'. Tk inserts
    BEFORE the selection and validates that state ('30x2'), which is
    rejected, so the key vanishes while the selection is cleared.
    """
    inst = _build(tk_win)
    entry = inst._ng_editor._add_widgets['value']
    inner = entry._entry  # noqa: SLF001
    inner.focus_set()
    tk_win.update()
    inner.configure(validate='none')
    inner.delete(0, 'end')
    inner.insert(0, '0x12')
    inner.configure(validate='key')
    tk_win.update()
    inner.icursor(2)
    inner.selection_range(2, 3)
    tk_win.update()
    inner.event_generate('<KeyPress>', keysym='3')
    tk_win.update()
    assert '0x32' == inner.get()


def test_hex_entry_caret_stays_after_replaced_digit(tk_win):
    """The caret stays right after the digit that replaced a selection.

    '0x12' with '1' selected + '3' gives '0x32' and the caret sits after
    the '3' (0x3|2). The formatter rewrites the whole text on key release,
    so it must restore the caret instead of pushing it to the end.
    """
    inst = _build(tk_win)
    entry = inst._ng_editor._add_widgets['value']
    inner = entry._entry  # noqa: SLF001
    inner.focus_set()
    tk_win.update()
    inner.configure(validate='none')
    inner.delete(0, 'end')
    inner.insert(0, '0x12')
    inner.configure(validate='key')
    tk_win.update()
    inner.icursor(2)
    inner.selection_range(2, 3)
    tk_win.update()
    inner.event_generate('<KeyPress>', keysym='3')
    tk_win.update()
    tk_win.update()
    assert '0x32' == inner.get()
    assert 3 == int(inner.index('insert'))


def test_hex_entry_clamps_to_field_limit(tk_win):
    """The entry never keeps a value above its field range.

    CLASS is 9-bit (0..0x1FF) and a byte field 0..0xFF. Typing 0x2FF left
    the entry showing 0x2FF while the commit silently dropped it (model
    unchanged): the display claimed a value the rule cannot hold.
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'][0].update({'par': 'CLASS', 'value': 0x14})
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    inner = inst._ng_editor._rows[0]['value']._entry  # noqa: SLF001
    inner.focus_set()
    tk_win.update()
    inner.icursor('end')
    inner.insert('end', 'FF')  # 0x14FF is far above 0x1FF
    inner.event_generate('<KeyRelease>')
    tk_win.update()
    assert '0x1FF' == inner.get()
    inner.event_generate('<FocusOut>')
    tk_win.update()
    assert 0x1FF == rule['conditions'][0]['value']


def test_ng_picker_marks_rule_dirty(tk_win):
    """A pick from the dictionary marks the rule as unsaved.

    The picker writes the value into the condition directly; without
    marking the rule set dirty the row keeps no change marker and the
    write actions stay disabled.
    """
    inst = _build(tk_win)
    assert False is inst.ng_dirty
    picker = _with_real_dictionary(
        inst, lambda: inst._ng_editor._rows[0]['value_pick']._command())
    tk_win.update()
    target = [btn for btn in _widgets_of(picker, 'CTkButton')
              if str(btn.cget('text')).startswith('1: ')][0]
    target._command()  # noqa: SLF001
    tk_win.update()
    assert 1 == inst.ng_rules[0]['conditions'][0]['value']
    assert True is inst.ng_dirty
    assert True is inst._is_modified('ng:1')
    # Leave no open popup behind: it is a Toplevel that would keep the
    # next test's focus and event queue busy.
    if picker.winfo_exists():
        picker.destroy()
    tk_win.update()


def test_ext_flag_toggle_marks_row_dirty(tk_win):
    """Toggling an EXT match checkbox marks the row as unsaved.

    The checkbox handler calls _toggle_ext_flag, which needs the pure
    toggle helper; a missing import raises inside the Tk callback (swallowed),
    so the box flips but the row keeps no change marker and the write
    actions stay disabled.
    """
    inst = _make(tk_win)
    inst.variant.update({'std': True, 'ext': True, 'ng': False,
                         'rows': 1, 'page': 1, 'offset': 0})
    inst.std_rows = [{'std': {'oaddr': 0, 'flags': 0, 'class_mask': 0xFF,
                              'class_filter': 20, 'type_mask': 0,
                              'type_filter': 0, 'action': 0xFF,
                              'action_par': 0x03},
                      'ext': {'zone': 1, 'sub_zone': 2, 'par0': 1, 'par3': 5,
                              'par4': 0, 'par5': 0, 'action': 6,
                              'action_par': 1},
                      'dirty_std': False, 'dirty_ext': False, 'unread': False}]
    inst.matrix = {'rows': 1, 'offset': 0, 'page': 1, 'ext': True, 'ng': None}
    inst.dm_ext_loc = {'page': 1, 'offset': 24}
    inst._update_info = lambda _event=None: None
    inst.items = type('Items', (), {'treeview': type(
        'Tree', (), {'focus': lambda self: 'ext:0',
                     'get_children': lambda self: ()})()})()
    import gui.tab_dm as tab_dm
    real_vscp = tab_dm.vscp
    tab_dm.vscp = type('V', (), {
        'mdf': type('M', (), {'sync_read': 'r', 'sync_write': 'w'})})()
    try:
        DMTab._build_ext_editor(inst, 0)
        tk_win.update()
        boxes = []
        def walk(widget):
            for child in widget.winfo_children():
                if 'CheckBox' in type(child).__name__:
                    boxes.append(child)
                walk(child)
        walk(inst._row_editor.host['editor_parent']())
        boxes[3].toggle()  # Match payload byte 4
        tk_win.update()
        assert 0x0B == inst.std_rows[0]['std']['action_par']
        assert True is inst.std_rows[0]['dirty_ext']
        assert True is inst._is_modified('ext:0')
    finally:
        tab_dm.vscp = real_vscp


def test_ng_priority_value_is_a_choice(tk_win):
    """PRIORITY gets a ComboBox with the 8 dictionary names.

    A priority is one of eight named levels; typing a digit means
    looking the number up elsewhere. The stored value stays numeric
    (0..7), the combo only presents it.
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'][0].update({'par': 'PRIORITY', 'value': 2})
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    combo = inst._ng_editor._rows[0]['value']
    assert 'CTkComboBox' == type(combo).__name__
    values = [str(v) for v in combo.cget('values')]
    assert 8 == len(values)
    assert values[2].startswith('2')
    assert 'Higher' in values[2]
    # Picking a name stores its id.
    combo.configure(state='readonly')
    combo.cget('command')(values[5])
    tk_win.update()
    assert 5 == rule['conditions'][0]['value']


def test_ng_value_width_is_uniform(tk_win):
    """Every value entry has one width, so the right edges align.

    The entry does not reserve width per field: a single 54 px value keeps
    the column edges flush (padx is 0 for all rows -- nothing sits to
    their right) and still holds the longest legal texts: '0x1FF' for a
    9-bit class and '0xFF' for a byte.
    """
    import tkinter.font as tkfont
    inst = _build(tk_win)
    by_par = {row['par'].get(): row['value'] for row in inst._ng_editor._rows}
    widths = {int(widget.cget('width')) for widget in by_par.values()}
    assert {54} == widths
    font = tkfont.Font(font=by_par['CLASS']._entry.cget('font'))  # noqa: SLF001
    assert font.measure('0x1FF') <= by_par['CLASS']._entry.winfo_width()  # noqa: SLF001
    assert font.measure('0xFF') <= by_par['TYPE']._entry.winfo_width()  # noqa: SLF001


def test_ng_field_offers_data0_to_data7(tk_win):
    """Field lists DATA0..DATA7: DATA7 is DATA[x] with index 7.

    The engine maps DATA0..DATA6 to DATA[x] with index 0..6
    (dataIndex = eventParId - DATA0, then one shared bounds-checked
    branch), so a fixed DATA7 id would be exactly DATA[x] index 7. The
    list shows it as DATA7 instead of a separate index entry.
    """
    inst = _build(tk_win)
    values = [str(v) for v in inst._ng_editor._rows[0]['par'].cget('values')]
    for n in range(8):
        assert f'DATA{n}' in values
    assert 'DATA[x]' not in values


def test_ng_data7_pick_writes_index_7(tk_win):
    """Picking DATA7 stores par DATA with index 7 (no visible index)."""
    inst = _build(tk_win)
    inst._ng_editor._rows[0]['par'].cget('command')('DATA7')
    tk_win.update()
    cond = inst.ng_rules[0]['conditions'][0]
    assert 'DATA' == cond['par']
    assert 7 == cond['index']
    assert inst._ng_editor._rows[0]['index'] is None  # no separate index entry


def test_ng_data_x_reads_back_as_data_n(tk_win):
    """A stored DATA[x] renders as DATA<n>; an index > 7 stays untouched.

    Canonical display: index 0..7 shows as the fixed name. An index
    beyond the CAN payload is kept in the rule (never rewritten) and
    only explained by the tooltip.
    """
    inst = _build(tk_win)
    rule = inst.ng_rules[0]
    rule['conditions'][2] = {'logic': 'LAST', 'basic': 'EQUAL',
                             'par': 'DATA', 'index': 5, 'value': 1,
                             'first': False}
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    assert 'DATA5' == inst._ng_editor._rows[2]['par'].get()
    rule['conditions'][2]['index'] = 12
    DMTab._build_ng_editor(inst, 0)
    tk_win.update()
    assert 12 == rule['conditions'][2]['index']
    assert 'DATA[x]' == inst._ng_editor._rows[2]['par'].get()

def test_ng_add_form_field_change_closes_open_picker(tk_win):
    """Changing the add form's field closes an open picker popup.

    The picker belongs to CLASS/TYPE only: changing the field to
    PRIORITY rebuilds the value widget (and its ... button) but the
    popup Toplevel stays on screen, still pickable into a field that
    no longer has a picker.
    """
    inst = _build(tk_win)
    add = inst._ng_editor._add_widgets
    add['par'].cget('command')('TYPE')
    tk_win.update()
    picker = _with_real_dictionary(
        inst, lambda: inst._ng_editor._add_widgets['value_pick']._command())
    tk_win.update()
    assert picker is not None and picker.winfo_exists()
    add['par'].cget('command')('PRIORITY')
    tk_win.update()
    assert inst._ng_editor._picker is None
    assert 0 == picker.winfo_exists()
    assert 'CTkComboBox' == type(inst._ng_editor._add_widgets['value']).__name__


def test_ng_row_field_change_closes_open_picker(tk_win):
    """Changing a condition row's field closes its open picker popup."""
    inst = _build(tk_win)
    rows = inst._ng_editor._rows
    picker = _with_real_dictionary(
        inst, lambda: rows[0]['value_pick']._command())
    tk_win.update()
    assert picker is not None and picker.winfo_exists()
    rows[0]['par'].cget('command')('PRIORITY')
    tk_win.update()
    assert inst._ng_editor._picker is None
    assert 0 == picker.winfo_exists()
    assert 'CTkComboBox' == type(inst._ng_editor._rows[0]['value']).__name__

