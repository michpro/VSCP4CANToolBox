"""Pure valuelist normalization (no Tk): MDF valuelist to combo entries.

_gui.tab_base.ConfigTabBase._valuelist_items normalizes the three MDF
shapes (dict {val: {...}}, list of dicts with 'value', plain list =
index-as-value) into [(int_value, label, desc)]; the Tk shell only
builds the ComboBox from the result. Testable without a GUI.
"""
from __future__ import annotations


def valuelist_items(valuelist) -> list:
    """Normalizes an MDF valuelist to [(int_value, label, desc)].

    Args:
        valuelist: Raw valuelist: dict {val: {name, description} | name},
            list of {'value', 'name', ...} dicts, or plain list (index
            is the value).

    Returns:
        list: [(value_int, label, description), ...]; unparseable
            entries skipped.
    """
    result = []
    items = []
    if isinstance(valuelist, dict):
        items = list(valuelist.items())
    elif isinstance(valuelist, list):
        for idx, item in enumerate(valuelist):
            if isinstance(item, dict):
                val = item.get('value')
                if val is not None:
                    items.append((val, item))
            else:
                items.append((idx, {'name': str(item)}))

    for val_key, val_data in items:
        try:
            val_int = int(str(val_key), 0)
            if isinstance(val_data, dict):
                label = val_data.get('name', str(val_int))
                desc = val_data.get('description', '')
            else:
                label = str(val_data)
                desc = ''
            result.append((val_int, label, desc))
        except (ValueError, TypeError):
            continue
    return result
