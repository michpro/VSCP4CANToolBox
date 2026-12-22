"""Regression test: RemoteVarsTab decodes Value from the shared snapshot.

Covers the 2026-11-29 Remote Variables regression (empty Value column
while Registers showed live values): the registers tab owns the bus
snapshot and RemoteVarsTab renders from it via refresh_from_registers.
A logic-level replica of that method must fill variable displays from
snapshot bytes, or the tab stays blank after every read.

@file test_remote_vars_refresh.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'tests'))

from gui_leaf_loader import load_gui_leaf  # noqa: E402

sys.path.insert(0, str(REPO / 'vscp'))

from mdf_parser import MdfParser  # noqa: E402
from remote_vars import decode_value, type_size  # noqa: E402


def _span(var: dict) -> int:
    """Register span for a variable (mirrors RemoteVarsTab._variable_span)."""
    result = type_size(var.get('type', 'unknown'), var.get('size', 0))
    return result if 1 <= result else 1


def _refresh(variables_data: dict, snapshot: dict) -> dict:
    """Logic replica of RemoteVarsTab.refresh_from_registers (no Tk).

    Args:
        variables_data: {name: var record} with page/offset/type/bitpos.
        snapshot: {page: {addr: {'value': '0xNN'}}} from the registers tab.

    Returns:
        dict: {name: display} for fully covered variables.
    """
    filled = {}
    for name, var in variables_data.items():
        page = int(var.get('page', 0))
        offset = int(var.get('offset', 0))
        span = _span(var)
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
            display = decode_value(var.get('type', 'unknown'),
                                   bytes(collected), var.get('bitpos', 0))
            if display:
                filled[name] = display
    return filled


def test_refresh_fills_panel_values():
    """Panel snapshot decodes to the values the device reported."""
    parser = MdfParser()
    parser.parse((REPO / 'mdf' / 'touch_switch.mdf').read_text(encoding='utf-8'))
    variables = {item['name']: item for item in parser.get_remote_variables_info()}
    snapshot = parser.get_registers_info()
    filled = _refresh(variables, snapshot)
    assert '650' == filled['Temp: Alarm Threshold']
    assert '20' == filled['Temp: Hysteresis']
    assert '0' == filled['Temp: Report Interval']
    assert '0' == filled['Temp: Current Value']


def test_refresh_partial_snapshot_skips_gaps():
    """Missing span bytes leave that variable blank, others still fill."""
    parser = MdfParser()
    parser.parse((REPO / 'mdf' / 'touch_switch.mdf').read_text(encoding='utf-8'))
    variables = {item['name']: item for item in parser.get_remote_variables_info()}
    snapshot = parser.get_registers_info()
    del snapshot[0][25]
    filled = _refresh(variables, snapshot)
    assert 'Temp: Alarm Threshold' not in filled
    assert '20' == filled['Temp: Hysteresis']
